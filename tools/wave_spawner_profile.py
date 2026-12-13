"""Compile repeatedly-respawning trigger-point enemy spawners from source."""
from tools.character_profile import literal


def _extract_rrandom_bounds(group, target_oi):
    for a in group['actions']:
        if a['type'] == 2 and a['oi'] == target_oi and a['opcode'] == 2 and a.get('parameters'):
            tokens = a['parameters'][0].get('expression', {}).get('tokens', [])
            rr_idx = next((i for i, t in enumerate(tokens) if t.get('type') == -1 and t.get('opcode') == 65), None)
            if rr_idx is None:
                continue
            args = []
            depth = 0
            for j in range(rr_idx + 1, len(tokens)):
                t = tokens[j]
                if t.get('type') == -1 and t.get('opcode') == -2:
                    if depth == 0:
                        break
                    depth -= 1
                elif t.get('type') == -1 and t.get('opcode') in (-1, 29, 65):
                    depth += 1
                elif depth == 0 and t.get('type') == -1 and t.get('opcode') == 0 and 'integer' in t:
                    val = t['integer']
                    prev = tokens[j - 1] if j > rr_idx + 1 else None
                    if prev and prev.get('type') == 0 and prev.get('opcode') == 4:
                        val = -val
                    args.append(val)
            if len(args) == 2:
                lo, hi = min(args), max(args)
                sub = rr_idx > 0 and tokens[rr_idx - 1].get('type') == 0 and tokens[rr_idx - 1].get('opcode') == 4
                return (-hi, -lo) if sub else (lo, hi)
    return None


