import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from coop.profile_bundle import ProfileBundle, SCHEMA, validate_player


def player(name, **changes):
    value = {'attributes': [3, 3, 3, 3, 3, 3], 'level': 2, 'hp': 311, 'max_hp': 323,
             'mp': 100.25, 'max_mp': 120, 'equipment': list(range(14)),
             'skills': ['skill:a', 'skill:b'], 'skill_rewards': [20, 0, 0, 0, 0, 0, 0],
             'currency': 123, 'inventory': {'1400': 2, '1401': 1}, 'item_state': [0] * 50,
             'pose': {'map_id': 'sha256:' + 'a' * 64 + '/area:0/room:5676', 'x': 120, 'y': 240},
             'flags': {'downed': False}}
    value.update(changes)
    return value


class ProfileBundleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.save = self.root / 'data' / 'save.sav'
        self.save.parent.mkdir(parents=True)
        self.save_bytes = bytes(range(256)) * 17 + b'blood-root'
        self.save.write_bytes(self.save_bytes)
        self.world_id = 'sha256:' + 'b' * 64
        self.world = {'map_id': 'sha256:' + 'a' * 64 + '/area:0/room:5676',
                      'epoch': 0, 'revision': 3, 'facts': ['chest:1']}
        self.bundle = ProfileBundle(self.root, self.world_id, '1')
        self.players = {'p1': player('p1'), 'p2': player('p2', level=4)}
        self.rights = {'p1': ['chest:1'], 'p2': ['chest:1']}

    def tearDown(self):
        self.temp.cleanup()

    def create(self):
        return self.bundle.create(self.players, self.world, self.save, '2',
                                  rights=self.rights)

    def test_create_writes_sidecar_and_never_changes_the_original_save(self):
        before = hashlib.sha256(self.save.read_bytes()).hexdigest()
        data = self.create()
        self.assertEqual(data['schema'], SCHEMA)
        self.assertEqual(data['save']['slot'], '2')
        self.assertEqual(data['save']['sha256'], before)
        self.assertEqual(self.save.read_bytes(), self.save_bytes)
        self.assertTrue(self.bundle.exists())
        self.assertTrue(self.bundle.assert_original_untouched(self.save))
        self.assertEqual(self.bundle.load()['players']['p2']['level'], 4)

    def test_commit_is_atomic_revisioned_and_keeps_previous_generation(self):
        self.create()
        changed = {'p1': player('p1', hp=300), 'p2': player('p2', level=5, hp=400, max_hp=400)}
        result = self.bundle.commit(changed, {**self.world, 'revision': 4}, expected_revision=0,
                                    original_save=self.save)
        self.assertTrue(result['save_untouched'])
        self.assertEqual(result['bundle']['revision'], 1)
        self.assertEqual(result['bundle']['generation'], 2)
        self.assertTrue(self.bundle.backup.exists())
        self.assertEqual(self.bundle.load()['players']['p1']['hp'], 300)
        self.assertEqual(self.save.read_bytes(), self.save_bytes)
        with self.assertRaisesRegex(ValueError, 'stale'):
            self.bundle.commit(changed, self.world, expected_revision=0)

    def test_tampering_and_foreign_world_or_slot_are_rejected(self):
        self.create()
        data = json.loads(self.bundle.path.read_text(encoding='utf-8'))
        data['players']['p1']['hp'] = 1
        self.bundle.path.write_text(json.dumps(data), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'checksum'):
            self.bundle.load()
        with self.assertRaises((ValueError, FileNotFoundError)):
            ProfileBundle(self.root, 'sha256:' + 'c' * 64, '1').load()
        with self.assertRaises((ValueError, FileNotFoundError)):
            ProfileBundle(self.root, self.world_id, '2').load()

    def test_external_save_change_is_detected_but_never_rewritten(self):
        self.create()
        self.save.write_bytes(b'changed-by-the-game')
        self.assertFalse(self.bundle.assert_original_untouched(self.save))
        result = self.bundle.commit(self.players, self.world, original_save=self.save)
        self.assertFalse(result['save_untouched'])
        self.assertEqual(self.save.read_bytes(), b'changed-by-the-game')

    def test_reconnect_resumes_pose_and_new_session_is_a_late_join(self):
        self.create()
        self.bundle.begin_session('session-1', ('p1', 'p2'))
        same = self.bundle.join('p2', 'session-1')
        self.assertTrue(same['reconnect'])
        self.assertTrue(same['pose_resume'])
        self.assertEqual(same['profile']['pose']['x'], 120)
        late = self.bundle.join('p2', 'session-2')
        self.assertTrue(late['late_join'])
        self.assertFalse(late['pose_resume'])
        self.assertIn('chest:1', late['rights'])
        self.bundle.end_session('session-1')
        with self.assertRaises(ValueError):
            self.bundle.end_session('session-1')
        with self.assertRaises(ValueError):
            self.bundle.begin_session('session-2', ('p1', 'p1'))

    def test_switch_slot_returns_another_bundle_without_mutating_this_one(self):
        self.create()
        other = ProfileBundle(self.root, self.world_id, '2')
        other.create({'p1': player('p1', level=7), 'p2': player('p2', level=8)},
                     self.world, self.save, '2', rights={'p1': [], 'p2': []})
        selected = self.bundle.switch_slot('2')
        self.assertEqual(selected['slot'], '2')
        self.assertEqual(selected['players']['p1']['level'], 7)
        self.assertEqual(self.bundle.load()['players']['p1']['level'], 2)
        fourth = ProfileBundle(self.root, self.world_id, '4')
        fourth.create(self.players, self.world, self.save, '4')
        self.assertEqual(self.bundle.switch_slot('4')['save']['slot'], '4')
        with self.assertRaises(ValueError):
            self.bundle.switch_slot('5')

    def test_v1_bundle_migrates_unknown_new_fields_without_rewriting_disk(self):
        legacy = self.create()
        legacy['schema'] = 'bloodroot.coop_profile_bundle.v1'
        for profile in legacy['players'].values():
            for name in ('currency', 'skill_rewards', 'item_state'):
                profile.pop(name)
        legacy['checksum'] = self.bundle._checksum(legacy)
        self.bundle.path.parent.mkdir(parents=True, exist_ok=True)
        self.bundle.path.write_text(json.dumps(legacy), encoding='utf-8')
        before = self.bundle.path.read_bytes()
        loaded = self.bundle.load()
        self.assertEqual(loaded['schema'], SCHEMA)
        for profile in loaded['players'].values():
            self.assertIsNone(profile['currency'])
            self.assertIsNone(profile['skill_rewards'])
            self.assertIsNone(profile['item_state'])
        self.assertEqual(self.bundle.path.read_bytes(), before)

    def test_player_validation_rejects_out_of_bounds_and_missing_fields(self):
        bad = player('p1', attributes=[0, 1, 1, 1, 1, 1])
        with self.assertRaises(ValueError):
            validate_player('p1', bad)
        with self.assertRaises(ValueError):
            validate_player('p1', player('p1', hp=999))
        with self.assertRaises(ValueError):
            validate_player('p1', player('p1', equipment=[1] * 13))
        with self.assertRaises(ValueError):
            validate_player('p3', player('p3'))
        with self.assertRaises(ValueError):
            self.bundle.create({'p1': player('p1')}, self.world, self.save, '2')
        with self.assertRaises(ValueError):
            self.bundle.create(self.players, self.world, self.save, '9')

    def test_graduation_save_level_is_accepted_up_to_the_audited_cap(self):
        # Level = sum(six attributes) - 5; the original cap is 6*99-5 = 589, not 99.
        for level in (127, 589):
            validate_player('p1', player('p1', level=level, attributes=[99] * 6))
        with self.assertRaises(ValueError):
            validate_player('p1', player('p1', level=590))

    def test_inventory_keys_use_the_aligned_runtime_bank_range(self):
        validate_player('p1', player('p1', inventory={'1399': 1, '1548': 2}))
        for key in ('1398', '1549'):
            with self.assertRaises(ValueError):
                validate_player('p1', player('p1', inventory={key: 1}))

    def test_create_refuses_to_overwrite_an_existing_slot(self):
        self.create()
        with self.assertRaises(FileExistsError):
            self.create()


if __name__ == '__main__':
    unittest.main()
