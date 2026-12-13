from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from tools.avatar_state import capture_avatar, load_avatar, save_avatar, validate_avatar
from tools.gameplay_frames import map_id
from tools.native_profile import DAT_SHA256


class AvatarContinuityTests(unittest.TestCase):
    def report(self):
        return {'config': {'dat_sha256': DAT_SHA256, 'frame_resource': 9, 'map_id': map_id(DAT_SHA256, 9)},
            'events': [{'payload': {'kind': 'complete', 'owned_remaining': 0,
                'state': {'x': 1234, 'y': 900}, 'vitals': {'restored': True, 'end_hp': 87, 'initial_hp': 311}}}]}

    def test_clean_avatar_roundtrip_keeps_health_and_pose_without_native_pointers(self):
        avatar = capture_avatar(self.report())
        self.assertEqual((avatar['hp'], avatar['x']), (87, 1234))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'avatar.json'; save_avatar(path, avatar)
            self.assertEqual(load_avatar(path), avatar)
            self.assertFalse(path.with_name('avatar.json.pending').exists())

    def test_unrestored_health_or_live_owned_objects_cannot_be_checkpointed(self):
        for change in [{'owned_remaining': 1}, {'vitals': {'restored': False}}]:
            report = self.report(); report['events'][0]['payload'].update(change)
            with self.assertRaises(ValueError): capture_avatar(report)

    def test_native_addresses_wrong_build_and_wrong_resource_cannot_enter_resume_config(self):
        avatar = capture_avatar(self.report())
        for change in [{'addr': 12345}, {'dat': 'other'}, {'frame_resource': 10}, {'hp': 1000}, {'x': True}]:
            with self.assertRaises(ValueError): validate_avatar({**avatar, **change})

    def test_overkill_is_saved_as_downed_instead_of_a_free_heal_on_the_next_map(self):
        report = self.report(); report['events'][0]['payload']['vitals']['end_hp'] = -47
        self.assertEqual(capture_avatar(report)['hp'], 0)


if __name__ == '__main__': unittest.main()
