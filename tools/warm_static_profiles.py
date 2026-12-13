"""Pre-generate and benchmark build-locked static profiles without a game process."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.gameplay_frames import GAMEPLAY_FRAMES
from tools.role_trial_profile import compile_profile, death_profile
from tools.run_original_role_trial import ROOT, static_profiles
from tools.target_profile import compile_target_config
from tools.world_fact_guard import compile_guard


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--all-families', action='store_true')
    parser.add_argument('--world-facts', action='store_true')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('refuse to overwrite retained evidence')
    cache = static_profiles()
    report = ROOT / 'tools/data/reward_inventory.json'
    report_hash = sha256(report.read_bytes()).hexdigest() if args.world_facts else None

    def build_all():
        for resource in GAMEPLAY_FRAMES:
            cache.load_or_build('role_trial', resource, {'all_enemy_families': args.all_families},
                lambda resource=resource: compile_profile(ROOT / 'Blood root.dat', resource, args.all_families))
            cache.load_or_build('target_gate', resource, {},
                lambda resource=resource: compile_target_config(ROOT / 'Blood root.dat', resource))
            if args.world_facts:
                cache.load_or_build('world_fact_guard', resource, {'report_sha256': report_hash},
                    lambda resource=resource: compile_guard(ROOT / 'Blood root.dat', report, resource))
        cache.load_or_build('death_absorption', 9, {}, lambda: death_profile(ROOT / 'Blood root.dat', 9))

    started = time.perf_counter(); build_all(); cold_ms = (time.perf_counter() - started) * 1000
    cold = dict(cache.stats)
    started = time.perf_counter(); build_all(); warm_ms = (time.perf_counter() - started) * 1000
    result = {'schema': 'bloodroot.static_profile_benchmark.v1', 'resources': list(GAMEPLAY_FRAMES),
              'all_families': args.all_families, 'world_facts': args.world_facts,
              'cold_ms': round(cold_ms, 3), 'warm_ms': round(warm_ms, 3),
              'cold_stats': cold, 'total_stats': dict(cache.stats),
              'cache_root': str(cache.cache_root.resolve()), 'generator': cache.fingerprint,
              'game_launched': False, 'game_instrumented': False,
              'note': 'Static generation only; native runtime binding and visible-peer latency require operator sampling.'}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, ensure_ascii=True, indent=2)
    print(json.dumps(result, ensure_ascii=True))


if __name__ == '__main__':
    main()
