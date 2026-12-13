"""Collect a bounded, read-only game observation series for offline review."""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

if __package__:
    from . import fusion_runtime as fusion
    from .windows_process import WindowsProcess
else:
    import fusion_runtime as fusion
    from windows_process import WindowsProcess


def find_pid(name):
    if os.name != 'nt':
        raise OSError('Live capture requires Windows. Use compare_evidence.py for offline analysis.')
    result = subprocess.run(['tasklist', '/FI', f'IMAGENAME eq {name}', '/FO', 'CSV', '/NH'],
                            capture_output=True, text=True, errors='replace', check=True)
    pids = [int(row[1]) for row in csv.reader(result.stdout.splitlines())
            if len(row) > 1 and row[0].casefold() == name.casefold()]
    if len(pids) != 1:
        raise ValueError(f'Expected exactly one {name} process, found {len(pids)}; use --pid.')
    return pids[0]


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as image:
        for block in iter(lambda: image.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def process_metadata(process):
    metadata = process.metadata()
    metadata['image_sha256'] = sha256_file(metadata['image_path'])
    for module in metadata.get('modules', []):
        if module['name'].casefold() in ('mmfs2.dll', 'mmf2d3d9.dll'):
            try:
                module['sha256'] = sha256_file(module['path'])
            except OSError as error:
                module['hash_error'] = str(error)
    return metadata


def collect(process, samples, interval, runheader=None):
    metadata = process_metadata(process)
    capture = {'schema': 'bloodroot.evidence.v1', 'capture_id': str(uuid.uuid4()),
               'created_at': datetime.now(timezone.utc).isoformat(), 'process': metadata,
               'layout_profile': fusion.PROFILE, 'layout_verified_in_game': False,
               'value_count_candidate': fusion.VALUE_COUNT, 'snapshots': [],
               'limitations': ['External reads are not atomic.', 'SDK offsets require local game validation.',
                               'Frame pointers are local observations, not cross-process map IDs.',
                               '16-bit creation IDs can wrap; these are short-interval evidence identities, not network IDs.']}
    previous = None
    epoch = 0
    for sequence in range(samples):
        started = time.monotonic_ns()
        rows = fusion.scan_objects(process, runheader)
        if runheader is None:
            hypotheses = fusion.discover_runheaders(process, rows)
            capture['runheader_hypotheses'] = hypotheses
            if len(hypotheses) != 1:
                raise ValueError(f'Expected one RunHeader candidate, got {hypotheses}. Select a verified --runheader.')
            runheader = hypotheses[0]['runhdr']
        frame = fusion.frame_observation(process, runheader)
        if frame is None:
            raise ValueError('RunHeader frame fields unavailable; verify layout or supply the new --runheader.')
        if previous is not None and (any(previous[key] != frame[key] for key in ('runhdr', 'frame_pointer_candidate', 'width', 'height'))
                                     or frame['loop_count_candidate'] < previous['loop_count_candidate']):
            epoch += 1
        objects = []
        for row in rows:
            if row['runhdr'] == runheader:
                observed = fusion.observe_object(process, row)
                if observed is not None:
                    objects.append(observed)
        after = fusion.frame_observation(process, runheader)
        stable = after is not None and all(after[key] == frame[key] for key in ('runhdr', 'frame_pointer_candidate', 'width', 'height'))
        stable = stable and after['loop_count_candidate'] >= frame['loop_count_candidate']
        capture['snapshots'].append({'sequence': sequence, 'started_ns': started,
                                     'finished_ns': time.monotonic_ns(), 'frame_epoch': epoch,
                                     'frame_stable': stable, 'frame': frame, 'objects': objects,
                                     'scan_candidates': len(rows), 'discarded_or_other_runheader': len(rows) - len(objects)})
        print(f"sample {sequence}: {len(objects)} objects; {sum(r['runtime_values']['status'] == 'candidate' for r in objects)} runtime arrays; frame_stable={stable}", file=sys.stderr)
        previous = after if stable else None
        if not stable:
            epoch += 1
        if sequence + 1 < samples:
            time.sleep(max(0, interval - (time.monotonic_ns() - started) / 1e9))
    return capture


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pid', type=int)
    parser.add_argument('--process-name', default='Blood root.exe')
    parser.add_argument('--runheader', type=lambda value: int(value, 0))
    parser.add_argument('--samples', type=int, default=8)
    parser.add_argument('--interval', type=float, default=0.5)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    if not (2 <= args.samples <= 240 and 0 <= args.interval <= 60):
        parser.error('--samples must be 2..240 and --interval must be 0..60 seconds')
    if args.output.exists():
        parser.error(f'refusing to overwrite {args.output}')
    try:
        pid = args.pid if args.pid is not None else find_pid(args.process_name)
        if pid <= 0:
            raise ValueError('PID must be positive')
        with WindowsProcess(pid) as process:
            capture = collect(process, args.samples, args.interval, args.runheader)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open('x', encoding='utf-8') as output:
            json.dump(capture, output, ensure_ascii=False, allow_nan=False, indent=2)
        print(f'Saved read-only observations: {args.output}')
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f'capture failed: {error}\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
