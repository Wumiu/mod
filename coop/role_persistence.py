"""Live original-role checkpointing, host map ownership and reward receipts.

Only fields present in the native role packet are projected into a profile.
Legacy bundles can still contain unobserved skills, inventory and maximum HP;
those placeholders are never restored into either original character.
"""
from copy import deepcopy
import hashlib
import json

from .profile_bundle import ProfileBundle
from .role_world import HostWorldRuntime, map_id
from .world_store import WorldStore
from .character_fields import SKILL_GLOBALS, SKILL_FIELD_COUNTS


OBSERVED = ('attributes', 'level', 'hp', 'mp', 'max_mp', 'equipment', 'pose')


def observed_profile(state, previous=None):
    if not isinstance(state, dict) or not isinstance(state.get('character'), dict):
        raise ValueError('native character observation required')
    character = state['character']
    resource = state.get('resource')
    pose = state.get('pose')
    if type(resource) is not int or not isinstance(pose, dict):
        raise ValueError('native character pose/resource required')
    old = deepcopy(previous) if previous is not None else {
        'max_hp': None, 'skills': [], 'skill_rewards': None, 'currency': None,
        'inventory': {}, 'item_state': None, 'flags': {}}
    for name in ('skill_rewards', 'currency', 'item_state'):
        old.setdefault(name, None)
    observed = list(OBSERVED)
    if 'max_hp' in character:
        old['max_hp'] = character['max_hp']
        observed.append('max_hp')
    if all(name in character for name in ('currency', 'skill_rewards', 'inventory', 'item_state')):
        if len(character['skill_rewards']) not in SKILL_FIELD_COUNTS or len(character['inventory']) != 150 or len(character['item_state']) != 50:
            raise ValueError('native persistent character field count differs')
        old['currency'] = character['currency']
        rewards = list(character['skill_rewards'])
        # A legacy packet may observe just the old prefix. Preserve previously
        # recorded later skills rather than silently shortening the profile.
        previous_rewards = old.get('skill_rewards') or []
        old['skill_rewards'] = rewards + previous_rewards[len(rewards):]
        old['inventory'] = {str(1399 + index): value for index, value in enumerate(character['inventory'])}
        old['item_state'] = list(character['item_state'])
        observed += ['currency', 'skill_rewards', 'inventory', 'item_state']
    elif any(name in character for name in ('currency', 'skill_rewards', 'inventory', 'item_state')):
        raise ValueError('partial native persistent character observation')
    old.update({'attributes': list(character['attributes']), 'level': character['level'],
                'hp': character['hp'], 'mp': character['mp'], 'max_mp': character['max_mp'],
                'equipment': list(character['equipment']),
                'pose': {'map_id': map_id(resource), 'x': pose['x'], 'y': pose['y']},
                'observed_fields': observed})
    return old


