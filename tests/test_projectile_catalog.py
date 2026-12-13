import unittest
from pathlib import Path

from tools.projectile_catalog import (SCHEMA, STATIONARY_CHANNEL_OIS,
                                      build_catalog, catalog_resource,
                                      classify_carrier, compile_family_attacks,
                                      discover_carriers, load_enemy_candidates)

ROOT = Path(__file__).resolve().parents[1]
DAT = ROOT / 'Blood root.dat'
DAMAGE = ROOT / '_dev' / 'qoder' / 'm2-damage' / 'damage-entries.json'


def creation_action(carrier, created, offset=100):
    return {'type': 7, 'opcode': 1, 'oi': carrier, 'runtime_offset': offset,
            'parameters': [{'code': 21, 'created_object': {'oi': created, 'hfii': 1},
                            'position': {'parent_oi': carrier}}]}


def global_write_action(offset=120):
    return {'type': -1, 'opcode': 3, 'oi': 0, 'runtime_offset': offset,
            'parameters': [{'code': 49, 'index': 5}]}


def group(actions, offset=90):
    return {'actions': actions, 'conditions': [], 'runtime_offset': offset,
            'size': 40, 'flags': 0}


def frame(groups):
    return {'events': {'groups': groups}}


class CompilerTests(unittest.TestCase):
    def test_clean_carrier_yields_whole_event_spec(self):
        spec_frame = frame([group([creation_action(812, 946)])])
        rows = compile_family_attacks(spec_frame, 812)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row['source_group'], 0)
        self.assertEqual(row['parent_oi'], 812)
        self.assertEqual(row['encounter_id'], 'oi-812')
        self.assertEqual([c['oi'] for c in row['created']], [946])
        self.assertEqual(row['trigger']['oi'], 946)
        self.assertIn('conditions', row)
        self.assertIn('offset', row)

    def test_multi_create_group_is_kept_whole(self):
        actions = [creation_action(812, 946), creation_action(812, 1132, offset=110)]
        rows = compile_family_attacks(frame([group(actions)]), 812)
        self.assertEqual(len(rows), 1)
        self.assertEqual([c['oi'] for c in rows[0]['created']], [946, 1132])

    def test_global_write_in_attack_group_is_refused(self):
        actions = [creation_action(812, 946), global_write_action()]
        with self.assertRaisesRegex(ValueError, 'global writes'):
            compile_family_attacks(frame([group(actions)]), 812)

    def test_carrier_without_creation_returns_empty(self):
        spec_frame = frame([group([creation_action(999, 946)])])
        self.assertEqual(compile_family_attacks(spec_frame, 812), [])

    def test_custom_encounter_id_is_propagated(self):
        rows = compile_family_attacks(frame([group([creation_action(812, 946)])]),
                                      812, encounter_id='blood-knight')
        self.assertEqual(rows[0]['encounter_id'], 'blood-knight')


class DiscoveryTests(unittest.TestCase):
    def test_only_creating_candidates_are_discovered(self):
        spec_frame = frame([group([creation_action(812, 946)]),
                            group([creation_action(781, 782)], offset=200)])
        carriers = discover_carriers(spec_frame, [812, 781, 1234])
        self.assertEqual(carriers, {781: [782], 812: [946]})

    def test_non_candidate_parents_are_ignored(self):
        spec_frame = frame([group([creation_action(937, 903)])])
        self.assertEqual(discover_carriers(spec_frame, [812]), {})

    def test_classification(self):
        self.assertEqual(classify_carrier(781, ()), 'stationary_channel')
        self.assertEqual(classify_carrier(899, ()), 'stationary_channel')
        self.assertEqual(classify_carrier(812, (812,)), 'encounter')
        self.assertEqual(classify_carrier(779, ()), 'enemy_family')


class CatalogResourceTests(unittest.TestCase):
    def test_every_row_is_offline_only(self):
        spec_frame = frame([group([creation_action(812, 946)]),
                            group([creation_action(781, 782)], offset=200),
                            group([creation_action(779, 780, offset=300),
                                   global_write_action(offset=310)], offset=290)])
        result = catalog_resource(spec_frame, 10, [812, 781, 779], encounter_carriers=(812,))
        rows = {r['carrier_oi']: r for r in result['carriers']}
        self.assertTrue(all(not r['promotable'] for r in rows.values()))
        self.assertEqual(rows[812]['classification'], 'encounter')
        self.assertEqual(rows[812]['status'], 'ok')
        self.assertEqual(rows[781]['classification'], 'stationary_channel')
        self.assertEqual(rows[779]['status'], 'blocked')
        self.assertIn('global writes', rows[779]['reason'])
        self.assertEqual(rows[779]['attack_groups'], [])


@unittest.skipUnless(DAT.exists(), 'immutable local DAT absent')
class RealDatTests(unittest.TestCase):
    def test_blood_knight_anchor_reproduces_live_profile_closure(self):
        from tools.fusion_chunks import GameFile
        from tools.encounter_profile import blood_knight_profile
        with GameFile(DAT) as game:
            tenth = next(game.frames([10], include_instances=True))
        rows = compile_family_attacks(tenth, 812, encounter_id='blood-knight')
        generic = sorted(r['source_group'] for r in rows)
        live = sorted(s['source_group'] for s in blood_knight_profile(tenth)['native_plan']['attack_groups'])
        self.assertEqual(generic, live)
        self.assertEqual(generic, [13524, 13528, 13546, 13547, 13652, 13653,
                                   13654, 13655, 13710, 13711, 13729, 13730])

    def test_catalog_flags_stationary_red_line_and_never_promotes(self):
        candidates = load_enemy_candidates(DAMAGE)
        catalog = build_catalog(DAT, candidates, resources=[9, 10])
        self.assertEqual(catalog['schema'], SCHEMA)
        self.assertEqual(catalog['activation'], 'offline_catalog_only_never_promoted')
        self.assertEqual(catalog['stationary_channel_ois'], sorted(STATIONARY_CHANNEL_OIS))
        for resource in catalog['resources']:
            rows = {r['carrier_oi']: r for r in resource['carriers']}
            for oi in (781, 782, 899):
                self.assertEqual(rows[oi]['classification'], 'stationary_channel')
                self.assertFalse(rows[oi]['promotable'])
            self.assertTrue(all(not r['promotable'] for r in rows.values()))
        tenth = next(r for r in catalog['resources'] if r['resource'] == 10)
        boss = next(r for r in tenth['carriers'] if r['carrier_oi'] == 812)
        self.assertEqual(boss['classification'], 'encounter')
        self.assertEqual(len(boss['attack_groups']), 12)

    def test_stationary_live_boundary_source_is_unchanged(self):
        # The catalog must never loosen the hardcoded double-settlement guard.
        source = (ROOT / 'tools' / 'role_trial_profile.py').read_text(encoding='utf-8')
        self.assertIn("if len(attacks)!=6:raise ValueError('stationary NPC attack boundary differs')", source)
        self.assertIn("if attack_ois!={899}:raise ValueError('stationary NPC attack object set changed')", source)
        # The catalog module is decoupled from the live profile entirely.
        catalog_source = (ROOT / 'tools' / 'projectile_catalog.py').read_text(encoding='utf-8')
        self.assertNotIn('role_trial_profile', catalog_source)


if __name__ == '__main__':
    unittest.main()