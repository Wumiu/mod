"""Compiled config for the existing two-player enemy targeting gate.

The gate (enemy_target_gate.c) reroutes OI122/937/748 coordinate reads to the
second original player only inside audited event groups. This module compiles
that filter independently for each gameplay resource: group offsets and counts
are resource-local and must never be reused after native travel.

It is an offline config builder. It does not start the gate, create a proxy
player, call native code or read a game process.
"""

from pathlib import Path

from tools.fusion_chunks import GameFile,frame_source
from tools.enemy_target_profile import target_groups

SCHEMA = 'bloodroot.target_gate.v1'
BOSS_SCHEMA = 'bloodroot.boss_target_gate.v1'
REGULAR_EXTRA_SCHEMA = 'bloodroot.regular_extra_target_gate.v1'
RESOURCE = 9
GROUP_COUNT = 241  # Compatibility alias for the original resource-9 profile.
GROUP_COUNTS = {9: 241, 10: 222, 11: 345, 12: 275, 13: 315, 14: 310}
BOSS_MAIN_OIS = (812, 1326, 1698, 2115, 2487, 2307, 2383, 3095, 3372, 3396)
BOSS_VISUAL_OIS = (791, 1327, 1699, 2117, 2481, 2309, 2384, 3096, 1859, 3397)
BOSS_PROJECTILE_OIS = (829, 1394, 1695, 1736, 1872, 1877, 2788, 2789)
BOSS_ROUTING_OIS = BOSS_MAIN_OIS + BOSS_VISUAL_OIS + BOSS_PROJECTILE_OIS
BOSS_VISUAL_TO_MAIN = dict(zip(BOSS_VISUAL_OIS, BOSS_MAIN_OIS))
BOSS_COORD_OPCODES = (1, 11, 25, 26)
Q3_OIS = (
    752, 779, 781, 783, 784, 786, 793, 798, 1007, 1139, 1154, 1158, 1217, 1221,
    1236, 1310, 1328, 1337, 1342, 1384, 1421, 1477, 1509, 1525, 1599, 1613,
    1616, 1646, 1647, 1701, 1719, 1734, 1754, 1767, 1778, 1835, 1865, 1866,
    2052, 2056, 2119, 2199, 2270, 2276, 2277, 2282, 2285, 2310, 2364, 2386,
    2425, 2462, 2482, 2502, 2597, 2613, 2621, 2715, 2727, 2728, 2774, 2929,
    2943, 2944, 3340, 3400,
)


def compile_target_config(path, resource=RESOURCE, game=None):
    if resource not in GROUP_COUNTS:
        raise ValueError('two-target profiles cover gameplay resources 9..14 only')
    if len(Q3_OIS) != 66 or len(set(Q3_OIS)) != 66:
        raise ValueError('qualifier-3 enemy list changed')
    with frame_source(path, resource, game) as frame:
        groups = frame['events']['groups']
    rows = target_groups(groups, {oi: oi for oi in Q3_OIS}, 703)
    if len(rows) != GROUP_COUNTS[resource]:
        raise ValueError('two-target group count changed for resource ' + str(resource))
    offsets = [row['offset'] for row in rows]
    if len(set(offsets)) != len(offsets) or offsets != sorted(offsets):
        raise ValueError('two-target groups are not unique and ordered')
    for row in rows:
        if not row['selectors'] or any(oi not in Q3_OIS for oi in row['selectors']):
            raise ValueError('two-target group names an unapproved selector')
    return {'schema': SCHEMA, 'resource': resource, 'group_count': len(rows),
            'q3_count': len(Q3_OIS), 'groups': rows}


def _canonicalize_boss_selectors(selectors):
    """Collapse a Boss's paired visual/projectile selectors onto its main_oi so
    native routing never rejects single-Boss multi-object groups as ambiguous."""
    sel_set = set(selectors)
    mains = [oi for oi in selectors if oi in BOSS_MAIN_OIS]
    if len(mains) == 1:
        return mains
    # Drop any visual_oi whose paired main_oi is also selected.
    deduped = [oi for oi in selectors if BOSS_VISUAL_TO_MAIN.get(oi) not in sel_set]
    return deduped or list(selectors)


def compile_boss_target_groups(path, resource=RESOURCE, game=None):
    """Compile coordinate-only AI routing groups for Boss main, visual, and projectile OIs.

    Boss root, visual, and projectile OIs lack qualifier 3 on the native object bank, so C
    routing checks this disjoint table without relaxing the qualifier-3 requirement on
    regular enemies. Includes opcodes 25/26 (X/Y action-point/bounds reads used in Boss
    dash velocity formulas) and canonicalizes paired main+visual selectors.
    """
    if resource not in GROUP_COUNTS:
        raise ValueError('two-target profiles cover gameplay resources 9..14 only')
    with frame_source(path, resource, game) as frame:
        groups = frame['events']['groups']
    existing_offsets = {row['offset'] for row in compile_target_config(path, resource, game=game)['groups']}
    raw_rows = target_groups(groups, {oi: oi for oi in BOSS_ROUTING_OIS}, 703, coord_opcodes=BOSS_COORD_OPCODES)
    rows = []
    for row in raw_rows:
        if row['offset'] in existing_offsets:
            continue
        rows.append({'offset': row['offset'], 'selectors': _canonicalize_boss_selectors(row['selectors'])})
    return {'schema': BOSS_SCHEMA, 'resource': resource, 'group_count': len(rows), 'groups': rows}


