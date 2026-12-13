import socket
import threading
import unittest

from coop.local_agent import LocalFridaOperations
from coop.link import encode
from coop.remote_agent import (PROTOCOL, RemoteAgentHost, RemoteAgentWorker,
                               RemoteSession, _hello_read, worker_connect)


class Exports:
    def __init__(self, owner):
        self.owner = owner

    def echo(self, value):
        return {'pid': self.owner.pid, 'value': value}

    def cancel(self, reason):
        self.owner.cancelled = reason

    def stop(self):
        return {'stopped': True}


class Script:
    def __init__(self, owner):
        self.owner = owner
        self.exports_sync = Exports(owner)

    def on(self, kind, callback):
        self.owner.message_callback = callback

    def load(self):
        self.owner.loaded = self.owner.source

    def unload(self):
        self.owner.loaded = None


class Session:
    def __init__(self, owner):
        self.owner = owner

    def on(self, kind, callback):
        self.owner.detach_callback = callback

    def compile_script(self, source):
        self.owner.compiled = source

    def create_script(self, source):
        self.owner.source = source
        self.owner.script = Script(self.owner)
        return self.owner.script

    def detach(self):
        self.owner.detached = True
        if self.owner.detach_callback is not None:
            self.owner.detach_callback('application-requested')


class Device:
    def __init__(self, owner):
        self.owner = owner

    def attach(self, pid):
        self.owner.attached = pid
        return Session(self.owner)


class Native:
    def __init__(self, pid):
        self.pid = pid
        self.attached = None
        self.detached = False
        self.loaded = None
        self.cancelled = None


