"""Source-bound encounter profiles; static semantics, never runtime addresses."""
from tools.character_profile import literal
from tools.fusion_chunks import global_write

SCHEMA = 'bloodroot.encounter_profile.v1'
PLAYERS = ('host', 'client')


def _writes(group):
    result = {}
    for action in group['actions']:
        write = global_write(action)
        if write is None:
            continue
        if write.get('operation') != 'set' or len(action['parameters']) < 2:
            raise ValueError('encounter contains a non-literal global mutation')
        value = literal(action['parameters'][1])
        if type(value) is not int:
            raise ValueError('encounter global value is not a literal integer')
        result[write['index']] = {'value': value, 'action_offset': action['runtime_offset']}
    return result


DEFAULT_PHASES = {
    'start': ('dormant', 'combat'),
    'boss_defeated': ('combat', 'aftermath'),
    'players_defeated': ('combat', 'aftermath'),
    'dialogue_completed': ('aftermath', 'completed'),
}


def transition_phases(row):
    """Return declared source/target phases, with v1 compatibility for old profiles."""
    source, target = DEFAULT_PHASES.get(row.get('kind'), (None, None))
    return row.get('from_phase', source), row.get('to_phase', target)


def _transition(groups, number, kind, expected):
    group = groups[number]
    writes = _writes(group)
    if any(writes.get(index, {}).get('value') != value for index, value in expected.items()):
        raise ValueError('encounter transition writes differ: ' + str(number))
    source, target = DEFAULT_PHASES[kind]
    return {'kind': kind, 'source_group': number, 'from_phase': source, 'to_phase': target,
            'runtime_offset': group['runtime_offset'],
            'writes': [{'index': index, **writes[index]} for index in sorted(expected)]}


BOSS_GUARD_OIS = (791, 792, 793)
BOSS_PROGRESS_GLOBAL = 499
BOSS_REWARD_GLOBAL = 501


def _global_mutations(group):
    """Every global this group mutates, with its literal value and operation.

    `_writes` only accepts literal SETs because a transition must be exact. A
    reward counter is an ADD, so discovery needs the operation too.
    """
    rows = {}
    for action in group['actions']:
        write = global_write(action)
        if write is None or len(action['parameters']) < 2:
            continue
        try:
            value = literal(action['parameters'][1])
        except Exception:
            continue
        # A non-literal mutation cannot be a progress/reward boundary; skip it
        # rather than rejecting a group that merely computes something else.
        if type(value) is not int:
            continue
        rows[write['index']] = {'value': value, 'operation': write['operation'],
                                'action_offset': action['runtime_offset']}
    return rows


def _created_ois(group):
    return [p['created_object']['oi'] for action in group['actions']
            for p in action['parameters'] if p.get('created_object')]


def boss_bodies(frame):
    """Discover the Boss bodies this resource declares, from source alone.

    Every map pays its Boss victory through one global and guards the award on
    the three original player bodies plus a single enemy. That guard names the
    Boss without any per-map hard-coding, so a statically placed Boss is bound
    on exactly the same evidence as one created by an entry event.
    """
    groups = frame['events']['groups']
    players = set(BOSS_GUARD_OIS)
    rows = []
    for number, group in enumerate(groups):
        reward = _global_mutations(group).get(BOSS_REWARD_GLOBAL)
        if reward is None or reward['operation'] != 'add':
            continue
        bodies = sorted({condition['oi'] for condition in group['conditions']
                         if 0 < condition['oi'] < 0x8000} - players)
        if len(bodies) != 1:
            raise ValueError('boss reward guard is ambiguous: ' + str(number))
        rows.append({'source_group': number, 'boss_oi': bodies[0],
                     'reward_index': BOSS_REWARD_GLOBAL, 'reward_amount': reward['value']})
    identities = sorted({row['boss_oi'] for row in rows})
    if len(identities) != len(rows):
        raise ValueError('boss reward guard is not unique per body')
    return rows


