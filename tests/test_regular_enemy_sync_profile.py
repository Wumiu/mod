"""Offline verification of cross-map regular enemy sync manifests across all gameplay maps (R9..R14)."""
import unittest
from pathlib import Path

from coop.role_world import HostWorldRuntime
from coop.static_profile import get_static_game
from tools.native_profile import DAT_SHA256
from tools.role_trial_profile import compile_profile
from tools.run_original_role_trial import shared_snapshot_entities
from tools.target_profile import (
    BOSS_ROUTING_OIS,
    bind_target_config,
    compile_boss_target_groups,
    compile_regular_non_q3_target_groups,
    compile_target_config,
)

ROOT = Path(__file__).resolve().parents[1]
DAT = ROOT / 'Blood root.dat'


class RegularEnemySyncProfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.game = get_static_game(DAT, DAT_SHA256)
        cls.profiles = {
            res: compile_profile(DAT, res, all_families=True, game=cls.game)
            for res in range(9, 15)
        }

    def test_all_maps_cover_0x802e_and_all_regular_enemy_world_interest(self):
        expected_reset = {9: 13164, 10: 13024, 11: 13364, 12: 13049, 13: 13101, 14: 13121}
        for res, prof in self.profiles.items():
            with self.subTest(resource=res):
                frame = next(self.game.frames([res], include_instances=True, copy=False))
                groups = frame['events']['groups']
                conds = set(prof['world_interest']['conditions'])
                awake = set(prof['world_interest']['awake_types'])
                reset_g = groups[expected_reset[res]]
                reset_border_offsets = {
                    c['runtime_offset'] for c in reset_g['conditions']
                    if c['oi'] == 0x802e and c['opcode'] == -22
                }
                self.assertTrue(reset_border_offsets)
                self.assertTrue(reset_border_offsets <= conds)
                for m in prof['markers']:
                    if m.get('coop_enabled'):
                        self.assertIn(m['oi'], awake)
                        self.assertIn(m['enemy_oi'], awake)
                        self.assertIn(m.get('source_root_oi', m['enemy_oi']), awake)

    def test_all_maps_compile_clean_regular_spawn_reset_and_room_wipe_manifests(self):
        expected_reset = {9: 13164, 10: 13024, 11: 13364, 12: 13049, 13: 13101, 14: 13121}
        protected = {122, 937, 679, 629, 716, 748, 893, 812, 791, 792, 793}
        for res, prof in self.profiles.items():
            with self.subTest(resource=res):
                spawns = prof['regular_spawn_groups']
                resets = prof['regular_spawn_reset_groups']
                wipes = prof['regular_room_wipe_groups']
                companions = prof['regular_family_companions']
                self.assertGreaterEqual(len(spawns), 30)
                self.assertEqual([r['source_group'] for r in resets], [expected_reset[res]])
                self.assertGreaterEqual(len(wipes), 18)
                self.assertTrue(companions)
                for g in spawns:
                    self.assertEqual(g['flags'] & 0x1e, 0)
                    expected_off = g['offset'] + 16
                    for c in g['conditions']:
                        self.assertEqual(c['offset'], expected_off)
                        expected_off += c['size']
                    self.assertEqual(expected_off, g['action_offset'])
                for w in wipes:
                    self.assertFalse(set(w['destroys']) & protected)
                # Every active regular marker enemy OI is covered by a wipe group,
                # and every regular source root has an automatic visual sprite mapping.
                wiped_ois = {oi for w in wipes for oi in w['destroys']}
                vis_map = prof['regular_visual_by_root']
                for m in prof['markers']:
                    self.assertIn(m['enemy_oi'], wiped_ois)
                    root_key = str(m.get('source_root_oi', m['enemy_oi']))
                    self.assertIn(root_key, vis_map)

    def test_regular_enemy_respawn_and_map_reentry_never_insta_kills_fresh_mobs(self):
        mob_id = 'sha256:test/frame:13/instance:2460/hp:1477'
        boss_id = 'boss:3095:100:200:6'
        world = HostWorldRuntime('session', {13: {mob_id, boss_id}})
        world.presence('host', 13, 1)
        world.presence('client', 13, 1)
        world.observe(13, [{'id': mob_id, 'hp': 282, 'x': 12720, 'y': 736, 'state': 'alive'}], allow_regular_respawn=True)
        # Client kills the cannon mob
        world.observe(13, [{'id': mob_id, 'hp': 0, 'x': 12720, 'y': 736, 'state': 'dead'}], allow_regular_respawn=True)
        self.assertEqual(world.reconciliation_required(13), [])
        # Same-map room re-entry: Host natively respawns the mob at full HP -> accepted cleanly, no reconciliation kill!
        world.observe(13, [{'id': mob_id, 'hp': 282, 'x': 12720, 'y': 736, 'state': 'alive'}], allow_regular_respawn=True)
        self.assertEqual(world.reconciliation_required(13), [])
        snap = {r['id']: r for r in world.snapshot_entities(13)}
        self.assertEqual(snap[mob_id]['hp'], 282)
        self.assertFalse(snap[mob_id]['dead'])

        # Kill mob and boss, then both players travel to another map and return:
        world.observe(13, [
            {'id': mob_id, 'hp': 0, 'x': 12720, 'y': 736, 'state': 'dead'},
            {'id': boss_id, 'hp': 0, 'x': 100, 'y': 200, 'state': 'dead'},
        ], allow_regular_respawn=True)
        # Snapshot omits vanished dead regular mobs when regular_spawn_groups is active:
        cfg = {'markers': [{'id': mob_id, 'coop_enabled': True, 'capabilities': {'phases': True}}],
               'boss_markers': [{'id': boss_id, 'coop_enabled': True, 'capabilities': {'phases': True}}],
               'regular_spawn_groups': [{'source_group': 26930}]}
        snap_filtered = shared_snapshot_entities(world, 13, cfg, [])
        self.assertEqual([r['id'] for r in snap_filtered], [boss_id])

        # Map becomes empty -> clear_regular_entities removes regular mob while keeping boss intact:
        removed = world.clear_regular_entities(13)
        self.assertEqual(removed, 1)
        remaining = {r['id']: r for r in world.snapshot_entities(13)}
        self.assertNotIn(mob_id, remaining)
        self.assertIn(boss_id, remaining)
        self.assertTrue(remaining[boss_id]['dead'])

    def test_non_q3_regular_enemy_roots_and_spawn_markers_route_in_extra_groups(self):
        for res in range(9, 15):
            with self.subTest(resource=res):
                base = compile_target_config(DAT, res, game=self.game)
                boss = compile_boss_target_groups(DAT, res, game=self.game)
                extra = compile_regular_non_q3_target_groups(DAT, res, game=self.game)
                base_off = {r['offset'] for r in base['groups']}
                boss_off = {r['offset'] for r in boss['groups']}
                extra_off = {r['offset'] for r in extra['groups']}
                self.assertGreater(len(extra['groups']), 100)
                # Multi-part regular roots (e.g. Bat OI 785 whose ForEach runs before
                # Q3 hurtbox OI 1613 is selected) MUST appear in extra_groups even when
                # their Q3 hurtbox also appears later in the same group.
                self.assertTrue(extra_off & base_off)
                self.assertFalse(extra_off & boss_off)
                all_ois = {oi for r in extra['groups'] for oi in r['selectors']}
                self.assertIn(785, all_ois)
                self.assertFalse(all_ois & set(BOSS_ROUTING_OIS))
                if res in (12, 14):
                    self.assertTrue({1430, 1431} <= all_ois)
                oil_map = {oi: i for i, oi in enumerate(sorted(all_ois | {781}))}
                bound = bind_target_config(base, oil_map, boss_groups=boss['groups'], extra_groups=extra['groups'])
                self.assertEqual(len(bound['extra_groups']), len(extra['groups']))

    def test_regular_hitboxes_and_av_pos_compiled_for_bat_and_all_maps(self):
        for res in range(9, 15):
            with self.subTest(resource=res):
                prof = compile_profile(DAT, res, all_families=True, game=self.game)
                hb_map = prof.get('regular_hitboxes_by_root') or {}
                av_map = prof.get('regular_av_pos_by_root') or {}
                self.assertIn('785', hb_map)
                self.assertIn(785, hb_map['785'])
                self.assertEqual(av_map.get('785'), [23, 24])
                self.assertGreaterEqual(len(hb_map), 10)


if __name__ == '__main__':
    unittest.main()
