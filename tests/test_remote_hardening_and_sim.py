"""Regression tests for remote co-op hardening, pool recovery, and local remote-sim mode."""
from concurrent.futures import BrokenExecutor, ThreadPoolExecutor
import json
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest

from coop.preparation import PreparationDispatcher
from coop.remote_agent import RemoteAgentHost, RemoteAgentWorker, worker_connect, _sendall_bounded
from tools import trial_launcher_model as model


class _BrokenSubmitExecutor:
    def submit(self, fn, *args):
        raise BrokenExecutor('simulated worker crash')

    def shutdown(self, wait=False, cancel_futures=True):
        pass


class _FakeOperations:
    def __init__(self):
        self.source = None
        self.script = None

    def attach(self, payload):
        return {'attached': True}

    def compile(self, payload):
        return {'compiled': True}

    def load(self, payload):
        return {'loaded': True}

    def rpc(self, payload):
        return {'method': payload.get('method'), 'ok': True}

    def unload(self, payload):
        return {'unloaded': True}

    def detach(self, payload):
        return {'detached': True}

    def status(self, payload):
        return {'status': 'ok'}


class RemoteHardeningTests(unittest.TestCase):
    def test_preparation_dispatcher_recovers_from_broken_process_pool(self):
        disp = PreparationDispatcher(
            _BrokenSubmitExecutor(),
            fallback_factory=lambda: ThreadPoolExecutor(max_workers=1),
        )
        try:
            ticket = disp.submit('host', lambda x: x + 1, 41)
            deadline = time.monotonic() + 5.0
            done = []
            while not done and time.monotonic() < deadline:
                done = disp.poll()
                if not done:
                    time.sleep(0.01)
            self.assertEqual(len(done), 1)
            got_ticket, result, err = done[0]
            self.assertEqual(got_ticket, ticket)
            self.assertIsNone(err)
            self.assertEqual(result, 42)
            self.assertEqual(disp.stats['pool_recoveries'], 1)
        finally:
            disp.close()

    def test_sendall_bounded_handles_large_payload_and_timeout_retries(self):
        class _FlakySocket:
            def __init__(self):
                self.chunks = []
                self.calls = 0

            def send(self, data):
                self.calls += 1
                if self.calls % 2 == 1:
                    raise socket.timeout('simulated 250ms wan stall')
                piece = bytes(data[:1024])
                self.chunks.append(piece)
                return len(piece)

        sock = _FlakySocket()
        payload = b'X' * 5000
        closed = threading.Event()
        _sendall_bounded(sock, payload, closed, timeout=5.0)
        self.assertEqual(b''.join(sock.chunks), payload)
        self.assertGreaterEqual(sock.calls, 10)

    def test_remote_agent_ping_pong_and_resume_continuity(self):
        build = {'exe': 'a' * 64, 'dat': 'b' * 64}
        code = 'test-join-code-123456'
        session_id = 'sess-hardening-test-1'
        port = model.pick_loopback_port(0)
        host = RemoteAgentHost('127.0.0.1', port, code, session_id, build)
        worker_errors = []
        stop = threading.Event()
        ops = _FakeOperations()

        def accept_once(resume=False):
            host.accept(timeout=5.0, resume=resume)

        try:
            t_acc = threading.Thread(target=accept_once, kwargs={'resume': False}, daemon=True)
            t_acc.start()
            stream, got_sid = worker_connect('127.0.0.1', port, code, build, timeout=5.0)
            t_acc.join(timeout=5.0)
            self.assertEqual(got_sid, session_id)
            worker = RemoteAgentWorker(stream, session_id, ops, lambda opts, epoch, prev: {'ok': True, 'epoch': epoch})
            t_serve = threading.Thread(target=worker.serve, kwargs={'stop_event': stop}, daemon=True)
            t_serve.start()

            # Ping/pong must succeed without bumping worker.commands
            host._send({'schema': 'bloodroot.remote-agent.v2', 'kind': 'ping',
                        'session_id': session_id, 'agent_id': 'client'})
            res = host.request('attach')
            self.assertEqual(res, {'attached': True})
            self.assertEqual(worker.commands, 1)

            # Simulate transient network drop and verify resume=True succeeds seamlessly
            stream.close()
            t_serve.join(timeout=5.0)
            deadline = time.monotonic() + 5.0
            while not host.closed.is_set() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue(host.closed.is_set())

            t_res = threading.Thread(target=accept_once, kwargs={'resume': True}, daemon=True)
            t_res.start()
            stream2, got_sid2 = worker_connect('127.0.0.1', port, code, build, timeout=5.0, resume_session_id=session_id)
            t_res.join(timeout=5.0)
            self.assertEqual(got_sid2, session_id)
            worker.rebind_stream(stream2)
            t_serve2 = threading.Thread(target=worker.serve, kwargs={'stop_event': stop}, daemon=True)
            t_serve2.start()

            res2 = host.request('status')
            self.assertEqual(res2, {'status': 'ok'})
            host.request('shutdown')
            t_serve2.join(timeout=5.0)
            self.assertFalse(worker_errors)
        finally:
            stop.set()
            host.close()

    def test_local_remote_sim_plan_builds_paired_loopback_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            trial_dir = base / 'trial'
            client_paths = {
                'session': base / 'client',
                'output': base / 'client' / 'worker',
                'stop_file': base / 'client' / 'stop.request',
                'log': base / 'client' / 'client.log',
            }
            port = model.pick_loopback_port()
            self.assertTrue(1 <= port <= 65535)
            plan = model.build_local_remote_sim_plan(
                'python.exe', 1111, 2222, trial_dir, client_paths, 0, 0,
                flags={'allow_death': True, 'absorption_proof': True, 'dual_target': True},
                port=port, join_code='SimJoinCode12345678', use_tls=False,
            )
            self.assertFalse(plan['use_tls'])
            self.assertIn('--remote-client', plan['host_command'])
            self.assertIn('127.0.0.1', plan['host_command'])
            self.assertIn(str(port), plan['host_command'])
            self.assertIsNotNone(plan['client_command'])
            self.assertIn('--pid', plan['client_command'])
            self.assertIn('2222', plan['client_command'])
            self.assertIn('--host', plan['client_command'])
            self.assertIn('127.0.0.1', plan['client_command'])

            plan_tls = model.build_local_remote_sim_plan(
                'python.exe', 1111, 2222, trial_dir, client_paths, 0, 0,
                flags={'allow_death': True}, port=port, join_code='SimJoinCode12345678', use_tls=True,
            )
            self.assertTrue(plan_tls['use_tls'])
            self.assertIn('--frp-tls', plan_tls['host_command'])
            self.assertIsNone(plan_tls['client_command'])

    def test_release_bundle_includes_readme_installer_and_diagnostics(self):
        from tools import package_friend_bundle
        summary = package_friend_bundle.build_patch_zip(Path('_dist/dry.zip'), dry_run=True)
        paths = {row['path'] for row in summary['entries']}
        for required in (
            '一键安装.bat',
            '启动联机.vbs',
            '一键导出日志.bat',
            'MOD玩之前读我！！！！！使用须知.txt',
            'README.md',
            'CONTRIBUTING.md',
            'LICENSE',
            'tools/start_coop.ps1',
            'tools/install_coop.ps1',
            'tools/collect_logs.py',
        ):
            self.assertIn(required, paths)

    def test_collect_logs_redacts_secrets_and_excludes_saves(self):
        import zipfile
        from tools import collect_logs
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            trial_dir = root / '_dev' / 'role-trial' / 'ui-20261213-120000-000001' / 'trial'
            trial_dir.mkdir(parents=True)
            (trial_dir.parent / 'launcher.log').write_text(
                'cmd --remote-join-code=SuperSecretCode123 BR2:host.org:12345#SecretPinAndCode\n',
                encoding='utf-8',
            )
            (trial_dir / 'events.jsonl').write_text(
                '{"kind":"preflight_start"}\n{"kind":"finished","error":null}\n',
                encoding='utf-8',
            )
            (root / 'data').mkdir()
            (root / 'data' / 'save.sav').write_bytes(b'SECRET_SAVE')
            out_zip = root / '_dev' / 'diag.zip'
            res = collect_logs.build_diagnostics_zip(out_zip, root=root)
            self.assertTrue(res['ok'])
            with zipfile.ZipFile(out_zip) as zf:
                names = set(zf.namelist())
                self.assertIn('env-report.json', names)
                self.assertFalse(any(n.lower().endswith('.sav') for n in names))
                log_text = zf.read('host/ui-20261213-120000-000001/launcher.log').decode('utf-8')
                self.assertNotIn('SuperSecretCode123', log_text)
                self.assertNotIn('SecretPinAndCode', log_text)
                self.assertIn('<REDACTED>', log_text)
                self.assertIn('<REDACTED_INVITE>', log_text)


if __name__ == '__main__':
    unittest.main()