def _group_spec(groups, number):
    group = groups[number]
    if not group['actions']:
        raise ValueError('native encounter application has no actions')
    return {'source_group': number, 'offset': group['runtime_offset'], 'size': group['size'],
            'action_offset': group['actions'][0]['runtime_offset'], 'flags': group['flags'],
            'conditions': [{'offset': row['runtime_offset'], 'size': row['size']}
                           for row in group['conditions']]}


def constructor_manifest(frame, profiles, rematch=()):
    """Creation contracts for private applications, separate from saved profiles.

    JavaScript listeners cannot re-enter while the native iterator is invoked
    from a JavaScript frame callback. The isolated domain's table difference is
    therefore checked against these exact source actions, without needing that
    listener. A same-template creation in two groups is refused as ambiguous.
    """
    groups=frame['events']['groups']; result={}
    applications=[application for profile in profiles for application in profile['native_plan']['applications']]
    applications.extend(rematch)
    for application in applications:
        origins={}
        for spec in application['groups']:
            source=groups[spec['source_group']]
            if source['runtime_offset']!=spec['offset']:
                raise ValueError('encounter constructor source boundary differs')
            created=[]
            for action in source['actions']:
                for parameter in action['parameters']:
                    row=parameter.get('created_object')
                    if row:
                        key=(row['oi'],row['hfii'])
                        old=origins.setdefault(key,spec['source_group'])
                        if old!=spec['source_group']:
                            raise ValueError('encounter constructor template has ambiguous source groups')
                        position=parameter.get('position')
                        if not position or type(position.get('parent_oi'))is not int:
                            raise ValueError('encounter constructor creation parent is missing')
                        created.append({'oi':row['oi'],'hfii':row['hfii'],
                                        'parent_oi':position['parent_oi'],
                                        'action_offset':action['runtime_offset']})
            result[spec['source_group']]={'source_group':spec['source_group'],
                                         'offset':spec['offset'],'created':created}
    return [result[key]for key in sorted(result)]


def rematch_applications(frame, profiles):
    """Audited rematch start applications, kept separate from persisted profiles.

    Blood Knight rematches on a progressed save run group 13144 (tier 1,
    1279.AV0=1) or 13147 (tier 2, 1279.AV0=2) plus their boss-bar children
    13145/13148. Replaying the first-encounter group 13107 on the client
    instead overwrites global 499=1, spawns the story banner (OI 2086), and
    mismatches tier-2 HP/phase setup.
    """
    from tools.fusion_chunks import references
    groups = frame['events']['groups']
    owned = {791, 792, 793, 812, 1814, 1815, 2086, 2189, 909, 1276}
    result = []
    for profile in profiles:
        if profile.get('encounter_id') != 'blood-knight' or profile.get('resource') != 10:
            continue
        if frame.get('index') != 10:
            raise ValueError('Blood Knight rematch applications belong to resource 10')
        for number, child, tier in ((13144, 13145, 1), (13147, 13148, 2)):
            if _created_ois(groups[number]) != [812]:
                raise ValueError('Blood Knight rematch spawn boundary changed: ' + str(number))
            if not _sets_alterable(groups[number], 1279, 0, tier):
                raise ValueError('Blood Knight rematch tier setup changed: ' + str(number))
            if not _sets_flag(groups[number], 26, 20):
                raise ValueError('Blood Knight rematch flag changed: ' + str(number))
            if BOSS_PROGRESS_GLOBAL in _global_mutations(groups[number]):
                raise ValueError('Blood Knight rematch unexpectedly mutates story progress: ' + str(number))
            if groups[child]['conditions'][0]['opcode'] != -43 or _created_ois(groups[child]) != [2189]:
                raise ValueError('Blood Knight rematch boss-bar child changed: ' + str(child))
            specs = [_group_spec(groups, number), _group_spec(groups, child)]
            actors = set()
            for spec in specs:
                group = groups[spec['source_group']]
                for event in group['conditions'] + group['actions']:
                    objects, _ = references(event)
                    actors.update(oi for oi in objects if 0 < oi < 0x8000)
            actors.difference_update(owned)
            result.append({'encounter_id': profile['encounter_id'], 'source_group': number,
                           'groups': specs, 'actor_ois': sorted(actors)})
    return result