def _walking_parasite(frame, groups):
    insts = [inst for inst in frame['instances'] if inst['oi'] == 1160]
    if not insts:
        return None
    spawns = []
    precharges = []
    timers = []
    cams = []
    inits = []
    removals = []
    for index, group in enumerate(groups):
        cs = group['conditions']
        acts = group['actions']
        if any(c['type'] == 2 and c['oi'] == 1158 and c['opcode'] == -25
               and c['parameters'] and literal(c['parameters'][0]) == 4 for c in cs):
            if len(acts) >= 3 and (acts[2]['oi'], acts[2]['opcode']) == (1158, 24):
                removals.append((index, group))
        if any(c['type'] == 2 and c['oi'] == 1160 and c['opcode'] == -41
               and literal(c['parameters'][0]) == 'hokouseisei' for c in cs):
            creates = [a for a in acts if a['type'] == -5 and a.get('parameters')
                       and a['parameters'][0].get('created_object', {}).get('oi') == 1158
                       and a['parameters'][0].get('position', {}).get('parent_oi') == 1160]
            if creates:
                spawns.append((index, group, creates))
            for a in acts:
                if (a['type'] == 2 and a['oi'] == 1160 and a['opcode'] == 31
                        and len(a.get('parameters', [])) > 1 and a['parameters'][0].get('index') == 0):
                    val = literal(a['parameters'][1])
                    if type(val) is int and val > 0:
                        precharges.append(val)
        if any(c['type'] == 2 and c['oi'] == 1158 and c['opcode'] == -41 for c in cs) and any(
                c['type'] == 2 and c['oi'] == 1158 and c['opcode'] == -42
                and c['parameters'] and c['parameters'][0].get('index') == 11 for c in cs) and any(
                a['type'] == 2 and a['oi'] == 1158 and a['opcode'] == 35
                and a['parameters'] and literal(a['parameters'][0]) == 4 for a in acts):
            timers.append((index, group))
        if any(c['type'] == 2 and c['oi'] == 1158 and c['opcode'] == -41 for c in cs) and any(
                c['type'] == 2 and c['oi'] == 716 and c['opcode'] == -25
                and c['parameters'] and literal(c['parameters'][0]) == 0 for c in cs) and any(
                a['type'] == 2 and a['oi'] == 1158 and a['opcode'] == 24 for a in acts):
            cams.append((index, group))
        if any(c['type'] == -1 and c['opcode'] == -43 and any(
                s.get('oi') == 1158 for s in c['parameters'][0].get('selection_objects', []))
               for c in cs if c.get('parameters')) and any(
                c['type'] == 2 and c['oi'] == 1158 and c['opcode'] == -42
                and c['parameters'] and c['parameters'][0].get('index') == 12
                and len(c['parameters']) > 1 and literal(c['parameters'][1]) == 0 for c in cs) and any(
                a['type'] == 2 and a['oi'] == 1158 and a['opcode'] == 32
                and a['parameters'] and a['parameters'][0].get('index') == 12 for a in acts):
            inits.append((index, group))
    if len(spawns) != 1 or len(spawns[0][2]) != 1:
        raise ValueError('walking-parasite wave spawner group is missing or ambiguous')
    if len(timers) != 1 or len(cams) != 1 or not inits:
        raise ValueError('walking-parasite lifecycle groups are incomplete or ambiguous')
    if len(removals) != 1:
        raise ValueError('walking-parasite removal group is missing or ambiguous')
    removal_index, removal = removals[0]
    # The first two actions remove the actor and its graphic from ForEach.
    # The hitbox is not registered. The original destruction actions must stay out.
    registered_ois = [1158, 1159]
    for action, oi in zip(removal['actions'], registered_ois):
        params = action['parameters']
        if ((action['type'], action['oi'], action['opcode']) != (41, 738, 87)
                or len(params) != 2 or params[0].get('object_reference', {}).get('oi') != oi
                or literal(params[1]) != '敵固定'):
            raise ValueError('walking-parasite ForEach removal actions differ from source')
    if len(set(precharges)) != 1:
        raise ValueError('walking-parasite precharge cap is missing or ambiguous')
    spawn_idx, spawn_group, creates = spawns[0]
    hfii = creates[0]['parameters'][0]['created_object']['hfii']
    action_offset = creates[0]['runtime_offset']
    copy_y_to_av = next((
        a['parameters'][0]['index'] for a in spawn_group['actions']
        if a['type'] == 2 and a['oi'] == 1158 and a['opcode'] == 31
        and len(a.get('parameters', [])) > 1
        and any(t.get('type') == 2 and t.get('opcode') == 1 and t.get('oi') == 1160
                for t in a['parameters'][1].get('expression', {}).get('tokens', []))
    ), None)
    layer_from_player = any(
        a['type'] == 2 and a['oi'] == 1158 and a['opcode'] == 61
        and a.get('parameters')
        and any(t.get('type') == 2 and t.get('oi') == 122
                for t in a['parameters'][0].get('expression', {}).get('tokens', []))
        for a in spawn_group['actions']
    )
    if copy_y_to_av is None or not layer_from_player:
        raise ValueError('walking-parasite spawn initialization differs from source')
    max_live = next((
        literal(c['parameters'][0]) for c in spawn_group['conditions']
        if c['type'] == 2 and c['oi'] == 1158 and c['opcode'] == -32 and c.get('parameters')
    ), None)
    charge_ticks = next((
        literal(c['parameters'][1]) for c in spawn_group['conditions']
        if c['type'] == 2 and c['oi'] == 1160 and c['opcode'] == -42
        and len(c.get('parameters', [])) > 1 and c['parameters'][0].get('index') == 0
    ), None)
    cooldown_ticks = next((
        literal(a['parameters'][1]) for a in spawn_group['actions']
        if a['type'] == 2 and a['oi'] == 1161 and a['opcode'] == 32
        and len(a.get('parameters', [])) > 1 and a['parameters'][0].get('index') == 0
    ), None)
    range_x = next((
        literal(c['parameters'][1]) for c in spawn_group['conditions']
        if c['type'] == -1 and c['opcode'] == -3 and len(c.get('parameters', [])) > 1
        and any(t.get('oi') == 748 and t.get('opcode') == 11
                for t in c['parameters'][0].get('expression', {}).get('tokens', []))
    ), None)
    range_y = next((
        literal(c['parameters'][1]) for c in spawn_group['conditions']
        if c['type'] == -1 and c['opcode'] == -3 and len(c.get('parameters', [])) > 1
        and any(t.get('oi') == 748 and t.get('opcode') == 1
                for t in c['parameters'][0].get('expression', {}).get('tokens', []))
    ), None)
    x_bounds = _extract_rrandom_bounds(spawn_group, 1158)
    if any(type(v) is not int or v <= 0 for v in (max_live, charge_ticks, cooldown_ticks, range_x, range_y)):
        raise ValueError('walking-parasite peer trigger parameters differ from source')
    if not x_bounds or x_bounds[1] <= 0 or x_bounds[0] != -x_bounds[1]:
        raise ValueError('walking-parasite spawn jitter differs from source')
    show_on_spawn = any(a['type'] == 2 and a['oi'] == 1158 and a['opcode'] == 23 for a in spawn_group['actions'])
    companion_sets = [
        tuple(sorted({
            a['parameters'][0]['created_object']['oi']
            for a in grp['actions']
            if a['type'] == -5 and a.get('parameters')
            and a['parameters'][0].get('created_object')
            and a['parameters'][0].get('position', {}).get('parent_oi') == 1158
        }))
        for _, grp in inits
    ]
    if len(set(companion_sets)) != 1 or not companion_sets[0]:
        raise ValueError('walking-parasite companion set is inconsistent')
    mask = [(spawn_idx, spawn_group), timers[0], cams[0]]
    return {
        'spawner_id': 'wave-walking-parasite',
        'spawner_oi': 1160,
        'enemy_oi': 1158,
        'hp_carrier_oi': None,
        'companion_ois': list(companion_sets[0]),
        'hfii': hfii,
        'initialization_av': 12,
        'despawn_flag': 4,
        'unregister': {
            'source_group': removal_index, 'offset': removal['runtime_offset'],
            'flags': removal['flags'], 'size': removal['size'],
            'action_offset': removal['actions'][0]['runtime_offset'],
            'conditions': [{'offset': c['runtime_offset'], 'size': c['size']} for c in removal['conditions']],
            'registered_ois': registered_ois,
        },
        'layer_from_player': True,
        'copy_y_to_av': copy_y_to_av,
        'show_on_spawn': show_on_spawn,
        'spawn_av_init': {},
        'spawn_actions': [{'source_group': spawn_idx, 'offset': spawn_group['runtime_offset'], 'action_offset': action_offset}],
        'client_mask_groups': [{'source_group': idx, 'offset': grp['runtime_offset']} for idx, grp in mask],
        'peer_trigger': {
            'kind': 'proximity',
            'max_live': max_live,
            'charge_ticks': charge_ticks,
            'precharge_cap': precharges[0],
            'cooldown_oi': 1161,
            'cooldown_ticks': cooldown_ticks,
            'range_x': range_x,
            'range_y': range_y,
            'x_jitter': x_bounds[1],
            'triggers': [{'handle': i['handle'], 'x': i['x'], 'y': i['y'], 'layer': i['layer']} for i in insts],
        },
    }


