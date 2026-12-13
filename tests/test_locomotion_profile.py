from copy import deepcopy
from pathlib import Path
import unittest

from tools.fusion_chunks import GameFile
from tools.gameplay_frames import template_profile
from tools.locomotion_profile import profile

ROOT = Path(__file__).resolve().parents[1]


class LocomotionSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with GameFile(ROOT/'Blood root.dat') as game:
            cls.frames = [(f, template_profile(f, game.objects)['platform_oi'])
                          for f in game.frames(range(9, 15), include_instances=True)]

    def test_all_six_resources_use_the_actual_event_velocity_driver(self):
        for frame, platform in self.frames:
            with self.subTest(resource=frame['index']):
                row = profile(frame, platform)
                self.assertEqual(row['fields'], {'gravity': 9, 'jump_strength': 10})
                self.assertEqual(row['units_per_pixel'], 100)
                self.assertEqual(len(row['source_actions']['jump']), 4)

    def test_refuse_a_changed_jump_rhs_instead_of_reusing_an_editor_default(self):
        frame, platform = self.frames[0]; frame = deepcopy(frame)
        target = profile(frame, platform)['source_actions']['jump'][0]
        action = next(a for g in frame['events']['groups'] for a in g['actions'] if a['runtime_offset'] == target)
        action['parameters'][1]['expression']['tokens'][0]['alterable_index'] = 11
        with self.assertRaisesRegex(ValueError, 'equations'): profile(frame, platform)

    def test_refuse_mfx_motion_activation(self):
        frame, platform = self.frames[0]; frame = deepcopy(frame)
        frame['events']['groups'][0]['actions'].append({'oi': platform, 'opcode': 82})
        with self.assertRaisesRegex(ValueError, 'extension ownership'): profile(frame, platform)

    def test_refuse_changed_gravity_initialization_on_an_otherwise_matching_jump(self):
        frame, platform = self.frames[0]; frame = deepcopy(frame)
        target = profile(frame, platform)['source_actions']['jump'][0]
        group = next(g for g in frame['events']['groups'] if any(a['runtime_offset'] == target for a in g['actions']))
        action = next(a for a in group['actions'] if a['oi'] == 741 and a['opcode'] == 31
                      and a['parameters'][0].get('index') == 8)
        action['parameters'][1]['expression']['tokens'][0]['alterable_index'] = 10
        with self.assertRaisesRegex(ValueError, 'initializes'): profile(frame, platform)


if __name__ == '__main__': unittest.main()