def encounter_extra_attacks(frame, profiles):
    """Runtime-only auxiliary attack groups for adapted encounters (non-combat parents).

    Blood Knight emits several attacks parented to visual OI 791 (G13621, G13651,
    G13682, G13683) and arena-center anchor OI 2069 (G13786..G13818). Keeping
    them separate from the persisted `blood_knight_profile` preserves v1 schema
    compatibility while giving Blood Knight identical attack replication coverage.
    """
    from tools.normal_boss_profile import (
        NON_ATTACK_TRANSITION_OIS,
        _group_reposition_flags,
        _never_conditions,
    )
    groups = frame['events']['groups']
    result = []
    for profile in profiles:
        if profile.get('encounter_id') != 'blood-knight' or profile.get('resource') != 10:
            continue
        if frame.get('index') != 10:
            raise ValueError('Blood Knight extra attacks belong to resource 10')
        existing = {row['source_group'] for row in profile['native_plan']['attack_groups']}
        rows = _attack_specs(groups, 'blood-knight', {791, 2069})
        filtered = []
        for row in rows:
            if row['source_group'] in existing:
                continue
            if all(c['oi'] in NON_ATTACK_TRANSITION_OIS for c in row['created']):
                continue
            keep_x, keep_y = _group_reposition_flags(groups[row['source_group']], row['trigger']['oi'])
            if keep_x:
                row['keep_group_x'] = True
            if keep_y:
                row['keep_group_y'] = True
            row['never_conditions'] = _never_conditions(groups[row['source_group']])
            filtered.append(row)
        expected = {
            13621, 13651, 13682, 13683,
            13786, 13787, 13788, 13789, 13790, 13791, 13792, 13793,
            13796, 13797, 13798, 13799, 13800, 13801, 13802, 13803,
            13804, 13805, 13806, 13807,
            13812, 13813, 13814, 13815, 13817, 13818,
        }
        if {r['source_group'] for r in filtered} != expected:
            raise ValueError('Blood Knight auxiliary attack closure changed')
        result.extend(filtered)
    return result


def encounter_boss_sync(frame, profiles, extra_attacks=()):
    """Runtime-only Boss hitbox & projectile sync descriptors for adapted encounters."""
    from tools.normal_boss_profile import _extract_sync_projectiles
    groups = frame['events']['groups']
    result = []
    for profile in profiles:
        if profile.get('encounter_id') != 'blood-knight' or profile.get('resource') != 10:
            continue
        companion_sources = {13524, 13528}
        atks = [
            row for row in profile['native_plan']['attack_groups']
            if row['source_group'] not in companion_sources
        ] + [row for row in extra_attacks if row.get('encounter_id') == 'blood-knight']
        # OI 1205 (クロ必殺設置) derives its X offset from config OI 1279 AV[1],
        # so keep it synced alongside 748/Random-driven projectiles (OI 829).
        sync_proj = _extract_sync_projectiles(groups, atks, extra_sync_ois=(1205,))
        result.append({
            'encounter_id': 'blood-knight',
            'main_oi': 812,
            'visual_oi': 791,
            'hp_carrier_oi': 793,
            'attack_hitbox_ois': [792],
            'sync_projectile_ois': sync_proj,
        })
    return result


