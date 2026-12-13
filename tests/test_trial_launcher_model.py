from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest

from tools.trial_launcher_model import (build_trial_command, can_start_shared, cleanup_verdict,
                                         control_phase, detect_game_pids, format_sandbox_summary,
                                         gate, new_folder, read_status, status_text,
                                         travel_follow, trial_paths, validate_options)
from tools.entry_gate import LegacyEntry


class LauncherModelTests(unittest.TestCase):
    def test_command_contains_both_pids_and_only_requested_flags(self):
        command = build_trial_command('py', 10, 20, 'out', 900, 3,
                                      {'allow_death': True, 'absorption_proof': True,
                                       'enemy_lifecycle': True, 'all_enemy_families': True,
                                       'dual_target': True, 'world_facts': True, 'boss_bars': True,
                                       'encounter_events': True})
        self.assertIn('--host-pid', command)
        self.assertEqual(command[command.index('--host-pid') + 1], '10')
        self.assertEqual(command[command.index('--client-pid') + 1], '20')
        self.assertIn('--rediscover', command)
        self.assertIn('--allow-death', command)
        self.assertIn('--absorption-proof', command)
        self.assertIn('--absorption-optional', command)
        self.assertIn('--enemy-lifecycle', command)
        self.assertIn('--all-enemy-families', command)
        self.assertIn('--dual-target', command)
        self.assertIn('--world-facts', command)
        self.assertIn('--boss-bars', command)
        self.assertIn('--encounter-events', command)
        self.assertNotIn('--client-npc-attacks', command)
        self.assertNotIn('--attack-replay', command)
        self.assertNotIn('--state-root', command)

    def test_remote_command_uses_agent_authentication_without_a_local_client_pid(self):
        remote = {'listen': '0.0.0.0', 'port': 18773, 'join_code': ' -correct-horse '}
        command = build_trial_command('py', 10, 0, 'out', 0, remote=remote)
        self.assertIn('--remote-client', command)
        self.assertEqual(command[command.index('--remote-listen') + 1], '0.0.0.0')
        self.assertEqual(command[command.index('--remote-port') + 1], '18773')
        self.assertIn('--remote-join-code=-correct-horse', command)
        self.assertNotIn('--client-pid', command)
        for change in ({'port': 0}, {'port': 65536}, {'join_code': 'short'},
                       {'join_code': ''}, {'listen': ''}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                build_trial_command('py', 10, 0, 'out', 0, remote={**remote, **change})
        with self.assertRaisesRegex(ValueError, '参数不完整'):
            build_trial_command('py', 10, 0, 'out', 0, remote={'port': 18773})

    def test_default_persistence_binds_original_save_read_only_and_passes_both_slots(self):
        from tools.trial_launcher_model import persistence_options
        with tempfile.TemporaryDirectory() as base:
            root = Path(base) / 'game' / 'mod'
            original = Path(base) / 'game' / 'data' / 'save.sav'
            original.parent.mkdir(parents=True)
            root.mkdir()
            original.write_bytes(b'original-save')
            options = persistence_options('3', root=root)
            command = build_trial_command('py', 10, 20, 'out', 0, persistence=options)
            self.assertEqual(command[command.index('--state-root') + 1], str(root))
            self.assertEqual(command[command.index('--original-save') + 1], str(original))
            self.assertEqual(command[command.index('--coop-slot') + 1], '3')
            self.assertEqual(command[command.index('--original-save-slot') + 1], '1')
            self.assertEqual(original.read_bytes(), b'original-save')
            with self.assertRaisesRegex(ValueError, '存档位'):
                persistence_options('5', root=root)
            with self.assertRaisesRegex(ValueError, '参数不完整'):
                build_trial_command('py', 10, 20, 'out', 0,
                                    persistence={'state_root': str(root)})
        with tempfile.TemporaryDirectory() as base:
            with self.assertRaisesRegex(ValueError, '不会创建或修改'):
                persistence_options('1', root=Path(base) / 'mod')

    def test_delete_coop_slot_removes_only_that_slots_sidecar_files(self):
        from tools.trial_launcher_model import delete_coop_slot
        with tempfile.TemporaryDirectory() as base:
            root = Path(base)
            original = root / 'data' / 'save.sav'
            original.parent.mkdir(parents=True)
            original.write_bytes(b'original-save')
            profiles = root / '_mod_state' / 'coop' / 'profiles'
            profiles.mkdir(parents=True)
            kept = profiles / 'profile-2.json'
            kept.write_text('keep', encoding='utf-8')
            (profiles / 'profile-1.json').write_text('gone', encoding='utf-8')
            (profiles / 'profile-1.json.previous').write_text('old', encoding='utf-8')
            world = root / '_mod_state' / 'coop' / 'world-1.sqlite3'
            world.write_bytes(b'db')
            (root / '_mod_state' / 'coop' / 'world-1.sqlite3-wal').write_bytes(b'wal')
            characters = root / '_mod_state' / 'characters'
            characters.mkdir()
            (characters / 'player2-1.json').write_text('p2', encoding='utf-8')
            (characters / 'player2-1.json.previous').write_text('p2-old', encoding='utf-8')
            removed = delete_coop_slot('1', root=root)
            self.assertEqual(len(removed), 6)
            self.assertFalse((profiles / 'profile-1.json').exists())
            self.assertFalse(world.exists())
            self.assertFalse((characters / 'player2-1.json').exists())
            self.assertEqual(kept.read_text(encoding='utf-8'), 'keep')
            self.assertEqual(original.read_bytes(), b'original-save')
            self.assertEqual(delete_coop_slot('1', root=root), [])
            with self.assertRaisesRegex(ValueError, '存档位'):
                delete_coop_slot('9', root=root)

    def test_persistence_status_distinguishes_new_restore_commit_and_failure(self):
        from tools.trial_launcher_model import persistence_text
        self.assertIn('创建新档', persistence_text({'persistence': {'enabled': True, 'slot': '2'}}))
        self.assertIn('恢复', persistence_text({'persistence': {'enabled': True, 'slot': '2', 'restored': True}}))
        committed = persistence_text({'persistence': {'enabled': True, 'slot': '2', 'generation': 4, 'revision': 3}})
        self.assertIn('各自加点', committed)
        self.assertIn('代次 4', committed)
        self.assertIn('保存错误', persistence_text({'persistence': {
            'enabled': True, 'slot': '2', 'last_error': 'original save changed'}}))

    def test_option_validation_rejects_bad_bounds_and_unsafe_absorption(self):
        self.assertTrue(validate_options(900, 4, {}))
        self.assertTrue(validate_options(0, 0, {}))
        command = build_trial_command('py', 10, 20, 'out', 0)
        self.assertEqual(command[command.index('--seconds') + 1], '0')
        self.assertEqual(command[command.index('--max-targets') + 1], '0')
        self.assertEqual(command[command.index('--checkpoint-seconds') + 1], '600')
        custom = build_trial_command('py', 10, 20, 'out', 0, checkpoint_minutes=15)
        self.assertEqual(custom[custom.index('--checkpoint-seconds') + 1], '900')
        for minutes in (0, 61, 90):
            with self.assertRaisesRegex(ValueError, '自动存档'):
                build_trial_command('py', 10, 20, 'out', 0, checkpoint_minutes=minutes)
        for seconds, targets, flags in ((10, 4, {}), (-1, 4, {}), (3601, 4, {}), (900, -1, {}), (900, 4097, {}),
                                        (900, 4, {'absorption_proof': True}),
                                        (900, 4, {'unknown': True})):
            with self.assertRaises(ValueError):
                validate_options(seconds, targets, flags)

    def test_host_projectile_mode_cannot_run_a_second_local_firing_timer(self):
        with self.assertRaises(ValueError):
            validate_options(900, 1, {'enemy_attack_replay': True, 'client_npc_attacks': True})
        command = build_trial_command('py', 10, 20, 'out', 900, 1,
                                      {'enemy_attack_replay': True, 'client_npc_attacks': False})
        self.assertIn('--enemy-attack-replay', command)
        self.assertNotIn('--client-npc-attacks', command)

    def test_folder_is_unique_and_created(self):
        with tempfile.TemporaryDirectory() as base:
            folder = new_folder(base, lambda: datetime(2026, 10, 29, 11, 0, 0, tzinfo=timezone.utc))
            self.assertTrue(folder.is_dir())
            self.assertIn('ui-20261029-110000', str(folder))

    def test_log_parent_exists_but_runner_output_must_be_new(self):
        with tempfile.TemporaryDirectory(prefix='blood root launcher ') as base:
            session = new_folder(base)
            paths = trial_paths(session)
            paths['log'].write_text('launcher output', encoding='utf-8')
            self.assertFalse(paths['output'].exists())
            paths['output'].mkdir(exist_ok=False)
            self.assertTrue(paths['log'].is_file())
            with self.assertRaises(ValueError):
                trial_paths(session)

    def test_control_file_is_written_atomically_and_read_by_the_operator_loop(self):
        with tempfile.TemporaryDirectory() as base:
            folder = Path(base)
            self.assertEqual(control_phase(folder, 'original'), 'original')
            self.assertEqual(json.loads((folder / 'control.json').read_text(encoding='utf-8')),
                             {'phase': 'original'})
            self.assertEqual(control_phase(folder, 'shared'), 'shared')
            with self.assertRaises(ValueError):
                control_phase(folder, 'bad')

    def test_shared_phase_requires_both_fresh_roles(self):
        state = {'phase': 'original', 'closing': False,
                 'roles': {'host': {'age_seconds': 0.4}, 'client': {'age_seconds': 0.5}}}
        self.assertTrue(can_start_shared(state))
        self.assertFalse(can_start_shared({**state, 'roles': {'host': {'age_seconds': 0.1}}}))
        self.assertFalse(can_start_shared({**state, 'roles': {'host': {'age_seconds': 0.1},
                                                              'client': {'age_seconds': 3}}}))
        self.assertFalse(can_start_shared({**state, 'closing': True}))
        self.assertFalse(can_start_shared({**state, 'phase': 'shared'}))

    def test_status_text_covers_original_shared_and_error(self):
        original = {'phase': 'original', 'roles': {}, 'counts': {}}
        self.assertIn('开始共享', status_text(original))
        shared = {'phase': 'shared', 'targets': ['a', 'b'], 'counts': {'commits': 3, 'deaths': 2}}
        self.assertIn('目标 2 只', status_text(shared))
        self.assertIn('非致死', status_text({**shared, 'features': {'allow_death': False}}))
        self.assertIn('错误', status_text({'phase': 'original', 'error': 'boom'}))

    def test_cleanup_verdict_accepts_only_proven_cleanup(self):
        with tempfile.TemporaryDirectory() as base:
            folder = Path(base)
            self.assertEqual(cleanup_verdict(folder)['state'], 'unknown')
            self.assertEqual(cleanup_verdict(folder, child_running=True)['state'], 'pending')
            report = {'error': None, 'detached': {},
                      'completions': {
                          'host': {'owned_remaining': 0, 'restored_groups': True,
                                   'restored_health': True, 'restored_group_flags': True},
                          'client': {'owned_remaining': 0, 'restored_groups': True,
                                     'restored_health': True, 'restored_group_flags': True}}}
            (folder / 'result.json').write_text(json.dumps(report), encoding='utf-8')
            verdict = cleanup_verdict(folder)
            self.assertEqual(verdict['state'], 'clean')
            report['completions']['client']['owned_remaining'] = 1
            (folder / 'result.json').write_text(json.dumps(report), encoding='utf-8')
            blocked = cleanup_verdict(folder)
            self.assertEqual(blocked['state'], 'blocked')
            self.assertEqual(blocked['code'], 'ownership_leak')

    def test_preflight_failure_can_retry_without_fabricating_native_cleanup(self):
        with tempfile.TemporaryDirectory() as base:
            paths = trial_paths(new_folder(base))
            folder = paths['output']; folder.mkdir()
            paths['log'].write_text('Traceback...\nValueError: map is not ready\n', encoding='utf-8')
            proof = {'schema': 'bloodroot.trial_startup.v1', 'trial': 'a'*32,
                     'stage': 'preflight', 'native_attach_attempted': False}
            (folder / 'startup.json').write_text(json.dumps(proof), encoding='utf-8')
            self.assertEqual(cleanup_verdict(folder, child_running=True)['state'], 'pending')
            verdict = cleanup_verdict(folder)
            self.assertEqual(verdict['state'], 'not_attached')
            self.assertIn('map is not ready', verdict['detail'])
            self.assertFalse((folder / 'result.json').exists())
            paths['log'].write_text('ValueError: expected exactly one current gameplay context, found []\n',
                                    encoding='utf-8')
            self.assertIn('进入实际地图后再启动联机', cleanup_verdict(folder)['detail'])
            for change in ({'native_attach_attempted': True}, {'stage': 'attaching'}, {'trial': 'bad'}):
                (folder / 'startup.json').write_text(json.dumps({**proof, **change}), encoding='utf-8')
                self.assertEqual(cleanup_verdict(folder)['state'], 'unknown')

    def test_runtime_failure_is_shown_separately_when_both_roles_prove_cleanup(self):
        with tempfile.TemporaryDirectory() as base:
            folder = Path(base)
            report = {'error': 'protocol validation failed', 'detached': {}, 'completions': {
                role: {'owned_remaining': 0, 'restored_groups': True, 'restored_health': True}
                for role in ('host', 'client')}}
            target = folder / 'result.json'
            target.write_text(json.dumps(report), encoding='utf-8')
            verdict = cleanup_verdict(folder)
            self.assertEqual(verdict['state'], 'clean_error')
            self.assertEqual(verdict['session_error'], report['error'])
            report['completions']['client']['owned_remaining'] = 1
            target.write_text(json.dumps(report), encoding='utf-8')
            self.assertEqual(cleanup_verdict(folder)['code'], 'ownership_leak')

    def test_window_close_and_remote_disconnect_unlock_when_surviving_roles_prove_clean(self):
        with tempfile.TemporaryDirectory() as base:
            folder = Path(base)
            target = folder / 'result.json'
            clean_host = {'owned_remaining': 0, 'restored_groups': True, 'restored_health': True}
            # 1. Client window closed cleanly while Host proved full restoration -> clean_error (unlocked!)
            exited_report = {
                'error': "trial process detached: {'client': ['process-terminated']}",
                'detached': {'client': ['process-terminated']},
                'completions': {'host': clean_host},
                'cleanup_state': {'state': 'clean', 'blocked': {}, 'exited_roles': ['client'], 'remote_disconnected': False},
            }
            target.write_text(json.dumps(exited_report), encoding='utf-8')
            verdict = cleanup_verdict(folder)
            self.assertEqual(verdict['state'], 'clean_error')
            self.assertEqual(verdict['reason'], 'process_exited')
            self.assertIn('已关闭', verdict['message'])

            # 2. Remote client dropped while Host proved full restoration -> clean_error (unlocked!)
            remote_report = {
                'error': 'remote client control connection lost: EOF',
                'detached': {},
                'completions': {'host': clean_host},
                'cleanup_state': {'state': 'clean', 'blocked': {}, 'exited_roles': [], 'remote_disconnected': True},
            }
            target.write_text(json.dumps(remote_report), encoding='utf-8')
            r_verdict = cleanup_verdict(folder)
            self.assertEqual(r_verdict['state'], 'clean_error')
            self.assertEqual(r_verdict['reason'], 'remote_disconnected')
            self.assertIn('远程客机已断开', r_verdict['message'])

            # 3. If surviving Host leaked an object, verdict MUST remain blocked!
            leaked_report = {
                **remote_report,
                'completions': {'host': {**clean_host, 'owned_remaining': 1}},
            }
            target.write_text(json.dumps(leaked_report), encoding='utf-8')
            self.assertEqual(cleanup_verdict(folder)['state'], 'blocked')
            self.assertEqual(cleanup_verdict(folder)['code'], 'ownership_leak')

    def test_only_a_clean_travel_ending_may_auto_continue(self):
        travel = {'state': 'clean', 'report': {'error': None, 'completions': {
            'host': {'reason': 'native travel'}, 'client': {'reason': 'cancelled'}}}}
        self.assertTrue(travel_follow(travel, 3))
        self.assertTrue(travel_follow(travel))
        self.assertTrue(travel_follow(travel, None))
        self.assertFalse(travel_follow(travel, 0))
        for verdict in ({**travel, 'state': 'blocked'},
                        {**travel, 'report': {**travel['report'], 'error': 'boom'}},
                        {'state': 'clean', 'report': {'error': None, 'completions': {
                            'host': {'reason': 'operator stop'}, 'client': {'reason': 'operator stop'}}}}):
            self.assertFalse(travel_follow(verdict, 3))

    def test_gate_allows_current_launcher(self):
        self.assertTrue(gate([])['allowed'])
        with self.assertRaises(LegacyEntry):
            gate([(9, 'python tools/campaign_session.py --role host')])

    def test_status_reader_tolerates_missing_or_partial_file(self):
        with tempfile.TemporaryDirectory() as base:
            folder = Path(base)
            self.assertIsNone(read_status(folder))
            (folder / 'status.json').write_text('{not json', encoding='utf-8')
            self.assertIsNone(read_status(folder))

    def test_sync_mode_command_and_native_sandbox_status_text(self):
        from tools.trial_launcher_model import persistence_text
        cmd_guest = build_trial_command('py', 10, 20, 'out', 0)
        self.assertEqual(cmd_guest[cmd_guest.index('--sync-mode') + 1], 'guest')
        cmd_shared = build_trial_command('py', 10, 20, 'out', 0, sync_mode='shared')
        self.assertEqual(cmd_shared[cmd_shared.index('--sync-mode') + 1], 'shared')
        with self.assertRaisesRegex(ValueError, '剧情同步模式'):
            build_trial_command('py', 10, 20, 'out', 0, sync_mode='invalid')
        guest_text = persistence_text({'persistence': {'enabled': False, 'mode': 'native_sandbox', 'sync_mode': 'guest'}})
        self.assertIn('做客模式', guest_text)
        shared_text = persistence_text({'persistence': {'enabled': False, 'mode': 'native_sandbox', 'sync_mode': 'shared'}})
        self.assertIn('共同推图模式', shared_text)

    def test_coop_slot_command_summary_and_persistence_text(self):
        from tools.trial_launcher_model import persistence_text
        cmd = build_trial_command(
            'py', 10, 20, 'out', 0, sync_mode='coop', enemy_hp_scale=1,
            coop_save={
                'root': 'D:/game', 'slot': '2', 'load_mode': 'both',
                'client_mode': 'fresh', 'restore_source': 'latest_backup',
                'auto_backup_seconds': 120,
                'host_sandbox_dir': 'D:/game/_mod_state/saves/slot-2/host',
            },
        )
        self.assertEqual(cmd[cmd.index('--sync-mode') + 1], 'coop')
        self.assertEqual(cmd[cmd.index('--enemy-hp-scale') + 1], '1')
        self.assertEqual(cmd[cmd.index('--coop-save-root') + 1], 'D:/game')
        self.assertEqual(cmd[cmd.index('--coop-save-slot') + 1], '2')
        self.assertEqual(cmd[cmd.index('--coop-save-load') + 1], 'both')
        self.assertEqual(cmd[cmd.index('--coop-client-mode') + 1], 'fresh')
        self.assertEqual(cmd[cmd.index('--coop-restore-source') + 1], 'latest_backup')
        self.assertEqual(cmd[cmd.index('--coop-auto-backup-seconds') + 1], '120')
        self.assertEqual(cmd[cmd.index('--host-sandbox-dir') + 1], 'D:/game/_mod_state/saves/slot-2/host')
        # Default enemy_hp_scale=2 omits flag
        cmd_default_hp = build_trial_command('py', 10, 20, 'out', 0, sync_mode='coop')
        self.assertNotIn('--enemy-hp-scale', cmd_default_hp)
        with self.assertRaises(ValueError):
            build_trial_command('py', 10, 20, 'out', 0, sync_mode='coop', enemy_hp_scale=3)
        with self.assertRaises(ValueError):
            build_trial_command('py', 10, 20, 'out', 0, sync_mode='coop', coop_save={'root': 'D:/game', 'slot': '9'})
        with self.assertRaises(ValueError):
            build_trial_command('py', 10, 20, 'out', 0, sync_mode='coop', coop_save={'root': 'D:/game', 'slot': '1', 'client_mode': 'bad'})
        with tempfile.TemporaryDirectory() as base:
            summary = format_sandbox_summary('1', 'coop', root=Path(base))
            self.assertIn('联机档 1', summary)
            self.assertIn('客机默认在主机旁', summary)
            self.assertIn('客机存档仅存自身', summary)
        txt = persistence_text({'persistence': {
            'enabled': True, 'mode': 'coop_slot', 'slot': '2', 'host_saves': 1,
            'client_saves': 2, 'auto_backups': 2, 'enemy_hp_scale': 1, 'identity_mismatch': True,
            'p1_level': 80, 'p2_level': 12, 'revision': 1,
        }})
        self.assertIn('联机档 2', txt)
        self.assertIn('敌怪血量×1', txt)
        self.assertIn('Lv.80 / Lv.12', txt)
        self.assertIn('已自动备份 2 次', txt)
        self.assertIn('新朋友身份', txt)
        self.assertIn('客机自身游戏存档已保存 2 次', txt)

    def test_detect_game_pids_resolves_two_sandboxed_main_exe_windows(self):
        from tools import save_sandbox as sb
        with tempfile.TemporaryDirectory() as base:
            root = Path(base)
            exe = root / 'Blood root.exe'
            exe.write_bytes(b'MZ')
            sb.write_active_record(111, 'host', '1', sb.sandbox_dir('1', 'host', root), exe, root=root)
            sb.write_active_record(222, 'client', '1', sb.sandbox_dir('1', 'client', root), exe, root=root)
            found = detect_game_pids([(111, str(exe)), (222, str(exe))], remote_host=False, root=root)
            self.assertEqual(found['host_pid'], 111)
            self.assertEqual(found['client_pid'], 222)
            self.assertTrue(found['host_sandboxed'])
            self.assertTrue(found['client_sandboxed'])
            remote_found = detect_game_pids([(111, str(exe)), (222, str(exe))], remote_host=True, root=root)
            self.assertEqual(remote_found['host_pid'], 111)
            self.assertIsNone(remote_found['client_pid'])
            summary = format_sandbox_summary('1', 'shared', root=root)
            self.assertIn('共同推图模式', summary)
            # Two unsandboxed same-path windows yield an actionable prompt naming both PIDs
            sb.remove_active_record(111, root=root)
            sb.remove_active_record(222, root=root)
            with self.assertRaisesRegex(ValueError, '111.*222.*启动主机游戏'):
                detect_game_pids([(111, str(exe)), (222, str(exe))], remote_host=False, root=root)


if __name__ == '__main__':
    unittest.main()
