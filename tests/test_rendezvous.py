import unittest
from coop.rendezvous import RendezvousBarrier
from coop.world_ledger import WorldLedger, placement_source


class RendezvousTests(unittest.TestCase):
    def setUp(self):
        self.ledger = WorldLedger('w', 'm')
        self.key = self.ledger.register(placement_source('spawn'), 68, x=10, y=20)
        self.barrier = RendezvousBarrier('s', self.ledger, 1)

    def test_snapshot_is_required_before_open(self):
        self.barrier.begin()
        with self.assertRaises(ValueError):
            self.barrier.open()
        snap = self.barrier.send_snapshot()
        self.barrier.bind({self.key: {'slot': 1, 'creation_id': 2}})
        self.barrier.apply(snap['world_revision'], snap['checksum'])
        self.barrier.ack()
        self.barrier.open()
        self.assertEqual(self.barrier.summary()['state'], 'OPEN')

    def test_old_snapshot_cannot_open(self):
        self.barrier.begin(); snap = self.barrier.send_snapshot()
        self.barrier.bind({self.key: {'slot': 1, 'creation_id': 2}})
        with self.assertRaises(ValueError):
            self.barrier.apply(snap['world_revision'] + 1, snap['checksum'])


if __name__ == '__main__':
    unittest.main()
