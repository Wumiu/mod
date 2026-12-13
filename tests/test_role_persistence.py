import json
from pathlib import Path
import tempfile
import unittest

from coop.profile_bundle import ProfileBundle, validate_player
from coop.role_persistence import RolePersistence, observed_profile
from coop.role_world import HostWorldRuntime
from coop.world_store import WorldStore
from coop.character_fields import SKILL_GLOBALS, LEGACY_SKILL_GLOBALS


STATIC = 'sha256:test/frame:9/instance:10'


def state(role='host', resource=9, hp=311, equipment=None):
    return {'role': role, 'resource': resource, 'pose': {'x': 10, 'y': 20},
            'character': {'attributes': [2, 1, 1, 1, 1, 1], 'level': 2, 'hp': hp,
                          'mp': 100, 'max_mp': 120,
                          'equipment': equipment or list(range(14))},
            'absorption': [{'target': STATIC, 'sequence': 1, 'amount': 20}]}


def populated():
    world = HostWorldRuntime('world', {9: {STATIC}})
    world.presence('host', 9, 1)
    world.observe(9, [{'id': STATIC, 'hp': 67.5, 'x': 10, 'y': 20, 'phase': 0}])
    return world


class RolePersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.save = self.root / 'original.sav'
        self.save.write_bytes(b'original-save')

    def tearDown(self):
        self.temp.cleanup()

    def persistence(self, session='session-1'):
        return RolePersistence(self.root, 'world', '1', self.save, '2', 'build', session)

    def test_partial_profile_never_invents_unobserved_character_data(self):
        profile = observed_profile(state())
        validate_player('p1', profile)
        self.assertIsNone(profile['max_hp'])
        self.assertNotIn('skills', profile['observed_fields'])
        self.assertNotIn('inventory', profile['observed_fields'])
        with self.assertRaises(ValueError):
            validate_player('p1', {**profile, 'observed_fields': ['max_hp']})

    def test_native_max_hp_is_an_observed_round_trip_field(self):
        current = state()
        current['character']['max_hp'] = 323
        profile = observed_profile(current)
        validate_player('p1', profile)
        self.assertEqual(profile['max_hp'], 323)
        self.assertIn('max_hp', profile['observed_fields'])

    def test_native_persistent_fields_round_trip_without_losing_zero_slots(self):
        current = state()
        current['character'].update({'currency': 456, 'skill_rewards': [20, 0, 40, 0, 60, 0, 80],
            'inventory': [(index * 7) % 100 for index in range(150)],
            'item_state': [(index * 11) % 1000 for index in range(50)]})
        profile = observed_profile(current)
        validate_player('p1', profile)
        self.assertEqual(profile['currency'], 456)
        self.assertEqual(profile['skill_rewards'], [20, 0, 40, 0, 60, 0, 80])
        self.assertEqual(len(profile['inventory']), 150)
        self.assertEqual(profile['inventory']['1399'], 0)
        self.assertEqual(profile['inventory']['1548'], (149 * 7) % 100)
        self.assertEqual(profile['item_state'][49], (49 * 11) % 1000)
        for name in ('currency', 'skill_rewards', 'inventory', 'item_state'):
            self.assertIn(name, profile['observed_fields'])
        partial = dict(current['character']); partial.pop('item_state')
        with self.assertRaises(ValueError):
            observed_profile({**current, 'character': partial})

    def test_restart_restores_world_and_keeps_equipment_separate(self):
        first = self.persistence()
        world = populated()
        receipt = first.checkpoint(world, {'host': state(equipment=[1] * 14),
                                           'client': state('client', hp=250, equipment=[2] * 14)})
        self.assertEqual(receipt['ownership']['9']['authority'], 'host')
        first.close()
        second = self.persistence('session-2')
        restored = second.restore_world({9: {STATIC}})
        self.assertEqual(restored.snapshot_entities(9)[0]['hp'], 67.5)
        data = second.bundle.load()
        self.assertEqual(data['players']['p1']['equipment'], [1] * 14)
        self.assertEqual(data['players']['p2']['equipment'], [2] * 14)
        self.assertIsNone(data['players']['p2']['max_hp'])
        second.close()

    def test_late_game_skills_survive_restart_and_legacy_partial_observation(self):
        current=state('client')
        current['character'].update({'currency':0,'skill_rewards':list(range(14)),
            'inventory':[0]*150,'item_state':[0]*50})
        profile=observed_profile(current);validate_player('p2',profile)
        legacy={**current,'character':{**current['character'],'skill_rewards':[20]*7}}
        merged=observed_profile(legacy,profile)
        self.assertEqual(merged['skill_rewards'],[20]*7+list(range(7,14)))
        persistence=self.persistence()
        persistence.checkpoint(populated(),{'host':state(),'client':current});persistence.close()
        reopened=self.persistence('session-2')
        operations=reopened.restoration_plan('p2')['operations']
        rewards={r['index']:r['value']for r in operations if r['field']=='skill_rewards'}
        self.assertEqual(rewards,dict(zip(SKILL_GLOBALS,range(14))))
        self.assertEqual(SKILL_GLOBALS[:7],LEGACY_SKILL_GLOBALS)
        reopened.close()

    def test_legacy_skill_profile_does_not_invent_late_game_restore_operations(self):
        current=state('client')
        current['character'].update({'currency':0,'skill_rewards':[0]*7,
            'inventory':[0]*150,'item_state':[0]*50})
        persistence=self.persistence()
        persistence.checkpoint(populated(),{'host':state(),'client':current})
        indices={r['index']for r in persistence.restoration_plan('p2')['operations'] if r['field']=='skill_rewards'}
        self.assertEqual(indices,set(LEGACY_SKILL_GLOBALS));persistence.close()

    def test_free_attribute_builds_round_trip_independently(self):
        host = state()
        client = state('client', hp=250)
        host['character'].update({'attributes': [9, 2, 3, 4, 5, 6], 'level': 10})
        client['character'].update({'attributes': [1, 12, 2, 8, 3, 7], 'level': 17})
        original_bytes = self.save.read_bytes()
        first = self.persistence()
        first.checkpoint(populated(), {'host': host, 'client': client})
        first.close()
        second = self.persistence('session-2')
        plans = {player: second.restoration_plan(player) for player in ('p1', 'p2')}
        attributes = {player: [row['value'] for row in plan['operations']
                               if row['field'] == 'attributes']
                      for player, plan in plans.items()}
        self.assertEqual(attributes['p1'], [9, 2, 3, 4, 5, 6])
        self.assertEqual(attributes['p2'], [1, 12, 2, 8, 3, 7])
        self.assertEqual(second.data['players']['p1']['level'], 10)
        self.assertEqual(second.data['players']['p2']['level'], 17)
        client['character']['attributes'] = [1, 13, 2, 8, 3, 7]
        second.checkpoint(populated(), {'host': host, 'client': client})
        self.assertEqual(second.data['players']['p1']['attributes'], [9, 2, 3, 4, 5, 6])
        self.assertEqual(second.data['players']['p2']['attributes'], [1, 13, 2, 8, 3, 7])
        self.assertEqual(self.save.read_bytes(), original_bytes)
        second.close()

    def test_offline_p2_uses_last_committed_profile_and_revision(self):
        persistence = self.persistence()
        with self.assertRaisesRegex(ValueError, 'initial checkpoint'):
            persistence.checkpoint(populated(), {'host': state()})
        first = persistence.checkpoint(populated(), {
            'host': state(equipment=[1] * 14),
            'client': state('client', hp=250, equipment=[2] * 14)})
        self.assertEqual(first['character_revisions'], {'p1': 0, 'p2': 0})
        second = persistence.checkpoint(populated(), {'host': state(equipment=[3] * 14)})
        self.assertTrue(second['p2_reused'])
        self.assertEqual(second['character_revisions'], {'p1': 1, 'p2': 0})
        self.assertEqual(persistence.data['players']['p2']['equipment'], [2] * 14)
        self.assertEqual(persistence.data['players']['p2']['hp'], 250)
        third = persistence.checkpoint(populated(), {
            'host': state(), 'client': state('client', equipment=[4] * 14)})
        self.assertFalse(third['p2_reused'])
        self.assertEqual(third['character_revisions'], {'p1': 2, 'p2': 2})
        self.assertEqual(persistence.data['players']['p2']['equipment'], [4] * 14)
        persistence.close()

    def test_original_save_change_during_a_session_reanchors_and_keeps_committing(self):
        # The original game writes save.sav at statue rests, which are supported
        # trial gameplay; an in-session change re-anchors the binding instead of
        # aborting the co-op run. Unexplained attach-time changes stay refused.
        persistence = self.persistence()
        persistence.checkpoint(populated(), {'host': state(), 'client': state('client')})
        self.save.write_bytes(b'changed-by-a-statue-rest-save')
        result = persistence.checkpoint(populated(), {'host': state(hp=300), 'client': state('client')})
        self.assertTrue(result['save_untouched'])
        persistence.close()
        reattached = self.persistence('session-2')
        self.assertIsNotNone(reattached.data)
        self.assertEqual(reattached.bundle.load()['save']['sha256'],
                         ProfileBundle.read_save(self.save)['sha256'])
        reattached.close()

    def test_applied_p2_reward_is_filtered_after_restart_and_cannot_change_payload(self):
        first = self.persistence(); world = populated(); event = state()['absorption'][0]
        first.record_absorption('host', event, world, 9, 'committed')
        first.record_absorption('client', event, world, 9, 'applied')
        filtered = first.filter_peer_absorption(state(), world)
        self.assertIsNone(filtered['absorption'])
        with self.assertRaises(ValueError):
            first.record_absorption('client', {**event, 'amount': 40}, world, 9, 'applied')
        first.close()
        second = self.persistence('session-2')
        self.assertIsNone(second.filter_peer_absorption(state(), world)['absorption'])
        second.close()

    def test_restore_plan_preserves_known_zeros_and_excludes_unobserved_values(self):
        current = state('client', hp=250)
        current['character'].update({'currency': 0, 'skill_rewards': [0] * 7,
            'inventory': [0] * 150, 'item_state': [0] * 50})
        persistence = self.persistence()
        persistence.checkpoint(populated(), {'host': state(), 'client': current})
        plan = persistence.restoration_plan('p2')
        self.assertEqual(plan['player'], 'p2')
        self.assertNotIn('max_hp', {row['field'] for row in plan['operations']})
        self.assertEqual(next(row for row in plan['operations'] if row['key'] == 'inventory:1548')['value'], 0)
        self.assertNotIn('item_state', {row['field'] for row in plan['operations']})
        self.assertEqual({row['index'] for row in plan['operations'] if row['field'] == 'inventory'},
                         set(range(1399, 1549)))
        self.assertEqual(next(row for row in plan['operations'] if row['key'] == 'currency:61')['value'], 0)
        self.assertNotIn('skills', {row['field'] for row in plan['operations']})
        with self.assertRaisesRegex(ValueError, 'stale bundle'):
            persistence.restoration_plan('p2', expected_revision=99)
        kept = persistence.restoration_plan('p2', apply_pose=False)
        self.assertNotIn('native_pose', {row['kind'] for row in kept['operations']})
        self.assertIn('hp', {row['field'] for row in kept['operations']})
        begun = persistence.begin_restoration(kept)
        self.assertFalse(begun['gameplay_open'])
        readback = {row['key']: row['value'] for row in kept['operations']}
        evidence = {'restore_id': kept['restore_id'], 'native_epoch': 1,
                    'completed': kept['required_rebuild'], 'source_groups': [1]}
        done = persistence.complete_restoration(kept, readback, evidence)
        self.assertTrue(done['gameplay_open'])
        persistence.close()

    def test_restore_interruption_stays_closed_until_rebuild_and_full_readback(self):
        persistence = self.persistence()
        persistence.checkpoint(populated(), {'host': state(), 'client': state('client', hp=250)})
        plan = persistence.restoration_plan('p2')
        begun = persistence.begin_restoration(plan)
        self.assertTrue(begun['fresh']); self.assertFalse(begun['gameplay_open'])
        readback = {row['key']: row['value'] for row in plan['operations']}
        # Resource 9's real formula closure has 166 source groups. The receipt
        # contract must accept that native evidence, not only a two-group mock.
        evidence = {'restore_id': plan['restore_id'], 'native_epoch': 2,
                    'completed': plan['required_rebuild'], 'source_groups': list(range(166))}
        bad = dict(readback); bad['hp'] = 249
        with self.assertRaisesRegex(ValueError, 'readback differs'):
            persistence.complete_restoration(plan, bad, evidence)
        receipt = persistence.store.role_receipt(plan['restore_id'], 'p2', 'native_restore')
        self.assertEqual(receipt['state'], 'committed')
        done = persistence.complete_restoration(plan, readback, evidence)
        self.assertTrue(done['gameplay_open']); self.assertTrue(done['fresh'])
        self.assertFalse(persistence.complete_restoration(plan, readback, evidence)['fresh'])
        persistence.checkpoint(populated(), {'host': state(), 'client': state('client', hp=240)})
        with self.assertRaisesRegex(ValueError, 'stale or differs'):
            persistence.begin_restoration(plan)
        persistence.close()

    def test_attach_refuses_an_unexplained_save_change(self):
        persistence = self.persistence()
        persistence.checkpoint(populated(), {'host': state(), 'client': state('client', hp=250)})
        persistence.close()
        self.save.write_bytes(b'rolled-back-save')
        with self.assertRaisesRegex(ValueError, 'original save changed'):
            self.persistence('session-2')

    def test_restore_never_converts_none_or_unknown_observed_fields_to_zero(self):
        persistence = self.persistence()
        persistence.checkpoint(populated(), {'host': state(), 'client': state('client')})
        data = persistence.data
        data['players']['p2']['observed_fields'].append('flags')
        with self.assertRaisesRegex(ValueError, 'lack a native restore mapping'):
            # Validate the in-memory profile through the same plan guard without
            # writing an invalid sidecar or touching the original save.
            original = persistence.bundle.load
            persistence.bundle.load = lambda: data
            try:
                persistence.restoration_plan('p2')
            finally:
                persistence.bundle.load = original
        persistence.close()

    def test_wrong_slot_and_corrupt_bundle_are_not_reused(self):
        first = self.persistence(); first.checkpoint(populated(), {'host': state(), 'client': state('client')}); first.close()
        data = json.loads(first.bundle.path.read_text(encoding='utf-8'))
        data['players']['p2']['equipment'] = [9] * 14
        first.bundle.path.write_text(json.dumps(data), encoding='utf-8')
        with self.assertRaises(ValueError):
            self.persistence('session-2')
        other = RolePersistence(self.root, 'world', '2', self.save, '2', 'build', 'session-2')
        self.assertIsNone(other.data)
        self.assertNotEqual(other.bundle.path, first.bundle.path)
        other.close()

    def test_store_receipt_is_monotonic_and_idempotent(self):
        with WorldStore(self.root / 'receipts.sqlite3', 'world', 'build') as store:
            self.assertTrue(store.record_role_receipt('event', 'p2', 'absorption', 'committed', {'amount': 20}))
            self.assertFalse(store.record_role_receipt('event', 'p2', 'absorption', 'committed', {'amount': 20}))
            self.assertTrue(store.record_role_receipt('event', 'p2', 'absorption', 'applied', {'amount': 20}))
            self.assertFalse(store.record_role_receipt('event', 'p2', 'absorption', 'committed', {'amount': 20}))
            self.assertEqual(store.role_receipt('event', 'p2', 'absorption')['state'], 'applied')


if __name__ == '__main__':
    unittest.main()
