"""Durable, bounded-memory full/delta session files and lossless replay."""
from datetime import datetime, timezone
import gzip
import json
import os
from pathlib import Path
import shutil

if __package__:
    from .fusion_runtime import identity
else:
    from fusion_runtime import identity


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def write_json(path, value):
    """Replace only a recorder-owned metadata file after the new contents are durable."""
    path = Path(path)
    temporary = path.with_suffix(path.suffix + '.tmp')
    with temporary.open('w', encoding='utf-8') as output:
        json.dump(value, output, ensure_ascii=False, allow_nan=False, indent=2)
        output.write('\n')
        output.flush()
        os.fsync(output.fileno())
    os.replace(temporary, path)


class SessionWriter:
    def __init__(self, directory, metadata, segment_bytes=32 * 1024 * 1024, checkpoint_seconds=30):
        self.directory = Path(directory)
        # Every session owns a fresh directory. Never truncate a previous recording.
        self.directory.mkdir(parents=True, exist_ok=False)
        (self.directory / 'control').mkdir()
        self.metadata = dict(metadata, schema='bloodroot.session.v1', status='recording')
        write_json(self.directory / 'session.json', self.metadata)
        self.segment_bytes = segment_bytes
        self.checkpoint_ns = int(checkpoint_seconds * 1e9)
        self.part = 0
        self.output = None
        self.path = None
        self.previous = None
        self.previous_sequence = None
        self.previous_epoch = None
        self.last_full_ns = None
        self.bytes_written = 0
        self.counts = {'snapshots': 0, 'markers': 0, 'gaps': 0, 'parts': 0}

    def _seal(self):
        if self.output is None:
            return
        self.output.close()
        self.output = None
        # Keep the durable plain part until a complete gzip has been installed.
        temporary = self.path.with_suffix(self.path.suffix + '.gz.tmp')
        compressed = self.path.with_suffix(self.path.suffix + '.gz')
        with self.path.open('rb') as source, temporary.open('xb') as target:
            with gzip.GzipFile(fileobj=target, mode='wb', compresslevel=1, mtime=0) as zipped:
                shutil.copyfileobj(source, zipped, length=1024 * 1024)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary, compressed)
        self.path.unlink()

    def _prepare(self):
        if self.output is not None and self.bytes_written >= self.segment_bytes:
            self._seal()
        if self.output is None:
            self.part += 1
            self.counts['parts'] = self.part
            self.path = self.directory / f'part-{self.part:06d}.jsonl'
            self.output = self.path.open('x', encoding='utf-8', newline='\n')
            self.bytes_written = 0
            self.previous = None
            self.previous_sequence = None
            self.previous_epoch = None
            self.last_full_ns = None

    def _write(self, record):
        line = json.dumps(record, ensure_ascii=True, allow_nan=False, separators=(',', ':')) + '\n'
        self.output.write(line)
        self.output.flush()
        os.fsync(self.output.fileno())
        self.bytes_written += len(line)

    def event(self, kind, **fields):
        self._prepare()
        self._write({'kind': kind, 'recorded_at': utc_now(), **fields})
        if kind == 'marker':
            self.counts['markers'] += 1
        if kind == 'gap':
            self.counts['gaps'] += 1
            self.previous = None

    def snapshot(self, snapshot):
        self._prepare()
        rows = {identity(row): row for row in snapshot['objects']}
        if len(rows) != len(snapshot['objects']):
            raise ValueError('duplicate object identities in a snapshot')
        full = (self.previous is None or self.last_full_ns is None
                or self.previous_epoch != snapshot['frame_epoch'] or not snapshot['frame_stable']
                or snapshot['finished_ns'] - self.last_full_ns >= self.checkpoint_ns)
        fields = {key: value for key, value in snapshot.items() if key != 'objects'}
        if full:
            record = dict(kind='snapshot', mode='full', snapshot=fields, objects=list(rows.values()))
        else:
            record = dict(kind='snapshot', mode='delta', snapshot=fields,
                          previous_sequence=self.previous_sequence,
                          upsert=[row for key, row in rows.items() if self.previous.get(key) != row],
                          remove=[list(key) for key in self.previous.keys() - rows.keys()])
        self._write(record)
        self.previous = rows
        self.previous_sequence = snapshot['sequence']
        self.previous_epoch = snapshot['frame_epoch']
        if full:
            self.last_full_ns = snapshot['finished_ns']
        self.counts['snapshots'] += 1

    def finish(self, reason, error=None):
        self._prepare()
        self.event('stop', reason=reason, error=error, counts=dict(self.counts))
        self._seal()
        self.metadata.update(status='stopped', stopped_at=utc_now(), stop_reason=reason,
                             error=error, counts=dict(self.counts))
        write_json(self.directory / 'session.json', self.metadata)
        return self.metadata

    def close_unsealed(self):
        """Retain an active plain part if compression or finalization fails."""
        if self.output is not None:
            self.output.close()
            self.output = None


