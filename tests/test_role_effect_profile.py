from pathlib import Path
import unittest
from tools.fusion_chunks import GameFile
from tools.role_effect_profile import compile_profile

ROOT = Path(__file__).resolve().parents[1]


class RoleEffectProfileTests(unittest.TestCase):
    def test_shared_enemy_model_requires_player_birth_or_familiar_guard(self):
        with GameFile(ROOT / 'Blood root.dat') as game:
            frame = next(game.frames([9], include_instances=True))
            profile = compile_profile(frame)
        self.assertGreaterEqual(len(profile['types']), 160)
        self.assertGreaterEqual(len(profile['births']), 600)
        self.assertEqual(profile['root_ois'], [937, 777, 778, 833, 834, 493, 1229, 122])
        self.assertEqual(profile['interactive_ois'], [1002, 1003, 1347, 1348])
        self.assertTrue({5498, 5499, 5871, 5872, 5876, 5877, 5878, 9682, 14270,
                         4342, 4343, 6028, 8350}.issubset(
                             {b['source_group'] for b in profile['births']}))
        # Sub-weapons & weapon-parented effects (Light Small-Swords, Sub-Cannon,
        # Shotgun, Platform, Slash/Spider-Lily) must be captured without pulling in
        # non-effect body creations (725, 805, 937, 1599, 2652).
        self.assertTrue({721, 734, 735, 1625, 1628, 1636, 1659, 2025}.issubset(set(profile['types'])))
        self.assertTrue({725, 805, 937, 1599, 2652}.isdisjoint(set(profile['types'])))
        self.assertTrue(any(b['parent_oi'] == 122 and b['oi'] == 1659 for b in profile['births']))
        self.assertTrue(any(b['parent_oi'] in (493, 1229) and b['oi'] == 1625 for b in profile['births']))
        self.assertTrue(any(b['parent_oi'] == 1625 and b['oi'] == 1628 for b in profile['births']))
        self.assertTrue(any(b['parent_oi'] in (493, 1229) and b['oi'] == 1636 for b in profile['births']))
        self.assertFalse({10567, 10571, 10578, 10646} &
                         {b['source_group'] for b in profile['births']})
        self.assertTrue({(782, 606), (1408, 4439), (1410, 4446), (1411, 4445),
                         (903, 329), (1552, 6138), (1002, 1754), (1347, 3572)}.issubset(
                             {(t['oi'], t['hfii']) for t in profile['templates']}))
        self.assertTrue(all(0 <= t['layer'] <= 31 for t in profile['templates']))
        self.assertEqual(len(profile['light_orb_magic_gates']), 17)
        self.assertTrue(all(g['size'] >= 16 and g['offset'] > 0 for g in profile['light_orb_magic_gates']))

    def test_light_orb_magic_gates_present_across_all_gameplay_frames(self):
        with GameFile(ROOT / 'Blood root.dat') as game:
            for res in (9, 10, 11, 12, 13, 14):
                frame = next(game.frames([res], include_instances=True))
                profile = compile_profile(frame)
                self.assertEqual(len(profile['light_orb_magic_gates']), 17, f'R{res} light orb weapon-art gates')

    def test_flying_enemy_projectile_is_not_a_player_presentation_template(self):
        from tools.role_trial_profile import EFFECT_TYPES
        self.assertNotIn(899, EFFECT_TYPES)
        self.assertNotIn(900, EFFECT_TYPES)
        with GameFile(ROOT / 'Blood root.dat') as game:
            frame = next(game.frames([9], include_instances=True))
        group = frame['events']['groups'][14270]
        group['actions'][0]['parameters'][0]['position']['parent_oi'] = 782
        profile = compile_profile(frame)
        self.assertNotIn(14270, {b['source_group'] for b in profile['births']})

    def test_constructor_only_effect_uses_its_exact_event_template(self):
        with GameFile(ROOT / 'Blood root.dat') as game:
            frame = next(game.frames([9], include_instances=True))
        frame['instances'] = [row for row in frame['instances']
                              if not (row['oi'] == 1552 and row['handle'] == 6138)]
        profile = compile_profile(frame)
        self.assertIn({'oi': 1552, 'hfii': 6138, 'layer': 0}, profile['templates'])

    def test_missing_player_flag_rejects_root_instead_of_adopting_npc_factory(self):
        with GameFile(ROOT / 'Blood root.dat') as game:
            frame = next(game.frames([9], include_instances=True))
        group = frame['events']['groups'][5498]
        group['actions'] = [a for a in group['actions'] if not (a['oi'] == 782 and a['opcode'] == 35)]
        with self.assertRaises(ValueError):
            compile_profile(frame)


if __name__ == '__main__':
    unittest.main()
