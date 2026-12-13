import unittest
from coop.combat_epoch import CombatEpoch


def key(**overrides):
    row = {'session_id': 's', 'resource': 9, 'host_epoch': 2, 'client_epoch': 3,
           'combat_generation': 1}
    row.update(overrides)
    return row


class CombatEpochTests(unittest.TestCase):
    def setUp(self):
        self.epoch = CombatEpoch('s', 9, 2, 3, 1)
        self.epoch.begin_rendezvous()

    def test_cannot_open_before_full_barrier(self):
        with self.assertRaises(ValueError):
            self.epoch.open()

    def test_full_barrier_then_open(self):
        self.epoch.snapshot_ready('sum', 4)
        self.epoch.bindings_ready({'e': {'slot': 2, 'creation_id': 3}})
        self.epoch.snapshot_applied(4, 'sum')
        self.epoch.acknowledge()
        self.epoch.open()
        self.assertEqual(self.epoch.state, CombatEpoch.OPEN)
        self.assertTrue(self.epoch.accept_hit({**key(), 'channel': 'hit', 'sequence': 0})['accepted'])
        self.assertFalse(self.epoch.accept_hit({**key(), 'channel': 'hit', 'sequence': 0})['accepted'])
        self.assertTrue(self.epoch.accept_hit({**key(), 'channel': 'hit', 'sequence': 1})['accepted'])

    def test_old_generation_cannot_change_state(self):
        self.epoch.snapshot_ready('sum', 4); self.epoch.bindings_ready({'e': {'slot': 1, 'creation_id': 1}})
        self.epoch.snapshot_applied(4, 'sum'); self.epoch.acknowledge(); self.epoch.open()
        stale = self.epoch.accept_hit({**key(combat_generation=0), 'channel': 'hit', 'sequence': 0})
        self.assertFalse(stale['accepted'])
        self.assertEqual(self.epoch.state, CombatEpoch.OPEN)

    def test_degraded_requires_new_barrier(self):
        self.epoch.fail('timeout')
        self.assertEqual(self.epoch.state, CombatEpoch.DEGRADED)
        with self.assertRaises(ValueError):
            self.epoch.open()
        self.epoch.begin_rendezvous(); self.assertEqual(self.epoch.state, CombatEpoch.SYNCING)

    def test_ack_receipt_contains_full_key(self):
        receipt = self.epoch.acknowledge_channel('attack', 3, 'r')
        self.assertEqual(receipt['session_id'], 's')
        self.assertEqual(receipt['combat_generation'], 1)


if __name__ == '__main__':
    unittest.main()