def _attack_specs(groups, encounter_id, parent_ois):
    """Extract whole source events, never one projectile out of a multi-create group."""
    from tools.fusion_chunks import references
    rows = []
    for number, group in enumerate(groups):
        created = []
        for action in group['actions']:
            for parameter in action['parameters']:
                made = parameter.get('created_object')
                if made and parameter.get('position', {}).get('parent_oi') in parent_ois:
                    created.append({'oi': made['oi'], 'hfii': made['hfii'],
                                    'action_offset': action['runtime_offset']})
        if not created:
            continue
        if any(global_write(action) is not None for action in group['actions']):
            raise ValueError('encounter attack replay cannot contain global writes')
        parent = next(parameter['position']['parent_oi'] for action in group['actions']
                      for parameter in action['parameters'] if parameter.get('created_object')
                      and parameter.get('position', {}).get('parent_oi') in parent_ois)
        current = {row['oi'] for row in created}
        actors = set()
        for action in group['actions']:
            objects, _ = references(action)
            actors.update(oi for oi in objects if 0 < oi < 0x8000 and oi not in current)
        spec = _group_spec(groups, number)
        rows.append({**spec, 'encounter_id': encounter_id, 'parent_oi': parent,
                     'actor_ois': sorted(actors), 'created': created, 'trigger': dict(created[0])})
    return rows


