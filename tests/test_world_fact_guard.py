from pathlib import Path
import unittest

from tools.world_fact_guard import (SCHEMA, CHEST_SCHEMA, compile_guard, load_groups, validate_guard,
                                    compile_chest_switches, validate_chest_switches)

ROOT = Path(__file__).resolve().parents[1]
DAT = ROOT / 'Blood root.dat'
REPORT = ROOT / '_dev/qoder/m45-rewards/reward-inventory.json'


class WorldFactGuardTests(unittest.TestCase):
    def test_each_resource_has_13_or_14_world_unique_groups(self):
        for resource in range(9, 15):
            groups = load_groups(REPORT, resource)
            self.assertIn(len(groups), (13, 14))
            self.assertEqual(groups, sorted(set(groups)))

    def test_resource_9_guard_has_pinned_group_offsets(self):
        guard = compile_guard(DAT, REPORT, 9)
        self.assertEqual(guard['schema'], SCHEMA)
        self.assertEqual(guard['group_count'], 13)
        self.assertEqual(guard['groups'][0]['source_group'], 80)
        self.assertEqual(guard['groups'][-1]['source_group'], 25991)
        self.assertEqual(len({row['offset'] for row in guard['groups']}), 13)
        self.assertIn(521, [row['source_group'] for row in guard['groups']])

    def test_validator_rejects_tampering_and_other_resources(self):
        guard = compile_guard(DAT, REPORT, 9)
        self.assertIs(validate_guard(guard), guard)
        for change in ({'schema': 'other'}, {'resource': 15}, {'group_count': 12},
                       {'groups': guard['groups'][:-1]}):
            with self.assertRaises(ValueError):
                validate_guard({**guard, **change})
        row = dict(guard['groups'][0]); row['offset'] = -1
        with self.assertRaises(ValueError):
            validate_guard({**guard, 'groups': [row] + guard['groups'][1:]})

    def test_unknown_resource_is_rejected(self):
        with self.assertRaises(ValueError):
            load_groups(REPORT, 15)


# Audited from the world_unique chest groups' literal switch reads ∪ writes:
# eight literal loot chests plus the dynamically-indexed map chests named by the
# gate reads; resource 11 adds 114 and resource 13 adds 657.
EXPECTED_CHEST_SWITCHES = {
    9: [125, 420, 423, 431, 432, 643, 667, 897, 994, 1103, 1104],
    10: [125, 420, 423, 431, 432, 643, 667, 897, 994, 1103, 1104],
    11: [114, 125, 420, 423, 431, 432, 643, 667, 897, 994, 1103, 1104],
    12: [125, 420, 423, 431, 432, 643, 667, 897, 994, 1103, 1104],
    13: [125, 420, 423, 431, 432, 643, 657, 667, 897, 994, 1103, 1104],
    14: [125, 420, 423, 431, 432, 643, 667, 897, 994, 1103, 1104],
}


class ChestSwitchTests(unittest.TestCase):
    def test_each_resource_excludes_exactly_the_audited_chest_switches(self):
        for resource in range(9, 15):
            profile = validate_chest_switches(compile_chest_switches(DAT, REPORT, resource))
            self.assertEqual(profile['schema'], CHEST_SCHEMA)
            self.assertEqual(profile['resource'], resource)
            self.assertEqual(profile['indexes'], EXPECTED_CHEST_SWITCHES[resource])

    def test_borrowing_the_catalog_matches_the_plain_compile(self):
        from coop.static_profile import get_static_game
        from tools.native_profile import DAT_SHA256
        game = get_static_game(DAT, DAT_SHA256)
        for resource in range(9, 15):
            self.assertEqual(compile_chest_switches(DAT, REPORT, resource, game=game),
                             compile_chest_switches(DAT, REPORT, resource))

    def test_validator_rejects_tampering(self):
        profile = compile_chest_switches(DAT, REPORT, 10)
        self.assertIs(validate_chest_switches(profile), profile)
        for change in ({'schema': 'other'}, {'resource': 15}, {'switch_oi': 999},
                       {'indexes': []}, {'indexes': [125, 125]}, {'indexes': [3, 1]},
                       {'indexes': [-1]}, {'indexes': [1105]}):
            with self.assertRaises(ValueError):
                validate_chest_switches({**profile, **change})


if __name__ == '__main__':
    unittest.main()
