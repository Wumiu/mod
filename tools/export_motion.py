"""Export bounded, offline motion evidence from an existing recorder session.

No process access or player classification: every moving instance is retained.
"""
import argparse
import hashlib
import json
from pathlib import Path

if __package__:
    from .fusion_runtime import identity
    from .session_store import read_metadata, replay
else:
    from fusion_runtime import identity
    from session_store import read_metadata, replay


def blocks(events, limit=32):
    """Never join trajectories across gaps, frame resets or unstable reads."""
    batch = []
    context = None
    last_loop = None
    for event in events:
        if event['kind'] != 'snapshot':
            if event['kind'] == 'gap' and batch:
                yield batch
                batch = []
            continue
        sample = event['snapshot']
        frame = sample['frame']
        current = (sample['frame_epoch'], *(frame.get(k) for k in
                   ('runhdr', 'frame_pointer_candidate', 'width', 'height')))
        loop = frame.get('loop_count_candidate')
        reset = loop is not None and last_loop is not None and loop < last_loop
        if batch and (current != context or reset or not sample['frame_stable']):
            yield batch
            batch = []
        context, last_loop = current, loop
        if not sample['frame_stable']:
            continue
        batch.append(sample)
        if len(batch) == limit:
            yield batch
            batch = []
    if batch:
        yield batch


def endpoint(row):
    fields = ('addr', 'num', 'creation_id', 'oi', 'runhdr', 'type', 'size',
              'com', 'value_offset', 'flags', 'header_hex')
    result = {k: row[k] for k in fields if k in row}
    rv = row.get('runtime_values', {})
    result['runtime_status'] = rv.get('status')
    result['values_pointer'] = rv.get('values_pointer')
    return result


def trajectories(batch):
    tracks = []
    previous = {}
    for sample in batch:
        present = {}
        for row in sample['objects']:
            if not all(type(row.get(k)) is int for k in ('x', 'y')):
                continue
            key = identity(row)
            track = previous.get(key)
            if track is None:
                track = {'identity': list(key), 'first': endpoint(row), 'positions': [],
                         'controller_values': []}
                tracks.append(track)
            track['positions'].append([sample['sequence'], row['x'], row['y']])
            track['last'] = endpoint(row)
            # The verified panel controller remains useful even when stationary.
            if row['oi'] == 1633:
                rv = row.get('runtime_values', {})
                changes = track['controller_values']
                if not changes or changes[-1]['runtime_values'] != rv:
                    changes.append({'sequence': sample['sequence'], 'runtime_values': rv})
            present[key] = track
        previous = present  # disappearance breaks a track, even if identity later repeats
    selected = [t for t in tracks if t['identity'][3] == 1633 or
                any(p[1:] != t['positions'][0][1:] for p in t['positions'][1:])]
    return selected, len(tracks) - len(selected)


def encode(value):
    return (json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(',', ':')) + '\n').encode()


def pages(base, tracks, max_bytes=180 * 1024):
    page = []
    for track in tracks:
        if len(encode(dict(base, tracks=page + [track]))) > max_bytes:
            if not page:
                raise ValueError('single trajectory exceeds export limit')
            yield encode(dict(base, tracks=page))
            page = []
        if len(encode(dict(base, tracks=[track]))) > max_bytes:
            raise ValueError('single trajectory exceeds export limit')
        page.append(track)
    if page or not tracks:
        yield encode(dict(base, tracks=page))


def export(directory, output):
    directory, output = Path(directory), Path(output)
    metadata = read_metadata(directory)
    if metadata.get('status') == 'recording':
        raise ValueError('stop the recording before exporting; do not edit session metadata')
    output.mkdir(parents=True, exist_ok=False)
    source = {k: metadata.get(k) for k in ('capture_id', 'layout_profile', 'value_count_candidate')}
    source['session_name'] = directory.name
    source['session_json_sha256'] = hashlib.sha256((directory / 'session.json').read_bytes()).hexdigest()
    source['process'] = {k: metadata.get('process', {}).get(k) for k in
                         ('pid', 'process_started_100ns', 'image_sha256')}
    manifest = {'schema': 'bloodroot.motion_export.v1', 'source': source, 'files': [],
                'limitations': ['Movement does not identify the player.',
                                'Stationary non-controller instances are omitted.',
                                'Only sampled positions are known; gaps and block edges are not bridged.',
                                'Coordinates and frame fields retain the recorder layout assumptions.']}
    for index, batch in enumerate(blocks(replay(directory))):
        tracks, omitted = trajectories(batch)
        base = {'schema': 'bloodroot.motion_block.v1', 'source': source, 'block': index,
                'omitted_stationary_tracks': omitted,
                'samples': [{k: s.get(k) for k in ('sequence', 'elapsed_seconds', 'wall_time',
                            'frame_epoch', 'frame_stable', 'frame', 'runheader_selection',
                            'runheader_choice_ambiguous', 'object_discovery')} for s in batch]}
        for part, data in enumerate(pages(base, tracks)):
            name = f'block-{index:04d}-{part:03d}.json'
            with (output / name).open('xb') as target:
                target.write(data)
            manifest['files'].append({'name': name, 'bytes': len(data),
                                      'sha256': hashlib.sha256(data).hexdigest()})
    manifest['complete'] = True
    with (output / 'manifest.json').open('xb') as target:
        target.write(encode(manifest))
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('session')
    parser.add_argument('--output', required=True, help='new directory; existing output is never overwritten')
    args = parser.parse_args()
    result = export(args.session, args.output)
    print(f"Exported {len(result['files'])} files; no player identity inferred.")


if __name__ == '__main__':
    main()
