"""Keep a live two-player trial across map transitions.

Each map transition ends the current native session (the script deliberately
refuses to keep hooks across a frame change). Instead of dropping the operator
out of the trial, this wrapper detects that ending reason, re-runs the ordinary
trial entry point on whatever map both originals now stand on, and keeps doing
so until the session ends for any other reason.

A transition also needs a moment before the new map has a discoverable gameplay
context, so a start that fails that way is retried instead of aborting.

Nothing here launches, drives or screenshots the game; every child process is
the existing trial entry point.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
TRAVEL = 'native travel'
TRANSIENT = ('current gameplay context', 'trial map changed',
             'old adapter still owns player instances', 'original role is unavailable')
def session_reason(folder):
    report = folder / 'result.json'
    if not report.exists():
        return None
    try:
        data = json.loads(report.read_text(encoding='utf-8'))
    except Exception:
        return None
    reasons = {role: completion.get('reason') for role, completion in (data.get('completions') or {}).items()}
    return {'error': data.get('error'), 'reasons': reasons}


def build_command(args, folder):
    command = [sys.executable, '-u', str(ROOT / 'tools/run_original_role_trial.py'),
               '--host-pid', str(args.host_pid), '--client-pid', str(args.client_pid),
               '--seconds', str(args.seconds), '--max-targets', str(args.max_targets),
               '--output', str(folder)]
    for flag, enabled in (('--rediscover', args.rediscover), ('--allow-death', args.allow_death),
                          ('--absorption-proof', args.absorption_proof),
                          ('--enemy-attack-replay', args.enemy_attack_replay),
                          ('--client-npc-attacks', args.client_npc_attacks),
                          ('--enemy-lifecycle', args.enemy_lifecycle),
                          ('--all-enemy-families', args.all_enemy_families),
                          ('--world-facts', args.world_facts),
                          ('--boss-bars', args.boss_bars),
                          ('--dual-target', args.dual_target)):
        if enabled:
            command.append(flag)
    return command


def run_attempt(args, base, attempt):
    """Start one session, retrying while the new map is still loading."""
    retry = 0
    while True:
        retry += 1
        name = 'session-%02d' % attempt if retry == 1 else 'session-%02d-r%d' % (attempt, retry)
        folder = base / name
        print(json.dumps({'kind': 'session_start', 'attempt': attempt, 'retry': retry, 'folder': str(folder)}), flush=True)
        result = subprocess.run(build_command(args, folder), capture_output=True, text=True,
                                encoding='utf-8', errors='replace')
        summary = session_reason(folder)
        if summary is None:
            tail = (result.stdout or '') + (result.stderr or '')
            transient = any(marker in tail for marker in TRANSIENT)
            print(json.dumps({'kind': 'session_aborted', 'attempt': attempt, 'retry': retry,
                              'transient': transient, 'tail': tail[-600:]}), flush=True)
            if transient:
                time.sleep(2)
                continue
            return None
        print(json.dumps({'kind': 'session_end', 'attempt': attempt, 'retry': retry,
                          'returncode': result.returncode, 'summary': summary}), flush=True)
        return summary
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host-pid', type=int, required=True)
    parser.add_argument('--client-pid', type=int, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seconds', type=int, default=0, help='Per-map limit in seconds; 0 is unlimited')
    parser.add_argument('--sessions', type=int, default=0, help='Map lifetimes including the first; 0 follows travel indefinitely')
    parser.add_argument('--max-targets', type=int, default=4)
    parser.add_argument('--rediscover', action='store_true')
    parser.add_argument('--allow-death', action='store_true')
    parser.add_argument('--absorption-proof', action='store_true')
    parser.add_argument('--enemy-attack-replay', action='store_true')
    parser.add_argument('--client-npc-attacks', action='store_true')
    parser.add_argument('--enemy-lifecycle', action='store_true')
    parser.add_argument('--all-enemy-families', action='store_true')
    parser.add_argument('--world-facts', action='store_true')
    parser.add_argument('--boss-bars', action='store_true')
    parser.add_argument('--dual-target', action='store_true')
    args = parser.parse_args()
    if args.sessions < 0:
        parser.error('sessions must be 0 (unlimited) or a positive count')
    base = args.output.resolve()
    base.mkdir(parents=True, exist_ok=False)
    attempt = 0
    while args.sessions == 0 or attempt < args.sessions:
        attempt += 1
        summary = run_attempt(args, base, attempt)
        if summary is None:
            return 2
        reasons = set((summary['reasons'] or {}).values())
        if summary['error'] is None and TRAVEL in reasons and (args.sessions == 0 or attempt < args.sessions):
            print(json.dumps({'kind': 'travel_followed', 'attempt': attempt}), flush=True)
            continue
        print(json.dumps({'kind': 'session_finished', 'attempt': attempt,
                          'reasons': sorted(map(str, reasons))}), flush=True)
        return 0 if summary['error'] is None else 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
