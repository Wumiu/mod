from pathlib import Path
import tempfile
import unittest

from coop.world_store import WorldStore


class EntitlementTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'coop.sqlite3'
        self.store = WorldStore(self.path, 'world-1', 'build-1')

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def test_unique_chest_opens_once_and_both_players_get_a_right(self):
        result = self.store.open_unique('frame9/chest/491', 'skill:high-jump', ['p1', 'p2'], 'open:1')
        self.assertTrue(result['opened']['opened_now'])
        self.assertEqual([row['granted_now'] for row in result['rights']], [True, True])
        self.assertTrue(self.store.has_right('frame9/chest/491', 'p1'))
        self.assertTrue(self.store.has_right('frame9/chest/491', 'p2'))
        self.assertEqual(self.store.progress()['shared_unlocks'], ['skill:high-jump'])
        self.assertEqual(len(self.store.progress()['entitlements']), 2)

    def test_replay_and_late_join_do_not_open_again(self):
        first = self.store.open_unique('chest', 'skill', ['p1'], 'open:1')
        replay = self.store.open_unique('chest', 'skill', ['p1', 'p2'], 'open:1')
        self.assertEqual(replay['opened'], first['opened'])
        self.assertEqual(len(self.store.progress()['entitlements']), 2)
        late = self.store.open_unique('chest', 'skill', ['p1', 'p2'], 'open:2')
        self.assertFalse(late['opened']['opened_now'])
        self.assertFalse(late['opened']['reward_created'])
        self.assertEqual([row['granted_now'] for row in late['rights']], [False, False])
        self.assertTrue(self.store.has_right('chest', 'p2'))
        self.assertEqual(self.store.progress()['opened_chests'], ['chest'])

    def test_late_join_after_only_p1_gets_the_missing_right(self):
        self.store.open_unique('chest', 'skill', ['p1'], 'open:1')
        self.assertTrue(self.store.has_right('chest', 'p1'))
        self.assertFalse(self.store.has_right('chest', 'p2'))
        result = self.store.open_unique('chest', 'skill', ['p2'], 'open:2')
        self.assertTrue(result['rights'][0]['granted_now'])
        self.assertTrue(self.store.has_right('chest', 'p2'))
        self.assertEqual(len(self.store.rights('p2')), 1)

    def test_shared_chests_lists_only_opened_shared_unlocks(self):
        self.assertEqual(self.store.shared_chests(), [])
        self.store.open_unique('chest:9:13', 'world_unique:9:13', ['p1', 'p2'], 'open:9:13')
        self.store.open_unique('chest:9:20', 'world_unique:9:20', ['p1'], 'open:9:20')
        self.assertEqual(self.store.shared_chests(), [
            {'chest_id': 'chest:9:13', 'reward_id': 'world_unique:9:13'},
            {'chest_id': 'chest:9:20', 'reward_id': 'world_unique:9:20'}])

    def test_rejoin_regrant_is_idempotent_and_never_reopens(self):
        # The live late-join path: a chest opened while only P1 was present, then
        # P2 attaches and the runner confirms P2's right with a stable command.
        opened = self.store.open_unique('chest:9:13', 'world_unique:9:13', ['p1'], 'open:9:13')
        self.assertFalse(self.store.has_right('chest:9:13', 'p2'))
        first = self.store.grant_entitlement('chest:9:13', 'world_unique:9:13', 'p2', 'rejoin:chest:9:13')
        self.assertTrue(first['granted_now'])
        again = self.store.grant_entitlement('chest:9:13', 'world_unique:9:13', 'p2', 'rejoin:chest:9:13')
        self.assertEqual(again, first)  # command cache returns the original result; no second right
        self.assertTrue(self.store.has_right('chest:9:13', 'p2'))
        self.assertEqual(len(self.store.rights('p2')), 1)
        self.assertEqual(self.store.progress()['opened_chests'], ['chest:9:13'])
        self.assertEqual(opened['opened']['receipt'],
                         self.store.open_unique('chest:9:13', 'world_unique:9:13', ['p1', 'p2'], 'open:9:13')['opened']['receipt'])

    def test_conflicting_reward_for_one_chest_is_rejected(self):
        self.store.open_unique('chest', 'skill-a', ['p1'], 'open:1')
        with self.assertRaisesRegex(ValueError, 'identity changed'):
            self.store.open_unique('chest', 'skill-b', ['p2'], 'open:2')
        with self.assertRaisesRegex(ValueError, 'already recorded'):
            self.store.grant_entitlement('other', 'missing', 'p2', 'right:1')
        self.assertFalse(self.store.has_right('chest', 'p2'))

    def test_command_reuse_with_a_different_request_is_rejected(self):
        self.store.open_unique('chest', 'skill', ['p1'], 'open:1')
        with self.assertRaisesRegex(ValueError, 'reused'):
            self.store.grant_entitlement('other', 'skill', 'p1', 'open:1')
        with self.assertRaisesRegex(ValueError, 'reused'):
            self.store.open_unique('chest', 'skill', ['p2'], 'open:1:right:p1')

    def test_key_door_and_exploration_facts_are_shared_with_rights(self):
        result = self.store.unlock_access('frame9/door/boss', ['p1', 'p2'], 'door:1')
        self.assertTrue(result['opened']['opened_now'])
        self.assertTrue(self.store.has_right('frame9/door/boss', 'p1'))
        self.assertTrue(self.store.has_right('frame9/door/boss', 'p2'))
        self.assertEqual(self.store.progress()['shared_unlocks'], ['frame9/door/boss'])

    def test_rights_survive_reopen_and_wrong_owner_is_rejected(self):
        self.store.open_unique('chest', 'skill', ['p1', 'p2'], 'open:1')
        self.store.close()
        with WorldStore(self.path, 'world-1', 'build-1') as other:
            self.assertTrue(other.has_right('chest', 'p1'))
            self.assertEqual(len(other.rights('p2')), 1)
            with self.assertRaises(ValueError):
                other.has_right('chest', 'p3')
            with self.assertRaises(ValueError):
                other.grant_entitlement('chest', 'skill', 'p3', 'right:3')
        self.store = WorldStore(self.path, 'world-1', 'build-1')

    def test_empty_player_set_is_rejected(self):
        with self.assertRaises(ValueError):
            self.store.open_unique('chest', 'skill', [], 'open:1')
        with self.assertRaises(ValueError):
            self.store.open_unique('chest', 'skill', ['p1', 'p1'], 'open:1')


if __name__ == '__main__':
    unittest.main()
