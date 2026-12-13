"""Continuous read-only game recording; play normally, then press Ctrl+C to save."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import signal
import sys
import threading
import time
import uuid

if __package__:
    from . import fusion_runtime as fusion
    from .capture_evidence import find_pid, process_metadata
    from .session_store import SessionWriter, export_pair, read_metadata, replay, utc_now
    from .windows_process import WindowsProcess
else:
    import fusion_runtime as fusion
    from capture_evidence import find_pid, process_metadata
    from session_store import SessionWriter, export_pair, read_metadata, replay, utc_now
    from windows_process import WindowsProcess


def choose_runheader(hypotheses):
    """Resolve several discovered RunHeader candidates.

    A resident splash/loading frame keeps running next to the real game frame, so
    discovery legitimately returns more than one candidate for the whole session.
    A wide object-count margin is a heuristic, not proof of which frame is playable.
    Report competing candidates so the choice can be audited instead of trusted.

    Returns (chosen_list, ambiguous). Raises when no defensible choice exists.
    """
    if not hypotheses:
        raise ValueError('RunHeader unavailable/ambiguous: []')
    ranked = sorted(hypotheses, key=lambda item: item['objects'], reverse=True)
    best = ranked[0]['objects']
    runner_up = ranked[1]['objects'] if len(ranked) > 1 else 0
    if best < max(8, runner_up * 4):
        raise ValueError(f'RunHeader unavailable/ambiguous: {hypotheses}')
    return ranked[:1], len(ranked) > 1


class RuntimeSampler:
    def __init__(self, process, runheader=None, rescan_seconds=1.0):
        self.process = process
        self.hint = runheader
        self.previous = None
        self.epoch = 0
        self.in_gap = False
        # Full-device scans cost ~2 s here, which is far too slow for combat. Re-read the
        # rows we already know about every tick and only rescan periodically for
        # created/destroyed objects. observe_object() re-validates identity, so a
        # recycled address is detected instead of silently reported.
        self.rows = None
        self.scanned_at = 0.0
        self.rescan_seconds = max(0.05, float(rescan_seconds))
        self.last_object_count = 0

    def gap(self):
        if not self.in_gap:
            self.epoch += 1
        self.previous = None
        self.in_gap = True
        self.rows = None  # force a full rescan after any gap

    def sample(self, sequence, session_started_ns):
        started = time.monotonic_ns()
        wall_time = utc_now()
        now = time.monotonic()
        full_rescan = self.rows is None or (now - self.scanned_at) >= self.rescan_seconds
        if full_rescan:
            self.rows = fusion.scan_objects(self.process)
            self.scanned_at = time.monotonic()
            rows = self.rows
        else:
            # Cache addresses, not object identities. A recycled slot must be sampled
            # as its NEW instance now, not silently omitted until the next full scan.
            rows = []
            for cached in self.rows:
                address = cached['addr']
                current = fusion.parse_header(self.process.read(address, fusion.HEADER_SIZE), address)
                if current is not None:
                    rows.append(current)
        hypotheses = fusion.discover_runheaders(self.process, rows)
        candidates = [item['runhdr'] for item in hypotheses]
        candidate_counts = [{'runhdr': item['runhdr'], 'objects': item.get('objects')} for item in hypotheses]
        selection = 'unique'
        # A supplied address is a springboard, not a permanent binding: keep using it
        # only while that frame is still present, otherwise fall back to discovery.
        if self.hint is not None:
            matching = [item for item in hypotheses if item['runhdr'] == self.hint]
            if matching:
                hypotheses = matching
                selection = 'explicit_hint'
            else:
                self.hint = None
        ambiguous = False
        if len(hypotheses) != 1:
            hypotheses, ambiguous = choose_runheader(hypotheses)
            selection = 'object_count_heuristic'
        runheader = hypotheses[0]['runhdr']
        frame = fusion.frame_observation(self.process, runheader)
        if frame is None:
            raise ValueError('frame fields unavailable during transition')
        fields = ('runhdr', 'frame_pointer_candidate', 'width', 'height')
        context_changed = self.previous is not None and (any(self.previous[key] != frame[key] for key in fields)
                or frame['loop_count_candidate'] < self.previous['loop_count_candidate'])
        if context_changed:
            self.epoch += 1
        objects = []
        for row in rows:
            if row['runhdr'] == runheader:
                observed = fusion.observe_object(self.process, row)
                if observed is not None:
                    objects.append(observed)
        after = fusion.frame_observation(self.process, runheader)
        stable = after is not None and all(after[key] == frame[key] for key in fields)
        stable = stable and after['loop_count_candidate'] >= frame['loop_count_candidate']
        # A sharp drop means the frame changed under the cached rows; rebuild next tick.
        if context_changed or (self.last_object_count and len(objects) < self.last_object_count * 0.5):
            self.rows = None
        self.last_object_count = len(objects)
        snapshot = {'sequence': sequence, 'started_ns': started, 'finished_ns': time.monotonic_ns(),
                    'wall_time': wall_time, 'elapsed_seconds': (started - session_started_ns) / 1e9,
                    'frame_epoch': self.epoch, 'frame_stable': stable, 'frame': frame,
                    'objects': objects, 'scan_candidates': len(rows),
                    'runheader_candidates': candidates,
                    'runheader_candidate_counts': candidate_counts,
                    'runheader_choice_ambiguous': ambiguous or len(candidates) > 1,
                    'runheader_selection': selection,
                    'object_discovery': {'full_rescan': full_rescan,
                                         'cache_age_seconds': time.monotonic() - self.scanned_at,
                                         'full_rescan_period_seconds': self.rescan_seconds},
                    'discarded_or_other_runheader': len(rows) - len(objects)}
        self.previous = after if stable else None
        self.in_gap = False
        if not stable:
            self.gap()
        return snapshot


def send_control(directory, kind, label=None):
    directory = Path(directory)
    metadata = read_metadata(directory)
    if metadata.get('status') != 'recording':
        raise ValueError('this recording has already stopped')
    requested = time.monotonic_ns()
    event = {'kind': kind, 'label': label, 'requested_at': utc_now(), 'requested_ns': requested,
             'elapsed_seconds': (requested - metadata['started_ns']) / 1e9}
    # One atomic file per request avoids concurrent append corruption and half-read markers.
    target = directory / 'control' / f'{requested:020d}-{uuid.uuid4().hex}.json'
    temporary = target.with_suffix('.tmp')
    with temporary.open('x', encoding='utf-8') as output:
        json.dump(event, output, ensure_ascii=False, allow_nan=False)
        output.flush()
        os.fsync(output.fileno())
    os.replace(temporary, target)
    return event


def drain_control(writer, stop):
    for path in sorted((writer.directory / 'control').glob('*.json')):
        with path.open(encoding='utf-8') as source:
            event = json.load(source)
        kind = event.pop('kind')
        if kind not in ('marker', 'stop_request'):
            raise ValueError('unknown recorder control request')
        writer.event(kind, **event)
        path.unlink()
        if kind == 'stop_request':
            stop.set()


def record(process, directory, interval=0.25, runheader=None, stop=None, rescan_seconds=1.0):
    stop = stop if stop is not None else threading.Event()
    started = time.monotonic_ns()
    metadata = {'capture_id': str(uuid.uuid4()), 'created_at': utc_now(), 'started_ns': started,
                'process': process_metadata(process), 'layout_profile': fusion.PROFILE,
                'layout_verified_in_game': False, 'value_count_candidate': fusion.VALUE_COUNT,
                'requested_interval_seconds': interval,
                'full_rescan_period_seconds': rescan_seconds,
                'limitations': ['External reads are not atomic.', 'Only heuristic object/value candidates are recorded.',
                                'Changes entirely between samples can be missed.', 'SDK offsets require local validation.',
                                'New object addresses can be missed until the next full rescan.',
                                'An object-count margin does not verify the playable frame.',
                                'Frame identities and 16-bit creation IDs are local, temporary observations.']}
    writer = SessionWriter(directory, metadata)
    sampler = RuntimeSampler(process, runheader, rescan_seconds)
    sequence = 0
    reason = 'user_stopped'
    failure = None
    last_notice = 0
    print(f'Recording to {writer.directory.resolve()}\nPlay normally. Press Ctrl+C here when finished. Data is saved after every sample.', file=sys.stderr, flush=True)
    try:
        writer.event('start', elapsed_seconds=0)
        while not stop.is_set():
            drain_control(writer, stop)
            if stop.is_set():
                break
            if not process.is_running():
                reason = 'game_exited'
                break
            sample_started = time.monotonic()
            try:
                snapshot = sampler.sample(sequence, started)
            except (OSError, ValueError) as error:
                sampler.gap()
                writer.event('gap', elapsed_seconds=(time.monotonic_ns() - started) / 1e9,
                             error=str(error), next_sequence=sequence)
                if time.monotonic() - last_notice >= 2:
                    print(f'Waiting for readable game state: {error}', file=sys.stderr, flush=True)
                    last_notice = time.monotonic()
            else:
                writer.snapshot(snapshot)
                sequence += 1
                if time.monotonic() - last_notice >= 2:
                    duration = (snapshot['finished_ns'] - snapshot['started_ns']) / 1e9
                    print(f"{snapshot['wall_time']} +{snapshot['elapsed_seconds']:.1f}s sample={snapshot['sequence']} objects={len(snapshot['objects'])} epoch={snapshot['frame_epoch']} scan={duration:.2f}s", file=sys.stderr, flush=True)
                    last_notice = time.monotonic()
            drain_control(writer, stop)
            stop.wait(max(0, interval - (time.monotonic() - sample_started)))
    except KeyboardInterrupt:
        # The CLI handler sets stop without interrupting a write. This is a fallback for library callers.
        stop.set()
    except Exception as error:
        reason, failure = 'error', str(error)
        raise
    finally:
        try:
            # Process a final marker/stop request even if the game exited while it was queued.
            drain_control(writer, stop)
            writer.finish(reason, failure)
        finally:
            writer.close_unsealed()
    return writer.metadata


def summarize(directory):
    metadata = read_metadata(directory)
    report = {'capture_id': metadata['capture_id'], 'status': metadata['status'],
              'created_at': metadata.get('created_at'), 'stopped_at': metadata.get('stopped_at'),
              'requested_interval_seconds': metadata.get('requested_interval_seconds'),
              'stop_reason': metadata.get('stop_reason'), 'snapshots': 0, 'markers': [],
              'gap_count': 0, 'gaps': [], 'frame_epochs': [], 'last_elapsed_seconds': None,
              'samples_with_runtime_candidates': 0, 'first_wall_time': None, 'last_wall_time': None,
              'actual_interval_seconds': None, 'object_count_range': None,
              'note': 'recording status without a stop record can mean force-close; complete saved lines remain recoverable'}
    epochs = set()
    last_started = None
    intervals, interval_sum, interval_min, interval_max = 0, 0.0, None, None
    object_min, object_max = None, None
    for event in replay(directory):
        kind = event['kind']
        if kind == 'snapshot':
            snapshot = event['snapshot']
            report['snapshots'] += 1
            report['last_elapsed_seconds'] = snapshot['elapsed_seconds']
            report['last_wall_time'] = snapshot['wall_time']
            if report['first_wall_time'] is None:
                report['first_wall_time'] = snapshot['wall_time']
            count = len(snapshot['objects'])
            object_min = count if object_min is None else min(object_min, count)
            object_max = count if object_max is None else max(object_max, count)
            if any(row.get('runtime_values', {}).get('status') == 'candidate' for row in snapshot['objects']):
                report['samples_with_runtime_candidates'] += 1
            if last_started is not None:
                interval = (snapshot['started_ns'] - last_started) / 1e9
                intervals += 1
                interval_sum += interval
                interval_min = interval if interval_min is None else min(interval_min, interval)
                interval_max = interval if interval_max is None else max(interval_max, interval)
            last_started = snapshot['started_ns']
            epochs.add(snapshot['frame_epoch'])
        elif kind == 'marker':
            report['markers'].append({key: event.get(key) for key in ('label', 'requested_at', 'elapsed_seconds')})
        elif kind == 'gap':
            report['gap_count'] += 1
            if len(report['gaps']) < 20:
                report['gaps'].append({key: event.get(key) for key in ('elapsed_seconds', 'error')})
    report['frame_epochs'] = sorted(epochs)
    if intervals:
        report['actual_interval_seconds'] = {'min': interval_min, 'mean': interval_sum / intervals, 'max': interval_max}
    if object_min is not None:
        report['object_count_range'] = {'min': object_min, 'max': object_max}
    return report


def timeline(directory, output):
    """Stream a human/harness timeline without loading the recording into memory."""
    previous = None
    with Path(output).open('x', encoding='utf-8') as target:
        for recorded in replay(directory):
            if recorded['kind'] != 'snapshot':
                target.write(json.dumps(recorded, ensure_ascii=False, allow_nan=False, separators=(',', ':')) + '\n')
                if recorded['kind'] == 'gap':
                    previous = None
                continue
            snapshot = recorded['snapshot']
            event = {key: snapshot[key] for key in ('sequence', 'wall_time', 'elapsed_seconds', 'frame_epoch', 'frame_stable')}
            event['kind'] = 'snapshot_summary'
            event['objects'] = len(snapshot['objects'])
            if previous is not None:
                event['frame_boundary'] = previous['frame_epoch'] != snapshot['frame_epoch']
                try:
                    changes = fusion.compare_snapshots({'schema': 'bloodroot.evidence.v1', 'snapshots': [previous, snapshot]}, 0, 1)
                    event.update(gone=changes['gone'], new=changes['new'],
                                 numeric_changes_count=len(changes['numeric_changes']),
                                 numeric_changes=changes['numeric_changes'])
                except ValueError as error:
                    event['comparison_unavailable'] = str(error)
            target.write(json.dumps(event, ensure_ascii=False, allow_nan=False, separators=(',', ':')) + '\n')
            previous = snapshot


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    run = commands.add_parser('record', help='Record until you press Ctrl+C or request stop')
    run.add_argument('--pid', type=int)
    run.add_argument('--process-name', default='Blood root.exe')
    run.add_argument('--runheader', type=lambda value: int(value, 0), help='Optional initially verified RunHeader hint')
    run.add_argument('--interval', type=float, default=0.25)
    run.add_argument('--rescan-seconds', type=float, default=1.0,
                     help='Full object rescan period; between rescans the known rows are re-read')
    run.add_argument('--output', type=Path, help='New session directory; default _dev/sessions/<timestamp-id>')
    for name in ('stop', 'mark', 'summary', 'export', 'timeline'):
        sub = commands.add_parser(name)
        sub.add_argument('session', type=Path)
        if name == 'mark':
            sub.add_argument('label')
        if name in ('export', 'timeline'):
            sub.add_argument('--output', type=Path, required=True)
        if name == 'export':
            sub.add_argument('--before', type=int, required=True)
            sub.add_argument('--after', type=int, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == 'record':
            if not (0.05 <= args.interval <= 10):
                raise ValueError('--interval must be 0.05..10 seconds')
            if not (0.05 <= args.rescan_seconds <= 60):
                raise ValueError('--rescan-seconds must be 0.05..60 seconds')
            if args.pid is not None and args.pid <= 0:
                raise ValueError('PID must be positive')
            output = args.output or Path('_dev/sessions') / (datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8])
            if output.exists():
                raise ValueError(f'refusing to overwrite existing session {output}')
            stop = threading.Event()
            handlers = {}
            try:
                for name in ('SIGINT', 'SIGTERM', 'SIGBREAK'):
                    if hasattr(signal, name):
                        number = getattr(signal, name)
                        handlers[number] = signal.signal(number, lambda *_: stop.set())
                with WindowsProcess(args.pid if args.pid is not None else find_pid(args.process_name)) as process:
                    result = record(process, output, args.interval, args.runheader, stop, args.rescan_seconds)
            finally:
                for number, handler in handlers.items():
                    signal.signal(number, handler)
            print(f"Saved {result['counts']['snapshots']} snapshots to {output} ({result['stop_reason']}).")
        elif args.command in ('stop', 'mark'):
            event = send_control(args.session, 'stop_request' if args.command == 'stop' else 'marker',
                                 getattr(args, 'label', None))
            print(json.dumps(event, ensure_ascii=False))
        elif args.command == 'summary':
            print(json.dumps(summarize(args.session), ensure_ascii=False, indent=2))
        elif args.command == 'export':
            value = export_pair(args.session, args.before, args.after)
            with args.output.open('x', encoding='utf-8') as target:
                json.dump(value, target, ensure_ascii=False, allow_nan=False)
            print(f'Exported snapshots {args.before}, {args.after}: {args.output}')
        elif args.command == 'timeline':
            timeline(args.session, args.output)
            print(f'Saved timeline: {args.output}')
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f'recorder failed: {error}\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
