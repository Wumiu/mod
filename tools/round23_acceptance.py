"""Delivery manifest and evidence audit for the round-2/3 offline candidate.

This tool never launches or instruments the game. It checks that the promised
offline evidence, candidate flags and acceptance documents exist, and emits the
exact commands/checklists the operator should use. It is deliberately small so
a failed delivery is visible before a live test.
"""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = 'bloodroot.round23_acceptance.v1'

FEATURES = {
    '--enemy-lifecycle': 'host phase/death/corpse/absorption snapshot fields',
    '--all-enemy-families': '18 spawn-loop enemy types / 256 markers',
    '--dual-target': '241-group gate, private 122/748 proxy, host only',
    '--world-facts': 'switch bank 0..1104 mirror and client world_unique guard',
    '--boss-bars': 'host Boss HP bar counters mirrored to client counters',
}
REQUIRED_FILES = (
    'tools/run_original_role_trial.py', 'tools/coop_launcher.py', 'tools/entry_gate.py',
    '启动联机.vbs', 'tools/start_coop.ps1',
    'coop/lifecycle.py', 'coop/hp_plan.py', 'coop/world_facts.py',
    'coop/profile_bundle.py', 'coop/transition.py', 'coop/statue.py',
    'tools/target_profile.py', 'tools/world_fact_guard.py',
    'tools/native_dual_target.js', 'tools/native_switch_facts.js',
    'docs/ROUND23_OFFLINE.md', 'docs/ACCEPTANCE_ROUND23.md',
)


def latest(pattern, root=ROOT):
    paths = sorted(root.glob(pattern))
    return paths[-1] if paths else None


def inspect(root=ROOT):
    root = Path(root)
    checks = []
    for name in REQUIRED_FILES:
        path = root / name
        checks.append({'check': 'file:' + name, 'passed': path.is_file()})
    trial = (root / 'tools/run_original_role_trial.py')
    trial_text = trial.read_text(encoding='utf-8') if trial.is_file() else ''
    for flag, description in FEATURES.items():
        checks.append({'check': 'flag:' + flag, 'passed': flag in trial_text,
                       'description': description})
    launcher = (root / 'tools/coop_launcher.py')
    launcher_text = launcher.read_text(encoding='utf-8') if launcher.is_file() else ''
    checks.append({'check': 'launcher:self-check', 'passed': "'--self-check'" in launcher_text})
    gate = (root / 'tools/entry_gate.py')
    gate_text = gate.read_text(encoding='utf-8') if gate.is_file() else ''
    checks.append({'check': 'gate:legacy-entries', 'passed': 'Start-LocalP2.ps1' in gate_text and 'campaign_session.py' in gate_text})
    offline = None
    for candidate in sorted(root.glob('_dev/verification/offline-*/result.json'), reverse=True):
        try:
            report = json.loads(candidate.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if report.get('passed') is True:
            offline = candidate
            break
    if offline is None:
        checks.append({'check': 'evidence:offline-result', 'passed': False})
    else:
        checks.append({'check': 'evidence:offline-result', 'passed': True,
                       'path': str(offline.relative_to(root))})
    for pattern, name in (('_dev/verification/dual-target-compile-*.json', 'evidence:dual-target-compile'),
                          ('_dev/verification/world-facts-compile-*.json', 'evidence:world-facts-compile')):
        path = latest(pattern, root)
        checks.append({'check': name, 'passed': path is not None,
                       'path': str(path.relative_to(root)) if path else None})
    passed = all(row['passed'] for row in checks)
    return {'schema': SCHEMA, 'generated_at': datetime.now(timezone.utc).isoformat(),
            'passed': passed, 'checks': checks,
            'features': FEATURES,
            'limits': ['Evidence existence is not live gameplay acceptance.',
                       'Native writes for source HP/boss bars/full weapons remain outstanding.']}


def manifest():
    return {'launcher': 'tools/start_coop.ps1 (invoked by 启动联机.vbs, no terminal, writes control.json itself)',
            'baseline_command': 'py -3.10 tools/run_original_role_trial.py --host-pid <H> --client-pid <C> '
                                '--rediscover --seconds 900 --output _dev/role-trial/<new>',
            'candidate_flags': list(FEATURES),
            'operator_checks': [
                'both games manually opened on the same actual map',
                'launcher detects exactly one host and one client window',
                'original phase shows both roles fresh before starting shared combat',
                'existing two-target combat/death/corpse/absorption regression',
                'enemy lifecycle phase/state parity if enabled',
                'all-family mode only nonlethal/non-absorption first',
                'dual-target mode only nonlethal first; proxy damage is not forwarded',
                'world-facts mode verifies chest/door display; unique rewards are host-only guarded',
                'stop and wait for cleanup confirmation before restarting',
            ],
            'acceptance_doc': 'docs/ACCEPTANCE_ROUND23.md',
            'legacy': 'Start-LocalP2*, Start-NativeCoopTest, campaign_session.py and native_character.py are retired'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    report = inspect()
    report['manifest'] = manifest()
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps({'passed': report['passed'], 'checks': len(report['checks']),
                      'output': str(args.output) if args.output else None}))
    if not report['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
