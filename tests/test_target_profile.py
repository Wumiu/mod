from pathlib import Path
import unittest

from tools.target_profile import GROUP_COUNT, Q3_OIS, SCHEMA, compile_target_config, validate_target_config, bind_target_config

ROOT = Path(__file__).resolve().parents[1]
DAT = ROOT / 'Blood root.dat'


class TargetProfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = compile_target_config(DAT)

    def test_pinned_selector_set_has_66_qualifier_three_enemies(self):
        self.assertEqual(len(Q3_OIS), 66)
        self.assertEqual(len(set(Q3_OIS)), 66)
        self.assertEqual(self.config['q3_count'], 66)

    def test_the_gate_has_exactly_241_unique_ordered_groups(self):
        self.assertEqual(self.config['schema'], SCHEMA)
        self.assertEqual(self.config['group_count'], GROUP_COUNT)
        self.assertEqual(len(self.config['groups']), 241)
        offsets = [row['offset'] for row in self.config['groups']]
        self.assertEqual(offsets, sorted(set(offsets)))

    def test_every_group_names_only_approved_enemy_selectors(self):
        for row in self.config['groups']:
            self.assertTrue(row['selectors'])
            self.assertTrue(set(row['selectors']) <= set(Q3_OIS))

    def test_validator_rejects_foreign_or_tampered_tables(self):
        self.assertIs(validate_target_config(self.config), self.config)
        for change in ({'schema': 'other'}, {'resource': 10}, {'group_count': 240},
                       {'q3_count': 65}, {'groups': self.config['groups'][:-1]}):
            with self.assertRaises(ValueError):
                validate_target_config({**self.config, **change})
        row = dict(self.config['groups'][0])
        row['selectors'] = [1]
        with self.assertRaises(ValueError):
            validate_target_config({**self.config, 'groups': [row] + self.config['groups'][1:]})

    def test_every_gameplay_resource_gets_its_own_audited_table(self):
        from tools.target_profile import GROUP_COUNTS
        offsets = set()
        for resource, count in GROUP_COUNTS.items():
            config = compile_target_config(DAT, resource)
            self.assertEqual(config['resource'], resource)
            self.assertEqual(config['group_count'], count)
            self.assertEqual(len(config['groups']), count)
            self.assertIs(validate_target_config(config), config)
            offsets.add(config['groups'][0]['offset'])
        self.assertEqual(len(offsets), len(GROUP_COUNTS))
        with self.assertRaises(ValueError):
            compile_target_config(DAT, 8)

    def test_native_binding_translates_oi_to_real_bank_index_and_drops_absent_types(self):
        native = bind_target_config(self.config, {781: 7, 779: 9})
        self.assertEqual(native['selector_kind'], 'oil_index')
        self.assertTrue(native['groups'])
        self.assertTrue(all(set(row['selectors']) <= {7, 9} for row in native['groups']))
        self.assertTrue(any(7 in row['selectors'] for row in native['groups']))
        self.assertEqual(self.config['schema'], SCHEMA)
        with self.assertRaises(ValueError):
            bind_target_config(self.config, {})


if __name__ == '__main__':
    unittest.main()
