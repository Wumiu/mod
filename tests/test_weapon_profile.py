import json
from pathlib import Path
import unittest

from tools.weapon_profile import (ANCHORS, CONSTRUCTOR_ROOT, DEFAULT_LIMITS, EXPANDED_LIMITS,
                                  WEAPON_DATA_ROOT, compile_plan, load_boundary)

ROOT = Path(__file__).resolve().parents[1]
BOUNDARY = ROOT / '_dev/verification/native-weapon-constructor-boundary-20261028-v2.json'
DAT = ROOT / 'Blood root.dat'


class WeaponProfileTests(unittest.TestCase):
    def test_pinned_constructor_boundary(self):
        data = load_boundary(BOUNDARY)
        self.assertEqual(data['frame_resource'], 9)
        self.assertEqual(len(data['member_groups']), 40)
        self.assertEqual(len(data['native_constructors']), 9)
        self.assertEqual(data['root_group'], CONSTRUCTOR_ROOT)
        self.assertFalse(data['replay_enabled'])
        self.assertEqual(len(data['unresolved_actors']), 5)

    def test_five_anchor_templates_are_extracted_from_the_dat(self):
        plan = compile_plan(BOUNDARY, DAT, groups=335, actors=16)
        self.assertEqual(len(plan['anchors']), 5)
        self.assertEqual([row['oi'] for row in plan['anchors']], [row['oi'] for row in ANCHORS])
        self.assertEqual({row['role'] for row in plan['anchors']},
                         {'movement', 'weapon_effect', 'weapon_hitbox', 'crouch_effect', 'weapon_hitbox_2'})
        for row in plan['anchors']:
            self.assertIsInstance(row['handle'], int)
            self.assertGreaterEqual(row['layer'], 0)
        self.assertEqual(plan['constructor_root'], CONSTRUCTOR_ROOT)
        self.assertEqual(plan['weapon_data_root'], WEAPON_DATA_ROOT)

    def test_default_capacity_covers_the_40_group_constructor_but_not_335_groups(self):
        small = compile_plan(BOUNDARY, DAT, groups=40, actors=16)
        self.assertFalse(small['expanded'])
        self.assertEqual(small['limits'], DEFAULT_LIMITS)
        large = compile_plan(BOUNDARY, DAT, groups=335, actors=16)
        self.assertTrue(large['expanded'])
        self.assertEqual(large['limits'], EXPANDED_LIMITS)
        self.assertEqual(large['required'], {'members': 335, 'actors': 16, 'depth': 335})

    def test_expanded_ceiling_is_still_bounded(self):
        for groups, actors in ((513, 16), (335, 65), (0, 16), (335, 0), (1025, 16)):
            with self.assertRaises(ValueError):
                compile_plan(BOUNDARY, DAT, groups=groups, actors=actors)

    def test_anchor_identity_cannot_be_renamed(self):
        data = json.loads(BOUNDARY.read_text(encoding='utf-8-sig'))
        data['unresolved_actors'][0]['name'] = 'renamed'
        with self.assertRaisesRegex(ValueError, 'anchor identity'):
            from tempfile import NamedTemporaryFile
            with NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8') as stream:
                json.dump(data, stream)
                path = stream.name
            try:
                load_boundary(path)
            finally:
                Path(path).unlink()


if __name__ == '__main__':
    unittest.main()
