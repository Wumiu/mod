"""Offline unit tests for all 10 normal Boss profiles, dual-side down policy, Boss target gate, and sandbox Boss warp."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DAT = ROOT / 'Blood root.dat'
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import boss_warp
from tools import trial_launcher_model as launcher_model
from tools.enemy_target_profile import PRIVATE_ACTORS
from tools.fusion_chunks import GameFile
from tools.normal_boss_profile import (
    NORMAL_BOSS_SPECS,
    compile_boss_down_policy,
    compile_normal_bosses,
)
from tools.run_original_role_trial import shared_enemy_ids
from tools.target_profile import (
    BOSS_MAIN_OIS,
    BOSS_PROJECTILE_OIS,
    BOSS_ROUTING_OIS,
    BOSS_VISUAL_OIS,
    BOSS_VISUAL_TO_MAIN,
    bind_target_config,
    compile_boss_target_groups,
    compile_target_config,
)


class NormalBossProfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frames = {}
        cls.bosses = []
        cls.down_policies = {}
        with GameFile(DAT) as game:
            for frame in game.frames(range(9, 15)):
                r = frame['index']
                cls.frames[r] = frame
                cls.bosses.extend(compile_normal_bosses(frame))
                cls.down_policies[r] = compile_boss_down_policy(frame)

    def test_all_ten_normal_bosses_compile_without_knockdown_rescue(self):
        expected = {spec['boss_id'] for spec in NORMAL_BOSS_SPECS}
        self.assertEqual(len(self.bosses), 10)
        self.assertEqual({b['boss_id'] for b in self.bosses}, expected)
        for boss in self.bosses:
            with self.subTest(boss_id=boss['boss_id']):
                self.assertFalse(boss['has_knockdown_rescue'])
                self.assertEqual(boss['initialization_av'], 12)
                self.assertTrue(boss['combat_birth_groups'])
                self.assertTrue(boss['attack_groups'])
                self.assertIn(boss['visual_oi'], boss['companion_ois'])
                self.assertIn(boss['hp_carrier_oi'], boss['companion_ois'])
                self.assertTrue(boss['leave_room_jump_groups'])
                for atk in boss['attack_groups']:
                    self.assertIsNone(atk['encounter_id'])
                    self.assertEqual(atk['normal_boss_id'], boss['boss_id'])
                    self.assertFalse(set(atk['actor_ois']) & PRIVATE_ACTORS)
                    self.assertTrue(atk['created'])
        by_id = {b['boss_id']: b for b in self.bosses}
        self.assertEqual({g['source_group'] for g in by_id['reaper']['dormant_reset_groups']}, {13156, 15940, 15941})
        self.assertEqual({g['source_group'] for g in by_id['rapier']['dormant_reset_groups']}, {15110})
        self.assertEqual({g['source_group'] for g in by_id['yuris-r13']['dormant_reset_groups']}, {13256})
        for bid in ('reaper', 'rapier', 'yuris-r13'):
            masked = {g['source_group'] for g in by_id[bid]['client_mask_groups']}
            dormant = {g['source_group'] for g in by_id[bid]['dormant_reset_groups']}
            self.assertTrue(dormant.issubset(masked))
        # OI 946 (魔装割れ) stagger/defeat transitions and zero-HP defeat groups must
        # never be masked on Client, otherwise defeated Bosses freeze before AV[19]=1000
        # instead of returning to their post-defeat talkable NPC pose.
        expected_unmasked_defeat = {
            'rapier': {15434, 15435, 15447},
            'mage': {21171, 21172, 21184},
            'succubus': {15573, 15574, 15586},
            'thief': {23582, 23583, 23584, 23598},
            'reaper': {16236, 16237, 16249},
            'yuris-r13': {19720, 19721, 19722, 19736, 19929},
            'water-spirit': {23504, 23505, 23517},
            'yuris-r14': {19956, 19957, 19958, 19972, 20189},
            'queen-shadow': {27590, 27591, 27592, 27606},
            'bloated-root': {22443},
        }
        for bid, defeat_groups in expected_unmasked_defeat.items():
            masked = {g['source_group'] for g in by_id[bid]['client_mask_groups']}
            atk_ois = {c['oi'] for g in by_id[bid]['attack_groups'] for c in g['created']}
            self.assertNotIn(946, atk_ois, msg=bid)
            self.assertNotIn(925, atk_ois, msg=bid)
            self.assertTrue(defeat_groups.isdisjoint(masked), msg=(bid, defeat_groups & masked))
        # Companion-parented projectiles on late-game Bosses must be synced & masked on Client,
        # while cosmetic dust puffs (OI 925) and zero-HP death flames (G22444..22447) stay local.
        expected_companion_attacks = {
            'water-spirit': {23378, 23379, 23383, 23384, 23388, 23389, 23393, 23394},
            'queen-shadow': {27559, 27560, 27561, 27562},
            'bloated-root': {22483, 22505, 22507, 22508, 22557, 22558},
        }
        for bid, expected_groups in expected_companion_attacks.items():
            atk_groups = {g['source_group'] for g in by_id[bid]['attack_groups']}
            masked = {g['source_group'] for g in by_id[bid]['client_mask_groups']}
            self.assertTrue(expected_groups.issubset(atk_groups), msg=(bid, expected_groups - atk_groups))
            self.assertTrue(expected_groups.issubset(masked), msg=(bid, expected_groups - masked))
        br_masked = {g['source_group'] for g in by_id['bloated-root']['client_mask_groups']}
        self.assertTrue({22444, 22445, 22446, 22447, 22514, 22545}.isdisjoint(br_masked))
        # R14 Yuris (洩光羽根之剣士) creates secondary visual model OI 3387 in child init groups
        # G18971/G18974; they must stay unmasked on Client, 3387 must be in companion_ois, and
        # 3387-parented attacks must be replicated.
        y14 = by_id['yuris-r14']
        self.assertIn(3387, y14['companion_ois'])
        self.assertTrue({18971, 18974}.issubset(set(y14['companion_init_groups'])))
        y14_masked = {g['source_group'] for g in y14['client_mask_groups']}
        y14_atk = {g['source_group'] for g in y14['attack_groups']}
        self.assertTrue({18971, 18974}.isdisjoint(y14_masked))
        self.assertTrue({18971, 18974}.isdisjoint(y14_atk))
        self.assertTrue({19056, 19246, 19574, 20114}.issubset(y14_atk))
        self.assertTrue({19056, 19246, 19574, 20114}.issubset(y14_masked))
        # Bloated Root AV[4]-linked blood roots (1861/1866) belong in companion_ois.
        self.assertTrue({1861, 1866}.issubset(set(by_id['bloated-root']['companion_ois'])))
        # Succubus Phase-2 visual toggle lives in config_oi 2120 AV[40].
        self.assertEqual(by_id['succubus']['form_av'], 40)
        # All 9 humanoid Bosses write subpixel position AV[23]/AV[24] -> hoX/hoY every tick;
        # stationary Bloated Root has no subpixel position AVs but owns camera room-wipe G22421.
        for bid, boss in by_id.items():
            if bid == 'bloated-root':
                self.assertIsNone(boss['pos_av_x'])
                self.assertIsNone(boss['pos_av_y'])
                self.assertEqual({g['source_group'] for g in boss['room_wipe_destroy_groups']}, {22421})
            else:
                self.assertEqual(boss['pos_av_x'], 23, msg=bid)
                self.assertEqual(boss['pos_av_y'], 24, msg=bid)
                self.assertEqual(boss['room_wipe_destroy_groups'], [], msg=bid)
            for row in boss['client_mask_groups'] + boss['leave_room_jump_groups'] + boss['non_combat_birth_groups'] + boss['room_wipe_destroy_groups']:
                self.assertTrue(row.get('never_conditions'), msg=(bid, row['source_group']))
                for nc in row['never_conditions']:
                    self.assertGreaterEqual(nc['size'], 16, msg=(bid, row['source_group']))
        self.assertEqual(by_id['yuris-r14']['alt_visual_oi'], 3387)
        self.assertEqual(by_id['succubus']['alt_visual_oi'], 2143)
        self.assertEqual(by_id['water-spirit']['alt_visual_oi'], 3099)
        # OR-separated Boss rematch births (G13440, G13245) and leave-room jump (G13454)
        # must export EVERY OR-branch start so Never patching seals all branches.
        y14_g13440 = next(g for g in by_id['yuris-r14']['client_mask_groups'] if g['source_group'] == 13440)
        self.assertEqual(len(y14_g13440['never_conditions']), 2)
        qs_g13245 = next(g for g in by_id['queen-shadow']['client_mask_groups'] if g['source_group'] == 13245)
        self.assertEqual(len(qs_g13245['never_conditions']), 2)
        y14_g13454 = next(g for g in by_id['yuris-r14']['leave_room_jump_groups'] if g['source_group'] == 13454)
        self.assertEqual(len(y14_g13454['never_conditions']), 4)

    def test_down_policy_covers_all_eleven_bosses_and_excludes_or_combat(self):
        all_policies = {}
        for r, policy in self.down_policies.items():
            self.assertEqual(policy['char_stats_oi'], 678)
            self.assertEqual(policy['keep_fighting_flag'], 4)
            self.assertIsInstance(policy['return_to_statue_group']['source_group'], int)
            all_policies.update(policy['p1_down_stop_groups'])
        self.assertEqual(len(all_policies), 11)
        # Blood Knight rescue prelude groups must never be added to p1_down_stop_groups.
        bk_groups = {g['source_group'] for g in all_policies['blood-knight']}
        self.assertEqual(bk_groups, {13551, 13552})
        self.assertTrue(bk_groups.isdisjoint({13590, 13605, 13763, 13764}))
        # Spot-check exact stop sets and verify OR-mixed combat groups were filtered out.
        self.assertEqual({g['source_group'] for g in all_policies['rapier']}, {15147, 15148})
        self.assertEqual({g['source_group'] for g in all_policies['mage']}, {20604, 20608, 20609})
        self.assertEqual({g['source_group'] for g in all_policies['yuris-r13']}, {18874, 18875})
        self.assertEqual({g['source_group'] for g in all_policies['yuris-r14']}, {19050, 19051})
        self.assertEqual({g['source_group'] for g in all_policies['queen-shadow']}, {27285, 27286, 27660, 27664})
        self.assertEqual({g['source_group'] for g in all_policies['water-spirit']}, {23278})
        self.assertEqual({g['source_group'] for g in all_policies['bloated-root']}, set())

    def test_boss_target_groups_disjoint_and_cover_routing_ois(self):
        for r in range(9, 15):
            q3 = compile_target_config(DAT, r)
            boss_gate = compile_boss_target_groups(DAT, r)
            q3_offsets = {row['offset'] for row in q3['groups']}
            boss_offsets = {row['offset'] for row in boss_gate['groups']}
            self.assertTrue(boss_offsets)
            self.assertTrue(q3_offsets.isdisjoint(boss_offsets))
            for row in boss_gate['groups']:
                self.assertTrue(row['selectors'])
                self.assertTrue(set(row['selectors']).issubset(BOSS_ROUTING_OIS))
                # No Boss group may keep both a visual_oi and its paired main_oi (prevents false ambiguity).
                sel_set = set(row['selectors'])
                for vis_oi in sel_set:
                    self.assertNotIn(BOSS_VISUAL_TO_MAIN.get(vis_oi), sel_set)
            oil_map = {oi: idx for idx, oi in enumerate(sorted(set(q3['groups'][0]['selectors']) | set(BOSS_ROUTING_OIS)))}
            # Ensure every Q3 selector is mapped so bind_target_config succeeds.
            for row in q3['groups']:
                for oi in row['selectors']:
                    oil_map.setdefault(oi, len(oil_map) + 100)
            bound = bind_target_config(q3, oil_map, boss_groups=boss_gate['groups'])
            self.assertEqual(len(bound['boss_groups']), len(boss_gate['groups']))
            self.assertTrue(set(BOSS_MAIN_OIS).issubset(BOSS_ROUTING_OIS))
            self.assertTrue(set(BOSS_VISUAL_OIS).issubset(BOSS_ROUTING_OIS))
            self.assertTrue(set(BOSS_PROJECTILE_OIS).issubset(BOSS_ROUTING_OIS))
        # Spot-check R12 Reaper dash velocity group (G16380, uses 122 opcode 25) and projectile pillars (G16636, OI 2788).
        r12_boss = compile_boss_target_groups(DAT, 12)
        r12_offsets = {row['offset'] for row in r12_boss['groups']}
        r12_groups = self.frames[12]['events']['groups']
        self.assertIn(r12_groups[16380]['runtime_offset'], r12_offsets)
        self.assertIn(r12_groups[16636]['runtime_offset'], r12_offsets)

    def test_shared_enemy_ids_admits_normal_boss_records(self):
        cfg = {
            'markers': [],
            'encounters': [],
            'normal_bosses': [{'boss_id': 'rapier', 'main_oi': 1326}],
            'normal_boss_events': True,
        }
        observed = [
            {'id': 'dynamic:boss:rapier:native:15100:100:0', 'oi': 1326, 'spawn': {'kind': 'normal_boss'}},
            {'id': 'dynamic:boss:rogue:native:1:1:0', 'oi': 9999, 'spawn': {'kind': 'normal_boss'}},
        ]
        admitted = shared_enemy_ids(None, 9, cfg, observed)
        self.assertEqual(admitted, {'dynamic:boss:rapier:native:15100:100:0'})

    def test_world_runtime_accepts_normal_boss_and_boss_marker_provenance(self):
        from coop.role_world import HostWorldRuntime
        world = HostWorldRuntime('w1', {13: {'boss:812:1836:3008:6'}})
        world.bind_native_execution(13, 1)
        world.presence('host', 13, 1)
        boss_row = {
            'id': 'dynamic:boss:water-spirit:native:15165:3800000:0',
            'oi': 3294,
            'x': 31200,
            'y': 980,
            'hp': 4200,
            'phase': 1,
            'state': 'alive',
            'spawn': {
                'kind': 'normal_boss',
                'parent_id': 'water-spirit',
                'event_point': 'native:15165:3800000',
                'ordinal': 0,
                'generation': 1,
            },
        }
        marker_row = {
            'id': 'boss:812:1836:3008:6',
            'oi': 812,
            'x': 1836,
            'y': 3008,
            'hp': 1500,
            'phase': 0,
            'state': 'alive',
        }
        world.observe(13, [boss_row, marker_row])
        snap = {row['id']: row for row in world.snapshot_entities(13)}
        self.assertEqual(snap[boss_row['id']]['x'], 31200)
        self.assertEqual(snap[marker_row['id']]['hp'], 1500)

    def test_all_eleven_bosses_export_external_attacks_hitboxes_and_sync_projectiles(self):
        from tools.encounter_profile import blood_knight_profile, encounter_boss_sync, encounter_extra_attacks

        by_id = {b['boss_id']: b for b in self.bosses}
        # External-parented Boss attacks (748 / 65535) must be captured & masked on Client:
        expected_external = {
            'water-spirit': {23440, 23441},
            'mage': {20618, 20619},
            'succubus': {15424},
            'yuris-r14': {19245, 20104, 20115, 20116, 20258},
        }
        for bid, groups in expected_external.items():
            atk_by_group = {g['source_group']: g for g in by_id[bid]['attack_groups']}
            masked = {g['source_group'] for g in by_id[bid]['client_mask_groups']}
            self.assertTrue(groups.issubset(atk_by_group), msg=(bid, groups - set(atk_by_group)))
            self.assertTrue(groups.issubset(masked), msg=(bid, groups - masked))
        # Water Spirit G23440/G23441 create 2509 at 748 then move Y to ceiling 2466.AV[2]+64 -> keep_group_y=True!
        ws_atks = {g['source_group']: g for g in by_id['water-spirit']['attack_groups']}
        for gid in (23440, 23441):
            self.assertTrue(ws_atks[gid].get('keep_group_y'), msg=gid)
            self.assertIn(2509, [c['oi'] for c in ws_atks[gid]['created']])
        # Every normal Boss exports contact/melee hitbox OIs; Water Spirit exports 2503 + tracked 2509 sword:
        for bid, boss in by_id.items():
            self.assertTrue(boss.get('attack_hitbox_ois'), msg=bid)
            self.assertIsInstance(boss.get('sync_projectile_ois'), dict)
        self.assertIn(2503, by_id['water-spirit']['attack_hitbox_ois'])
        ws_proj = by_id['water-spirit']['sync_projectile_ois']
        self.assertIn('2509', ws_proj)
        self.assertEqual((ws_proj['2509']['pos_av_x'], ws_proj['2509']['pos_av_y']), (23, 24))
        self.assertEqual(
            by_id['bloated-root']['articulated_visual_ois'],
            [1857, 1860, 1861, 1862, 1863, 1864, 1866, 1880],
        )

        # R10 Blood Knight: 30 auxiliary attack groups + hitbox 792 + synced projectiles (829, 1205):
        r10_frame = self.frames[10]
        encounters = [blood_knight_profile(r10_frame)]
        extra = encounter_extra_attacks(r10_frame, encounters)
        extra_by_group = {g['source_group']: g for g in extra}
        self.assertEqual(len(extra), 30)
        self.assertTrue({13621, 13651, 13682, 13683, 13786, 13807, 13818}.issubset(extra_by_group))
        self.assertTrue(extra_by_group[13786].get('keep_group_x'))
        self.assertTrue(extra_by_group[13786].get('keep_group_y'))
        boss_sync = encounter_boss_sync(r10_frame, encounters, extra)
        self.assertEqual(len(boss_sync), 1)
        bk_sync = boss_sync[0]
        self.assertEqual(bk_sync['encounter_id'], 'blood-knight')
        self.assertEqual(bk_sync['attack_hitbox_ois'], [792])
        bk_proj_ois = set(bk_sync['sync_projectile_ois'])
        self.assertTrue({'829', '1205'}.issubset(bk_proj_ois))

    def test_fresh_save_boss_intro_cutscenes_are_masked_while_post_defeat_dialogues_stay_unmasked(self):
        by_id = {b['boss_id']: b for b in self.bosses}
        expected_intros = {
            'rapier': ({13225, 13246}, [512, 8]),
            'mage': ({13304, 13306}, [536, 10]),
            'yuris-r13': ({13157, 13159}, [526, 5]),
            'queen-shadow': ({13292, 13294}, [540, 2]),
            'yuris-r14': ({13315, 13317}, [532, 7]),
        }
        for bid, boss in by_id.items():
            intro_groups = {g['source_group'] for g in boss['intro_cutscene_groups']}
            masked = {g['source_group'] for g in boss['client_mask_groups']}
            if bid in expected_intros:
                exp_groups, exp_settled = expected_intros[bid]
                self.assertEqual(intro_groups, exp_groups, msg=bid)
                self.assertEqual(boss['intro_settled_global'], exp_settled, msg=bid)
                self.assertTrue(exp_groups.issubset(masked), msg=(bid, exp_groups - masked))
                for row in boss['intro_cutscene_groups']:
                    self.assertTrue(row.get('never_conditions'), msg=(bid, row['source_group']))
            else:
                self.assertEqual(intro_groups, set(), msg=bid)
                self.assertIsNone(boss['intro_settled_global'], msg=bid)
        # Post-defeat cutscenes and ending/credits must NEVER be masked on Client:
        self.assertNotIn(15648, {g['source_group'] for g in by_id['rapier']['client_mask_groups']})
        self.assertNotIn(13191, {g['source_group'] for g in by_id['yuris-r13']['client_mask_groups']})
        self.assertNotIn(19035, {g['source_group'] for g in by_id['yuris-r14']['client_mask_groups']})


class BossWarpTests(unittest.TestCase):
    def test_catalog_and_warp_plan(self):
        self.assertEqual(len(boss_warp.BOSS_WARP_CATALOG), 11)
        expected_ids = {spec['boss_id'] for spec in NORMAL_BOSS_SPECS} | {'blood-knight'}
        self.assertEqual({row['boss_id'] for row in boss_warp.BOSS_WARP_CATALOG}, expected_ids)
        bk_first = boss_warp.warp_plan('blood-knight', 'first')
        self.assertTrue(bk_first['has_knockdown_rescue'])
        self.assertEqual(bk_first['globals'], {'499': 0, '500': 0})
        bk_rematch = boss_warp.warp_plan('blood-knight', 'rematch')
        self.assertFalse(bk_rematch['has_knockdown_rescue'])
        self.assertEqual(bk_rematch['globals'], {'499': 4, '500': 1})
        rapier_first = boss_warp.warp_plan('rapier', 'first')
        self.assertFalse(rapier_first['has_knockdown_rescue'])
        self.assertEqual(rapier_first['resource'], 9)
        with self.assertRaises(ValueError):
            boss_warp.warp_plan('unknown-boss', 'first')
        with self.assertRaises(ValueError):
            boss_warp.warp_plan('rapier', 'invalid')

    def test_succubus_rematch_uses_the_door_by_the_rematch_switch(self):
        first = boss_warp.warp_plan('succubus', 'first')
        rematch = boss_warp.warp_plan('succubus', 'rematch')
        self.assertEqual((first['door_x'], first['door_y']), (3392, 496))
        self.assertEqual((rematch['door_x'], rematch['door_y']), (3920, 312))
        self.assertEqual(rematch['globals'], {'499': 4, '500': 3, '504': 2})

    def test_verify_sandbox_pids_refuses_non_sandbox_processes(self):
        active = [{'pid': 1001, 'role': 'host'}, {'pid': 1002, 'role': 'client'}]
        verified = boss_warp.verify_sandbox_pids([1001, 1002], active)
        self.assertEqual([r['pid'] for r in verified], [1001, 1002])
        with self.assertRaises(ValueError):
            boss_warp.verify_sandbox_pids([9999], active)
        with self.assertRaises(ValueError):
            boss_warp.verify_sandbox_pids([], active)

    def test_build_boss_warp_command(self):
        cmd = launcher_model.build_boss_warp_command('python.exe', 'queen-shadow', 'rematch', [222, 333], root=ROOT)
        self.assertEqual(cmd[0], 'python.exe')
        self.assertTrue(cmd[1].endswith('boss_warp.py'))
        self.assertEqual(cmd[2:], ['--boss', 'queen-shadow', '--mode', 'rematch', '--pids', '222,333'])


if __name__ == '__main__':
    unittest.main()
