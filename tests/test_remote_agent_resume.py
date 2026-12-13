import socket
import threading
import time
import unittest

from coop.local_agent import LocalFridaOperations
from coop.remote_agent import PROTOCOL, RemoteAgentHost, RemoteAgentWorker, worker_connect
from tests.test_remote_agent import Device, Native


def free_port():
    probe = socket.socket()
    probe.bind(('127.0.0.1', 0))
    port = probe.getsockname()[1]
    probe.close()
    return port


class ResumeTests(unittest.TestCase):
    def setUp(self):
        self.port = free_port()
        self.build = {'exe': 'e' * 64, 'dat': 'd' * 64}
        self.host = RemoteAgentHost('127.0.0.1', self.port, 'correct-code', 'session-1', self.build)
        self.streams = []
        self.workers = []
        self.threads = []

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

    def connect_async(self, code='correct-code', build=None, resume_session_id=None):
        result = {}
        def run():
            try:
                stream, session = worker_connect('127.0.0.1', self.port, code, build or self.build,
                                                 resume_session_id=resume_session_id)
                result['stream'], result['session'] = stream, session
                self.streams.append(stream)
            except Exception as error:
                result['error'] = error
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        self.threads.append(thread)
        return result, thread

    def wait_closed(self, timeout=2):
        deadline = time.monotonic() + timeout
        while not self.host.closed.is_set() and time.monotonic() < deadline:
            time.sleep(.01)

    def first_connect(self):
        result, thread = self.connect_async()
        accepted = self.host.accept(timeout=2)
        thread.join(timeout=2)
        self.assertNotIn('error', result)
        return accepted, result['stream'], result['session']

    def test_first_connect_welcome_has_exactly_five_fields(self):
        accepted, stream, session = self.first_connect()
        self.assertFalse(accepted['resumed'])
        self.assertEqual(session, 'session-1')
        self.assertTrue(self.host.summary()['connected'])

    def test_cannot_accept_while_still_connected(self):
        self.first_connect()
        with self.assertRaisesRegex(RuntimeError, 'already connected'):
            self.host.accept(timeout=1)

    def test_fresh_host_rejects_a_resume_hello(self):
        result, thread = self.connect_async(resume_session_id='session-1')
        with self.assertRaisesRegex(ValueError, 'resume mode differs'):
            self.host.accept(timeout=2)
        thread.join(timeout=2)
        self.assertIn('error', result)
        self.assertFalse(self.host.summary()['connected'])

    def test_resume_after_loss_restores_the_same_session(self):
        accepted, stream1, session = self.first_connect()
        stream1.close()
        self.wait_closed()
        self.assertTrue(self.host.closed.is_set())
        result, thread = self.connect_async(resume_session_id=session)
        accepted2 = self.host.accept(timeout=2, resume=True)
        thread.join(timeout=2)
        self.assertNotIn('error', result)
        self.assertTrue(accepted2['resumed'])
        self.assertEqual(result['session'], session)
        self.assertTrue(self.host.summary()['connected'])
        self.assertFalse(self.host.closed.is_set())

    def test_resumed_control_channel_is_functional_and_sequence_survives(self):
        native = Native(234)
        accepted, stream1, session = self.first_connect()
        before = self.host.sequence
        stream1.close()
        self.wait_closed()
        result, thread = self.connect_async(resume_session_id=session)
        self.host.accept(timeout=2, resume=True)
        thread.join(timeout=2)
        stream2 = result['stream']
        holder = {}
        operations = LocalFridaOperations(native.pid, 'resume', Device(native),
            on_message=lambda message, data=None: holder['worker'].on_native(message, data),
            on_detached=lambda *details: holder['worker'].on_detached(*details))
        worker = RemoteAgentWorker(stream2, session, operations, lambda options, epoch, previous: {'epoch': epoch})
        holder['worker'] = worker
        self.workers.append(worker)
        serve = threading.Thread(target=worker.serve, daemon=True)
        serve.start()
        self.threads.append(serve)
        self.host.request('attach')
        self.assertEqual(native.attached, 234)
        self.assertGreater(self.host.sequence, before)
        self.host.request('shutdown')
        serve.join(timeout=2)

    def test_resume_with_a_foreign_session_is_rejected(self):
        accepted, stream1, session = self.first_connect()
        stream1.close()
        self.wait_closed()
        result, thread = self.connect_async(resume_session_id='some-other-session')
        with self.assertRaisesRegex(ValueError, 'resume session differs'):
            self.host.accept(timeout=2, resume=True)
        thread.join(timeout=2)
        self.assertIn('error', result)
        self.assertFalse(self.host.summary()['connected'])

    def test_resume_with_wrong_join_code_is_rejected(self):
        accepted, stream1, session = self.first_connect()
        stream1.close()
        self.wait_closed()
        result, thread = self.connect_async(code='wrong-code', resume_session_id=session)
        with self.assertRaisesRegex(ValueError, 'wrong join code'):
            self.host.accept(timeout=2, resume=True)
        thread.join(timeout=2)
        self.assertFalse(self.host.summary()['connected'])

    def test_resume_with_incompatible_build_is_rejected(self):
        accepted, stream1, session = self.first_connect()
        stream1.close()
        self.wait_closed()
        result, thread = self.connect_async(build={'exe': '0' * 64, 'dat': 'd' * 64}, resume_session_id=session)
        with self.assertRaisesRegex(ValueError, 'incompatible native build'):
            self.host.accept(timeout=2, resume=True)
        thread.join(timeout=2)
        self.assertFalse(self.host.summary()['connected'])

    def test_listener_survives_a_rejected_handshake_for_a_later_valid_client(self):
        bad, bad_thread = self.connect_async(code='wrong-code')
        with self.assertRaisesRegex(ValueError, 'wrong join code'):
            self.host.accept(timeout=2)
        bad_thread.join(timeout=2)
        self.assertTrue(self.host.listener_open)
        accepted, stream, session = self.first_connect()
        self.assertEqual(session, 'session-1')


if __name__ == '__main__':
    unittest.main()