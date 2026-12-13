"""Source-audited normal Boss encounter profiles & dual-side player-down policy.

Covers all 10 normal Boss encounters across gameplay resources 9..14 (every
Boss other than R10 Blood Knight, which keeps its exclusive first-fight
knockdown rescue in tools/encounter_profile.py), plus the symmetric p1-down AI
and return-to-statue safety policy covering all 11 Bosses.
"""
from tools.character_profile import literal
from tools.encounter_profile import _group_spec
from tools.enemy_target_profile import PRIVATE_ACTORS
from tools.fusion_chunks import frame_source, global_write, references

SCHEMA = 'bloodroot.normal_boss_profile.v1'
DOWN_POLICY_SCHEMA = 'bloodroot.boss_down_policy.v1'
# OI 946 (魔装割れ) is purely a visual shatter particle emitted by Boss stagger,
# armor-break, and defeat-finish state transitions (AV[19]=1 / AV[19]=1000) on
# all 9 humanoid normal Bosses. Masking those groups on Client strands defeated
# Bosses before AV[19]=1000 and freezes them mid-collapse instead of returning
# to their talkable post-defeat NPC pose.
# OI 925 (煙 丸) is cosmetic dust smoke spawned by Bloated Root arm slams alongside
# screen-shake (OI 716); keeping it local avoids wasting attack outbox slots on dust.
NON_ATTACK_TRANSITION_OIS = frozenset({925, 946})
# External-parented (parent_oi=748/65535) non-attack objects that must never be
# captured or masked as Boss attacks: OI 1132 (ドロップアイテム loot drop) and
# OI 1417 (スキル夢見 post-defeat Reaper dialogue reward grant).
NON_ATTACK_EXTERNAL_OIS = frozenset({1132, 1417})
# Fusion system expression opcodes for Random (1, 19) and RRandom (65, 69).
RANDOM_EXPR_OPCODES = frozenset({1, 19, 65, 69})

