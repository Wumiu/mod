"""Tests for invite_code token codec, remote client launcher model helpers,
mod patch packager safety boundaries, and 3-mode coop_launcher --self-check.
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tools import invite_code
from tools import package_friend_bundle
from tools import trial_launcher_model as model

ROOT = Path(__file__).resolve().parents[1]


class InviteCodeTests(unittest.TestCase):
    def test_format_and_parse_invite_across_lan_vpn_frp_and_ipv6(self):
        cases = [
            ('192.168.1.25', 18773, 'AbCdEfGh12345678', '192.168.1.25', 18773),
            ('26.44.88.12', 18773, 'RadminSecret_2026', '26.44.88.12', 18773),
            ('100.82.10.9', 19000, 'Tailscale_Key_99', '100.82.10.9', 19000),
            ('frp-top.com:27318', 18773, 'FrpTunnelCode888', 'frp-top.com', 27318),
            ('tcp://cn-sz.sakurafrp.com:31920', 18773, 'SakuraToken_1234', 'cn-sz.sakurafrp.com', 31920),
            ('::1', 18773, 'Ipv6LoopbackCode', '::1', 18773),
        ]
        for endpoint, default_port, code, expected_host, expected_port in cases:
            token = invite_code.format_invite(endpoint, default_port, code)
            self.assertTrue(token.startswith('BR1:'))
            parsed = invite_code.parse_invite(token)
            self.assertEqual(parsed, {
                'host': expected_host,
                'port': expected_port,
                'join_code': code,
            })

    def test_parse_invite_extracts_token_from_chat_message_and_alternate_formats(self):
        chat = '来联机吧！复制这串粘贴就行：BR1:26.18.99.4:18773#MyJoinCode_8899（直接点粘贴邀请码）'
        # Trailing fullwidth punctuation shouldn't break token if separated or within base64url chars
        chat_clean = '来联机吧： BR1:26.18.99.4:18773#MyJoinCode_8899 直接进'
        self.assertEqual(invite_code.parse_invite(chat_clean), {
            'host': '26.18.99.4',
            'port': 18773,
            'join_code': 'MyJoinCode_8899',
        })
        self.assertEqual(invite_code.parse_invite('BR1:frp.example.org:25100:AltColonCode12'), {
            'host': 'frp.example.org',
            'port': 25100,
            'join_code': 'AltColonCode12',
        })
        self.assertEqual(invite_code.parse_invite('br1://10.0.0.8:18773/UriInviteCode99'), {
            'host': '10.0.0.8',
            'port': 18773,
            'join_code': 'UriInviteCode99',
        })
        # Ensure fullwidth parenthesis right after join code in chat text also parses cleanly!
        parsed_chat = invite_code.parse_invite(chat)
        self.assertEqual(parsed_chat['host'], '26.18.99.4')
        self.assertEqual(parsed_chat['port'], 18773)
        self.assertEqual(parsed_chat['join_code'], 'MyJoinCode_8899')

    def test_rejects_short_or_invalid_invites(self):
        with self.assertRaises(ValueError):
            invite_code.format_invite('192.168.1.2', 18773, 'short')
        with self.assertRaises(ValueError):
            invite_code.parse_invite('')
        with self.assertRaises(ValueError):
            invite_code.parse_invite('hello world without invite')
        with self.assertRaises(ValueError):
            invite_code.format_invite('192.168.1.2', 18773, 'validpart!extra')
        with self.assertRaises(ValueError):
            invite_code.parse_invite('BR1:192.168.1.2:18773#' + 'A' * 257)

    def test_classify_ipv4_ranks_radmin_and_tailscale_ahead_of_wsl(self):
        radmin = invite_code.classify_ipv4('26.10.20.30')
        tailscale = invite_code.classify_ipv4('100.101.102.103')
        lan = invite_code.classify_ipv4('192.168.50.10')
        wsl = invite_code.classify_ipv4('172.24.16.1')
        self.assertIsNone(invite_code.classify_ipv4('127.0.0.1'))
        self.assertIsNone(invite_code.classify_ipv4('169.254.1.9'))
        self.assertLess(radmin[0], tailscale[0])
        self.assertLess(tailscale[0], lan[0])
        self.assertLess(lan[0], wsl[0])
        rows = invite_code.detect_local_addresses()
        self.assertTrue(rows)
        self.assertIn('ip', rows[0])
        self.assertIn('label', rows[0])


class RemoteClientLauncherModelTests(unittest.TestCase):
    def test_status_text_reports_host_waiting_for_remote_reconnect(self):
        txt = model.status_text({
            'phase': 'shared',
            'remote_agent': {'reconnecting': True, 'resumes': 2},
        }, running=True)
        self.assertIn('自动重连', txt)
        self.assertIn('2', txt)

    def test_build_remote_client_command_and_cleanup_verdicts(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            stop_file = base / 'stop.request'
            out_dir = base / 'worker'
            cmd = model.build_remote_client_command(
                sys.executable, 4321, 'frp-node.example.com:29999', 18773,
                '-ValidJoinCode_1234', stop_file, out_dir, reconnect_seconds=30.0, root=ROOT,
            )
            self.assertIn('--host', cmd)
            self.assertEqual(cmd[cmd.index('--host') + 1], 'frp-node.example.com')
            self.assertEqual(cmd[cmd.index('--port') + 1], '29999')
            self.assertIn('--join-code=-ValidJoinCode_1234', cmd)
            self.assertEqual(cmd[cmd.index('--reconnect-seconds') + 1], '30.0')

            # Before status file exists -> not_attached
            v0 = model.remote_client_cleanup_verdict(out_dir, child_running=False)
            self.assertEqual(v0['state'], 'not_attached')

            # Connected / reconnecting status text
            out_dir.mkdir(parents=True, exist_ok=True)
            status_path = out_dir / 'client-status.json'
            status_path.write_text(json.dumps({'state': 'reconnecting'}), encoding='utf-8')
            self.assertIn('自动重连', model.remote_client_status_text(model.read_remote_client_status(out_dir), running=True))

            status_path.write_text(json.dumps({'state': 'connected', 'resumed': True}), encoding='utf-8')
            self.assertIn('无感重连', model.remote_client_status_text(model.read_remote_client_status(out_dir), running=True))

            # Clean stop verdict
            status_path.write_text(json.dumps({'state': 'stopped', 'cleanup': {'clean': True}}), encoding='utf-8')
            v_clean = model.remote_client_cleanup_verdict(out_dir, child_running=False)
            self.assertEqual(v_clean['state'], 'clean')

    def test_detect_client_only_pid_prefers_sandbox_and_rejects_ambiguous_windows(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            exe = base / 'Blood root.exe'
            exe.write_bytes(b'stub')
            self.assertEqual(
                model.detect_client_only_pid([(5100, exe)], root=base),
                {'client_pid': 5100, 'client_sandboxed': False, 'coop_slot': None},
            )
            with self.assertRaises(ValueError):
                model.detect_client_only_pid([(5100, exe), (5101, exe)], root=base)


class PackagerAndLauncherSelfCheckTests(unittest.TestCase):
    def test_patch_packager_rejects_an_incomplete_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'patch.zip'
            with self.assertRaisesRegex(FileNotFoundError, 'Start-Coop.vbs'):
                package_friend_bundle.build_patch_zip(output, root=tmp)
            self.assertFalse(output.exists())

    def test_patch_packager_excludes_game_binaries_and_saves(self):
        summary = package_friend_bundle.build_patch_zip(ROOT / '_dist' / 'dry.zip', root=ROOT, dry_run=True)
        paths = {row['path'] for row in summary['entries']}
        self.assertIn('Start-Coop.vbs', paths)
        self.assertIn('Start-CoopClient.vbs', paths)
        self.assertIn('tools/coop_launcher.py', paths)
        self.assertIn('tools/invite_code.py', paths)
        self.assertIn('coop/remote_agent.py', paths)
        self.assertIn('coop/coop_save.py', paths)
        self.assertIn('tools/data/enemy_families.json', paths)
        self.assertIn('tools/data/reward_inventory.json', paths)
        self.assertNotIn('Run-OfflineChecks.ps1', paths)
        for rel in paths:
            lower = rel.lower()
            self.assertFalse(lower.endswith('.sav'), rel)
            self.assertNotIn(lower, ('blood root.exe', 'blood root.dat'))

    def test_audited_gameplay_and_launcher_contracts(self):
        from coop.static_profile import get_static_game
        from tools.native_profile import DAT_SHA256
        from tools import normal_boss_profile
        from tools import role_trial_profile
        from tools import save_guard_profile

        # R12 Reaper story global 520 is included in SHARED_STORY_GLOBALS
        self.assertIn(520, save_guard_profile.SHARED_STORY_GLOBALS)

        # Bat (1613 <- 785) and Torso (1221 <- 1217) placements are coop_enabled & lethal_enabled
        game = get_static_game(ROOT / 'Blood root.dat', DAT_SHA256)
        prof_r9 = role_trial_profile.compile_profile(ROOT / 'Blood root.dat', 9, all_families=True, game=game)
        by_oi = {}
        for m in prof_r9['markers']:
            by_oi.setdefault(m['enemy_oi'], []).append(m)
        for carrier_oi in (1613, 1221):
            self.assertTrue(by_oi.get(carrier_oi), f'expected placements for {carrier_oi}')
            self.assertTrue(all(m['coop_enabled'] and m['lethal_enabled'] for m in by_oi[carrier_oi]))

        # Dormant Normal Boss wake_groups are masked on Client
        frame_r10 = next(game.frames([10], include_instances=True, copy=False))
        succubus = normal_boss_profile.compile_normal_bosses(frame_r10)[0]
        self.assertTrue(succubus['wake_groups'])
        masked_groups = {g['source_group'] for g in succubus['client_mask_groups']}
        for wg in succubus['wake_groups']:
            self.assertIn(wg['source_group'], masked_groups)

        # --auto-shared and connecting status text
        cmd = model.build_trial_command('py', 10, 20, 'out', 0, auto_shared=True)
        self.assertIn('--auto-shared', cmd)
        self.assertIn('25', model.remote_client_status_text({'state': 'connecting'}, running=True))

    def test_coop_launcher_three_modes_self_check_hidden_and_safe(self):
        modes = [
            ([], 'local', 'trial'),
            (['--host-mode'], 'remote_host', 'trial'),
            (['--client-mode'], 'remote_client', 'client'),
        ]
        for extra_args, expected_net, expected_role in modes:
            proc = subprocess.run(
                [sys.executable, '-B', str(ROOT / 'tools' / 'coop_launcher.py'), '--self-check', *extra_args],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                timeout=20,
                check=True,
            )
            payload = json.loads(proc.stdout.strip())
            self.assertTrue(payload['launcher_constructed'])
            self.assertFalse(payload['visible'])
            self.assertFalse(payload['game_launched'])
            self.assertFalse(payload['game_instrumented'])
            self.assertFalse(payload['control_file_written'])
            self.assertEqual(payload['net_mode'], expected_net)
            self.assertEqual(payload['role'], expected_role)
            self.assertEqual(payload['sync_mode'], 'coop')
            self.assertEqual(payload['coop_client_mode'], 'resume_coop')
            self.assertEqual(payload['coop_load_mode'], 'client')
            self.assertEqual(payload['enemy_hp_scale'], 2)
            self.assertFalse(payload['restore_from_backup'])
            self.assertTrue(payload['boss_warp_removed'])
        launcher_source = (ROOT / 'tools' / 'coop_launcher.py').read_text(encoding='utf-8')
        self.assertNotIn('import boss_warp', launcher_source)
        self.assertNotIn('warp_to_boss_door', launcher_source)
        self.assertNotIn('传送到Boss门前', launcher_source)


if __name__ == '__main__':
    unittest.main()