def blood_knight_profile(frame):
    """Bind Blood Knight observation and native application to exact source groups.

    13605 is the Blood Knight heal settlement, called by the boss approach
    parent only after the boss is close and its animation timer reaches 300.
    One local knockout also runs the ordinary groups 13763 and 13764: they
    lock controls, pull the boss into the rescue pose, and arm that parent.
    13590 then rewrites the boss animation for as long as the hurtbox stays
    down. Co-op holds those live groups, and 13605, until both original lives
    have stayed at 0. The hold is then released so the original approach can
    run; 13605 itself is never replayed. Gates are owned by the instances
    created while replaying 13121/13122, never by a map-wide OI deletion.
    """
    if frame.get('index') != 10:
        raise ValueError('Blood Knight profile belongs to resource 10')
    groups = frame['events']['groups']
    start = _transition(groups, 13107, 'start', {499: 1})
    created = [p['created_object']['oi'] for action in groups[13107]['actions']
               for p in action['parameters'] if p.get('created_object')]
    if created != [812, 2086]:
        raise ValueError('Blood Knight spawn boundary changed')
    camera=[c for c in groups[13107]['conditions']if c['oi']==716 and c['opcode']==-16]
    if len(camera)!=1 or literal(camera[0]['parameters'][0])!=384 or camera[0]['parameters'][0]['expression']['comparison']!=3:
        raise ValueError('Blood Knight camera/room guard changed')
    if groups[13108]['conditions'][0]['opcode'] != -43:
        raise ValueError('Blood Knight boss-bar child scope changed')
    for number, oi in ((13121, 909), (13122, 1276)):
        made = [p['created_object']['oi'] for action in groups[number]['actions']
                for p in action['parameters'] if p.get('created_object')]
        if made != [oi, oi]:
            raise ValueError('Blood Knight gate constructor changed: ' + str(number))
    if not any(condition['oi'] == 812 and condition['opcode'] == -42
               and condition['parameters'][0].get('index') == 7
               and condition['parameters'][1]['expression']['comparison'] == 2
               for condition in groups[13123]['conditions']):
        raise ValueError('Blood Knight boss-death guard changed')
    rescue = groups[13605]
    if rescue['conditions'][0]['opcode'] != -43 or not all(
            any(condition['oi'] == oi and condition['opcode'] == -27 for condition in rescue['conditions'])
            for oi in (791, 792, 793)):
        raise ValueError('Blood Knight player-rescue child scope changed')
    rescue_hold = (13590, 13763, 13764)
    for number in rescue_hold:
        group = groups[number]
        if group['flags'] & 0x8000 or not _player_downed(group):
            raise ValueError('Blood Knight rescue hold is not a live player-down group: ' + str(number))
    if not _sets_alterable(groups[13763], 812, 19, -50) or not _sets_flag(groups[13763], 20, 5):
        raise ValueError('Blood Knight rescue start no longer locks controls')
    if global_write(next(action for action in groups[13764]['actions'] if global_write(action)))['index'] != 47 or not _sets_flag(groups[13764], 812, 7):
        raise ValueError('Blood Knight rescue commit no longer arms the approach')
    if not any(action['oi'] == 812 and action['opcode'] == 17 for action in groups[13590]['actions']):
        raise ValueError('Blood Knight downed animation reaction changed')
    transitions = [start,
                   _transition(groups, 13123, 'boss_defeated', {499: 2}),
                   _transition(groups, 13605, 'players_defeated', {499: 2}),
                   _transition(groups, 13138, 'dialogue_completed', {499: 4, 500: 1})]
    applications = [
        {'source_group': 13107, 'groups': [_group_spec(groups, 13107), _group_spec(groups, 13108)]},
        {'source_group': 13123, 'groups': [_group_spec(groups, 13123)]},
        {'source_group': 13605, 'groups': [_group_spec(groups, 13605)]},
        {'source_group': 13138, 'groups': [_group_spec(groups, 13138)]},
        {'source_group': 13121, 'groups': [_group_spec(groups, 13121)]},
        {'source_group': 13122, 'groups': [_group_spec(groups, 13122)]},
    ]
    from tools.fusion_chunks import references
    owned = {791, 792, 793, 812, 1814, 1815, 2086, 2189, 909, 1276}
    for application in applications:
        actors = set()
        for spec in application['groups']:
            group = groups[spec['source_group']]
            for event in group['conditions'] + group['actions']:
                objects, _ = references(event)
                actors.update(oi for oi in objects if 0 < oi < 0x8000)
        # Static same-OI markers must never be selected as the dynamic Boss.
        # Other encounter-owned actors are resolved from this application's
        # previously registered creation identities by the native adapter.
        if application['source_group'] in (13107, 13121, 13122):
            actors.difference_update(owned)
        application['actor_ois'] = sorted(actors)
    attacks = _attack_specs(groups, 'blood-knight', {812})
    expected_attacks = {13524, 13528, 13546, 13547, 13652, 13653,
                        13654, 13655, 13710, 13711, 13729, 13730}
    if {row['source_group'] for row in attacks} != expected_attacks:
        raise ValueError('Blood Knight attack/creation closure changed')
    return {'schema': SCHEMA, 'encounter_id': 'blood-knight', 'resource': 10,
            'transitions': transitions,
            'owned_ois': [812, 1814, 1815, 2086, 2189],
            'gate_ois': [909, 1276], 'native_adapted': True,
            'native_plan': {
                'entry': {'body_oi': 748, 'min_x_exclusive': 2176, 'max_x_exclusive': 2560},
                'start_gate_groups': [13121, 13122], 'applications': applications,
                # 13118 recreates the Boss once progress is already 1 and the
                # player is still past the left door. A save made inside the
                # room must not run it the moment co-op attaches.
                'resume_groups': [_group_spec(groups, 13118)],
                # Live single-knockout reactions, plus the 13605 settlement, stay
                # sealed until both players are down. Releasing the seal lets the
                # original approach run. Nothing replays 13605.
                'rescue_hold_groups': [_group_spec(groups, number) for number in rescue_hold],
                # Only the source-created Boss body enters shared combat. Visuals,
                # bars and gates retain their own ownership/lifecycle paths.
                # Lethal HP is settled by source group 13123, not by the generic
                # resource-9 corpse/reward configuration.
                'combat_ois': [812], 'lethal_ois': [812], 'attack_groups': attacks}}


def _player_downed(group):
    """True when a condition requires the player hurtbox OI 8 flag 2 to be on."""
    return any(condition['type'] == 2 and condition['oi'] == 8 and condition['opcode'] == -25
               and condition['parameters'] and literal(condition['parameters'][0]) == 2
               for condition in group['conditions'])


