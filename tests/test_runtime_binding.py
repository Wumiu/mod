import struct
import unittest
from unittest.mock import Mock, patch

from tools import run_original_role_trial as trial


class RuntimeBindingTests(unittest.TestCase):
    def setUp(self):
        self.process = object()
        self.game = object()
        self.profile = {'live_base': 0x400000}
        self.current = 0x12345000
        self.players = [{'oi': 122}, {'oi': 937}]

    def pool(self, players=None, stable=True):
        return {'context_stable': stable, 'objects': self.players if players is None else players}

    def test_valid_current_context_never_scans_the_process(self):
        with patch.object(trial, 'read_exact', return_value=struct.pack('<I', self.current)), \
                patch.object(trial, 'enumerate_table', return_value=self.pool()), \
                patch.object(trial, 'match_live_frame', return_value=({'index':11}, [], 0x9000)) as match, \
                patch.object(trial, 'scan_objects') as scan, \
                patch.object(trial, 'discover_runheaders') as discover:
            result = trial.bind_current_runheader(self.process, self.profile, self.game)
        self.assertEqual(result[:2], (self.current, 'current_context'))
        self.assertEqual(result[2], ({'index':11}, [], 0x9000))
        match.assert_called_once_with(self.process,self.current,self.game)
        scan.assert_not_called()
        discover.assert_not_called()

    def test_invalid_current_context_falls_back_and_validates_candidates(self):
        stale = self.current + 0x1000
        with patch.object(trial, 'read_exact', return_value=struct.pack('<I', self.current)), \
                patch.object(trial, 'enumerate_table', side_effect=[self.pool(stable=False), self.pool(stable=False), self.pool()]), \
                patch.object(trial, 'match_live_frame'), \
                patch.object(trial, 'scan_objects', return_value=['rows']) as scan, \
                patch.object(trial, 'discover_runheaders', return_value=[{'runhdr': stale}, {'runhdr': self.current}]) as discover:
            result = trial.bind_current_runheader(self.process, self.profile, self.game)
        self.assertEqual(result[:2], (self.current, 'full_process_scan'))
        scan.assert_called_once_with(self.process)
        discover.assert_called_once_with(self.process, ['rows'], require_native_table=True)

    def test_ambiguous_fallback_is_rejected(self):
        with patch.object(trial, 'read_exact', side_effect=ValueError('stale pointer')), \
                patch.object(trial, 'enumerate_table', return_value=self.pool()), \
                patch.object(trial, 'match_live_frame'), \
                patch.object(trial, 'scan_objects', return_value=[]), \
                patch.object(trial, 'discover_runheaders', return_value=[{'runhdr': self.current}, {'runhdr': self.current + 0x2000}]):
            with self.assertRaisesRegex(ValueError, 'exactly one current gameplay context'):
                trial.bind_current_runheader(self.process, self.profile, self.game)

    def test_navigation_poll_finds_gameplay_when_the_current_pointer_is_a_menu(self):
        gameplay=self.current+0x1000
        def match(process,rh,game):
            if rh==self.current:raise ValueError('current event program is not one unique verified gameplay resource')
            return {'index':10},None,0x9000
        binding={}
        with patch.object(trial,'read_exact',return_value=struct.pack('<I',self.current)), \
                patch.object(trial,'match_live_frame',side_effect=match), \
                patch.object(trial,'enumerate_table',return_value=self.pool()), \
                patch.object(trial,'bind_current_runheader',return_value=(gameplay,'full_process_scan',({'index':10},None,0x9000)))as discover:
            self.assertEqual(trial.current_map_resource(self.process,self.profile,self.game,binding),(10,None))
            self.assertEqual(binding['runheader'],gameplay)
            self.assertEqual(trial.current_map_resource(self.process,self.profile,self.game,binding),(10,None))
        self.assertEqual(discover.call_count,1,'verified gameplay hint avoids a full scan on every poll')

    def test_navigation_poll_discovers_the_replacement_after_travel_retires_its_hint(self):
        retired=self.current+0x1000;replacement=self.current+0x2000
        binding={'runheader':retired}
        def match(process,rh,game):
            if rh!=replacement:raise ValueError('not a gameplay program')
            return {'index':12},None,0x9000
        with patch.object(trial,'read_exact',return_value=struct.pack('<I',self.current)), \
                patch.object(trial,'match_live_frame',side_effect=match), \
                patch.object(trial,'enumerate_table',return_value=self.pool(stable=False)), \
                patch.object(trial,'bind_current_runheader',return_value=(replacement,'full_process_scan',({'index':12},None,0x9000))):
            self.assertEqual(trial.current_map_resource(self.process,self.profile,self.game,binding),(12,None))
        self.assertEqual(binding['runheader'],replacement)

    def test_navigation_poll_does_not_guess_when_fallback_is_ambiguous(self):
        with patch.object(trial,'read_exact',return_value=struct.pack('<I',self.current)), \
                patch.object(trial,'match_live_frame',side_effect=ValueError('not gameplay')), \
                patch.object(trial,'bind_current_runheader',side_effect=ValueError('two gameplay contexts')):
            resource,reason=trial.current_map_resource(self.process,self.profile,self.game)
        self.assertIsNone(resource);self.assertIn('two gameplay contexts',reason)

    def test_app_table_locates_inner_gameplay_without_heap_scan_when_outer_shell_is_current(self):
        outer_rh = 0x11000000
        gameplay_rh = 0x1AF99000
        outer_app, gameplay_app = 0x01168000, 0x01190000
        outer_frame, gameplay_frame = 0x12000000, 0x12265E40
        app_array = 0x01500000
        mem = {
            (0x400000 + 0x9e5dc, 4): struct.pack('<I', outer_rh),
            (0x400000 + 0x9e5f0, 12): struct.pack('<iiI', 2, 10, app_array),
            (app_array, 8): struct.pack('<II', outer_app, gameplay_app),
            (outer_app + 0x1d8, 4): struct.pack('<I', outer_frame),
            (outer_frame + 0x7c, 4): struct.pack('<I', outer_rh),
            (gameplay_app + 0x1d8, 4): struct.pack('<I', gameplay_frame),
            (gameplay_frame + 0x7c, 4): struct.pack('<I', gameplay_rh),
        }

        def fake_read(_proc, addr, length):
            return mem[(addr, length)]

        def fake_enum(_proc, rh):
            if rh == outer_rh:
                return self.pool(players=[])
            if rh == gameplay_rh:
                return self.pool()
            raise AssertionError(f'unexpected rh {rh:#x}')

        with patch.object(trial, 'read_exact', side_effect=fake_read), \
                patch.object(trial, 'enumerate_table', side_effect=fake_enum), \
                patch.object(trial, 'match_live_frame', return_value=({'index': 10}, [], 0x26F87020)) as match, \
                patch.object(trial, 'scan_objects') as scan:
            result = trial.bind_current_runheader(self.process, self.profile, self.game, allow_full_scan=False)
        self.assertEqual(result, (gameplay_rh, 'app_table', ({'index': 10}, [], 0x26F87020)))
        match.assert_called_once_with(self.process, gameplay_rh, self.game)
        scan.assert_not_called()

    def test_mid_transition_app_table_skips_heap_scan_when_allow_full_scan_is_false(self):
        outer_rh = 0x11000000
        outer_app, gameplay_app = 0x01168000, 0x01190000
        outer_frame = 0x12000000
        app_array = 0x01500000
        mem = {
            (0x400000 + 0x9e5dc, 4): struct.pack('<I', outer_rh),
            (0x400000 + 0x9e5f0, 12): struct.pack('<iiI', 2, 10, app_array),
            (app_array, 8): struct.pack('<II', outer_app, gameplay_app),
            (outer_app + 0x1d8, 4): struct.pack('<I', outer_frame),
            (outer_frame + 0x7c, 4): struct.pack('<I', outer_rh),
            # gameplay_app m_Frame is temporarily 0 during map fade/load
            (gameplay_app + 0x1d8, 4): struct.pack('<I', 0),
        }
        with patch.object(trial, 'read_exact', side_effect=lambda _p, a, n: mem[(a, n)]), \
                patch.object(trial, 'enumerate_table', return_value=self.pool(players=[])), \
                patch.object(trial, 'scan_objects') as scan:
            with self.assertRaisesRegex(ValueError, 'expected exactly one current gameplay context'):
                trial.bind_current_runheader(self.process, self.profile, self.game, allow_full_scan=False)
        scan.assert_not_called()

    def test_preflight_peer_state_preserves_live_visual_pose_for_instant_ghost(self):
        cfg = {
            'trial': 't1',
            'role': 'client',
            'frame_resource': 10,
            'dat_sha256': 'd' * 64,
            'visual': {'x': 320, 'y': 640},
            'visual_pose': {
                'x': 320, 'y': 640, 'animation': 12, 'direction': 16,
                'frame': 2, 'scale_x': 1.0, 'scale_y': 1.0, 'angle': 0.0,
            },
        }
        seed = trial.preflight_peer_state(cfg, 2)
        self.assertEqual(seed['pose']['animation'], 12)
        self.assertEqual(seed['pose']['direction'], 16)
        self.assertEqual(seed['pose']['x'], 320)
        self.assertEqual(len(seed['character']['skill_rewards']), 14)


if __name__ == '__main__':
    unittest.main()
