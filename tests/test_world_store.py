from pathlib import Path
import tempfile
import unittest
from coop.world_store import WorldStore


class WorldStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.path = Path(self.temp.name) / 'coop.sqlite3'
        self.store = WorldStore(self.path, 'world-1', 'build-1')
    def tearDown(self): self.store.close(); self.temp.cleanup()

    def test_unique_chest_has_one_reward_across_players_reconnect_and_restart(self):
        first = self.store.record_reward('frame9/hfii7', 'unique-sword', 'unique_item', 'command-1', 'p1')
        second = self.store.record_reward('frame9/hfii7', 'unique-sword', 'unique_item', 'command-2', 'p2')
        self.assertEqual(first['receipt'], second['receipt']); self.assertEqual(second['owner'], 'p1')
        self.assertFalse(second['reward_created']); self.assertFalse(second['opened_now'])
        self.assertEqual(len(self.store.pending_deliveries('p1')), 1); self.assertEqual(self.store.pending_deliveries('p2'), [])
        with WorldStore(self.path, 'world-1', 'build-1') as other:
            third = other.record_reward('frame9/hfii7', 'unique-sword', 'unique_item', 'command-3', 'p2')
            self.assertEqual(third['receipt'], first['receipt'])

    def test_shared_unlock_is_a_single_world_fact_without_inventory_duplicates(self):
        a = self.store.record_reward('a', 'double-jump', 'shared_unlock', '1')
        b = self.store.record_reward('b', 'double-jump', 'shared_unlock', '2')
        self.assertEqual(a['receipt'], b['receipt']); self.assertFalse(b['reward_created'])
        self.assertEqual(self.store.progress()['shared_unlocks'], ['double-jump'])

    def test_delivery_crash_before_write_can_retry_and_crash_after_write_is_confirmed(self):
        receipt = self.store.record_reward('a', 'sword', 'unique_item', '1', 'p1')['receipt']
        before, after = {'sword': 0}, {'sword': 1}
        self.store.begin_delivery(receipt, before, after)
        with WorldStore(self.path, 'world-1', 'build-1') as other:
            self.assertEqual(other.reconcile_delivery(receipt, before), 'planned')
            other.begin_delivery(receipt, before, after)
            self.assertEqual(other.reconcile_delivery(receipt, after), 'confirmed')
        self.assertEqual(self.store.pending_deliveries('p1'), [])
        with self.assertRaises(ValueError): self.store.begin_delivery(receipt, before, after)

    def test_ambiguous_inventory_is_quarantined_without_automatic_redelivery(self):
        receipt = self.store.record_reward('a', 'sword', 'unique_item', '1', 'p1')['receipt']
        self.store.begin_delivery(receipt, {'sword': 0}, {'sword': 1})
        self.assertEqual(self.store.reconcile_delivery(receipt, {'sword': 2}), 'needs_review')
        with self.assertRaises(ValueError): self.store.begin_delivery(receipt, {'sword': 2}, {'sword': 3})

    def test_conflicting_command_or_chest_does_not_partially_grant(self):
        first = self.store.record_reward('a', 'skill', 'shared_unlock', '1')
        self.assertEqual(self.store.record_reward('a', 'skill', 'shared_unlock', '1'), first)
        with self.assertRaises(ValueError): self.store.record_reward('b', 'skill2', 'shared_unlock', '1')
        with self.assertRaises(ValueError): self.store.record_reward('a', 'skill2', 'shared_unlock', '2')
        self.assertEqual(self.store.progress()['shared_unlocks'], ['skill'])

    def test_stale_checkpoint_writer_cannot_overwrite_newer_map_state(self):
        self.assertEqual(self.store.save_checkpoint('maps', 0, {'epoch': 4}), 1)
        with WorldStore(self.path, 'world-1', 'build-1') as other:
            self.assertEqual(other.save_checkpoint('maps', 1, {'epoch': 5}), 2)
        with self.assertRaises(ValueError): self.store.save_checkpoint('maps', 1, {'epoch': 0})
        self.assertEqual(self.store.load_checkpoint('maps'), (2, {'epoch': 5}))

    def test_wrong_world_or_build_and_non_mod_state_file_are_rejected(self):
        for world, build in [('other', 'build-1'), ('world-1', 'other')]:
            with self.assertRaises(ValueError): WorldStore(self.path, world, build)
        with self.assertRaises(ValueError): WorldStore(Path(self.temp.name) / 'save.sav', 'w', 'b')


if __name__ == '__main__': unittest.main()
