import unittest
from coop.family_policy import (CAPABILITIES, boss_bar_maximum, lethal_allowed,
                                phase_health, promote_family, settle_damage, shared_allowed)


def row(**overrides):
    value = {name: True for name in CAPABILITIES}
    value.update(overrides)
    return value


class FamilyPolicyTests(unittest.TestCase):
    def test_incomplete_family_cannot_open_lethal(self):
        self.assertFalse(lethal_allowed(row(death=False)))
        with self.assertRaises(ValueError):
            promote_family({'a': row()}, 'a', row(corpse=False))

    def test_complete_family_can_promote(self):
        families = {'a': row()}
        self.assertTrue(lethal_allowed(row()))
        self.assertTrue(shared_allowed(row(), lifecycle=True))
        promote_family(families, 'a', row())
        self.assertTrue(families['a']['death'])
        self.assertFalse(shared_allowed(row(attacks=False)))
        self.assertFalse(shared_allowed(row(phases=False), lifecycle=True))
        # Absorption/rewards are a reward-commitment concern, not a lethal gate:
        # a family with death+corpse but no absorption may still be killed.
        self.assertTrue(lethal_allowed(row(rewards=False, absorption=False)))

    def test_observed_death_family_shares_and_dies_without_absorption_reward(self):
        observed = row(absorption=False, rewards=False)
        self.assertTrue(shared_allowed(observed, lifecycle=True))
        self.assertTrue(lethal_allowed(observed))
        self.assertFalse(lethal_allowed(row(death=False, absorption=False, rewards=False)))
        self.assertFalse(lethal_allowed(row(corpse=False, absorption=False, rewards=False)))

    def test_damage_is_halved_once_at_settlement(self):
        self.assertEqual(settle_damage(7)['settled_damage'], 3.5)
        self.assertEqual(settle_damage(8)['settled_damage'], 4)
        self.assertEqual(settle_damage(0.5)['settled_damage'], 0.25)
        with self.assertRaises(ValueError):
            settle_damage(8, factor=2)

    def test_phase_health_bypasses_halving_and_is_capped(self):
        self.assertEqual(phase_health(1, 68, 68), 68)
        self.assertEqual(phase_health(1, 68, 100), 68)

    def test_boss_bar_uses_effective_maximum(self):
        self.assertEqual(boss_bar_maximum(136), 136)
        with self.assertRaises(ValueError):
            boss_bar_maximum(0)


if __name__ == '__main__':
    unittest.main()
