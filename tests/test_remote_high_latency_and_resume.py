"""Tests for non-blocking WAN state_push coalescing, LocalAgent FIFO journal,
and seamless RemoteAgentWorker stream rebind on transient disconnect.
"""
import socket
import threading
import time
import unittest

from coop.local_agent import LocalAgent, LocalFridaOperations, command as agent_command
from coop.remote_agent import (RemoteAgentHost, RemoteAgentWorker, RemoteSession,
                               worker_connect)
from tests.test_remote_agent import Device, Native


def free_port():
    probe = socket.socket()
    probe.bind(('127.0.0.1', 0))
    port = probe.getsockname()[1]
    probe.close()
    return port


class SlowAcceptNative(Native):
    def __init__(self, pid, delay_seconds=0.04):
        super().__init__(pid)
        self.delay_seconds = delay_seconds
        self.accepted = []
        self.lock = threading.Lock()


class SlowExports:
    def __init__(self, owner):
        self.owner = owner

    def accept(self, state):
        if self.owner.delay_seconds > 0:
            time.sleep(self.owner.delay_seconds)
        with self.owner.lock:
            self.owner.accepted.append(dict(state))
        return {'accepted': True}

    def echo(self, value):
        return {'pid': self.owner.pid, 'value': value}

    def cancel(self, reason):
        self.owner.cancelled = reason
        if getattr(self.owner, 'message_callback', None) is not None:
            self.owner.message_callback({'type': 'send', 'payload': {'kind': 'complete'}}, None)

    def stop(self):
        return {'stopped': True}


class SlowDevice(Device):
    def attach(self, pid):
        session = super().attach(pid)
        orig_create = session.create_script

        def create_script(source):
            script = orig_create(source)
            script.exports_sync = SlowExports(self.owner)
            return script

        session.create_script = create_script
        return session