NORMAL_BOSS_SPECS = (
    {
        'boss_id': 'rapier',
        'resource': 9,
        'name': '刺剣使い',
        'main_oi': 1326,
        'visual_oi': 1327,
        'hp_carrier_oi': 1328,
        'config_oi': 1330,
        'rematch_oi': 1419,
        'gate_oi': 1332,
        'bar_oi': 1813,
        'story_global': 509,
        'arena': {'min_x': 768, 'max_x': 2048, 'min_y': 1984, 'max_y': 2400},
        'room_range': (13215, 13300),
        'intro_range': (13215, 13260),
        'intro_settled_global': (512, 8),
    },
    {
        'boss_id': 'mage',
        'resource': 9,
        'name': '魔法使い',
        'main_oi': 1698,
        'visual_oi': 1699,
        'hp_carrier_oi': 1701,
        'config_oi': 1702,
        'rematch_oi': 1691,
        'gate_oi': 1332,
        'bar_oi': 1813,
        'story_global': 534,
        'arena': {'min_x': 18464, 'max_x': 19500, 'min_y': 4192, 'max_y': 4544},
        'room_range': (13300, 13385),
        'intro_range': (13300, 13328),
        'intro_settled_global': (536, 10),
    },
    {
        'boss_id': 'succubus',
        'resource': 10,
        'name': '夢魔',
        'main_oi': 2115,
        'visual_oi': 2117,
        'alt_visual_oi': 2143,
        'hp_carrier_oi': 2119,
        'config_oi': 2120,
        'rematch_oi': 2122,
        'gate_oi': 2136,
        'bar_oi': 2189,
        'form_av': 40,
        'story_global': 504,
        'arena': {'min_x': 3616, 'max_x': 4500, 'min_y': 0, 'max_y': 600},
        'room_range': (13108, 13165),
    },
    {
        'boss_id': 'thief',
        'resource': 11,
        'name': '盗賊',
        'main_oi': 2487,
        'visual_oi': 2481,
        'hp_carrier_oi': 2482,
        'config_oi': 2484,
        'rematch_oi': 2485,
        'gate_oi': 2290,
        'bar_oi': 2556,
        'story_global': 559,
        'arena': {'min_x': 9504, 'max_x': 10240, 'min_y': 800, 'max_y': 1152},
        'room_range': (13658, 13695),
    },
    {
        'boss_id': 'reaper',
        'resource': 12,
        'name': '死神',
        'main_oi': 2307,
        'visual_oi': 2309,
        'hp_carrier_oi': 2310,
        'config_oi': 2312,
        'rematch_oi': 1422,
        'gate_oi': 2290,
        'bar_oi': 2556,
        'story_global': 519,
        'arena': {'min_x': 1120, 'max_x': 2016, 'min_y': 400, 'max_y': 1150},
        'room_range': (13125, 13160),
    },
    {
        'boss_id': 'yuris-r13',
        'resource': 13,
        'name': 'ユリス初戦',
        'main_oi': 2383,
        'visual_oi': 2384,
        'hp_carrier_oi': 2386,
        'config_oi': 2388,
        'rematch_oi': 2390,
        'gate_oi': 2932,
        'bar_oi': 3167,
        'story_global': 524,
        'arena': {'min_x': 13344, 'max_x': 14432, 'min_y': -400, 'max_y': 400},
        'room_range': (13250, 13284),
        'intro_range': (13155, 13185),
        'intro_settled_global': (526, 5),
    },
    {
        'boss_id': 'water-spirit',
        'resource': 13,
        'name': '水の精霊',
        'main_oi': 3095,
        'visual_oi': 3096,
        'alt_visual_oi': 3099,
        'hp_carrier_oi': 2502,
        'config_oi': 2506,
        'rematch_oi': 2505,
        'gate_oi': 2932,
        'bar_oi': 3167,
        'story_global': 564,
        'arena': {'min_x': 29536, 'max_x': 30272, 'min_y': 700, 'max_y': 1200},
        'room_range': (13284, 13324),
    },
    {
        'boss_id': 'yuris-r14',
        'resource': 14,
        'name': 'ユリス決戦',
        'main_oi': 2383,
        'visual_oi': 2384,
        'alt_visual_oi': 3387,
        'hp_carrier_oi': 2386,
        'config_oi': 2388,
        'rematch_oi': 2390,
        'gate_oi': 3303,
        'bar_oi': 3379,
        'form_oi': 3195,
        'form_flag': 8,
        'story_global': 529,
        'arena': {'min_x': 16352, 'max_x': 17440, 'min_y': 800, 'max_y': 1250},
        'room_range': (13425, 13460),
        'intro_range': (13311, 13352),
        'intro_settled_global': (532, 7),
    },
    {
        'boss_id': 'queen-shadow',
        'resource': 14,
        'name': '女王の影',
        'main_oi': 3396,
        'visual_oi': 3397,
        'hp_carrier_oi': 3400,
        'config_oi': 3399,
        'rematch_oi': 3402,
        'gate_oi': 3303,
        'bar_oi': 3379,
        'story_global': 539,
        'arena': {'min_x': 16352, 'max_x': 17440, 'min_y': 800, 'max_y': 1250},
        'room_range': (13234, 13275),
        'intro_range': (13288, 13306),
        'intro_settled_global': (540, 2),
    },
    {
        'boss_id': 'bloated-root',
        'resource': 14,
        'name': '肥大腐根',
        'main_oi': 3372,
        'visual_oi': 1859,
        'hp_carrier_oi': 1865,
        'config_oi': 1878,
        'rematch_oi': 3487,
        'gate_oi': None,
        'bar_oi': 3379,
        'story_global': 569,
        'arena': {'min_x': 18560, 'max_x': 20000, 'min_y': 2272, 'max_y': 3360},
        'room_range': (13205, 13234),
    },
)

BLOOD_KNIGHT_POLICY_SPEC = {
    'boss_id': 'blood-knight',
    'resource': 10,
    'main_oi': 812,
    'visual_oi': 791,
    'hp_carrier_oi': 793,
    'config_oi': 1279,
    'exclude_groups': (13590, 13605, 13763, 13764),
}


def _cond_flag(cond, oi, opcode, flag):
    if cond['oi'] != oi or cond['opcode'] != opcode or not cond['parameters']:
        return False
    try:
        return literal(cond['parameters'][0]) == flag
    except Exception:
        return False


def _act_flag(action, oi, flag, on=True):
    opcode = 35 if on else 36
    if action['type'] != 2 or action['oi'] != oi or action['opcode'] != opcode or not action['parameters']:
        return False
    try:
        return literal(action['parameters'][0]) == flag
    except Exception:
        return False


def _never_conditions(group):
    """Return {offset, size} for the first condition of every OR-branch in group.

    Fusion's Activate Group (0x442a00) clears EVGFLAGS_INACTIVE (0x4000) on
    every event inside an activated folder unless condition[0] is Never
    (type=-1, opcode=-42). For OR-separated events (opcode -25/-26), every
    branch after an OR separator must also start with Never so branch 2+ can
    never fire when the event is evaluated.
    """
    conds = group['conditions']
    if not conds:
        return []
    indices = [0]
    for idx, cond in enumerate(conds):
        if cond['oi'] == 0 and cond['opcode'] in (-25, -26) and idx + 1 < len(conds):
            indices.append(idx + 1)
    return [{'offset': conds[i]['runtime_offset'], 'size': conds[i]['size']} for i in indices]


def _seal_spec(groups, gi):
    spec = _group_spec(groups, gi)
    spec['never_conditions'] = _never_conditions(groups[gi])
    return spec