def _sets_alterable(group, oi, index, value):
    return any(action['type'] == 2 and action['oi'] == oi and action['opcode'] == 31
               and action['parameters'] and action['parameters'][0].get('index') == index
               and len(action['parameters']) > 1 and literal(action['parameters'][1]) == value
               for action in group['actions'])


def _sets_flag(group, oi, flag):
    return any(action['type'] == 2 and action['oi'] == oi and action['opcode'] == 35
               and action['parameters'] and literal(action['parameters'][0]) == flag
               for action in group['actions'])


def _transition_kind(group, boss_oi, value):
    """Classify a progress write from the value the map writes and its guards.

    One progress global drives each encounter: 1 opens the fight, 2 closes it and
    4 finishes the aftermath. Value 2 is written by two different groups, one
    per losing side, so the guards decide which outcome a group represents.
    """
    if value == 1:
        return 'start'
    if value == 4:
        return 'dialogue_completed'
    if value != 2:
        return None
    guard = any(condition['oi'] == boss_oi and condition['opcode'] == -42 and condition['parameters']
                and condition['parameters'][0].get('index') == 7
                and len(condition['parameters']) > 1
                and condition['parameters'][1].get('expression', {}).get('comparison') == 2
                for condition in group['conditions'])
    if guard:
        return 'boss_defeated'
    rescue = all(any(condition['oi'] == oi and condition['opcode'] == -27 for condition in group['conditions'])
                 for oi in BOSS_GUARD_OIS)
    return 'players_defeated' if rescue else None



