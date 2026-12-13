import unittest
from coop.health import EncounterHealth


class EncounterHealthTests(unittest.TestCase):
    def ack(self, health, plan):
        return health.acknowledge(plan, plan.current, plan.maximum)

    def test_join_doubles_existing_hp_and_preserves_damage_ratio(self):
        h = EncounterHealth(); h.register('witch-1', 'main', 68, 26)
        p, = h.population(2)
        self.assertEqual((p.expected_current, p.expected_maximum, p.current, p.maximum), (26, 68, 52, 136))
        self.ack(h, p); self.assertEqual(h.view('witch-1', 'main')['factor'], 2)
        h.observe('witch-1', 'main', 10)
        self.assertEqual(h.population(1), ()); self.assertEqual(h.population(2), ())
        self.assertEqual(h.view('witch-1', 'main')['current'], 10)

    def test_new_spawn_and_new_boss_phase_get_exactly_one_multiplier(self):
        h = EncounterHealth(); h.population(2)
        first = h.register('boss-1', 'phase1', 500, 500)
        self.assertEqual(first, h.register('boss-1', 'phase1', 500, 500))
        self.ack(h, first); self.assertIsNone(h.register('boss-1', 'phase1', 500, 500))
        h.observe('boss-1', 'phase1', -40)
        second = h.register('boss-1', 'phase2', 900, 900); self.ack(h, second)
        self.assertEqual(h.view('boss-1', 'phase2')['maximum'], 1800)
        self.assertEqual(h.view('boss-1', 'phase1')['current'], 0)

    def test_dead_enemies_do_not_revive_when_player_joins_or_reconnects(self):
        h = EncounterHealth(); h.register('dead', 'main', 68, 0)
        p, = h.population(2); self.assertEqual(p.current, 0); self.ack(h, p)
        with self.assertRaises(ValueError): h.observe('dead', 'main', 1)
        self.assertEqual(h.population(2), ())

    def test_pending_native_plan_cannot_be_confused_with_damage_or_saved(self):
        h = EncounterHealth(); h.register('e', 'p', 100, 75); p, = h.population(2)
        with self.assertRaises(ValueError): h.observe('e', 'p', 75)
        with self.assertRaises(ValueError): h.checkpoint()
        with self.assertRaises(ValueError): h.acknowledge(p, 75, 100)
        self.ack(h, p); h.observe('e', 'p', 80)
        self.assertFalse(self.ack(h, p)); self.assertEqual(h.view('e', 'p')['current'], 80)

    def test_restart_does_not_rescale_or_restore_a_dead_phase(self):
        h = EncounterHealth(); h.register('e', 'p', 100, 75); self.ack(h, h.population(2)[0]); h.observe('e', 'p', 17)
        restored = EncounterHealth.restore(h.checkpoint()); self.assertEqual(restored.population(2), ())
        self.assertEqual(restored.view('e', 'p')['current'], 17)

    def test_invalid_baselines_and_corrupt_restore_fail_before_native_application(self):
        h = EncounterHealth()
        for maximum, current in [(0, 0), (68, 69), (True, 1), (68, -1)]:
            with self.assertRaises(ValueError): h.register('e', 'p', maximum, current)
        h.register('e', 'p', 68, 20)
        with self.assertRaises(ValueError): h.register('e', 'p', 70, 20)
        snapshot = h.checkpoint(); snapshot['entities'][0]['maximum'] = 136
        with self.assertRaises(ValueError): EncounterHealth.restore(snapshot)


if __name__ == '__main__': unittest.main()