class RemoteHighLatencyAndResumeTests(unittest.TestCase):
    def setUp(self):
        self.port = free_port()
        self.build = {'exe': 'a' * 64, 'dat': 'b' * 64}
        self.host = RemoteAgentHost('127.0.0.1', self.port, 'join-secret-1234', 'sess-wan-1', self.build)
        self.workers = []
        self.threads = []
        self.streams = []

    def tearDown(self):
        self.host.close()
        for worker in self.workers:
            worker.closed.set()
        for stream in self.streams:
            try:
                stream.close()
            except OSError:
                pass
        for thread in self.threads:
            thread.join(timeout=2)

    def _connect_pair(self, resume_session_id=None):
        box = {}

        def dial():
            try:
                stream, sid = worker_connect(
                    '127.0.0.1', self.port, 'join-secret-1234', self.build,
                    resume_session_id=resume_session_id,
                )
                box['stream'], box['session_id'] = stream, sid
                self.streams.append(stream)
            except Exception as err:
                box['error'] = err

        t = threading.Thread(target=dial, daemon=True)
        t.start()
        self.threads.append(t)
        accepted = self.host.accept(timeout=3, resume=bool(resume_session_id))
        t.join(timeout=3)
        self.assertNotIn('error', box)
        return accepted, box['stream'], box['session_id']

    def test_push_state_is_non_blocking_coalesces_bursts_and_keeps_journal_zero(self):
        native = SlowAcceptNative(777, delay_seconds=0.035)
        _, stream, sid = self._connect_pair()
        holder = {}
        ops = LocalFridaOperations(
            native.pid, 'wan-source', SlowDevice(native),
            on_message=lambda msg, data=None: holder['w'].on_native(msg, data),
            on_detached=lambda *d: holder['w'].on_detached(*d),
        )
        worker = RemoteAgentWorker(stream, sid, ops, lambda o, e, p: {'epoch': e})
        holder['w'] = worker
        self.workers.append(worker)
        serve = threading.Thread(target=worker.serve, daemon=True)
        serve.start()
        self.threads.append(serve)

        remote_session = RemoteSession(self.host)
        self.host.request('attach')
        script = remote_session.create_script('wan-source')
        script.load()
        commands_before = self.host.summary()['commands']
        journal_before = len(worker.agent.journal)

        start = time.perf_counter()
        for seq in range(1, 26):
            queued = self.host.push_state({'seq': seq, 'hp': 100 - seq})
            self.assertTrue(queued)
        elapsed = time.perf_counter() - start
        # All 25 push_state calls must return immediately without waiting on TCP/worker sleep
        self.assertLess(elapsed, 0.15)

        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            with native.lock:
                if native.accepted and native.accepted[-1].get('seq') == 25:
                    break
            time.sleep(0.01)

        with native.lock:
            self.assertTrue(native.accepted)
            self.assertEqual(native.accepted[-1]['seq'], 25)
            # Burst of 25 pushes against a 35ms consumer must coalesce intermediate frames
            self.assertLess(len(native.accepted), 25)

        summary = self.host.summary()
        self.assertEqual(summary['commands'], commands_before)
        self.assertEqual(len(worker.agent.journal), journal_before)
        self.assertGreaterEqual(summary['pushed_states'], 1)
        self.assertGreater(summary['coalesced_states'], 0)
        self.assertGreaterEqual(worker.accepted_states, 1)

        self.host.request('shutdown')
        serve.join(timeout=2)

    def test_local_agent_fifo_journal_evicts_oldest_above_4096_without_failing(self):
        native = SlowAcceptNative(888, delay_seconds=0.0)
        ops = LocalFridaOperations(native.pid, 'src', SlowDevice(native))
        agent = LocalAgent('sess-fifo', 'client', ops)
        self.assertEqual(agent.execute(agent_command('sess-fifo', 'client', 'cmd-attach', 'attach'))['outcome'], 'applied')
        self.assertEqual(agent.execute(agent_command('sess-fifo', 'client', 'cmd-load', 'load', {'source': 'src'}))['outcome'], 'applied')

        for idx in range(4150):
            cid = f'rpc-{idx}'
            req = agent_command('sess-fifo', 'client', cid, 'rpc', {'method': 'echo', 'args': [idx]})
            res = agent.execute(req)
            self.assertEqual(res['outcome'], 'applied')
            self.assertEqual(res['result']['value'], idx)

        self.assertLessEqual(len(agent.journal), 4096)
        # Recent command remains idempotent in the bounded journal
        recent_req = agent_command('sess-fifo', 'client', 'rpc-4149', 'rpc', {'method': 'echo', 'args': [4149]})
        replay = agent.execute(recent_req)
        self.assertEqual(replay['outcome'], 'applied')
        self.assertEqual(replay['result']['value'], 4149)

    def test_worker_rebind_stream_resumes_live_native_session_and_state_push(self):
        native = SlowAcceptNative(999, delay_seconds=0.0)
        _, stream1, sid = self._connect_pair()
        holder = {}
        ops = LocalFridaOperations(
            native.pid, 'resume-src', SlowDevice(native),
            on_message=lambda msg, data=None: holder['w'].on_native(msg, data),
            on_detached=lambda *d: holder['w'].on_detached(*d),
        )
        worker = RemoteAgentWorker(stream1, sid, ops, lambda o, e, p: {'epoch': e})
        holder['w'] = worker
        self.workers.append(worker)
        serve1 = threading.Thread(target=worker.serve, daemon=True)
        serve1.start()
        self.threads.append(serve1)

        remote_session = RemoteSession(self.host)
        self.host.request('attach')
        script = remote_session.create_script('resume-src')
        script.load()
        self.assertEqual(script.exports_sync.echo('before-drop')['value'], 'before-drop')

        # Simulate abrupt WAN socket drop without detaching the game process
        try:
            stream1.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        stream1.close()
        serve1.join(timeout=2)

        deadline = time.monotonic() + 2.0
        while not self.host.closed.is_set() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(self.host.closed.is_set())
        self.assertFalse(native.detached)
        self.assertIsNotNone(ops.script)

        # Reconnect & rebind stream on the same worker and native session
        accepted2, stream2, sid2 = self._connect_pair(resume_session_id=sid)
        self.assertTrue(accepted2['resumed'])
        self.assertEqual(sid2, sid)
        worker.rebind_stream(stream2)
        serve2 = threading.Thread(target=worker.serve, daemon=True)
        serve2.start()
        self.threads.append(serve2)

        self.assertEqual(script.exports_sync.echo('after-resume')['value'], 'after-resume')
        self.assertTrue(self.host.push_state({'seq': 99, 'resumed': True}))

        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            with native.lock:
                if any(row.get('seq') == 99 for row in native.accepted):
                    break
            time.sleep(0.01)
        with native.lock:
            self.assertTrue(any(row.get('seq') == 99 for row in native.accepted))

        self.host.request('shutdown')
        serve2.join(timeout=2)
        cleanup = worker.safe_cleanup()
        self.assertTrue(cleanup['clean'])
        self.assertTrue(native.detached)

    def test_safe_cleanup_succeeds_cleanly_when_game_already_exited(self):
        class DestroyedScript:
            class exports_sync:
                @staticmethod
                def cancel(_reason):
                    raise RuntimeError('script is destroyed')

                @staticmethod
                def stop():
                    raise RuntimeError('script is destroyed')

        class Ops:
            def __init__(self):
                self.script = DestroyedScript()
                self.detached = False

            def detach(self, _payload):
                self.detached = True

        accepted, stream, sid = self._connect_pair()
        ops = Ops()
        worker = RemoteAgentWorker(stream, sid, ops, lambda o, e, p: {})
        worker.on_detached('process-terminated')
        result = worker.safe_cleanup()
        self.assertTrue(result['clean'])
        self.assertTrue(result['process_exited'])
        self.assertTrue(ops.detached)
        stream.close()

    def test_accept_tolerate_invalid_survives_wrong_code_and_accepts_real_client(self):
        accepted = {}
        err = {}

        def _accept():
            try:
                accepted['v'] = self.host.accept(timeout=4, tolerate_invalid=True)
            except Exception as exc:
                err['e'] = exc

        t = threading.Thread(target=_accept, daemon=True)
        t.start()
        # 1. Stray probe with wrong join code is rejected without killing Host listener
        with self.assertRaises(ValueError):
            worker_connect('127.0.0.1', self.port, 'wrong-code-1234', self.build, timeout=2)
        # 2. Genuine friend connects immediately afterward on the same listener
        stream, sid = worker_connect('127.0.0.1', self.port, 'join-secret-1234', self.build, timeout=3)
        t.join(timeout=3)
        self.assertNotIn('e', err)
        self.assertEqual(accepted['v']['agent_id'], 'client')
        self.assertEqual(sid, 'sess-wan-1')
        self.assertGreaterEqual(self.host.rejected_handshakes, 1)
        stream.close()


if __name__ == '__main__':
    unittest.main()
