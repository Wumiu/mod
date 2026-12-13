"""Select coordinate-only enemy AI contexts, without rerouting player damage.

Only groups with an enemy selector and a player coordinate expression qualify.
Player mutations, native Lives, storyboard and save actions are excluded.
The native adapter still requires exactly one live selected enemy at evaluation.
"""
from .fusion_chunks import references

PRIVATE_ACTORS = {8, 17, 18, 122, 490, 629, 727, 893, 937, 1307}


def target_groups(groups, enemy_types, platform_oi, coord_opcodes=(1, 11)):
    result = []
    opcodes = set(coord_opcodes)
    for group in groups:
        events = group['conditions'] + group['actions']
        coordinates = any(t.get('oi') in (122, 937, 748) and t['opcode'] in opcodes
            for e in events for p in e['parameters'] for t in p.get('expression', {}).get('tokens', []))
        if not coordinates: continue
        if any(a['type'] in (-7, -3, 35, 48, 55, 61) or
               (a['type'] >= 0 and a['oi'] in PRIVATE_ACTORS | {platform_oi}) for a in group['actions']): continue
        selectors = set()
        for condition in group['conditions']:
            objects, _ = references(condition)
            if 0x8003 in objects: selectors.update(enemy_types.values())
            selectors.update(enemy_types[o] for o in objects if o in enemy_types)
        if selectors:
            result.append({'offset': group['runtime_offset'], 'selectors': sorted(selectors)})
    return sorted(result, key=lambda g: g['offset'])