def _extract_pos_avs(groups, main_oi):
    """Discover subpixel X/Y Alterable Values written directly to main_oi X/Y."""
    x_avs, y_avs = set(), set()
    for group in groups:
        for action in group['actions']:
            if action['type'] != 2 or action['oi'] != main_oi or action['opcode'] not in (2, 3) or not action['parameters']:
                continue
            toks = action['parameters'][0].get('expression', {}).get('tokens', [])
            if not toks or len(toks) > 4:
                continue
            if any(t.get('type') == 2 and t.get('oi') == main_oi and t.get('opcode') in (1, 11) for t in toks):
                continue
            avs = [t.get('alterable_index') for t in toks
                   if t.get('type') == 2 and t.get('oi') == main_oi and t.get('opcode') == 16]
            if len(avs) == 1 and type(avs[0]) is int:
                if action['opcode'] == 2:
                    x_avs.add(avs[0])
                else:
                    y_avs.add(avs[0])
    pos_x = next(iter(x_avs)) if len(x_avs) == 1 else None
    pos_y = next(iter(y_avs)) if len(y_avs) == 1 else None
    return pos_x, pos_y


def _extract_room_wipe_destroys(groups, main_oi):
    """Groups that destroy main_oi on camera room-transition wipe (OI 716 Flag 0 ON)."""
    rows = []
    for gi, group in enumerate(groups):
        if not any(a['type'] == 2 and a['oi'] == main_oi and a['opcode'] == 24 for a in group['actions']):
            continue
        if any(_cond_flag(c, 716, -25, 0) for c in group['conditions']):
            rows.append(_seal_spec(groups, gi))
    return rows


def _extract_births(groups, main_oi):
    combat, non_combat = [], []
    hfiis = set()
    av_votes, flag_votes = {}, {}
    for gi, group in enumerate(groups):
        creations = [
            (action, param['created_object'])
            for action in group['actions']
            for param in action['parameters']
            if param.get('created_object') and param['created_object']['oi'] == main_oi
        ]
        if not creations:
            continue
        for action, created in creations:
            hfiis.add(created['hfii'])
        # Post-defeat stand-ins and non-combat cutscene spawns set main_oi.Flag[4] ON.
        is_non_combat = any(_act_flag(action, main_oi, 4, on=True) for action in group['actions'])
        spec = {
            'source_group': gi,
            'offset': group['runtime_offset'],
            'action_offset': creations[0][0]['runtime_offset'],
            'hfii': creations[0][1]['hfii'],
            'flags': group['flags'],
            'never_conditions': _never_conditions(group),
        }
        if is_non_combat:
            non_combat.append(spec)
        else:
            combat.append(spec)
            for action in group['actions']:
                if action['type'] != 2 or action['oi'] != main_oi:
                    continue
                if action['opcode'] == 31 and len(action['parameters']) > 1:
                    idx = action['parameters'][0].get('index')
                    try:
                        val = literal(action['parameters'][1])
                    except Exception:
                        val = None
                    if type(idx) is int and idx != 7 and type(val) is int:
                        av_votes.setdefault(idx, []).append(val)
                elif action['opcode'] in (35, 36) and action['parameters']:
                    try:
                        flag = literal(action['parameters'][0])
                    except Exception:
                        flag = None
                    if type(flag) is int and flag not in (4, 31):
                        flag_votes.setdefault(flag, []).append(action['opcode'] == 35)
    if not combat or len(hfiis) != 1:
        raise ValueError('normal boss birth groups or template ambiguous: ' + str(main_oi))
    spawn_av_init = {
        str(idx): vals[0] for idx, vals in sorted(av_votes.items())
        if len(set(vals)) == 1
    }
    spawn_flag_init = {
        str(flag): vals[0] for flag, vals in sorted(flag_votes.items())
        if len(set(vals)) == 1
    }
    return combat, non_combat, next(iter(hfiis)), spawn_av_init, spawn_flag_init


def _group_links_av4_to(group, target_oi, anchor_ois):
    for a in group['actions']:
        if a['type'] == 2 and a['oi'] == target_oi and a['opcode'] == 31 and len(a['parameters']) > 1:
            if a['parameters'][0].get('index') != 4:
                continue
            toks = a['parameters'][1].get('expression', {}).get('tokens', [])
            if any(t.get('oi') in anchor_ois for t in toks):
                return True
    return False


