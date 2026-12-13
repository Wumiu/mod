from pathlib import Path
import unittest

from coop.static_profile import _reject_runtime, get_static_game
from tools.native_profile import DAT_SHA256
from tools.save_guard_profile import (
    CUTSCENE_BLOCKED_RANGES, MOVEMENT_ARTIFACT_OI_TO_AV, PERSONAL_EXCLUDED_GLOBALS,
    SCHEMA, SHARED_STORY_GLOBALS, START_LOOP_RVA, compile_save_guard_profile)

ROOT = Path(__file__).resolve().parents[1]
DAT = ROOT / 'Blood root.dat'


class SaveGuardProfileTests(unittest.TestCase):
    def test_story_globals_are_sorted_unique_and_disjoint_from_personal_globals(self):
        self.assertEqual(list(SHARED_STORY_GLOBALS), sorted(set(SHARED_STORY_GLOBALS)))
        self.assertEqual(set(SHARED_STORY_GLOBALS) & PERSONAL_EXCLUDED_GLOBALS, set())
        self.assertLessEqual(len(SHARED_STORY_GLOBALS), 64)
        self.assertIn(499, SHARED_STORY_GLOBALS)
        self.assertIn(500, SHARED_STORY_GLOBALS)
        self.assertIn(501, SHARED_STORY_GLOBALS)
        self.assertIn(599, SHARED_STORY_GLOBALS)
        # All 8 OI 1812 mini-boss arena globals across R9..R14 must be shared & gated on 1:
        for idx in (570, 571, 572, 576, 577, 578, 579, 580):
            self.assertIn(idx, SHARED_STORY_GLOBALS)
            self.assertEqual(CUTSCENE_BLOCKED_RANGES.get(idx), ((1, 1),))
        self.assertTrue(set(CUTSCENE_BLOCKED_RANGES).issubset(set(SHARED_STORY_GLOBALS)))

    @unittest.skipUnless(DAT.is_file(), 'Blood root.dat required')
    def test_movement_artifact_map_matches_real_dat_oc_defaults(self):
        import struct
        from tools.fusion_chunks import GameFile, decode, inflate

        with GameFile(DAT) as game:
            by_kind = {item.kind: item for item in game.items}
            offsets = decode(game.data, by_kind[0x2257], game.table, game.build)
            blob = decode(game.data, by_kind[0x2256], game.table, game.build)
            for oi, expected_av0 in MOVEMENT_ARTIFACT_OI_TO_AV.items():
                start, = struct.unpack_from('<I', offsets, oi * 4)
                end = struct.unpack_from('<I', offsets, (oi + 1) * 4)[0] if (oi + 2) * 4 <= len(offsets) else len(blob)
                size, _ = struct.unpack_from('<II', blob, start)
                oc = inflate(blob[start + 8:end], size)
                off, = struct.unpack_from('<H', oc, 0x26)
                cnt, = struct.unpack_from('<H', oc, off)
                vals = struct.unpack_from(f'<{cnt}i', oc, off + 2)
                self.assertEqual(vals[0], expected_av0, msg=f'OI {oi} AV[0] changed')

    @unittest.skipUnless(DAT.is_file(), 'Blood root.dat required')
    def test_real_dat_save_guard_extracts_verified_hooks_across_all_gameplay_maps(self):
        game = get_static_game(DAT, DAT_SHA256)
        expected_counts = {9: 2, 10: 2, 11: 2, 12: 2, 13: 2, 14: 4}
        for resource, expected in expected_counts.items():
            with self.subTest(resource=resource):
                profile = compile_save_guard_profile(DAT, resource, game=game)
                _reject_runtime(profile)
                self.assertEqual(profile['schema'], SCHEMA)
                self.assertEqual(profile['resource'], resource)
                self.assertEqual(profile['entry'], START_LOOP_RVA)
                self.assertEqual(len(profile['save_actions']), expected)
                self.assertEqual(len(profile['save_loop_offsets']), expected)
                names = {row['loop_name'] for row in profile['save_actions']}
                self.assertEqual(names, {'セーブ', 'リストセーブ'})


if __name__ == '__main__':
    unittest.main()
