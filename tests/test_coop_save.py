"""Offline unit tests for unified Co-op Slot persistence (coop/coop_save.py)."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from coop import coop_save
from tools import save_sandbox as sandbox


def _sample_state(level=12, hp=240, max_hp=260, mp=80, max_mp=100, currency=5000, resource=13):
    return {
        'resource': resource,
        'pose': {'x': 1234, 'y': 567, 'animation': 0, 'direction': 0, 'frame': 0, 'scale_x': 1, 'scale_y': 1, 'angle': 0},
        'character': {
            'level': level,
            'hp': hp,
            'max_hp': max_hp,
            'mp': mp,
            'max_mp': max_mp,
            'currency': currency,
            'weapon': 3,
            'category': 1,
            'attributes': [10, 8, 9, 7, 6, 5],
            'equipment': [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14],
            'skill_rewards': [1, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0],
            'inventory': [i % 5 for i in range(150)],
            'item_state': [0] * 50,
        },
    }


class CoopSaveTests(unittest.TestCase):
    def test_commit_host_save_stores_both_players_without_positions_and_snapshots_host_sandbox(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Vanilla data/save.sav must stay completely untouched
            vanilla_dir = root / 'data'
            vanilla_dir.mkdir(parents=True)
            vanilla_sav = vanilla_dir / 'save.sav'
            vanilla_sav.write_bytes(b'VANILLA_ORIGINAL')

            host_sb = sandbox.sandbox_dir('1', 'host', root)
            host_sb.mkdir(parents=True)
            (host_sb / 'save.sav').write_bytes(b'HOST_SAV_REV1')

            store = coop_save.CoopSlotStore(root, '1')
            self.assertFalse(store.exists())
            summary0 = coop_save.slot_summary('1', root=root)
            self.assertFalse(summary0['exists'])

            host_state = _sample_state(level=85, hp=640, max_hp=700, currency=99999, resource=13)
            client_state = _sample_state(level=3, hp=110, max_hp=120, currency=250, resource=13)
            receipt = store.commit_host_save(
                host_state,
                client_state,
                host_extras={'base_max_hp': 500},
                client_extras={'base_max_hp': 120},
                world_checkpoint={'world_id': 'w1', 'maps': {}},
                story_globals={'499': 4, '500': 1},
                host_sandbox_dir=host_sb,
                session_id='trial-abc',
            )
            self.assertEqual(receipt['revision'], 1)
            self.assertEqual(receipt['p1_level'], 85)
            self.assertEqual(receipt['p2_level'], 3)
            self.assertTrue(receipt['has_p2'])
            self.assertFalse(receipt['p2_reused'])
            self.assertEqual(len(receipt['host_files_copied']), 1)

            data = store.load()
            self.assertEqual(data['schema'], coop_save.SCHEMA)
            self.assertFalse(data['preserve_position'])
            self.assertEqual(data['world']['authority'], 'host')
            self.assertEqual(data['world']['story_globals'], {'499': 4, '500': 1})
            # Positions must NOT be stored on either player:
            self.assertNotIn('pose', data['players']['p1'])
            self.assertNotIn('pose', data['players']['p2'])
            self.assertEqual(data['players']['p1']['base_max_hp'], 500)
            self.assertEqual(data['players']['p2']['base_max_hp'], 120)

            # Second save while Client is absent reuses previous P2 and creates .previous backup:
            (host_sb / 'save.sav').write_bytes(b'HOST_SAV_REV2')
            receipt2 = store.commit_host_save(
                _sample_state(level=86, hp=650, max_hp=700, resource=14),
                None,
                host_extras={'base_max_hp': 510},
                host_sandbox_dir=host_sb,
                session_id='trial-abc',
            )
            self.assertEqual(receipt2['revision'], 2)
            self.assertTrue(receipt2['p2_reused'])
            self.assertEqual(receipt2['p2_level'], 3)
            self.assertTrue(store.previous_path.is_file())

            summary = coop_save.slot_summary('1', root=root)
            self.assertTrue(summary['exists'])
            self.assertEqual(summary['revision'], 2)
            self.assertEqual(summary['p1_level'], 86)
            self.assertEqual(summary['p2_level'], 3)
            self.assertTrue(summary['has_host_snapshot'])

            # Host snapshot seeds an empty host sandbox without overwriting existing saves:
            (host_sb / 'save.sav').unlink()
            seeded = store.seed_host_sandbox_if_empty()
            self.assertEqual(len(seeded), 1)
            self.assertEqual((host_sb / 'save.sav').read_bytes(), b'HOST_SAV_REV2')
            # Calling again when non-empty is a no-op:
            self.assertEqual(store.seed_host_sandbox_if_empty(), [])

            # Clearing slot removes sandbox + coop-slot.json + coop-host/, leaving vanilla data/save.sav intact:
            removed = sandbox.clear_sandbox_slot('1', root=root)
            self.assertTrue(removed)
            self.assertFalse(store.exists())
            self.assertFalse(store.host_dir.exists())
            self.assertEqual(vanilla_sav.read_bytes(), b'VANILLA_ORIGINAL')

    def test_restoration_plan_omits_pose_includes_base_max_hp_and_verifies_readback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = coop_save.CoopSlotStore(root, '2')
            store.commit_host_save(
                _sample_state(level=120, hp=900, max_hp=1000),
                _sample_state(level=99, hp=750, max_hp=800),
                host_extras={'base_max_hp': 600},
                client_extras={'base_max_hp': 520},
            )
            plan = store.restoration_plan('p2')
            self.assertEqual(plan['schema'], coop_save.RESTORE_SCHEMA)
            self.assertEqual(plan['player'], 'p2')
            kinds = {op['kind'] for op in plan['operations']}
            self.assertNotIn('native_pose', kinds)
            keys = {op['key']: op for op in plan['operations']}
            self.assertIn('base_max_hp:2', keys)
            self.assertEqual(keys['base_max_hp:2']['value'], 520)
            self.assertIn('hp', keys)
            self.assertEqual(keys['hp']['value'], 750)
            self.assertNotIn('max_hp', keys)

            readback = {op['key']: op['value'] for op in plan['operations']}
            evidence = {
                'restore_id': plan['restore_id'],
                'native_epoch': 1,
                'completed': list(plan['required_rebuild']),
                'source_groups': [100, 200],
            }
            receipt = coop_save.CoopSlotStore.verify_restoration(plan, readback, evidence)
            self.assertEqual(receipt['state'], 'applied')
            self.assertTrue(receipt['gameplay_open'])

            # Corrupted checksum is rejected on load and reported by slot_summary:
            raw = json.loads(store.path.read_text(encoding='utf-8'))
            raw['revision'] = 999
            store.path.write_text(json.dumps(raw), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'checksum'):
                store.load()
            bad_summary = coop_save.slot_summary('2', root=root)
            self.assertTrue(bad_summary['exists'])
            self.assertIsNotNone(bad_summary['error'])

    def test_identity_ids_friend_switch_backup_and_fresh_character_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            owner1 = coop_save.ensure_machine_identity(root)
            self.assertTrue(owner1.startswith('pc-'))
            self.assertEqual(coop_save.ensure_machine_identity(root), owner1)

            store = coop_save.CoopSlotStore(root, '1')
            r1 = store.commit_host_save(
                _sample_state(level=35, resource=10),
                _sample_state(level=20, resource=10),
                host_extras={'base_max_hp': 300},
                client_extras={'base_max_hp': 200},
                host_owner_id='pc-host-11111111',
                client_owner_id='pc-friendA-1111',
            )
            self.assertIsNotNone(r1['p1_character_id'])
            self.assertIsNotNone(r1['p2_character_id'])
            self.assertIsNone(r1['pre_replace_backup'])

            # Same friend matches identity & preserves character_id; different friend mismatches
            same_chk = store.check_client_identity('pc-friendA-1111')
            self.assertTrue(same_chk['has_saved_p2'])
            self.assertTrue(same_chk['matches'])
            diff_chk = store.check_client_identity('pc-friendB-2222')
            self.assertTrue(diff_chk['has_saved_p2'])
            self.assertFalse(diff_chk['matches'])

            plan_p2 = store.restoration_plan('p2')
            self.assertEqual(plan_p2['expected_owner_id'], 'pc-friendA-1111')

            # Saving with a different friend auto-writes a pre-replace backup and assigns a new character_id
            r2 = store.commit_host_save(
                _sample_state(level=36, resource=10),
                _sample_state(level=5, resource=10),
                host_extras={'base_max_hp': 305},
                client_extras={'base_max_hp': 120},
                host_owner_id='pc-host-11111111',
                client_owner_id='pc-friendB-2222',
            )
            self.assertIsNotNone(r2['pre_replace_backup'])
            self.assertTrue(Path(r2['pre_replace_backup']).is_file())
            self.assertEqual(r2['p1_character_id'], r1['p1_character_id'])
            self.assertNotEqual(r2['p2_character_id'], r1['p2_character_id'])

            # Fresh character plan builds a verified Lv.1 starter with no pose overwrite
            fresh = coop_save.fresh_character_plan('1', 'p2')
            self.assertEqual(fresh['schema'], coop_save.RESTORE_SCHEMA)
            self.assertTrue(fresh['restore_id'].startswith('coop-fresh:'))
            self.assertNotIn('expected_owner_id', fresh)
            op_map = {op['key']: op['value'] for op in fresh['operations']}
            self.assertEqual(op_map['level:62'], 1)
            self.assertEqual(op_map['base_max_hp:2'], 100)
            self.assertEqual(op_map['hp'], 100)
            self.assertEqual(op_map['currency:61'], 0)
            self.assertNotIn('native_pose', {op['kind'] for op in fresh['operations']})

    def test_rolling_auto_backups_exit_backup_and_fallback_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = coop_save.CoopSlotStore(root, '3')
            # Official statue save at Lv.10 / Lv.10
            store.commit_host_save(
                _sample_state(level=10, resource=9),
                _sample_state(level=10, resource=9),
                host_extras={'base_max_hp': 150},
                client_extras={'base_max_hp': 150},
            )
            # Rolling 3-slot auto-backups (write 4 times -> only 3 auto-*.json files exist, official stays Lv.10)
            for lv in (11, 12, 13, 14):
                store.commit_auto_backup(
                    _sample_state(level=lv, resource=10),
                    _sample_state(level=lv, resource=10),
                    host_extras={'base_max_hp': 150 + lv},
                    client_extras={'base_max_hp': 150 + lv},
                )
            auto_files = sorted(store.backups_dir.glob('auto-*.json'))
            self.assertEqual(len(auto_files), 3)
            # Official statue save must NEVER be modified by auto-backups
            self.assertEqual(store.load()['players']['p1']['level'], 10)
            self.assertEqual(store.load()['players']['p2']['level'], 10)

            # Recovery from latest_backup sees Lv.14
            latest_data, used_src = store.load_with_fallback(source='latest_backup')
            self.assertEqual(used_src, 'auto_backup')
            self.assertEqual(latest_data['players']['p2']['level'], 14)

            # Clean-exit backup records Lv.15 separately and becomes newest recovery source
            exit_rec = store.commit_exit_backup(
                _sample_state(level=15, resource=11),
                _sample_state(level=15, resource=11),
                host_extras={'base_max_hp': 200},
                client_extras={'base_max_hp': 200},
            )
            self.assertEqual(exit_rec['record_kind'], 'exit_backup')
            self.assertEqual(store.load()['players']['p1']['level'], 10)
            summary = coop_save.slot_summary('3', root=root)
            self.assertEqual(summary['auto_backup_count'], 3)
            self.assertEqual(summary['latest_backup']['kind'], 'exit_backup')
            self.assertEqual(summary['latest_backup']['p2_level'], 15)

            backup_plan = store.restoration_plan('p2', source='latest_backup')
            self.assertTrue(backup_plan['restore_id'].startswith('coop-backup:'))
            self.assertEqual({op['key']: op['value'] for op in backup_plan['operations']}['level:62'], 15)

            # Corrupting official coop-slot.json falls back cleanly via load_with_fallback
            store.path.write_text('{corrupt', encoding='utf-8')
            recovered, fallback_src = store.load_with_fallback(source='official')
            self.assertIsNotNone(recovered)
            self.assertIn(fallback_src, ('previous_backup', 'exit_backup', 'auto_backup'))


if __name__ == '__main__':
    unittest.main()