def _extract_companion_proof(groups, spec):
    main_oi = spec['main_oi']
    vis_oi = spec['visual_oi']
    hp_oi = spec['hp_carrier_oi']
    anchor_ois = (main_oi, vis_oi)
    init_groups = []
    companion_ois = set()
    for gi, group in enumerate(groups):
        av12_zero = any(
            c['oi'] == main_oi and c['opcode'] == -42 and c['parameters']
            and c['parameters'][0].get('index') == 12
            and len(c['parameters']) > 1 and literal(c['parameters'][1]) == 0
            for c in group['conditions']
        )
        if not av12_zero:
            continue
        created = []
        for a in group['actions']:
            for p in a['parameters']:
                made = p.get('created_object')
                if not made:
                    continue
                oi = made['oi']
                if p.get('position', {}).get('parent_oi') in anchor_ois or _group_links_av4_to(group, oi, anchor_ois):
                    created.append(oi)
        if vis_oi in created and hp_oi in created:
            has_vis_av4 = any(a['oi'] == vis_oi and a['opcode'] == 31 and a['parameters'] and a['parameters'][0].get('index') == 4 for a in group['actions'])
            has_hp_av4 = any(a['oi'] == hp_oi and a['opcode'] == 31 and a['parameters'] and a['parameters'][0].get('index') == 4 for a in group['actions'])
            if not (has_vis_av4 and has_hp_av4):
                raise ValueError('normal boss companion AV4 parent link missing: ' + spec['boss_id'])
            init_groups.append(gi)
            companion_ois.update(created)
            # Some multi-form Bosses (notably R14 Yuris 洩光羽根之剣士 G18971/G18974)
            # spawn their secondary visual model (OI 3387) in an immediate child group
            # right after the AV[12]==0 init group. Keep those child init groups unmasked
            # and register their AV[4]-linked companions so Client never misses the model.
            nxt = gi + 1
            while nxt < len(groups):
                child = groups[nxt]
                is_child = any(c['oi'] == 65535 and c['opcode'] == -43 for c in child['conditions'])
                if not is_child:
                    break
                child_av12 = any(
                    c['oi'] == main_oi and c['opcode'] == -42 and c['parameters']
                    and c['parameters'][0].get('index') == 12
                    for c in child['conditions']
                )
                if child_av12:
                    break
                child_linked = [
                    p['created_object']['oi']
                    for a in child['actions']
                    for p in a['parameters']
                    if p.get('created_object') and _group_links_av4_to(child, p['created_object']['oi'], anchor_ois)
                ]
                if child_linked:
                    init_groups.append(nxt)
                    companion_ois.update(child_linked)
                nxt += 1
    if not init_groups:
        raise ValueError('normal boss companion init missing: ' + spec['boss_id'])
    hp_copies = [
        gi for gi, group in enumerate(groups)
        if any(
            a['oi'] == main_oi and a['opcode'] == 31 and len(a['parameters']) == 2
            and a['parameters'][0].get('index') == 7
            and [(t['type'], t['opcode'], t.get('oi'), t.get('alterable_index'))
                 for t in a['parameters'][1].get('expression', {}).get('tokens', [])] == [(2, 16, hp_oi, 7)]
            for a in group['actions']
        )
    ]
    if len(hp_copies) != 1:
        raise ValueError('normal boss HP copy is not unique: ' + spec['boss_id'])
    return init_groups, sorted(companion_ois)


def _checks_boss_zero_hp(group, main_oi, hp_oi):
    for c in group['conditions']:
        if c['oi'] in (main_oi, hp_oi) and c['opcode'] == -42 and len(c['parameters']) > 1:
            if c['parameters'][0].get('index') == 7:
                try:
                    if literal(c['parameters'][1]) == 0:
                        return True
                except Exception:
                    pass
    return False


def _group_refs_ois(group):
    ois = set()
    for c in group['conditions']:
        objs, _ = references(c)
        ois.update(objs)
    for a in group['actions']:
        objs, _ = references(a)
        ois.update(objs)
    return ois


def _parent_chain_refs_ois(groups, gi):
    """Collect OIs referenced by group gi and its enclosing child-event parent chain."""
    ois = _group_refs_ois(groups[gi])
    cur = gi
    while cur > 0:
        conds = groups[cur]['conditions']
        is_child_cond = bool(conds and conds[0]['oi'] == 65535 and conds[0]['opcode'] == -43)
        prev_has_child_parent = any(
            a['type'] == -1 and a['oi'] == 65535 and a['opcode'] == 43
            for a in groups[cur - 1]['actions']
        )
        if not (is_child_cond or prev_has_child_parent):
            break
        cur -= 1
        ois |= _group_refs_ois(groups[cur])
        if not (groups[cur]['conditions'] and groups[cur]['conditions'][0]['oi'] == 65535 and groups[cur]['conditions'][0]['opcode'] == -43):
            break
    return ois


