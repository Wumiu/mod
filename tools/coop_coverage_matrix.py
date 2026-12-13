"""Inventory every enemy family and Boss the shared-combat layer can bind.

Read-only against the pinned DAT. This reports what the current profile can
actually arm for two players - families stay gated on their own source evidence,
so "listed" never means "silently enabled".
"""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DAT = ROOT / 'Blood root.dat'
RESOURCES = (9, 10, 11, 12, 13, 14)


def family_rows(profile):
    """One row per bindable family, with what this resource's events prove."""
    rows = {}
    for marker in profile['markers']:
        row = rows.setdefault(marker['enemy_oi'], {
            'enemy_oi': marker['enemy_oi'], 'family_id': marker.get('family_id'),
            'placements': 0, 'coop_enabled': False, 'lethal_enabled': False,
            'source_root_ois': set(), 'capabilities': marker['capabilities']})
        row['placements'] += 1
        row['coop_enabled'] = row['coop_enabled'] or marker['coop_enabled']
        row['lethal_enabled'] = row['lethal_enabled'] or marker['lethal_enabled']
        row['source_root_ois'].add(marker['source_root_oi'])
    for row in rows.values():
        row['source_root_ois'] = sorted(row['source_root_ois'])
    return sorted(rows.values(), key=lambda row: row['enemy_oi'])


def build(resource, path=DAT):
    from tools.role_trial_profile import compile_profile, death_profile
    profile = compile_profile(str(path), resource, all_families=True)
    death = death_profile(str(path), resource)
    bosses = profile.get('boss_markers', [])
    return {'resource': resource,
            'families': family_rows(profile),
            'boss_bodies': [{'enemy_oi': marker['enemy_oi'], 'x': marker['x'],
                             'y': marker['y'], 'layer': marker['layer']} for marker in bosses],
            'absorption_ois': death['absorption_ois'],
            'absorption_families': len(death['families']),
            'family_refusals': death['family_refusals'],
            'original_group_count': profile['original_group_count']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--dat', type=Path, default=DAT)
    args = parser.parse_args()
    rows = [build(resource, args.dat) for resource in RESOURCES]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({'schema': 'bloodroot.coop_coverage_matrix.v1',
                                    'dat': str(args.dat), 'resources': rows},
                                   ensure_ascii=False, indent=1), encoding='utf-8')
    shared = sorted({family['enemy_oi'] for row in rows for family in row['families']
                     if family['coop_enabled']})
    print('resources=%d shared_families=%s' % (len(rows), shared))
    for row in rows:
        enabled = sorted(family['enemy_oi'] for family in row['families'] if family['coop_enabled'])
        bosses = [marker['enemy_oi'] for marker in row['boss_bodies']]
        print('  r%-3d families=%-3d shared=%-24s bosses=%-12s refusals=%d'
              % (row['resource'], len(row['families']), enabled, bosses,
                 len(row['family_refusals'])))


if __name__ == '__main__':
    main()
