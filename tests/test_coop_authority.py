from pathlib import Path
import tempfile
import unittest
from coop.authority import CoopAuthority
from coop.world_store import WorldStore


class AuthorityIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.store = WorldStore(Path(self.temp.name) / 'world.sqlite3', 'world', 'build')
        self.host = CoopAuthority(self.store)
    def tearDown(self): self.store.close(); self.temp.cleanup()

    def apply_health(self, plans):
        for p in plans: self.host.acknowledge_health(p, p.write.current, p.write.maximum)

    def test_two_players_share_damaged_population_unique_reward_and_reconnect_without_reset(self):
        h = self.host; h.connect('p1', 'room-a', 0)
        h.register_enemy('room-a', 0, 'witch-1', 'alive', 68, 26)
        h.publish_map('room-a', 0, 1, {'dead': ['witch-2'], 'absorbable': ['witch-2-model']})
        _, plans = h.connect('p2', 'room-b', 1); self.apply_health(plans)
        p = plans[0]; self.assertEqual((p.write.current, p.write.maximum), (52, 136))
        h.publish_map('room-b', 0, 1, {'enemies': []})
        result, duplicate = h.connect('p2', 'room-a', 2)
        self.assertEqual(result.mode, 'reuse'); self.assertEqual(duplicate, ())
        self.assertEqual(h.view('room-a')['snapshot']['dead'], ['witch-2'])
        reward = h.record_reward('room-a', 'chest-unique', 'sword-unlock', 'shared_unlock', 'reward1')
        h.disconnect('p2', 3); self.assertEqual(h.expire(10), ())
        self.assertIn('p2', h.view('room-a')['occupants'])
        _, plans = h.connect('p2', 'room-a', 11); self.assertEqual(plans, ())
        again = h.record_reward('room-a', 'chest-unique', 'sword-unlock', 'shared_unlock', 'reward2')
        self.assertEqual(again['receipt'], reward['receipt']); self.assertFalse(again['reward_created'])
        h.save(); restored = CoopAuthority(self.store)
        self.assertEqual(restored.view('room-a')['occupants'], [])
        _, plans = restored.connect('p2', 'room-a', 12); self.assertEqual(plans, ())
        self.assertEqual(restored.view('room-a')['permanent_progress']['shared_unlocks'], ['sword-unlock'])

    def test_rest_waits_for_active_teammate_and_requires_native_reset_ack(self):
        h = self.host; h.connect('p1', 'room-a', 0); h.connect('p2', 'room-b', 0)
        for area in ['room-a', 'room-b']: h.publish_map(area, 0, 1, {'old_enemy': 26})
        plans = h.begin_rest('p1', 'rest1'); self.assertEqual([p.map_id for p in plans], ['room-a'])
        self.assertEqual(h.view('room-b')['snapshot'], {'old_enemy': 26})
        with self.assertRaises(ValueError): h.publish_map('room-a', 1, 1, {'fresh': 68})
        with self.assertRaises(ValueError): h.register_enemy('room-a', 1, 'new', 'alive', 68, 68)
        self.assertTrue(h.acknowledge_reset('room-a', 1)); self.assertFalse(h.acknowledge_reset('room-a', 1))
        h.publish_map('room-a', 1, 1, {'fresh': 68})
        h.disconnect('p2', 2); self.assertEqual(h.expire(10), ())
        released = h.expire(17); self.assertEqual([p.map_id for p in released], ['room-b'])
        with self.assertRaises(ValueError): h.publish_map('room-b', 0, 2, {'old': 'packet'})

    def test_reset_pending_survives_host_restart_and_cannot_be_skipped(self):
        h = self.host; h.connect('p1', 'room-a', 0); h.publish_map('room-a', 0, 1, {})
        h.begin_rest('p1', 'rest1'); h.save(); restored = CoopAuthority(self.store)
        self.assertTrue(restored.view('room-a')['native_reset_pending'])
        with self.assertRaises(ValueError): restored.publish_map('room-a', 1, 1, {})
        restored.acknowledge_reset('room-a', 1); restored.publish_map('room-a', 1, 1, {})

    def test_unacknowledged_hp_cannot_be_saved_or_cross_a_statue_reset(self):
        h = self.host; h.connect('p1', 'a', 0); h.register_enemy('a', 0, 'enemy', 'phase', 68, 68)
        _, plans = h.connect('p2', 'a', 0)
        with self.assertRaises(ValueError): h.save()
        with self.assertRaises(ValueError): h.begin_rest('p1', 'rest1')
        self.apply_health(plans); self.assertEqual(h.save(), 1)

    def test_invalid_population_promotion_does_not_partially_join_a_player(self):
        h = self.host; h.connect('p1', 'a', 0); h.register_enemy('a', 0, 'boss', 'p', 600000000, 100)
        with self.assertRaises(ValueError): h.connect('p2', 'a', 1)
        self.assertEqual(h.view('a')['occupants'], ['p1'])
        self.assertEqual(h.save(), 1)


if __name__ == '__main__': unittest.main()