def _group_reposition_flags(group, target_oi):
    """True when group repositions target_oi after Create Object (op 1/2/3)."""
    seen_create = False
    keep_x = False
    keep_y = False
    for a in group['actions']:
        if any(p.get('created_object', {}).get('oi') == target_oi for p in a['parameters']):
            seen_create = True
            continue
        if not seen_create or a['type'] != 2 or a['oi'] != target_oi:
            continue
        if a['opcode'] == 1:
            keep_x = True
            keep_y = True
        elif a['opcode'] == 2:
            keep_x = True
        elif a['opcode'] == 3:
            keep_y = True
    return keep_x, keep_y


def _extract_attack_hitbox_ois(groups, spec, companion_ois):
    """Discover Boss melee/contact hitbox companions (Flag[1] toggle or AV[8] write)."""
    excluded = {
        spec['main_oi'], spec['visual_oi'], spec['hp_carrier_oi'], spec['config_oi'],
        spec.get('alt_visual_oi'),
    }
    hitboxes = []
    for oi in companion_ois:
        if oi in excluded:
            continue
        found = False
        for g in groups:
            for a in g['actions']:
                if a['type'] != 2 or a['oi'] != oi or not a['parameters']:
                    continue
                if a['opcode'] in (35, 36):
                    try:
                        if literal(a['parameters'][0]) == 1:
                            found = True
                            break
                    except Exception:
                        pass
                elif a['opcode'] == 31 and a['parameters'][0].get('index') == 8:
                    found = True
                    break
            if found:
                break
        if found:
            hitboxes.append(oi)
    return sorted(hitboxes)


def _extract_sync_projectiles(groups, attack_groups, extra_sync_ois=()):
    """Discover Boss projectile OIs whose post-birth trajectory reads 748 or Random/RRandom."""
    candidate_ois = set(extra_sync_ois)
    for row in attack_groups:
        candidate_ois.add(row['trigger']['oi'])
    result = {}
    for oi in sorted(candidate_ois):
        needs_sync = oi in extra_sync_ois
        if not needs_sync:
            for g in groups:
                if any(p.get('created_object', {}).get('oi') == oi for a in g['actions'] for p in a['parameters']):
                    continue
                if not (any(c['oi'] == oi for c in g['conditions']) or any(a['oi'] == oi for a in g['actions'])):
                    continue
                for ev in g['conditions'] + g['actions']:
                    objs, _ = references(ev)
                    if 748 in objs:
                        needs_sync = True
                        break
                    for p in ev['parameters']:
                        for tok in p.get('expression', {}).get('tokens', []):
                            if tok.get('type') == -1 and tok.get('opcode') in RANDOM_EXPR_OPCODES:
                                needs_sync = True
                                break
                        if needs_sync:
                            break
                    if needs_sync:
                        break
                if needs_sync:
                    break
        if needs_sync:
            px, py = _extract_pos_avs(groups, oi)
            result[str(oi)] = {'pos_av_x': px, 'pos_av_y': py}
    return result


def _extract_attack_groups(groups, spec, companion_init_groups, companion_ois=()):
    parent_ois = {spec['main_oi'], spec['visual_oi'], spec['hp_carrier_oi'], spec['config_oi'], *companion_ois}
    boss_anchor = {spec['main_oi'], spec['visual_oi'], spec['hp_carrier_oi'], spec['config_oi']}
    if spec.get('alt_visual_oi') is not None:
        boss_anchor.add(spec['alt_visual_oi'])
    if spec.get('form_oi') is not None:
        boss_anchor.add(spec['form_oi'])
    excluded_external = NON_ATTACK_TRANSITION_OIS | NON_ATTACK_EXTERNAL_OIS | parent_ois
    if spec.get('bar_oi') is not None:
        excluded_external = excluded_external | {spec['bar_oi']}
    rows = []
    companion_set = set(companion_init_groups)
    for gi, group in enumerate(groups):
        if gi in companion_set:
            continue
        created = []
        parent = None
        for action in group['actions']:
            for param in action['parameters']:
                made = param.get('created_object')
                par = param.get('position', {}).get('parent_oi')
                if made and par in parent_ois:
                    created.append({'oi': made['oi'], 'hfii': made['hfii'],
                                    'action_offset': action['runtime_offset']})
                    if parent is None:
                        parent = par
        if not created:
            # Also capture Boss attacks created relative to the player proxy (748,
            # e.g. Water Spirit 2509 Water Swords, Mage 1736 Lightning Orbs, Succubus
            # 2137 Tentacles) or absolute arena coordinates (65535, e.g. R14 Yuris
            # 3525 ground light), excluding fastloops and non-combat events.
            is_fastloop = any(c['type'] == -1 and c['oi'] == 0 and c['opcode'] == -16 for c in group['conditions'])
            is_non_combat = any(_cond_flag(c, spec['main_oi'], -24, 31) for c in group['conditions'])
            if not is_fastloop and not is_non_combat:
                ext_created = []
                ext_parent = None
                for action in group['actions']:
                    for param in action['parameters']:
                        made = param.get('created_object')
                        par = param.get('position', {}).get('parent_oi')
                        if made and par in (748, 65535) and made['oi'] not in excluded_external:
                            ext_created.append({'oi': made['oi'], 'hfii': made['hfii'],
                                                'action_offset': action['runtime_offset']})
                            if ext_parent is None:
                                ext_parent = par
                if ext_created and (_parent_chain_refs_ois(groups, gi) & boss_anchor):
                    created = ext_created
                    parent = ext_parent
        if not created:
            continue
        if all(row['oi'] in NON_ATTACK_TRANSITION_OIS for row in created):
            continue
        if _checks_boss_zero_hp(group, spec['main_oi'], spec['hp_carrier_oi']):
            continue
        if any(global_write(action) is not None for action in group['actions']):
            continue
        if any(action['type'] == -3 and action['opcode'] == 2 for action in group['actions']):
            continue
        if any(action['type'] >= 0 and action['oi'] in PRIVATE_ACTORS for action in group['actions']):
            continue
        current = {row['oi'] for row in created}
        actors = set()
        for action in group['actions']:
            objects, _ = references(action)
            actors.update(oi for oi in objects if 0 < oi < 0x8000 and oi not in current)
        keep_x, keep_y = _group_reposition_flags(group, created[0]['oi'])
        group_spec = _group_spec(groups, gi)
        entry = {
            **group_spec,
            'encounter_id': None,
            'normal_boss_id': spec['boss_id'],
            'parent_oi': parent,
            'actor_ois': sorted(actors),
            'created': created,
            'trigger': dict(created[0]),
        }
        if keep_x:
            entry['keep_group_x'] = True
        if keep_y:
            entry['keep_group_y'] = True
        rows.append(entry)
    return rows


