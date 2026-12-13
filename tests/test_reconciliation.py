import unittest
from coop.reconciliation import OperationLedger, validate_key


def key(channel='hit', **changes):
    row = {'session_id': 'session', 'resource': 9, 'host_epoch': 2,
           'client_epoch': 3, 'combat_generation': 1,
           'channel': channel, 'sequence': 1}
    row.update(changes)
    return row


class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.ledger = OperationLedger('session')
        self.ledger.register(key(), 'enemy-a')
        self.ledger.register(key('attack'), 'enemy-a')

    def test_duplicate_registration_is_rejected(self):
        with self.assertRaises(ValueError):
            self.ledger.register(key(), 'enemy-a')

    def test_every_key_component_is_mandatory(self):
        for name in key():
            incomplete = key()
            del incomplete[name]
            with self.assertRaises(ValueError):
                validate_key(incomplete)
        with self.assertRaises(ValueError):
            self.ledger.register(key(host_epoch=0), 'enemy-a')
        with self.assertRaises(ValueError):
            self.ledger.register(key(session_id='other'), 'enemy-a')

    def test_committed_and_unresolved(self):
        self.ledger.mark_committed(key(), 'receipt-1')
        summary = self.ledger.summary()
        self.assertFalse(summary['complete'])
        self.assertEqual(summary['counts']['committed'], 1)
        self.assertEqual(len(summary['unresolved']), 1)

    def test_close_generation_cancels_attacks_but_keeps_hits_awaiting(self):
        summary = self.ledger.close_generation(1)
        self.assertEqual(summary['counts']['cancelled'], 1)
        self.assertEqual(len(summary['unresolved']), 1)
        self.assertEqual(summary['unresolved'][0]['channel'], 'hit')

    def test_snapshot_supersedes_uncommitted_hits(self):
        summary = self.ledger.apply_snapshot('snap', 'abc', committed=[key()])
        self.assertEqual(summary['counts']['committed'], 1)
        self.assertEqual(summary['counts']['cancelled'], 1)
        self.assertTrue(summary['complete'])

    def test_unresolved_hit_blocks_complete(self):
        summary = self.ledger.apply_snapshot('snap', 'abc')
        self.assertEqual(summary['counts']['superseded_by_snapshot'], 1)
        self.assertTrue(summary['complete'])
        self.ledger.register(key(sequence=2, combat_generation=2), 'enemy-b')
        self.assertFalse(self.ledger.finalize()['complete'])

    def test_receipt_cannot_change_an_operation_result(self):
        self.ledger.mark_committed(key(), 'receipt-1')
        with self.assertRaises(ValueError):
            self.ledger.mark_rejected(key(), 'receipt-2', 'late rejection')
        with self.assertRaises(ValueError):
            self.ledger.mark_committed(key(), 'different-receipt')


if __name__ == '__main__':
    unittest.main()