def _validate_native_plan(plan, transitions):
    if not isinstance(plan, dict):
        raise ValueError('invalid native encounter plan')
    # Saves written before resume groups existed still have to load.
    plan = dict(plan)
    plan.setdefault('resume_groups', [])
    plan.setdefault('rescue_hold_groups', [])
    if set(plan) != {'entry', 'start_gate_groups', 'applications', 'combat_ois', 'lethal_ois', 'attack_groups', 'resume_groups', 'rescue_hold_groups'}:
        raise ValueError('invalid native encounter plan')
    entry = plan['entry']
    if not isinstance(entry, dict) or set(entry) != {'body_oi', 'min_x_exclusive', 'max_x_exclusive'} or any(
            type(entry[key]) is not int for key in entry) or not (
            0 <= entry['body_oi'] < 0x8000 and entry['min_x_exclusive'] < entry['max_x_exclusive']):
        raise ValueError('invalid native encounter entry trigger')
    combat = plan['combat_ois']; lethal = plan['lethal_ois']
    if not isinstance(combat, list) or not combat or len(set(combat)) != len(combat) or any(
            type(oi) is not int or not 0 < oi <= 32767 for oi in combat):
        raise ValueError('invalid native encounter combat object set')
    if not isinstance(lethal, list) or len(set(lethal)) != len(lethal) or any(
            type(oi) is not int or oi not in combat for oi in lethal):
        raise ValueError('native encounter lethal objects must be a combat subset')
    groups = {row['source_group'] for row in transitions}
    gates = plan['start_gate_groups']
    if not isinstance(gates, list) or len(set(gates)) != len(gates) or any(
            type(number) is not int or number < 0 or number in groups for number in gates):
        raise ValueError('invalid native encounter gate groups')
    applications = plan['applications']
    if not isinstance(applications, list) or {row.get('source_group') for row in applications if isinstance(row, dict)} != groups | set(gates):
        raise ValueError('native encounter application coverage differs')
    for application in applications:
        if set(application) != {'source_group', 'groups', 'actor_ois'} or not isinstance(application['actor_ois'], list) or any(
                type(oi) is not int or not 0 < oi < 0x8000 for oi in application['actor_ois']) or len(set(application['actor_ois'])) != len(application['actor_ois']):
            raise ValueError('invalid native encounter actor binding set')
        specs = application['groups']
        if not isinstance(specs, list) or not specs or specs[0]['source_group'] != application['source_group']:
            raise ValueError('invalid native encounter application root')
        members = set()
        for spec in specs:
            fields = {'source_group', 'offset', 'size', 'action_offset', 'flags', 'conditions'}
            if not isinstance(spec, dict) or set(spec) != fields or spec['source_group'] in members:
                raise ValueError('invalid/duplicate native encounter group specification')
            members.add(spec['source_group'])
            if any(type(spec[key]) is not int or spec[key] < 0 for key in ('source_group', 'offset', 'size', 'action_offset', 'flags')):
                raise ValueError('invalid native encounter group boundary')
            expected = spec['offset'] + 16
            for condition in spec['conditions']:
                if not isinstance(condition, dict) or set(condition) != {'offset', 'size'} or any(
                        type(condition[key]) is not int or condition[key] < 16 for key in ('offset', 'size')) or condition['offset'] != expected:
                    raise ValueError('invalid native encounter condition boundary')
                expected += condition['size']
            if expected != spec['action_offset'] or spec['action_offset'] >= spec['offset'] + spec['size']:
                raise ValueError('native encounter action boundary differs')
    attacks = plan['attack_groups']
    if not isinstance(attacks, list) or len(attacks) > 128:
        raise ValueError('invalid native encounter attack group list')
    attack_sources = set()
    for spec in attacks:
        fields = {'source_group', 'offset', 'size', 'action_offset', 'flags', 'conditions',
                  'encounter_id', 'parent_oi', 'actor_ois', 'created', 'trigger'}
        if not isinstance(spec, dict) or set(spec) != fields or spec['source_group'] in attack_sources | groups | set(gates):
            raise ValueError('invalid/duplicate native encounter attack group')
        attack_sources.add(spec['source_group'])
        if spec['parent_oi'] not in combat or not isinstance(spec['actor_ois'], list) or any(
                type(oi) is not int or not 0 < oi < 0x8000 for oi in spec['actor_ois']):
            raise ValueError('invalid native encounter attack actors')
        created = spec['created']
        if not isinstance(created, list) or not 1 <= len(created) <= 128 or spec['trigger'] != created[0]:
            raise ValueError('native encounter attack creation list/trigger differs')
        for row in created:
            if not isinstance(row, dict) or set(row) != {'oi', 'hfii', 'action_offset'} or any(
                    type(row[key]) is not int or row[key] < 0 for key in row) or not (
                    spec['action_offset'] <= row['action_offset'] < spec['offset'] + spec['size']):
                raise ValueError('invalid native encounter attack creation')
        expected = spec['offset'] + 16
        for condition in spec['conditions']:
            if not isinstance(condition, dict) or set(condition) != {'offset', 'size'} or condition['offset'] != expected:
                raise ValueError('invalid native encounter attack condition boundary')
            expected += condition['size']
        if expected != spec['action_offset']:
            raise ValueError('native encounter attack action boundary differs')
    holds = plan['rescue_hold_groups']
    if not isinstance(holds, list) or len(holds) > 32:
        raise ValueError('invalid native encounter rescue hold list')
    held = set()
    for spec in holds:
        fields = {'source_group', 'offset', 'size', 'action_offset', 'flags', 'conditions'}
        if not isinstance(spec, dict) or set(spec) != fields or spec['source_group'] in held:
            raise ValueError('invalid/duplicate native encounter rescue hold')
        if spec['source_group'] in groups or spec['source_group'] in set(gates) or spec['source_group'] in attack_sources:
            raise ValueError('rescue hold group collides with encounter flow')
        held.add(spec['source_group'])
        if any(type(spec[key]) is not int or spec[key] < 0 for key in ('source_group', 'offset', 'size', 'action_offset', 'flags')):
            raise ValueError('invalid native encounter rescue hold boundary')
        expected = spec['offset'] + 16
        for condition in spec['conditions']:
            if not isinstance(condition, dict) or set(condition) != {'offset', 'size'} or condition['offset'] != expected:
                raise ValueError('invalid native encounter rescue hold condition')
            expected += condition['size']
        if expected != spec['action_offset'] or spec['action_offset'] >= spec['offset'] + spec['size']:
            raise ValueError('native encounter rescue hold action boundary differs')
    return plan