def _extract_leave_room_jumps(groups, spec):
    lo, hi = spec['room_range']
    boss_ois = {spec['main_oi'], spec['rematch_oi']}
    boundary_coords = {
        spec['arena']['min_x'], spec['arena']['max_x'],
        spec['arena']['min_y'], spec['arena']['max_y'],
    }
    rows = []
    for gi in range(lo, min(hi, len(groups))):
        group = groups[gi]
        if not any(action['type'] == -3 and action['opcode'] == 2 for action in group['actions']):
            continue
        has_748 = any(c['oi'] == 748 for c in group['conditions'])
        if not has_748:
            continue
        refs_boss = any(c['oi'] in boss_ois for c in group['conditions']) or any(
            a['oi'] in boss_ois for a in group['actions']
        )
        cond_coords = set()
        for c in group['conditions']:
            if c['oi'] == 748 and c['parameters']:
                try:
                    val = literal(c['parameters'][0])
                except Exception:
                    val = None
                if type(val) is int:
                    cond_coords.add(val)
        if refs_boss or (cond_coords & boundary_coords):
            rows.append(_seal_spec(groups, gi))
    return rows


def _extract_wake_groups(groups, main_oi):
    """Groups that wake a pre-placed dormant Boss (Flag 31 ON) without Create Object."""
    rows = []
    for gi, group in enumerate(groups):
        if any(p.get('created_object') and p['created_object']['oi'] == main_oi
               for a in group['actions'] for p in a['parameters']):
            continue
        if any(_act_flag(a, main_oi, 4, on=True) for a in group['actions']):
            continue
        if any(_act_flag(a, main_oi, 31, on=True) for a in group['actions']):
            rows.append(_seal_spec(groups, gi))
    return rows


def _extract_intro_cutscene_groups(groups, spec):
    """Discover Boss pre-fight intro cutscene starters (`Start loop 'シーン開始'`)
    and their enclosing room-entry trigger parents so Client never locks itself
    in an intro cutscene when entering an unvisited Boss room ahead of Host.

    Never touches post-defeat dialogue or ending cutscenes (strictly bounded to
    each Boss's audited `intro_range`).
    """
    intro_range = spec.get('intro_range')
    if not intro_range:
        return []
    lo, hi = intro_range
    selected = set()
    for gi in range(lo, min(hi + 1, len(groups))):
        group = groups[gi]
        starts_scene = False
        for action in group['actions']:
            if action['type'] == -1 and action['opcode'] == 14 and action.get('parameters'):
                try:
                    if literal(action['parameters'][0]) == 'シーン開始':
                        starts_scene = True
                        break
                except Exception:
                    pass
        if not starts_scene:
            continue
        selected.add(gi)
        # On R13 Yuris (G13157->G13159), R14 Queen Shadow (G13292->G13294), and
        # R14 Yuris Final (G13315->G13317), the intro entry trigger does NOT
        # require the Boss object to exist; sealing its immediate G[intro]==0
        # parent suppresses speech bubbles & auto-walk AV[20] cleanly too.
        for parent_gi in range(gi - 1, max(lo - 1, gi - 6), -1):
            parent = groups[parent_gi]
            if not any(a['type'] == -1 and a['oi'] == 65535 and a['opcode'] == 43 for a in parent['actions']):
                continue
            checks_zero_global = False
            for c in parent['conditions']:
                if c['oi'] == 0 and c['opcode'] == -8 and len(c['parameters']) > 1:
                    try:
                        if literal(c['parameters'][1]) == 0:
                            checks_zero_global = True
                            break
                    except Exception:
                        pass
            if checks_zero_global:
                selected.add(parent_gi)
                break
    return [_seal_spec(groups, gi) for gi in sorted(selected)]


