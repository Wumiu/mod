import unittest
from pathlib import Path

from coop.hp_plan import (APPLY, DO_NOT_APPLY, INHERIT, REVIEW, SCALE_WITH_MAX,
                          DoublingLedger, HealthScalingPlan, PLAYER_HP_BAR_OI)

ROOT = Path(__file__).resolve().parents[1]
FAMILY = ROOT / '_dev/qoder/r1-family/enemy-families.json'
BOSS = ROOT / '_dev/qoder/r1-bossbar/boss-bars.json'


class HPPlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = HealthScalingPlan.from_reports(FAMILY, BOSS)

    def test_source_reports_shape_is_pinned(self):
        summary = self.plan.summary()
        self.assertEqual(summary['families'], 47)
        self.assertEqual(summary['sites'], 539)
        self.assertEqual(summary['modes'], {'review': 131, 'apply': 187, 'do_not_apply': 106,
                                            'inherit': 82, 'scale_with_max': 33})
        self.assertEqual(summary['boss_bars'], 13)
        self.assertEqual(summary['shared_bar_sources'], 9)

    def test_player_hp_gauge_is_not_a_boss_bar(self):
        self.assertNotIn(PLAYER_HP_BAR_OI, [bar.oi for bar in self.plan.bars.bars])
        for bar in self.plan.bars.bars:
            self.assertGreaterEqual(bar.opcode84, 1)
            self.assertTrue(bar.layers)

    def test_family_781_keeps_its_native_multiplier_gate(self):
        family = self.plan.family('魔女生徒')
        self.assertEqual(family['members'], [781])
        self.assertEqual(len(family['init_sites']), 6)
        self.assertEqual(family['phase_sites'], [])
        self.assertEqual(family['review_sites'], [])
        self.assertEqual(family['native_double_gate']['global'], 19)
        self.assertEqual(family['native_double_gate']['value'], 14)

    def test_family_actions_split_apply_and_do_not_apply(self):
        kuro = self.plan.family('kuro')
        self.assertEqual(len(kuro['init_sites']), 6)
        self.assertEqual(len(kuro['phase_sites']), 6)
        self.assertEqual(len(kuro['review_sites']), 6)
        self.assertTrue(kuro['blocked_sites'])
        self.assertTrue(all(row['mode'] in (APPLY, SCALE_WITH_MAX, DO_NOT_APPLY, INHERIT, REVIEW)
                            for row in self.plan.actions_for('kuro')))

    def test_resource_filter_selects_only_that_resource(self):
        rows = self.plan.actions_for('kuro', resource=10)
        self.assertTrue(rows)
        self.assertTrue(all(row['resource'] == 10 for row in rows))

    def test_boss_opcode84_plan_is_once_per_bar_phase(self):
        ledger = DoublingLedger()
        first = self.plan.bars.opcode84_plan(9, 0, 'phase:0', ledger)
        self.assertEqual(len(first), 11)
        self.assertTrue(all(row['opcode'] == 84 and row['factor'] == 2 for row in first))
        self.assertEqual(self.plan.bars.opcode84_plan(9, 0, 'phase:0', ledger), [])
        self.assertEqual(len(self.plan.bars.opcode84_plan(9, 0, 'phase:1', ledger)), 11)
        other = self.plan.bars.opcode84_plan(13, 0, 'phase:0', ledger)
        self.assertTrue(other)
        self.assertTrue(all(row['resource'] == 13 for row in other))

    def test_boss_setting_sources_are_scaled_once_and_never_live_hp(self):
        ledger = DoublingLedger()
        first = self.plan.bars.source_scale_plan(9, 0, ledger)
        self.assertEqual(len(first), 22)
        self.assertTrue(all(row['factor'] == 2 for row in first))
        self.assertFalse(any(row['av'] == 7 for row in first))
        self.assertEqual(self.plan.bars.source_scale_plan(9, 0, ledger), [])
        self.assertEqual(len(self.plan.bars.source_scale_plan(9, 1, ledger)), 22)

    def test_live_bars_take_the_scaled_enemy_maximum(self):
        plans = self.plan.bars.live_plan('entity:781', 136)
        self.assertTrue(plans)
        for row in plans:
            self.assertEqual(row['maximum'], 136)
        with self.assertRaises(ValueError):
            self.plan.bars.live_plan('entity:781', 0)

    def test_ledger_is_scoped_by_resource_and_epoch(self):
        ledger = DoublingLedger()
        self.assertTrue(ledger.claim(9, 0, 'site', 'e', 'phase', 'k'))
        self.assertFalse(ledger.claim(9, 0, 'site', 'e', 'phase', 'k'))
        self.assertTrue(ledger.claim(9, 1, 'site', 'e', 'phase', 'k'))
        self.assertTrue(ledger.claim(10, 0, 'site', 'e', 'phase', 'k'))
        self.assertIn('9:0', ledger.snapshot())

    def test_unknown_family_or_site_is_rejected(self):
        with self.assertRaises(ValueError):
            self.plan.family('not-a-family')
        with self.assertRaises(ValueError):
            self.plan.site('0:0:0:0')

    def test_factor_is_fixed_to_two_players(self):
        with self.assertRaises(ValueError):
            HealthScalingPlan.from_reports(FAMILY, BOSS, factor=3)


if __name__ == '__main__':
    unittest.main()