class RolePersistence:
    def __init__(self, root, world_id, slot, original_save, original_save_slot, build, session_id):
        self.bundle = ProfileBundle(root, world_id, slot)
        self.original_save = original_save
        self.original_save_slot = original_save_slot
        self.session_id = session_id
        self.store = WorldStore(root / '_mod_state' / 'coop' / ('world-%s.sqlite3' % slot),
                                world_id, build)
        try:
            self.data = self.bundle.load() if self.bundle.exists() else None
            if self.data is not None and not self.bundle.assert_original_untouched(original_save):
                raise ValueError('original save changed; refusing to attach a stale co-op bundle')
        except BaseException:
            self.store.close()
            raise

    def close(self):
        self.store.close()

    def restore_world(self, static_identities):
        if self.data is None:
            return None
        checkpoint = deepcopy(self.data['world']['runtime'])
        for resource, ids in static_identities.items():
            checkpoint['static_identities'].setdefault(str(resource), [])
            checkpoint['static_identities'][str(resource)] = sorted(
                set(checkpoint['static_identities'][str(resource)]) | set(ids))
        return HostWorldRuntime.restore(checkpoint)

    @staticmethod
    def _restore_canonical(value):
        return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False)

    def restoration_plan(self, player, expected_revision=None, apply_pose=True):
        """Build a sidecar-only restore transaction; no original value is written here.

        Every operation names a known native destination. Unknown legacy fields and
        None placeholders are refused rather than converted to zero. The native
        adapter must still execute equipment/stat/skill reconstruction and readback
        at an idle game-thread barrier before complete_restoration can open play.

        A continued original save already placed the character. ``apply_pose``
        stays false on that path so the sidecar does not drag them to an older
        co-op sample. The sample remains in the bundle for the next checkpoint.
        """
        if player not in ('p1', 'p2'):
            raise ValueError('invalid restoration player')
        data = self.bundle.load()
        if expected_revision is not None and data['revision'] != expected_revision:
            raise ValueError('restoration plan belongs to a stale bundle revision')
        profile = data['players'][player]
        observed = set(profile.get('observed_fields') or [])
        unsupported = observed.intersection({'skills', 'flags'})
        if unsupported:
            raise ValueError('observed character fields lack a native restore mapping: ' + ','.join(sorted(unsupported)))
        operations = []

        def add(field, kind, value, index=None):
            if field not in observed:
                return
            if value is None:
                raise ValueError('unobserved character value cannot enter restoration: ' + field)
            row = {'key': field if index is None else '%s:%d' % (field, index), 'field': field,
                   'kind': kind, 'value': deepcopy(value)}
            if index is not None:
                row['index'] = index
            operations.append(row)

        for index, value in enumerate(profile['attributes']):
            add('attributes', 'global', value, 63 + index)
        add('level', 'global', profile['level'], 62)
        add('hp', 'vitals', profile['hp'])
        add('max_hp', 'vitals', profile['max_hp'])
        add('mp', 'global', profile['mp'], 3)
        add('max_mp', 'global', profile['max_mp'], 4)
        equipment_indices = list(range(24, 33)) + list(range(98, 103))
        for index, value in zip(equipment_indices, profile['equipment']):
            add('equipment', 'global', value, index)
        add('currency', 'global', profile['currency'], 61)
        for index, value in zip(SKILL_GLOBALS, profile['skill_rewards'] or []):
            add('skill_rewards', 'global', value, index)
        for key, value in sorted(profile['inventory'].items(), key=lambda row: int(row[0])):
            add('inventory', 'global', value, int(key))
        # item_state is the snapshot bank already covered by inventory keys 1499..1548.
        if apply_pose:
            add('pose', 'native_pose', profile['pose'])
        character_revision = data['world'].get('character_revisions', {}).get(player, data['revision'])
        restore_id = 'restore:%s:%s:%s:%d:%d' % (
            data['world_id'], data['slot'], player, data['generation'], character_revision)
        rebuild = sorted(observed.intersection({'attributes', 'equipment', 'skill_rewards', 'max_hp'}))
        plan = {'schema': 'bloodroot.native_role_restore.v1', 'restore_id': restore_id,
                'world_id': data['world_id'], 'slot': data['slot'], 'player': player,
                'bundle_generation': data['generation'], 'bundle_revision': data['revision'],
                'character_revision': character_revision,
                'world_revision': data['world']['revision'], 'operations': operations,
                'required_rebuild': rebuild,
                'barriers': ['identity_validated', 'idle_native_apply', 'original_rebuild',
                             'readback_verified', 'open_gameplay']}
        plan['sha256'] = hashlib.sha256(self._restore_canonical(plan).encode('utf-8')).hexdigest()
        return plan

    def _current_restoration(self, plan):
        if not isinstance(plan, dict) or plan.get('player') not in ('p1', 'p2'):
            raise ValueError('invalid native restoration plan')
        operations = plan.get('operations')
        if not isinstance(operations, list):
            raise ValueError('invalid native restoration plan')
        apply_pose = any(isinstance(row, dict) and row.get('kind') == 'native_pose' for row in operations)
        current = self.restoration_plan(plan['player'], apply_pose=apply_pose)
        if plan != current:
            raise ValueError('native restoration plan is stale or differs from the sidecar')
        return current

    def begin_restoration(self, plan):
        plan = self._current_restoration(plan)
        payload = {'sha256': plan['sha256'], 'world_revision': plan['world_revision']}
        fresh = self.store.record_role_receipt(plan['restore_id'], plan['player'], 'native_restore', 'committed', payload)
        return {'restore_id': plan['restore_id'], 'state': 'committed', 'fresh': fresh,
                'gameplay_open': False}

    def complete_restoration(self, plan, readback, rebuild_evidence):
        plan = self._current_restoration(plan)
        if not isinstance(rebuild_evidence, dict) or set(rebuild_evidence) != {
                'restore_id', 'native_epoch', 'completed', 'source_groups'}:
            raise ValueError('invalid native restoration rebuild evidence')
        if rebuild_evidence['restore_id'] != plan['restore_id'] or type(rebuild_evidence['native_epoch']) is not int \
                or rebuild_evidence['native_epoch'] < 1 \
                or sorted(rebuild_evidence['completed']) != plan['required_rebuild']:
            raise ValueError('native restoration rebuild does not match the plan')
        groups = rebuild_evidence['source_groups']
        if not isinstance(groups, list) or not groups or len(groups) > 512 or any(
                type(group) is not int or group < 0 for group in groups) \
                or groups != sorted(set(groups)):
            raise ValueError('native restoration source evidence is missing')
        if not isinstance(readback, dict) or set(readback) != {row['key'] for row in plan['operations']}:
            raise ValueError('native restoration readback fields differ')
        for row in plan['operations']:
            if self._restore_canonical(readback[row['key']]) != self._restore_canonical(row['value']):
                raise ValueError('native restoration readback differs: ' + row['key'])
        payload = {'sha256': plan['sha256'], 'world_revision': plan['world_revision']}
        self.store.record_role_receipt(plan['restore_id'], plan['player'], 'native_restore', 'committed', payload)
        fresh = self.store.record_role_receipt(plan['restore_id'], plan['player'], 'native_restore', 'applied', payload)
        return {'restore_id': plan['restore_id'], 'state': 'applied', 'fresh': fresh,
                'gameplay_open': True}

    @staticmethod
    def reward_id(world, resource, target):
        return 'absorption:%s:%d:%d:%s' % (
            world.world_id, resource, world.ledger(resource).population_epoch, target)

    def record_absorption(self, role, event, world, resource, state):
        if role not in ('host', 'client') or state not in ('committed', 'applied'):
            raise ValueError('invalid absorption receipt')
        if not isinstance(event, dict) or not isinstance(event.get('target'), str):
            raise ValueError('invalid absorption event')
        player = 'p1' if role == 'host' else 'p2'
        event_id = self.reward_id(world, resource, event['target'])
        payload = {'target': event['target'], 'sequence': event.get('sequence'),
                   'amount': event.get('amount'), 'resource': resource}
        fresh = self.store.record_role_receipt(event_id, player, 'absorption', state, payload)
        return {'event_id': event_id, 'player': player, 'fresh': fresh}

    def filter_peer_absorption(self, state, world):
        """Suppress an already-applied P2 reward before native peer delivery."""
        if not isinstance(state, dict) or state.get('role') != 'host':
            return state
        rows = state.get('absorption')
        if not isinstance(rows, list):
            return state
        resource = state['resource']
        retained = []
        for event in rows:
            event_id = self.reward_id(world, resource, event['target'])
            receipt = self.store.role_receipt(event_id, 'p2', 'absorption')
            if receipt is None or receipt['state'] != 'applied':
                retained.append(event)
        if len(retained) == len(rows):
            return state
        return {**state, 'absorption': retained or None}

    def checkpoint(self, world, states):
        if not isinstance(states, dict) or 'host' not in states or set(states) - {'host', 'client'}:
            raise ValueError('a live host character state is required')
        if self.data is None and 'client' not in states:
            raise ValueError('the initial checkpoint requires both native character states')
        if self.data is not None and not self.bundle.assert_original_untouched(self.original_save):
            # The original game writes save.sav at statue rests during play; an
            # in-session change re-anchors the binding. The players committed
            # below are live-observed, so binding and profiles stay in step.
            self.bundle.rebind_save(self.original_save)
        previous = self.data['players'] if self.data is not None else {}
        players = {'p1': observed_profile(states['host'], previous.get('p1'))}
        if 'client' in states:
            players['p2'] = observed_profile(states['client'], previous.get('p2'))
        else:
            players['p2'] = deepcopy(previous['p2'])
        target_revision = 0 if self.data is None else self.data['revision'] + 1
        old_revisions = (self.data['world'].get('character_revisions', {})
                         if self.data is not None else {})
        old_revision = 0 if self.data is None else self.data['revision']
        character_revisions = {
            'p1': target_revision,
            'p2': target_revision if 'client' in states else old_revisions.get('p2', old_revision)}
        host_resource = states['host']['resource']
        ownership = {str(resource): {
            'authority': 'host', 'simulation': 'live' if resource == host_resource else 'cached',
            'population_epoch': ledger.population_epoch, 'world_revision': ledger.revision}
            for resource, ledger in sorted(world.ledgers.items())}
        payload = {'revision': max((ledger.revision for ledger in world.ledgers.values()), default=0),
                   'runtime': world.checkpoint(), 'ownership': ownership,
                   'character_revisions': character_revisions}
        session = {'id': self.session_id, 'players': ['p1', 'p2']}
        if self.data is None:
            self.data = self.bundle.create(players, payload, self.original_save,
                                           self.original_save_slot, session=session)
        else:
            result = self.bundle.commit(players, payload, expected_revision=self.data['revision'],
                                        session=session, original_save=self.original_save)
            self.data = result['bundle']
        return {'revision': self.data['revision'], 'generation': self.data['generation'],
                'ownership': ownership, 'character_revisions': character_revisions,
                'p2_reused': 'client' not in states, 'save_untouched': True}