def _extract_dormant_reset_groups(groups, spec, birth_groups):
    """Story-progress groups that force an existing Boss into a non-combat/sleeping state."""
    main_oi = spec['main_oi']
    hp_oi = spec['hp_carrier_oi']
    birth_set = {g['source_group'] for g in birth_groups}
    rows = []
    for gi, group in enumerate(groups):
        if gi in birth_set:
            continue
        if any(c['type'] == -3 and c['opcode'] == -1 for c in group['conditions']):
            continue
        if any(c['oi'] == 0 and c['opcode'] == -28 and c['parameters']
               and c['parameters'][0].get('index') == 91 for c in group['conditions']):
            continue
        if not any(c['oi'] == 0 and c['opcode'] == -8 for c in group['conditions']):
            continue
        checks_zero_hp = False
        for c in group['conditions']:
            if c['oi'] in (main_oi, hp_oi) and c['opcode'] == -42 and len(c['parameters']) > 1:
                if c['parameters'][0].get('index') == 7:
                    try:
                        if literal(c['parameters'][1]) == 0:
                            checks_zero_hp = True
                    except Exception:
                        pass
        if checks_zero_hp:
            continue
        forces_dormant = False
        for a in group['actions']:
            if a['type'] != 2:
                continue
            if _act_flag(a, main_oi, 4, on=True):
                forces_dormant = True
            elif a['oi'] in (main_oi, hp_oi) and a['opcode'] == 31 and len(a['parameters']) > 1:
                if a['parameters'][0].get('index') == 7:
                    try:
                        val = literal(a['parameters'][1])
                    except Exception:
                        val = None
                    if type(val) is int and val <= 100:
                        forces_dormant = True
        if forces_dormant:
            rows.append(_seal_spec(groups, gi))
    return rows


def compile_normal_bosses(frame):
    """Compile source-audited normal Boss descriptors present in one gameplay frame."""
    resource = frame['index']
    groups = frame['events']['groups']
    profiles = []
    for spec in NORMAL_BOSS_SPECS:
        if spec['resource'] != resource:
            continue
        combat_births, non_combat_births, main_hfii, spawn_av_init, spawn_flag_init = _extract_births(groups, spec['main_oi'])
        companion_init_groups, companion_ois = _extract_companion_proof(groups, spec)
        attack_groups = _extract_attack_groups(groups, spec, companion_init_groups, companion_ois)
        attack_hitbox_ois = _extract_attack_hitbox_ois(groups, spec, companion_ois)
        sync_projectile_ois = _extract_sync_projectiles(groups, attack_groups)
        core_non_articulated = {
            spec['main_oi'], spec['visual_oi'], spec['hp_carrier_oi'], spec['config_oi'],
            spec.get('alt_visual_oi'), *attack_hitbox_ois,
        }
        articulated_visual_ois = sorted(oi for oi in companion_ois if oi not in core_non_articulated)
        leave_room_jumps = _extract_leave_room_jumps(groups, spec)
        room_wipe_destroys = _extract_room_wipe_destroys(groups, spec['main_oi'])
        wake_groups = _extract_wake_groups(groups, spec['main_oi'])
        intro_cutscene_groups = _extract_intro_cutscene_groups(groups, spec)
        dormant_reset_groups = _extract_dormant_reset_groups(groups, spec, combat_births + non_combat_births)
        pos_av_x, pos_av_y = _extract_pos_avs(groups, spec['main_oi'])
        mask_by_group = {}
        for row in combat_births + wake_groups + intro_cutscene_groups + dormant_reset_groups + attack_groups:
            gi = row['source_group']
            mask_by_group.setdefault(gi, {
                'source_group': gi,
                'offset': row['offset'],
                'flags': row['flags'],
                'never_conditions': _never_conditions(groups[gi]),
            })
        alt_vis_oi = spec.get('alt_visual_oi')
        if alt_vis_oi is not None and alt_vis_oi not in companion_ois:
            raise ValueError('alt_visual_oi missing from companion_ois: ' + spec['boss_id'])
        profiles.append({
            'schema': SCHEMA,
            'boss_id': spec['boss_id'],
            'resource': resource,
            'name': spec['name'],
            'has_knockdown_rescue': False,
            'main_oi': spec['main_oi'],
            'main_hfii': main_hfii,
            'visual_oi': spec['visual_oi'],
            'alt_visual_oi': alt_vis_oi,
            'hp_carrier_oi': spec['hp_carrier_oi'],
            'config_oi': spec['config_oi'],
            'rematch_oi': spec['rematch_oi'],
            'gate_oi': spec['gate_oi'],
            'bar_oi': spec['bar_oi'],
            'form_oi': spec.get('form_oi'),
            'form_flag': spec.get('form_flag'),
            'form_av': spec.get('form_av'),
            'pos_av_x': pos_av_x,
            'pos_av_y': pos_av_y,
            'story_global': spec['story_global'],
            'intro_settled_global': list(spec['intro_settled_global']) if spec.get('intro_settled_global') else None,
            'arena': dict(spec['arena']),
            'initialization_av': 12,
            'companion_ois': companion_ois,
            'attack_hitbox_ois': attack_hitbox_ois,
            'articulated_visual_ois': articulated_visual_ois,
            'sync_projectile_ois': sync_projectile_ois,
            'companion_init_groups': companion_init_groups,
            'spawn_av_init': spawn_av_init,
            'spawn_flag_init': spawn_flag_init,
            'combat_birth_groups': combat_births,
            'non_combat_birth_groups': non_combat_births,
            'wake_groups': wake_groups,
            'intro_cutscene_groups': intro_cutscene_groups,
            'dormant_reset_groups': dormant_reset_groups,
            'leave_room_jump_groups': leave_room_jumps,
            'room_wipe_destroy_groups': room_wipe_destroys,
            'client_mask_groups': [mask_by_group[k] for k in sorted(mask_by_group)],
            'attack_groups': attack_groups,
        })
    return profiles