def validate_profile(profile):
    required = {'schema', 'encounter_id', 'resource', 'transitions', 'owned_ois',
                'gate_ois', 'native_adapted'}
    if not isinstance(profile, dict) or not required.issubset(profile) or set(profile) - required - {'native_plan'}:
        raise ValueError('invalid encounter profile fields')
    if profile['schema'] != SCHEMA or not isinstance(profile['encounter_id'], str) or not profile['encounter_id']:
        raise ValueError('invalid encounter profile identity')
    if type(profile['resource']) is not int or not 0 <= profile['resource'] <= 4095:
        raise ValueError('invalid encounter resource')
    if type(profile['native_adapted']) is not bool:
        raise ValueError('invalid native encounter capability')
    if profile['native_adapted'] != ('native_plan' in profile):
        raise ValueError('native encounter capability and application plan differ')
    for name in ('owned_ois', 'gate_ois'):
        rows = profile[name]
        if not isinstance(rows, list) or len(set(rows)) != len(rows) or any(
                type(oi) is not int or not 0 <= oi <= 32767 for oi in rows):
            raise ValueError('invalid encounter object ownership')
    transitions = profile['transitions']
    if not isinstance(transitions, list) or not transitions:
        raise ValueError('encounter transitions required')
    kinds = set()
    groups = set()
    for row in transitions:
        fields = {'kind', 'source_group', 'runtime_offset', 'writes'}
        if not isinstance(row, dict) or not fields.issubset(row) or set(row) - fields - {'from_phase', 'to_phase'}:
            raise ValueError('invalid encounter transition')
        if row['kind'] not in DEFAULT_PHASES:
            raise ValueError('unsupported encounter transition')
        source, target = transition_phases(row)
        if any(not isinstance(phase, str) or not phase or len(phase) > 64 for phase in (source, target)) or source == target:
            raise ValueError('invalid encounter transition phase flow')
        if row['kind'] in kinds or type(row['source_group']) is not int or row['source_group'] < 0:
            raise ValueError('duplicate/invalid encounter transition')
        if row['source_group'] in groups or type(row['runtime_offset']) is not int or row['runtime_offset'] < 0:
            raise ValueError('ambiguous encounter source group')
        kinds.add(row['kind']); groups.add(row['source_group'])
        if not isinstance(row['writes'], list) or not row['writes']:
            raise ValueError('encounter transition has no state evidence')
        for write in row['writes']:
            if not isinstance(write, dict) or set(write) != {'index', 'value', 'action_offset'} or any(
                    type(write[key]) is not int or write[key] < 0 for key in ('index', 'value', 'action_offset')):
                raise ValueError('invalid encounter state write')
        offsets = [write['action_offset'] for write in row['writes']]
        if len(set(offsets)) != len(offsets) or max(offsets) <= row['runtime_offset']:
            raise ValueError('encounter write action is outside its source group')
    if 'start' not in kinds or bool('dialogue_completed' in kinds) and not kinds.intersection(
            {'boss_defeated', 'players_defeated'}):
        raise ValueError('encounter start/outcome/dialogue dependency is incomplete')
    if profile['native_adapted']:
        _validate_native_plan(profile['native_plan'], transitions)
        if not set(profile['native_plan']['combat_ois']).issubset(profile['owned_ois']):
            raise ValueError('native encounter combat objects must be encounter-owned')
    return profile
