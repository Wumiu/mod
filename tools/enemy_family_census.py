"""Cross-resource enemy / family census for the co-op conversion.

Reads the pinned DAT only, plus the already-audited Qoder family census
(``_dev/qoder/r1-family/enemy-families.json``). It never runs the game and
never injects.

Three questions the conversion keeps needing answered:

1. Which families exist in a resource at all?
2. Which of them are reachable through the literal named spawn loop (the only
   path the runtime can currently bind and therefore share)?
3. For a reachable family, is its whole death/absorption chain present and
   unambiguous — i.e. may it be promoted to shared combat?

The answer to (3) is deliberately per resource: the source proves a chain on
the map that carries it, and nothing else. A family present on one map is not
credited to another.
"""
import json
from pathlib import Path

from tools.fusion_chunks import GameFile
from tools.spawn_catalog import catalog_frame
from tools.native_profile import DAT_SHA256
from tools.family_evidence_profile import absorption_chain, capabilities_from_evidence

REPORT = Path(__file__).resolve().parents[1] / '_dev/qoder/r1-family/enemy-families.json'
PLAYER_CONTEXT = {8, 17, 18, 122, 490, 629, 727, 748, 893, 937, 1307}


def _defeated(group, oi):
    return any(condition['oi'] == oi and condition['opcode'] == -42
               and condition['parameters'][0].get('index') == 7
               and condition['parameters'][1]['expression']['comparison'] == 2
               for condition in group['conditions'])


def _load_census(report_path=REPORT):
    raw = Path(report_path).read_bytes()
    report = json.loads(raw.decode('utf-8-sig'))
    if report.get('dat_sha256') != DAT_SHA256:
        raise ValueError('enemy census does not match this build')
    return report


def family_table(report_path=REPORT):
    """{family_id: {members, hp_ois}} from the audited census."""
    report = _load_census(report_path)
    table = {}
    for row in report['families']:
        members = sorted({m['oi'] for m in row['members']} - PLAYER_CONTEXT)
        hp = sorted(row['q3_hp_holders'])
        table[row['family_id']] = {'members': members, 'hp_ois': hp}
    return table


def resource_census(path, resource, report_path=REPORT):
    """Everything this resource's events actually prove about its enemies."""
    with GameFile(path) as game:
        frame = next(game.frames([resource], include_instances=True))
        groups = frame['events']['groups']
        catalog = catalog_frame(frame, DAT_SHA256)
        from tools.progress_profile import save_columns
        switch_oi = save_columns(groups)['switches']

        # Which objects the named spawn loop creates, keyed by marker OI.
        by_parent = {}
        for site in catalog['spawn_sites']:
            if not site['template_matches_object']:
                raise ValueError('spawn-loop creation template differs from its source object')
            parent = site['position']['parent_oi']
            created = site['created_oi']
            if parent in by_parent and by_parent[parent] != created:
                raise ValueError('spawn marker creates more than one enemy type')
            by_parent[parent] = created

        loop_markers = {}
        for marker in catalog['marker_placements']:
            if marker['oi'] not in by_parent:
                continue
            active = marker['x'] >= 0 and marker['y'] >= 0
            loop_markers.setdefault(by_parent[marker['oi']], []).append(
                {'id': marker['placement_key'], 'marker_oi': marker['oi'],
                 'hfii': marker['handle'], 'x': marker['x'], 'y': marker['y'],
                 'layer': marker['layer'], 'active': active})

        # Defeated guards per HP carrier, resource-wide.
        guards = {}
        for number, group in enumerate(groups):
            for condition in group['conditions']:
                if condition['opcode'] != -42 or len(condition['parameters']) < 2 \
                        or condition['parameters'][0].get('index') != 7 \
                        or condition['parameters'][1].get('expression', {}).get('comparison') != 2:
                    continue
                if 0 < condition['oi'] < 0x8000:
                    guards.setdefault(condition['oi'], []).append(number)

        families = family_table(report_path)
        rows = []
        for identity in sorted(families):
            info = families[identity]
            hp_ois = info['hp_ois']
            markers = []
            for oi in hp_ois:
                markers.extend(loop_markers.get(oi, []))
            active_markers = [m for m in markers if m['active']]

            chains = []
            companions = []
            refusal = None
            for oi in hp_ois:
                try:
                    found = absorption_chain(groups, oi, switch_oi)
                except ValueError as error:
                    refusal = str(error)
                    found = []
                for chain in found:
                    chain = dict(chain)
                    chain['hp_oi'] = oi
                    if chain['role'] == 'grant':
                        chains.append(chain)
                    else:
                        companions.append({'enemy_oi': oi, 'source_group': chain['source_group'],
                                           'offset': chain['offset']})
            death_guards = {oi: guards.get(oi, []) for oi in hp_ois if guards.get(oi)}

            damage_actions = [a['runtime_offset'] for g in groups for a in g['actions']
                              if a['type'] == 2 and a['oi'] == 0x8003 and a['opcode'] == 33
                              and a['parameters'][0].get('index') == 7]

            # Constructor groups whose created object hangs off a member of this
            # family: the native attack / child-spawn surface we would have to
            # mirror for the family to fight back on both ends.
            member_set = set(info['members'])
            attack_birth_groups = sorted({
                number for number, g in enumerate(groups)
                for action in g['actions'] if action['type'] == -5
                for parameter in action['parameters']
                if (parameter.get('position') or {}).get('parent_oi') in member_set})

            row = {'family_id': identity, 'hp_ois': hp_ois, 'members': info['members'],
                   'spawn_loop_markers': len(markers),
                   'spawn_loop_active': len(active_markers),
                   'markers': len(active_markers),
                   'inactive_markers': len(markers) - len(active_markers),
                   'shared_damage_actions': len(damage_actions),
                   'present_in_events': bool(death_guards) or bool(chains) or bool(markers),
                   'death_guards': death_guards,
                   'absorption_chains': chains,
                   'absorption_companions': companions,
                   'attack_birth_groups': attack_birth_groups,
                   'absorption_refusal': refusal}
            row['capabilities'], row['shared_allowed'], row['lethal_allowed'] = \
                capabilities_from_evidence(row)
            rows.append(row)
        return {'schema': 'bloodroot.enemy_family_census.v1', 'resource': resource,
                'dat_sha256': DAT_SHA256, 'switch_oi': switch_oi,
                'spawn_loop_types': sorted(loop_markers),
                'families': rows}


def compile_census(path, resources, report_path=REPORT):
    return {str(resource): resource_census(path, resource, report_path)
            for resource in resources}


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('dat', nargs='?', default='Blood root.dat')
    parser.add_argument('--resources', default='9,10,11,12,13,14')
    parser.add_argument('--out', required=True)
    args = parser.parse_args()
    resources = [int(part) for part in args.resources.split(',') if part.strip()]
    data = compile_census(args.dat, resources)
    Path(args.out).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    print('wrote', args.out)