def _find_return_to_statue_group(groups):
    matches = [
        gi for gi, group in enumerate(groups)
        if any(_act_flag(a, 8, 14, on=True) for a in group['actions'])
        and any(_cond_flag(c, 8, -25, 13) for c in group['conditions'])
        and any(c['oi'] == 18 and c['opcode'] == -42 and c['parameters'] and c['parameters'][0].get('index') == 13
                for c in group['conditions'])
    ]
    if len(matches) != 1:
        raise ValueError('return-to-statue trigger group is missing or ambiguous: ' + str(matches))
    return _seal_spec(groups, matches[0])


def compile_boss_down_policy(frame):
    """Compile symmetric player-down Boss policy across all Bosses in this resource."""
    resource = frame['index']
    groups = frame['events']['groups']
    return_to_statue = _find_return_to_statue_group(groups)
    boss_entries = [spec for spec in NORMAL_BOSS_SPECS if spec['resource'] == resource]
    if BLOOD_KNIGHT_POLICY_SPEC['resource'] == resource:
        boss_entries = [BLOOD_KNIGHT_POLICY_SPEC, *boss_entries]
    per_boss = {}
    for entry in boss_entries:
        oi_set = {entry['main_oi'], entry['visual_oi'], entry['hp_carrier_oi'], entry['config_oi']}
        excluded = set(entry.get('exclude_groups', ()))
        stop_groups = []
        for gi, group in enumerate(groups):
            if gi in excluded or not group['actions']:
                continue
            has_on = any(_cond_flag(c, 8, -25, 2) for c in group['conditions'])
            has_off = any(_cond_flag(c, 8, -24, 2) for c in group['conditions'])
            if not has_on or has_off:
                continue
            has_or = any(c['oi'] == 0 and c['opcode'] == -25 for c in group['conditions'])
            has_deactivate = any(a['type'] == -1 and a['oi'] == 0 and a['opcode'] == 7 for a in group['actions'])
            if has_or and not has_deactivate:
                continue
            refs = {c['oi'] for c in group['conditions']} | {a['oi'] for a in group['actions']}
            if refs & oi_set:
                stop_groups.append(_seal_spec(groups, gi))
        per_boss[entry['boss_id']] = stop_groups
    return {
        'schema': DOWN_POLICY_SCHEMA,
        'resource': resource,
        'char_stats_oi': 678,
        'keep_fighting_flag': 4,
        'return_to_statue_group': return_to_statue,
        'p1_down_stop_groups': per_boss,
    }


def compile_resource_normal_boss_bundle(path, resource, game=None):
    with frame_source(path, resource, game) as frame:
        bosses = compile_normal_bosses(frame)
        down_policy = compile_boss_down_policy(frame)
    return {'bosses': bosses, 'boss_down_policy': down_policy}