def records(directory):
    """Read sealed parts and recover complete lines from an interrupted active part."""
    directory = Path(directory)
    parts = {}
    for path in directory.glob('part-*.jsonl*'):
        if path.name.endswith('.tmp'):
            continue
        if path.name.endswith('.jsonl.gz'):
            parts[path.name[:-3]] = path
        elif path.name.endswith('.jsonl'):
            parts.setdefault(path.name, path)
    numbers = sorted(int(name.removeprefix('part-').removesuffix('.jsonl')) for name in parts)
    if numbers != list(range(1, len(numbers) + 1)):
        raise ValueError('missing or misnumbered recording part')
    metadata = read_metadata(directory)
    if metadata.get('status') == 'stopped' and metadata['counts']['parts'] != len(parts):
        raise ValueError('recording part count does not match the finalized manifest')
    for name in sorted(parts):
        path = parts[name]
        compressed = path.name.endswith('.gz')
        opener = gzip.open if compressed else open
        with opener(path, 'rt', encoding='utf-8') as source:
            for line_number, line in enumerate(source, 1):
                if not line.endswith('\n'):
                    if compressed:
                        raise ValueError(f'incomplete record in sealed part {path.name}:{line_number}')
                    break  # Force-close can interrupt the last write; earlier records remain valid.
                try:
                    yield json.loads(line)
                except ValueError as error:
                    raise ValueError(f'invalid record {path.name}:{line_number}: {error}') from error


def replay(directory):
    objects = None
    sequence = None
    last_sequence = -1
    for record in records(directory):
        if record['kind'] == 'gap':
            objects = None
            sequence = None
        if record['kind'] != 'snapshot':
            yield record
            continue
        if record['snapshot']['sequence'] != last_sequence + 1:
            raise ValueError('missing or reordered snapshot sequence')
        if record['mode'] == 'full':
            objects = {identity(row): row for row in record['objects']}
        elif record['mode'] == 'delta':
            if objects is None or record['previous_sequence'] != sequence:
                raise ValueError('delta has no matching preceding snapshot')
            for key in record['remove']:
                if tuple(key) not in objects:
                    raise ValueError('delta removes a missing instance')
                del objects[tuple(key)]
            for row in record['upsert']:
                objects[identity(row)] = row
        else:
            raise ValueError('unknown snapshot encoding')
        sequence = record['snapshot']['sequence']
        last_sequence = sequence
        # Rows are replaced, never mutated, so previously yielded snapshots stay unchanged.
        yield {'kind': 'snapshot', 'snapshot': dict(record['snapshot'], objects=list(objects.values()))}


def snapshots(directory):
    for event in replay(directory):
        if event['kind'] == 'snapshot':
            yield event['snapshot']


def read_metadata(directory):
    with (Path(directory) / 'session.json').open(encoding='utf-8') as source:
        metadata = json.load(source)
    if metadata.get('schema') != 'bloodroot.session.v1':
        raise ValueError('unsupported session schema')
    return metadata


def export_pair(directory, before, after):
    if before < 0 or after <= before:
        raise ValueError('select two snapshot sequences in increasing order')
    metadata = read_metadata(directory)
    selected = {}
    for snapshot in snapshots(directory):
        sequence = snapshot['sequence']
        if sequence in (before, after):
            selected[sequence] = snapshot
        if sequence >= after:
            break
    if len(selected) != 2:
        raise ValueError('requested snapshots are not present in this recording')
    return {'schema': 'bloodroot.evidence.v1', 'capture_id': metadata['capture_id'],
            'process': metadata['process'], 'layout_profile': metadata['layout_profile'],
            'layout_verified_in_game': False, 'source_session': str(directory),
            'snapshots': [selected[before], selected[after]]}
