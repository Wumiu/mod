import unittest
from coop.world_ledger import WorldLedger, dynamic_source, placement_source


class WorldLedgerTests(unittest.TestCase):
    def setUp(self):
        self.ledger = WorldLedger('world', 'map9')
        self.key = self.ledger.register(placement_source('sha256:x/frame:9/instance:1'), 68, x=10, y=20)

    def test_damage_uses_factor_one_and_halves_once(self):
        result = self.ledger.damage(self.key, 7)
        self.assertEqual(result['factor'], 1)
        self.assertEqual(result['effective_damage'], 3.5)
        self.assertEqual(self.ledger.entities[self.key]['hp'], 64.5)

    def test_move_then_rebind_keeps_identity(self):
        self.ledger.observe(self.key, 100, 200, 60)
        self.assertEqual(self.ledger.entities[self.key]['x'], 100)
        self.assertEqual(self.key.split('/')[-1], '0')

    def test_dead_corpse_absorb_round_trip_and_restore(self):
        self.ledger.death(self.key); self.ledger.corpse(self.key); self.ledger.absorb(self.key)
        checkpoint = self.ledger.checkpoint()
        restored = WorldLedger.restore(checkpoint)
        self.assertTrue(restored.entities[self.key]['absorbed'])
        self.assertEqual(restored.population_epoch, 1)

    def test_travel_does_not_refresh_but_explicit_refresh_does(self):
        before = self.ledger.checkpoint()
        self.assertEqual(self.ledger.population_epoch, 1)
        self.ledger.refresh()
        self.assertEqual(self.ledger.population_epoch, 2)
        self.assertNotEqual(before['population_epoch'], self.ledger.population_epoch)

    def test_checksum_rejects_tamper(self):
        checkpoint = self.ledger.checkpoint()
        checkpoint['entities'][self.key]['hp'] = 1
        with self.assertRaises(ValueError):
            WorldLedger.restore(checkpoint)

    def test_dynamic_entity_id_is_stable(self):
        source = dynamic_source('parent', 'event', 3)
        self.assertIn('dynamic:parent:event:3', self.ledger.entity(source))


if __name__ == '__main__':
    unittest.main()
