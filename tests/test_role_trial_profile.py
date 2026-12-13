from pathlib import Path
import unittest

from tools.role_trial_profile import compile_profile, death_profile

ROOT = Path(__file__).resolve().parents[1]
DAT = ROOT / 'Blood root.dat'


class RoleTrialProfileTests(unittest.TestCase):
    def test_native_boss_companions_are_not_classified_or_masked_as_projectiles(self):
        profile=compile_profile(DAT,10,all_families=True)
        self.assertEqual({s['source_group']for s in profile['encounter_companion_groups']},{13524,13528})
        self.assertFalse({13524,13528}&{s['source_group']for s in profile['encounter_attack_groups']})
        self.assertNotIn(791,profile['attack_ois'])
        self.assertTrue({791,792,793,812}<=set(profile['world_interest']['awake_types']))
        self.assertEqual(len(profile['encounters'][0]['native_plan']['attack_groups']),12)
        self.assertTrue(all(s['initialization_av']==12 for s in profile['encounter_companion_groups']))
        from tools.encounter_profile import validate_profile
        validate_profile(profile['encounters'][0])
    @classmethod
    def setUpClass(cls):
        cls.single = compile_profile(DAT, 9, all_families=False)
        cls.all = compile_profile(DAT, 9, all_families=True)

    def test_default_trial_still_binds_only_the_first_spawn_family(self):
        markers = self.single['markers']
        self.assertEqual(len(markers), 15)
        self.assertEqual({m['enemy_oi'] for m in markers}, {781})
        self.assertEqual(len({m['id'] for m in markers}), 15)
        self.assertTrue(all(m['x'] >= 0 and m['y'] >= 0 for m in markers))
        self.assertEqual(self.single['damage_actions'].__len__(), 3)
        self.assertEqual(len(self.single['npc_attack_groups']), 6)
        self.assertEqual(self.single['proxy_template']['oi'], 748)
        self.assertIsInstance(self.single['proxy_template']['hfii'], int)

    def test_all_spawn_loop_families_have_unique_marker_identities(self):
        markers = self.all['markers']
        coverage=self.all['spawn_coverage']
        self.assertEqual(len({m['source_placement_id'] for m in markers})+len(coverage['non_HP_sources'])+len(coverage['unresolved_HP_sources']),256)
        self.assertEqual(len({m['id'] for m in markers}),len(markers))
        self.assertEqual(len({m['source_root_oi'] for m in markers}),17)
        self.assertEqual(len(coverage['unresolved_HP_sources']),3)
        self.assertTrue(any(m['source_root_oi']==785 and m['enemy_oi']==1613 and m['requires_source_parent'] for m in markers))
        self.assertIn(781, {m['enemy_oi'] for m in markers})
        self.assertTrue(all(m['x'] >= 0 and m['y'] >= 0 for m in markers))
        self.assertTrue(all(m['enemy_oi'] >= 0 for m in markers))

    def test_combat_admission_is_evidence_derived_per_category(self):
        """Three evidence-derived categories, never a hard-coded OI or flag.

        A full absorption chain shares combat and grants its reward; a native
        defeated guard without a chain shares combat and may be killed but never
        grants an absorption reward; everything else stays observable only. The
        chain lives on the source root, which mirrors its HP carrier natively, so
        a carrier marker is proven by its root's chain.
        """
        from tools.fusion_chunks import GameFile
        chains = set(death_profile(DAT, 9)['absorption_ois'])
        with GameFile(DAT) as game:
            groups = next(game.frames([9]))['events']['groups']
        death_guard = set()
        for g in groups:
            for c in g['conditions']:
                if c['opcode'] == -42 and c['parameters'] and c['parameters'][0].get('index') == 7 \
                        and len(c['parameters']) > 1 and c['parameters'][1].get('expression', {}).get('comparison') == 2 \
                        and 0 < c['oi'] < 0x8000:
                    death_guard.add(c['oi'])
        proven = {m['enemy_oi'] for m in self.all['markers']
                  if m.get('source_root_oi', m['enemy_oi']) in chains}
        observed = {m['enemy_oi'] for m in self.all['markers']
                    if (m['enemy_oi'] in death_guard
                        or m.get('source_root_oi', m['enemy_oi']) in death_guard)
                    and m['enemy_oi'] not in proven}
        self.assertTrue(proven)
        self.assertTrue({1613, 1221} <= observed)
        for marker in self.all['markers']:
            oi = marker['enemy_oi']
            caps = marker['capabilities']
            if oi in proven:
                self.assertTrue(marker['coop_enabled'])
                self.assertTrue(marker['lethal_enabled'])
                self.assertTrue(caps['attacks'])
                self.assertTrue(caps['absorption'])
                self.assertTrue(caps['rewards'])
            elif oi in observed:
                self.assertTrue(marker['coop_enabled'])
                self.assertTrue(marker['lethal_enabled'])
                self.assertTrue(caps['attacks'])
                self.assertTrue(caps['death'])
                self.assertTrue(caps['corpse'])
                self.assertFalse(caps['absorption'])
                self.assertFalse(caps['rewards'])
            else:
                self.assertFalse(marker['coop_enabled'])
                self.assertFalse(marker['lethal_enabled'])
                self.assertFalse(caps['attacks'])
                self.assertFalse(caps['rewards'])

    def test_small_maps_use_source_coverage_and_unique_identities_not_a_fixed_minimum(self):
        for resource, active, inactive in ((10, 42, 32), (12, 179, 31), (14, 132, 39)):
            with self.subTest(resource=resource):
                profile = compile_profile(DAT, resource, True)
                markers = profile['markers']
                coverage = profile['spawn_coverage']
                self.assertEqual(len({m['source_placement_id']for m in markers})+len(coverage['non_HP_sources'])+len(coverage['unresolved_HP_sources']),active)
                self.assertEqual(len(markers),coverage['HP_component_count'])
                self.assertEqual(coverage['active_markers'], active)
                self.assertEqual(coverage['inactive_placements'], inactive)
                self.assertEqual(coverage['compiled_placements'], active + inactive)
                self.assertGreater(coverage['source_sites'], 0)
                self.assertGreater(len(coverage['source_groups']), 0)
                self.assertLessEqual(len({m['oi'] for m in markers}),coverage['covered_parent_types'])
                self.assertEqual(len({m['id'] for m in markers}),len(markers))
                self.assertEqual(len({(m['enemy_oi'], m['x'], m['y'], m['layer']) for m in markers}),len(markers))
                self.assertTrue(all(m['x'] >= 0 and m['y'] >= 0 for m in markers))

    def test_marker_geometry_is_unique_so_binding_cannot_be_ambiguous(self):
        geometry = [(m['enemy_oi'], m['x'], m['y'], m['layer']) for m in self.all['markers']]
        self.assertEqual(len(geometry), len(set(geometry)))

    def test_static_placements_bind_proven_families_the_map_authors_directly(self):
        """A carrier placed straight into the frame with no spawn marker is bound
        from its compiled geometry, proven by its root's whole absorption chain.

        Static markers stay a separate channel so spawn-loop coverage accounting
        is unchanged; prepare() merges them into CONFIG.markers for native binding.
        """
        from tools.fusion_chunks import GameFile
        from tools.gameplay_frames import GAMEPLAY_FRAMES
        expected = {9: {1525}, 10: {1154, 1477, 1525}, 12: {1477}, 14: {781, 798, 1525}}
        with GameFile(DAT) as game:
            for resource in GAMEPLAY_FRAMES:
                with self.subTest(resource=resource):
                    profile = compile_profile(DAT, resource, True)
                    statics = profile['static_markers']
                    frame = next(game.frames([resource], include_instances=True))
                    instances = {(i['oi'], i['x'], i['y'], i['layer']) for i in frame['instances'] if i['layer'] > 0}
                    spawn_oi = {m['enemy_oi'] for m in profile['markers']}
                    self.assertEqual({m['enemy_oi'] for m in statics}, expected.get(resource, set()))
                    self.assertEqual(profile['spawn_coverage']['static_placements'], len(statics))
                    self.assertEqual(len({m['id'] for m in statics}), len(statics))
                    for marker in statics:
                        self.assertTrue(marker['coop_enabled'])
                        self.assertTrue(marker['lethal_enabled'])
                        self.assertFalse(marker['requires_source_parent'])
                        self.assertNotIn(marker['enemy_oi'], spawn_oi)
                        self.assertIn((marker['enemy_oi'], marker['x'], marker['y'], marker['layer']), instances)
                        self.assertTrue(marker['id'].startswith('static:'))
                    # Root-carrier statics keep their source root for the grant path.
                    by_oi = {m['enemy_oi']: m for m in statics}
                    if 1154 in by_oi:
                        self.assertEqual(by_oi[1154]['source_root_oi'], 1149)
                    if 1477 in by_oi:
                        self.assertEqual(by_oi[1477]['source_root_oi'], 1479)
                    self.assertEqual(compile_profile(DAT, resource, False)['static_markers'], [])

    def test_damage_and_attack_boundaries_do_not_change_with_family_extension(self):
        self.assertEqual(self.single['damage_actions'], self.all['damage_actions'])
        self.assertEqual(self.single['npc_attack_groups'], self.all['npc_attack_groups'])
        self.assertEqual(self.single['attack_ois'], self.all['attack_ois'])

    def test_equipped_weapon_sprites_are_the_two_singleton_images(self):
        from tools.gameplay_frames import GAMEPLAY_FRAMES
        for resource in GAMEPLAY_FRAMES:
            with self.subTest(resource=resource):
                profile = self.single if resource == 9 else compile_profile(DAT, resource, False)
                images = profile['weapon_images']
                self.assertEqual([row['oi'] for row in images], [493, 1229])
                self.assertTrue(all(row['layer'] == 6 and row['hfii'] > 0 for row in images))
                self.assertEqual(len({row['hfii'] for row in images}), 2)

    def test_two_view_interest_covers_native_marker_and_caster_attack_gate(self):
        from tools.fusion_chunks import GameFile
        with GameFile(DAT) as game:
            groups=next(game.frames([9]))['events']['groups']
        approved=set(self.single['world_interest']['conditions'])
        for n in (14886,10629):
            checks=[c['runtime_offset']for c in groups[n]['conditions']if c['opcode']==-22]
            self.assertTrue(checks)
            self.assertTrue(set(checks)<=approved)
        # The audited caster gate is covered, and Boss bodies are awake too.
        self.assertTrue({781, 782, 899, 900} <= set(self.single['world_interest']['awake_types']))

    def test_death_and_absorption_are_compiled_from_each_resources_actual_switch_bank(self):
        expected={9:(9194,9195),10:(9124,9125),11:(9327,9328),
                  12:(9130,9131),13:(9137,9138),14:(9142,9143)}
        for resource,groups in expected.items():
            with self.subTest(resource=resource):
                profile=death_profile(DAT,resource)
                self.assertEqual(profile['resource'],resource)
                self.assertTrue(profile['death_enabled'])
                self.assertEqual(tuple(g['source_group']for g in profile['reward_groups']),groups)
                self.assertTrue(profile['absorption_enabled'])
                self.assertEqual(profile['switch_oi'],{9:1806,10:2186,11:2542,12:2542,13:3148,14:3378}[resource])
                self.assertTrue(profile['families'])
                self.assertEqual(len({f['enemy_oi'] for f in profile['families']}),len(profile['families']))
                self.assertTrue(all(f['reward_amount']==20 and f['timer_index']==43 for f in profile['families']))
                # Every grant group is masked alongside its own pair.
                self.assertTrue(set(profile['absorption_grant_groups'])<=
                                {g['source_group'] for g in profile['absorption_groups']})
        original=death_profile(DAT,9)
        self.assertIn(781,original['absorption_ois'])
        self.assertEqual(len(original['absorption_actions']),len(original['families']))
        self.assertTrue(all(f['switch_index']>0 for f in original['families']))


if __name__ == '__main__':
    unittest.main()
