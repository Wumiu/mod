"""Source-derived player familiar and incoming hit-effect presentation.

782 is also an NPC graphic. Only player births and their selected descendants
belong to this family; the template catalog alone never authorizes export.
"""


def flag_literal(event, oi, opcode, flag):
    if (event['oi'], event['opcode']) != (oi, opcode):
        return False
    tokens = event['parameters'][0].get('expression', {}).get('tokens', [])
    return len(tokens) == 1 and tokens[0].get('integer') == flag


# Equipped weapon sprites (493 standing / 1229 crouching) and player body (122)
# also parent genuine player sub-weapons & ranged weapon effects (e.g. Light
# Small-Swords 370/371/372/362, Sub-Cannon 1625->1628, Shotgun 1636, Platform
# 2025, Slash/Spider-Lily 721/734/735, and weapon sparkle/flash 1519/1415/1481).
PLAYER_ROOT_OIS = (937, 777, 778, 833, 834, 493, 1229, 122)
# Non-effect internal/UI/character objects created relative to player body (122)
# across R9..R14: damage popup (725), permanent hitbox root (778), drop-attack
# hitbox (805), player visual body (937), anti-stuck helper (1599), and R11
# cutscene NPC spawn (2652 pユリス).
BODY_EXCLUDED_OIS = frozenset({725, 778, 805, 937, 1599, 2652})
# These four objects are the light/dark amplification orb pair. Only their
# remote copies may run original collision events; every other copy is visual.
INTERACTIVE_ORB_OIS = (1002, 1003, 1347, 1348)


def compile_profile(frame):
    """Compile every creation reachable from an original player's object roots.

    A type/HFII pair is never ownership evidence by itself: the runtime must see
    the exact source group and an owned parent. This includes ordinary weapons,
    spells, familiars, multi-stage projectiles, hit effects and their descendants.
    """
    groups = frame['events']['groups']
    by_parent = {}
    for number, group in enumerate(groups):
        for action in group['actions']:
            for parameter in action['parameters']:
                made = parameter.get('created_object')
                if not made:
                    continue
                parent = parameter.get('position', {}).get('parent_oi')
                by_parent.setdefault(parent, []).append({
                    'source_group': number, 'group_offset': group['runtime_offset'],
                    'parent_oi': parent, **made})

    root_oi, root_flag = 782, 30
    familiar = [row for row in by_parent.get(937, []) if row['oi'] == root_oi and
                any(flag_literal(a, root_oi, 35, root_flag)
                    for a in groups[row['source_group']]['actions'])]
    if len(familiar) != 2:
        raise ValueError('familiar player birth boundary changed')
    if len([row for row in by_parent.get(937, []) if row['oi'] == 1408]) != 1:
        raise ValueError('original purification orb birth is ambiguous')

    births = []
    types = set()
    visited = set()
    pending = list(PLAYER_ROOT_OIS)
    while pending:
        parent = pending.pop()
        if parent in visited:
            continue
        visited.add(parent)
        for row in by_parent.get(parent, []):
            # The shared NPC graphic is also an enemy. Only the branch guarded by
            # the original familiar flag can descend from a player-owned 782.
            if parent == root_oi and not any(
                    flag_literal(c, parent, -25, root_flag)
                    for c in groups[row['source_group']]['conditions']):
                continue
            if parent == 122 and row['oi'] in BODY_EXCLUDED_OIS:
                continue
            births.append(row)
            if row['oi'] not in types:
                types.add(row['oi'])
                pending.append(row['oi'])
    if len(types) < 160 or len(births) < 600:
        raise ValueError('player creation closure is unexpectedly incomplete')
    if not set(INTERACTIVE_ORB_OIS).issubset(types):
        raise ValueError('light/dark orb creation closure changed')

    pairs = {(row['oi'], row['hfii']) for row in births}
    templates = [{'oi': row['oi'], 'hfii': row['handle'], 'layer': row['layer']}
                 for row in frame['instances'] if (row['oi'], row['handle']) in pairs]
    present={(row['oi'],row['hfii'])for row in templates}
    # Some constructor-only objects (notably four resource-11 skills) have no
    # dormant map instance on any supported frame. The exact OI/HFII still comes
    # from this frame's creation action, never from a cross-map donor. Layer 0
    # is only a validator placeholder: remote creation uses the live effect's
    # validated layer, as it does for every other replicated effect.
    for oi,hfii in sorted(pairs-present):
        templates.append({'oi':oi,'hfii':hfii,'layer':0})
    excluded_hit_births = [
        {'source_group': row['source_group'], 'parent_oi': row['parent_oi']}
        for parent, rows in by_parent.items() if parent != 937
        for row in rows if row['oi'] == 903]
    # Weapon-art amplification groups (e.g. R11 G8433..G8449) check Global[5]==3
    # (equipped magic == Light Magic) alongside 1002 (増幅光 判定) overlap.
    # Relaxing that single global check to Always in co-op lets a partner who
    # equipped a different magic amplify their weapon arts through a shared 1002
    # orb, while still requiring an active 1002 orb and overlap.
    light_orb_magic_gates = []
    for number, group in enumerate(groups):
        if not any(c['oi'] == 1002 for c in group['conditions']):
            continue
        if any(a['oi'] == 0 and a['opcode'] == 0 and any((p.get('created_object') or {}).get('oi') == 1002 for p in a['parameters'])
               for a in group['actions']):
            continue
        for c in group['conditions']:
            if (c['oi'], c['opcode']) != (0, -28) or len(c['parameters']) < 2:
                continue
            if c['parameters'][0].get('index') != 5:
                continue
            tokens = c['parameters'][1].get('expression', {}).get('tokens', [])
            if len(tokens) == 1 and tokens[0].get('integer') == 3 and c['size'] >= 16:
                light_orb_magic_gates.append({
                    'source_group': number, 'offset': c['runtime_offset'], 'size': c['size'],
                })
    if len(light_orb_magic_gates) < 10:
        raise ValueError('light orb weapon-art magic gate count changed')
    return {'root_oi': root_oi, 'root_flag': root_flag,
            'root_ois': list(PLAYER_ROOT_OIS),
            'interactive_ois': list(INTERACTIVE_ORB_OIS),
            'light_orb_magic_gates': light_orb_magic_gates,
            'types': sorted(types), 'births': births, 'templates': templates,
            'excluded_world_hit_births': excluded_hit_births}