class RemoteAgentTests(unittest.TestCase):
    def setUp(self):
        probe = socket.socket()
        probe.bind(('127.0.0.1', 0))
        self.port = probe.getsockname()[1]
        probe.close()
        self.build = {'exe': 'e' * 64, 'dat': 'd' * 64}
        self.native = Native(234)
        self.worker = None
        self.thread = None
        self.host = None

    def tearDown(self):
        if self.host is not None:
            self.host.close()
        if self.worker is not None:
            self.worker.closed.set()
            try:
                self.worker.stream.close()
            except OSError:
                pass
        if self.thread is not None:
            self.thread.join(timeout=2)

    def start_worker(self, code='correct-code', prepare=None):
        ready = threading.Event()
        failure = []

        def run():
            try:
                stream, session = worker_connect('127.0.0.1', self.port, code, self.build)
                holder = {}
                operations = LocalFridaOperations(self.native.pid, 'initial', Device(self.native),
                    on_message=lambda message, data=None: holder['worker'].on_native(message, data),
                    on_detached=lambda *details: holder['worker'].on_detached(*details))
                self.worker = RemoteAgentWorker(stream, session, operations,
                    prepare or (lambda options, epoch, previous: {'options': options, 'epoch': epoch}))
                holder['worker'] = self.worker
                ready.set()
                self.worker.serve()
            except Exception as error:
                failure.append(error)
                ready.set()

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        return ready, failure

    def test_real_tcp_agent_prepares_attaches_loads_rpcs_and_detaches_locally(self):
        source = 'const CONFIG=' + ('x' * 100000) + ';'
        ready, failure = self.start_worker(prepare=lambda options, epoch, previous: {
            'options': options, 'epoch': epoch, 'previous': previous,
            'source': source if epoch == 2 else source + '// epoch 3'})
        events = []
        self.host = RemoteAgentHost('127.0.0.1', self.port, 'correct-code', 'session-1', self.build,
                                    on_message=lambda message, data: events.append((message, data)))
        accepted = self.host.accept(timeout=2)
        self.assertEqual(accepted['protocol'], PROTOCOL)
        self.assertTrue(ready.wait(1))
        self.assertEqual(failure, [])
        prepared = self.host.prepare({'seconds': 0}, 2, {'epoch': 1})
        self.assertEqual(prepared['epoch'], 2)
        self.assertEqual(prepared['previous'], {'epoch': 1})

        session = RemoteSession(self.host)
        self.host.request('attach')
        session.compile_script(source)
        with self.assertRaisesRegex(RuntimeError, 'locally prepared runtime'):
            session.create_script(source + '// different fixture').load()
        self.assertIsNone(self.native.loaded)
        script = session.create_script(source)
        script.load()
        self.assertEqual(self.native.attached, 234)
        self.assertEqual(self.native.compiled, source)
        self.assertEqual(self.native.loaded, source)
        self.assertEqual(script.exports_sync.echo(7), {'pid': 234, 'value': 7})

        self.worker.on_native({'type': 'send', 'payload': {'kind': 'trial_state'}}, b'\x00\xff')
        deadline = threading.Event()
        while not events and not deadline.wait(.01):
            pass
        self.assertEqual(events[0][0]['payload']['kind'], 'trial_state')
        self.assertEqual(events[0][1], b'\x00\xff')
        script.unload()
        session.detach()
        self.assertTrue(self.native.detached)
        self.assertFalse(self.worker.closed.is_set())

        # A normal native-travel detach does not end the authenticated control
        # channel. Loading the next lifetime resets its cleanup acknowledgement.
        self.worker.completed.set()
        second = RemoteSession(self.host)
        self.host.prepare({'seconds': 0}, 3, {'epoch': 2})
        self.host.request('attach')
        second_script = second.create_script(source + '// epoch 3')
        second_script.load()
        self.assertFalse(self.worker.completed.is_set())
        second_script.unload()
        second.detach()
        self.host.request('shutdown')
        self.thread.join(timeout=2)
        self.assertFalse(self.thread.is_alive())
        self.assertGreaterEqual(self.host.summary()['commands'], 11)

    def test_welcome_leaves_the_first_command_in_the_tcp_stream(self):
        reader, writer = socket.socketpair()
        with reader, writer:
            reader.settimeout(1)
            first_command = encode({'kind': 'prepare'})
            writer.sendall(encode({'kind': 'welcome'}) + first_command)
            self.assertEqual(_hello_read(reader), {'kind': 'welcome'})
            with reader.makefile('rb') as stream:
                self.assertEqual(stream.readline(), first_command)

    def test_late_prepare_receipt_does_not_disconnect_the_worker(self):
        release = threading.Event()

        def delayed_prepare(options, epoch, previous):
            release.wait(timeout=2)
            return {'epoch': epoch}

        ready, failure = self.start_worker(prepare=delayed_prepare)
        self.host = RemoteAgentHost('127.0.0.1', self.port, 'correct-code', 'session-1', self.build)
        self.host.accept(timeout=2)
        self.assertTrue(ready.wait(1))
        self.assertEqual(failure, [])
        try:
            with self.assertRaisesRegex(TimeoutError, 'prepare'):
                self.host.request('prepare', {'options': {}, 'epoch': 1, 'previous': None}, timeout=.05)
        finally:
            release.set()
        self.assertFalse(self.host.request('status', timeout=2)['loaded'])
        self.assertTrue(self.host.summary()['connected'])

    def test_wrong_join_code_is_rejected_before_any_native_attach(self):
        ready, failure = self.start_worker(code='wrong-code')
        self.host = RemoteAgentHost('127.0.0.1', self.port, 'correct-code', 'session-1', self.build)
        with self.assertRaisesRegex(ValueError, 'wrong join code'):
            self.host.accept(timeout=2)
        self.assertTrue(ready.wait(1))
        self.assertIsNone(self.native.attached)
        self.assertTrue(any('wrong_code' in str(error) for error in failure))

    def test_waiting_for_remote_client_can_be_cancelled_before_native_attach(self):
        self.host = RemoteAgentHost('127.0.0.1', self.port, 'correct-code', 'session-1', self.build)
        with self.assertRaisesRegex(RuntimeError, 'wait cancelled'):
            self.host.accept(timeout=5, cancel_check=lambda: True)
        self.assertFalse(self.host.summary()['connected'])
        self.assertIsNone(self.native.attached)

    def test_incompatible_build_is_rejected_before_agent_creation(self):
        failures = []
        def incompatible():
            try:
                worker_connect('127.0.0.1', self.port, 'correct-code',
                               {'exe': '0' * 64, 'dat': 'd' * 64})
            except ValueError as error:
                failures.append(str(error))
        self.thread = threading.Thread(target=incompatible, daemon=True)
        self.thread.start()
        self.host = RemoteAgentHost('127.0.0.1', self.port, 'correct-code', 'session-1', self.build)
        with self.assertRaisesRegex(ValueError, 'incompatible native build'):
            self.host.accept(timeout=2)
        self.thread.join(timeout=2)
        self.assertEqual(failures, ['host rejected remote client: incompatible_build'])
        self.assertIsNone(self.native.attached)


if __name__ == '__main__':
    unittest.main()