def _corridor_mermaid(frame, groups):
    insts2528 = [inst for inst in frame['instances'] if inst['oi'] == 2528]
    if not insts2528:
        return None
    if len(insts2528) != 1:
        raise ValueError('corridor-mermaid spawner instance count changed')
    spawner_inst = insts2528[0]
    spawns = []
    gates = []
    despawns = []
    inits = []
    hp_syncs = []
    for index, group in enumerate(groups):
        cs = group['conditions']
        acts = group['actions']
        if any(c['type'] == 2 and c['oi'] == 2528 and c['opcode'] == -42
               and c['parameters'] and c['parameters'][0].get('index') == 6 for c in cs):
            creates = [a for a in acts if a['type'] == -5 and a.get('parameters')
                       and a['parameters'][0].get('created_object', {}).get('oi') == 2527
                       and a['parameters'][0].get('position', {}).get('parent_oi') == 716]
            av12 = [a for a in acts if a['type'] == 2 and a['oi'] == 2527 and a['opcode'] == 31
                    and len(a.get('parameters', [])) > 1 and a['parameters'][0].get('index') == 12
                    and literal(a['parameters'][1]) == -5]
            if creates and av12:
                spawns.append((index, group, creates))
        if any(c['type'] == 2 and c['oi'] == 748 and c['opcode'] == -17 for c in cs) and any(
                c['type'] == 2 and c['oi'] == 748 and c['opcode'] == -16 for c in cs) and any(
                c['type'] == 2 and c['oi'] == 2528 and c['opcode'] == -27 for c in cs):
            gates.append((index, group))
        if any(c['type'] == 2 and c['oi'] == 2527 and c['opcode'] == -41
               and literal(c['parameters'][0]) == '人魚画面端消し' for c in cs) and any(
                a['type'] == 2 and a['oi'] == 2527 and a['opcode'] == 24 for a in acts):
            despawns.append((index, group))
        if any(c['type'] == 2 and c['oi'] == 2527 and c['opcode'] == -41 for c in cs) and any(
                c['type'] == 2 and c['oi'] == 2527 and c['opcode'] == -42
                and c['parameters'] and c['parameters'][0].get('index') == 12
                and c['parameters'][1].get('expression', {}).get('comparison') == 2
                for c in cs if len(c.get('parameters', [])) > 1) and any(
                a['type'] == -5 and a.get('parameters')
                and a['parameters'][0].get('position', {}).get('parent_oi') == 2527 for a in acts):
            inits.append((index, group))
        if any(c['type'] == 2 and c['oi'] == 2527 and c['opcode'] == -41 for c in cs):
            for a in acts:
                if (a['type'] == 2 and a['oi'] == 2527 and a['opcode'] == 31
                        and len(a.get('parameters', [])) > 1 and a['parameters'][0].get('index') == 7):
                    tokens = a['parameters'][1].get('expression', {}).get('tokens', [])
                    if len(tokens) == 1 and tokens[0].get('alterable_index') == 7 and tokens[0].get('oi') != 2527:
                        hp_syncs.append((index, tokens[0]['oi']))
    if len(spawns) != 2 or any(len(c) != 1 for _, _, c in spawns) or len(gates) != 1:
        raise ValueError('corridor-mermaid wave spawner groups changed')
    hfiis = {creates[0]['parameters'][0]['created_object']['hfii'] for _, _, creates in spawns}
    if len(hfiis) != 1:
        raise ValueError('corridor-mermaid wave spawner hfii is ambiguous')
    if len(despawns) != 2 or len(inits) != 1 or len(hp_syncs) != 1:
        raise ValueError('corridor-mermaid lifecycle groups are incomplete or ambiguous')
    gate = gates[0][1]
    min_x = next((
        literal(c['parameters'][0]) for c in gate['conditions']
        if c['type'] == 2 and c['oi'] == 748 and c['opcode'] == -17 and type(literal(c['parameters'][0])) is int
    ), None)
    max_x_av = next((
        c['parameters'][0]['expression']['tokens'][0]['alterable_index']
        for c in gate['conditions']
        if c['type'] == 2 and c['oi'] == 748 and c['opcode'] == -17
        and any(t.get('oi') == 2528 and 'alterable_index' in t
                for t in c['parameters'][0].get('expression', {}).get('tokens', []))
    ), None)
    max_y = next((
        literal(c['parameters'][0]) for c in gate['conditions']
        if c['type'] == 2 and c['oi'] == 748 and c['opcode'] == -16 and type(literal(c['parameters'][0])) is int
    ), None)
    live_cond = next((c for c in gate['conditions'] if c['type'] == 2 and c['oi'] == 2528 and c['opcode'] == -27), None)
    live_count_av = live_cond['parameters'][0].get('index') if live_cond else None
    max_live_av = (
        live_cond['parameters'][1].get('expression', {}).get('tokens', [{}])[0].get('alterable_index')
        if live_cond and len(live_cond.get('parameters', [])) > 1 else None
    )
    interval_avs = {
        c['parameters'][1]['expression']['tokens'][0].get('alterable_index')
        for _, grp, _ in spawns
        for c in grp['conditions']
        if c['type'] == 2 and c['oi'] == 2528 and c['opcode'] == -27 and len(c.get('parameters', [])) > 1
        and c['parameters'][0].get('index') == 0
    }
    if any(type(v) is not int for v in (min_x, max_x_av, max_y, live_count_av, max_live_av)) or len(interval_avs) != 1:
        raise ValueError('corridor-mermaid corridor gate parameters differ from source')
    interval_av = next(iter(interval_avs))
    if type(interval_av) is not int:
        raise ValueError('corridor-mermaid spawn interval AV is invalid')
    show_on_spawn = all(any(a['type'] == 2 and a['oi'] == 2527 and a['opcode'] == 23 for a in grp['actions']) for _, grp, _ in spawns)
    spawn_actions = []
    for idx, grp, creates in spawns:
        direction = next((
            literal(c['parameters'][1]) for c in grp['conditions']
            if c['type'] == 2 and c['oi'] == 2528 and c['opcode'] == -42
            and len(c.get('parameters', [])) > 1 and c['parameters'][0].get('index') == 6
        ), None)
        xb = _extract_rrandom_bounds(grp, 2527)
        if type(direction) is not int or xb is None:
            raise ValueError('corridor-mermaid spawn branch parameters differ from source')
        spawn_actions.append({
            'source_group': idx,
            'offset': grp['runtime_offset'],
            'action_offset': creates[0]['runtime_offset'],
            'direction': direction,
            'x_min': xb[0],
            'x_max': xb[1],
        })
    companion_ois = sorted({
        a['parameters'][0]['created_object']['oi']
        for a in inits[0][1]['actions']
        if a['type'] == -5 and a.get('parameters')
        and a['parameters'][0].get('created_object')
        and a['parameters'][0].get('position', {}).get('parent_oi') == 2527
    })
    hp_carrier_oi = hp_syncs[0][1]
    if hp_carrier_oi not in companion_ois:
        raise ValueError('corridor-mermaid HP carrier is not initialized as a companion')
    mask = [(idx, grp) for idx, grp, _ in spawns] + despawns
    return {
        'spawner_id': 'wave-corridor-mermaid',
        'spawner_oi': 2528,
        'enemy_oi': 2527,
        'hp_carrier_oi': hp_carrier_oi,
        'companion_ois': companion_ois,
        'hfii': next(iter(hfiis)),
        'initialization_av': 12,
        'despawn_flag': None,
        'layer_from_player': False,
        'copy_y_to_av': None,
        'show_on_spawn': show_on_spawn,
        'spawn_av_init': {'12': -5},
        'spawn_actions': spawn_actions,
        'client_mask_groups': [{'source_group': idx, 'offset': grp['runtime_offset']} for idx, grp in mask],
        'peer_trigger': {
            'kind': 'corridor',
            'min_x': min_x,
            'max_x_av': max_x_av,
            'max_y': max_y,
            'interval_av': interval_av,
            'max_live_av': max_live_av,
            'live_count_av': live_count_av,
            'fallback_y': spawner_inst['y'],
            'fallback_layer': spawner_inst['layer'],
        },
    }


def compile_wave_spawners(frame):
    """Extract repeatedly-respawning trigger-point enemy spawners for this frame."""
    groups = frame['events']['groups']
    spawners = []
    for extractor in (_walking_parasite, _corridor_mermaid):
        spec = extractor(frame, groups)
        if spec is not None:
            spawners.append(spec)
    return spawners