def compile_regular_non_q3_target_groups(path, resource=RESOURCE, game=None):
    """Compile coordinate-only AI/spawn routing groups for non-Q3 regular enemy
    roots and spawn markers (e.g. 1149, 1340, 1429/1430/1431, 1479, 1642, 1651,
    1721, 1733, 1756/1757, 1777/1780, 1837/1838, 2201/2202, 2304, 2596, 3305,
    3363, 3386) so Host spawns and aims multi-part regular enemies for Client too.
    """
    if resource not in GROUP_COUNTS:
        raise ValueError('two-target profiles cover gameplay resources 9..14 only')
    from tools.native_profile import DAT_SHA256
    from tools.spawn_catalog import catalog_frame
    with frame_source(path, resource, game, include_instances=True) as frame:
        groups = frame['events']['groups']
        catalog = catalog_frame(frame, DAT_SHA256)
    regular_ois = set()
    for site in catalog['spawn_sites']:
        regular_ois.add(site['created_oi'])
        regular_ois.add(site['position']['parent_oi'])
    regular_ois -= set(Q3_OIS) | set(BOSS_ROUTING_OIS)
    # Only exclude Boss-routed groups, NOT Q3 groups: multi-part regular enemies
    # (e.g. Bat OI 785 + hurtbox OI 1613, Swordsman 1149 + 1154, Spider 1642 + 1647,
    # Slime 1733 + 1734, Mermaid 1756 + 1754, Fish 1837 + 1835, etc.) run
    # ForEach <non-Q3 root> FIRST and evaluate X(748)/Y(748) BEFORE selecting their
    # Q3 hurtbox in a later condition. Keeping their offset in extra_groups lets
    # enemy_target_gate.c try Q3 first and fall back to the selected non-Q3 root!
    boss_offsets = {row['offset'] for row in compile_boss_target_groups(path, resource, game=game)['groups']}
    raw_rows = target_groups(groups, {oi: oi for oi in sorted(regular_ois)}, 703, coord_opcodes=BOSS_COORD_OPCODES)
    rows = [row for row in raw_rows if row['offset'] not in boss_offsets]
    return {'schema': REGULAR_EXTRA_SCHEMA, 'resource': resource,
            'group_count': len(rows), 'ois': sorted(regular_ois), 'groups': rows}


def validate_target_config(config):
    if not isinstance(config, dict) or set(config) != {
            'schema', 'resource', 'group_count', 'q3_count', 'groups'}:
        raise ValueError('invalid target gate config')
    if config['schema'] != SCHEMA or config['resource'] not in GROUP_COUNTS or config['q3_count'] != 66:
        raise ValueError('target gate config belongs to another build')
    expected = GROUP_COUNTS[config['resource']]
    rows = config['groups']
    if not isinstance(rows, list) or len(rows) != expected or config['group_count'] != expected:
        raise ValueError('target gate group count differs')
    previous = -1
    for row in rows:
        if not isinstance(row, dict) or set(row) != {'offset', 'selectors'}:
            raise ValueError('invalid target gate group row')
        if type(row['offset']) is not int or row['offset'] <= previous:
            raise ValueError('target gate group order changed')
        if not isinstance(row['selectors'], list) or not row['selectors']:
            raise ValueError('target gate group has no selector')
        if any(type(oi) is not int or oi not in Q3_OIS for oi in row['selectors']):
            raise ValueError('target gate group has an unapproved selector')
        previous = row['offset']
    return config


def bind_target_config(config, oil_indices, boss_groups=None, extra_groups=None):
    """Translate source OIs to this process's OIL indexes before C routing."""
    validate_target_config(config)
    if not isinstance(oil_indices, dict) or any(type(v) is not int or not 0 <= v < 4096 for v in oil_indices.values()):
        raise ValueError('invalid native OIL index map')
    rows = []
    for row in config['groups']:
        indices = sorted({oil_indices[oi] for oi in row['selectors'] if oi in oil_indices})
        if indices:
            rows.append({'offset': row['offset'], 'selectors': indices})
    if not rows:
        raise ValueError('target gate has no registered enemy selectors')
    result = {**config, 'schema': 'bloodroot.native_target_gate.v1', 'selector_kind': 'oil_index',
              'source_group_count': config['group_count'], 'group_count': len(rows), 'groups': rows}
    if boss_groups is not None:
        bound_boss = []
        for row in sorted(boss_groups, key=lambda item: item['offset']):
            indices = sorted({oil_indices[oi] for oi in row['selectors'] if oi in oil_indices and oi in BOSS_ROUTING_OIS})
            if indices:
                bound_boss.append({'offset': row['offset'], 'selectors': indices})
        result['boss_groups'] = bound_boss
    if extra_groups is not None:
        bound_extra = []
        for row in sorted(extra_groups, key=lambda item: item['offset']):
            indices = sorted({oil_indices[oi] for oi in row['selectors'] if oi in oil_indices and oi not in BOSS_ROUTING_OIS})
            if indices:
                bound_extra.append({'offset': row['offset'], 'selectors': indices})
        result['extra_groups'] = bound_extra
    return result
