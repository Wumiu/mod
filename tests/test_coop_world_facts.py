import unittest

from coop.world_facts import MAX_INDEX, WorldFacts, validate_values


class WorldFactsTests(unittest.TestCase):
    def setUp(self):
        self.world = 'sha256:' + 'a' * 64
        self.map = 'sha256:' + 'b' * 64 + '/resource:9/events:test'
        self.facts = WorldFacts(self.world)
        self.facts.begin(self.map, 0)

    def values(self, change=None):
        values = [0] * (MAX_INDEX + 1)
        if change:
            for index, value in change.items(): values[index] = value
        return values

    def test_bank_has_exactly_1105_integer_slots(self):
        self.assertEqual(len(self.facts.view(self.map)['values']), 1105)
        self.assertEqual(validate_values(self.values({0: 1, 1028: 2}))[1028], 2)
        for bad in ([], [0] * 1104, [0] * 1106, [0] * 1104 + [-1], [0] * 1104 + [1.5]):
            with self.assertRaises(ValueError):
                validate_values(bad)

    def test_publish_is_revisioned_and_idempotent(self):
        first = self.facts.publish(self.map, 0, 1, self.values({0: 1, 1028: 1}))
        self.assertTrue(first['changed']); self.assertEqual(first['revision'], 1)
        again = self.facts.publish(self.map, 0, 1, self.values({0: 1, 1028: 1}))
        self.assertFalse(again['changed']); self.assertEqual(again['revision'], 1)
        changed = self.facts.publish(self.map, 0, 2, self.values({0: 1, 1028: 1, 1029: 1}))
        self.assertTrue(changed['changed']); self.assertEqual(changed['revision'], 2)
        self.assertEqual(self.facts.diff(self.map, self.values({0: 1, 1028: 1, 1029: 1})), [])

    def test_stale_or_conflicting_facts_are_rejected(self):
        self.facts.publish(self.map, 0, 2, self.values({0: 1}))
        with self.assertRaisesRegex(ValueError, 'backwards'):
            self.facts.publish(self.map, 0, 1, self.values({0: 2}))
        with self.assertRaisesRegex(ValueError, 'same tick'):
            self.facts.publish(self.map, 0, 2, self.values({0: 2}))
        with self.assertRaisesRegex(ValueError, 'obsolete'):
            self.facts.publish(self.map, 1, 3, self.values({0: 1}))

    def test_epoch_reset_clears_values(self):
        self.facts.publish(self.map, 0, 1, self.values({7: 7}))
        self.assertEqual(self.facts.begin(self.map, 1)[7], 0)
        self.assertEqual(self.facts.view(self.map)['epoch'], 1)
        self.assertEqual(self.facts.view(self.map)['revision'], 0)

    def test_checkpoint_round_trip_and_checksum(self):
        self.facts.publish(self.map, 0, 3, self.values({0: 1, 1028: 9}))
        checkpoint = self.facts.checkpoint()
        restored = WorldFacts.restore(checkpoint)
        self.assertEqual(restored.view(self.map), self.facts.view(self.map))
        self.assertEqual(restored.checkpoint(), checkpoint)
        bad = self.facts.checkpoint(); bad['maps'][self.map]['values'][0] = 2
        with self.assertRaisesRegex(ValueError, 'checksum'):
            WorldFacts.restore(bad)

    def test_unknown_map_and_bad_epoch_are_rejected(self):
        with self.assertRaises(ValueError):
            self.facts.view('unknown')
        with self.assertRaises(ValueError):
            self.facts.begin(self.map, -1)


if __name__ == '__main__':
    unittest.main()
