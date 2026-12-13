from pathlib import Path
import unittest

from tools.fusion_chunks import frame_source
from tools.role_trial_profile import compile_profile
from tools.run_original_role_trial import shared_enemy_ids
from tools.wave_spawner_profile import compile_wave_spawners
from coop.static_profile import SOURCE_FILES

ROOT = Path(__file__).resolve().parents[1]
DAT = ROOT / 'Blood root.dat'


class WaveSpawnerProfileTests(unittest.TestCase):
    def test_wave_spawner_compiler_covers_all_gameplay_resources(self):
        self.assertIn('tools/wave_spawner_profile.py', SOURCE_FILES)
        for resource in range(9, 15):
            with frame_source(DAT, resource, include_instances=True) as frame:
                spawners = compile_wave_spawners(frame)
            ids = [s['spawner_id'] for s in spawners]
            self.assertIn('wave-walking-parasite', ids, f'resource {resource} missing parasite spawner')
            parasite = next(s for s in spawners if s['spawner_id'] == 'wave-walking-parasite')
            self.assertEqual(parasite['spawner_oi'], 1160)
            self.assertEqual(parasite['enemy_oi'], 1158)
            self.assertIsNone(parasite['hp_carrier_oi'])
            self.assertEqual(parasite['companion_ois'], [1159, 1615])
            self.assertEqual(parasite['initialization_av'], 12)
            self.assertEqual(parasite['despawn_flag'], 4)
            cleanup = parasite['unregister']
            self.assertEqual(cleanup['registered_ois'], [1158, 1159])
            group = frame['events']['groups'][cleanup['source_group']]
            self.assertEqual(cleanup['offset'], group['runtime_offset'])
            self.assertEqual(cleanup['action_offset'], group['actions'][0]['runtime_offset'])
            self.assertEqual([a['opcode'] for a in group['actions'][:3]], [87, 87, 24])
            self.assertEqual(parasite['copy_y_to_av'], 24)
            self.assertTrue(parasite['layer_from_player'])
            self.assertFalse(parasite['show_on_spawn'])
            self.assertEqual(len(parasite['spawn_actions']), 1)
            self.assertEqual(len(parasite['client_mask_groups']), 3)
            pt = parasite['peer_trigger']
            self.assertEqual(pt['kind'], 'proximity')
            self.assertEqual(
                (pt['max_live'], pt['charge_ticks'], pt['precharge_cap'], pt['cooldown_oi'],
                 pt['cooldown_ticks'], pt['range_x'], pt['range_y'], pt['x_jitter']),
                (2, 150, 125, 1161, 150, 320, 176, 150),
            )
            self.assertTrue(pt['triggers'])
            if resource == 11:
                self.assertEqual(ids, ['wave-walking-parasite', 'wave-corridor-mermaid'])
                mermaid = next(s for s in spawners if s['spawner_id'] == 'wave-corridor-mermaid')
                self.assertEqual(mermaid['spawner_oi'], 2528)
                self.assertEqual(mermaid['enemy_oi'], 2527)
                self.assertEqual(mermaid['hp_carrier_oi'], 1754)
                self.assertEqual(mermaid['companion_ois'], [1752, 1753, 1754, 1755])
                self.assertEqual(mermaid['initialization_av'], 12)
                self.assertIsNone(mermaid['despawn_flag'])
                self.assertTrue(mermaid['show_on_spawn'])
                self.assertEqual(mermaid['spawn_av_init'], {'12': -5})
                self.assertEqual(len(mermaid['spawn_actions']), 2)
                self.assertEqual({sa['direction'] for sa in mermaid['spawn_actions']}, {4, 6})
                self.assertEqual(
                    {sa['direction']: (sa['x_min'], sa['x_max']) for sa in mermaid['spawn_actions']},
                    {6: (-80, 280), 4: (-280, 80)},
                )
                self.assertEqual(
                    mermaid['peer_trigger'],
                    {'kind': 'corridor', 'min_x': 12704, 'max_x_av': 5, 'max_y': 1312,
                     'interval_av': 1, 'max_live_av': 2, 'live_count_av': 3,
                     'fallback_y': 1440, 'fallback_layer': 6},
                )
                self.assertEqual(len(mermaid['client_mask_groups']), 4)
            else:
                self.assertEqual(ids, ['wave-walking-parasite'])

    def test_role_trial_profile_exports_wave_spawners_and_awake_interest_types(self):
        p9 = compile_profile(DAT, 9, all_families=True)
        awake9 = set(p9['world_interest']['awake_types'])
        self.assertTrue({1158, 1159, 1615}.issubset(awake9))
        self.assertEqual([s['spawner_id'] for s in p9['wave_spawners']], ['wave-walking-parasite'])

        p11 = compile_profile(DAT, 11, all_families=True)
        awake11 = set(p11['world_interest']['awake_types'])
        self.assertTrue({1158, 1159, 1615, 2527, 1752, 1753, 1754, 1755}.issubset(awake11))
        self.assertEqual(
            [s['spawner_id'] for s in p11['wave_spawners']],
            ['wave-walking-parasite', 'wave-corridor-mermaid'],
        )

    def test_shared_enemy_ids_excludes_wave_enemies_while_keeping_encounter_dynamics(self):
        class FakeWorld:
            @staticmethod
            def encounter_summary(_res, _enc):
                return {'phase': 'combat'}

        cfg = {
            'markers': [{'id': 'static-a', 'coop_enabled': True, 'capabilities': {'phases': True}}],
            'boss_markers': [],
            'enemy_lifecycle': True,
            'encounter_events': True,
            'encounters': [{'encounter_id': 'blood-knight', 'native_plan': {'combat_ois': [812]}}],
        }
        observed = [
            {'id': 'dynamic:dynamic:blood-knight:native:13107:1310716:0', 'oi': 812,
             'spawn': {'kind': 'dynamic', 'parent_id': 'blood-knight', 'event_point': 'native:13107:1310716', 'ordinal': 0, 'generation': 1}},
            {'id': 'dynamic:wave:wave-walking-parasite:native:9803:2509388:0', 'oi': 1158,
             'spawn': {'kind': 'wave', 'parent_id': 'wave-walking-parasite', 'event_point': 'native:9803:2509388', 'ordinal': 0, 'generation': 1}},
            {'id': 'dynamic:wave:wave-corridor-mermaid:native:13644:3366742:0', 'oi': 2527,
             'spawn': {'kind': 'wave', 'parent_id': 'wave-corridor-mermaid', 'event_point': 'native:13644:3366742', 'ordinal': 0, 'generation': 1}},
        ]
        allowed = shared_enemy_ids(FakeWorld(), 10, cfg, observed)
        self.assertEqual(allowed, {'static-a', 'dynamic:dynamic:blood-knight:native:13107:1310716:0'})


if __name__ == '__main__':
    unittest.main()
