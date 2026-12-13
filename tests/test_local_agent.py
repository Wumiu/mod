import unittest

from coop.local_agent import AgentCoordinator, LocalAgent, LocalFridaOperations, command


class Exports:
    def __init__(self, owner):
        self.owner = owner

    def echo(self, value):
        self.owner.calls.append(('rpc', value))
        return {'agent': self.owner.name, 'value': value}


class Script:
    def __init__(self, owner):
        self.owner = owner
        self.exports_sync = Exports(owner)
        self.loaded = False

    def on(self, kind, callback):
        self.owner.calls.append(('script_on', kind))

    def load(self):
        self.loaded = True
        self.owner.calls.append(('load',))

    def unload(self):
        self.loaded = False
        self.owner.calls.append(('unload',))


class Session:
    def __init__(self, owner):
        self.owner = owner

    def on(self, kind, callback):
        self.owner.calls.append(('session_on', kind))

    def compile_script(self, source):
        self.owner.calls.append(('compile', source))

    def create_script(self, source):
        self.owner.calls.append(('create', source))
        self.owner.script = Script(self.owner)
        return self.owner.script

    def detach(self):
        self.owner.calls.append(('detach',))


class Device:
    def __init__(self, owner):
        self.owner = owner

    def attach(self, pid):
        self.owner.calls.append(('attach', pid))
        self.owner.session = Session(self.owner)
        return self.owner.session


class Native:
    def __init__(self, name):
        self.name = name
        self.calls = []
        self.session = None
        self.script = None


class LocalAgentTests(unittest.TestCase):
    def setUp(self):
        self.coordinator = AgentCoordinator()
        self.native = {}
        for role, pid in (('host', 100), ('client', 200)):
            native = Native(role)
            operations = LocalFridaOperations(pid, role + '-source', Device(native))
            self.native[role] = native
            self.coordinator.register(LocalAgent('session', role, operations))

    def test_two_isolated_agents_attach_load_rpc_and_detach_by_receipt(self):
        for role, pid in (('host', 100), ('client', 200)):
            self.assertEqual(self.coordinator.execute(role, 'attach', 'attach')['outcome'], 'applied')
            self.assertEqual(self.coordinator.execute(role, 'compile', 'compile')['outcome'], 'applied')
            self.assertEqual(self.coordinator.execute(role, 'load', 'load')['outcome'], 'applied')
            reply = self.coordinator.execute(role, 'echo', 'rpc', {'method': 'echo', 'args': [7]})
            self.assertEqual(reply['result'], {'agent': role, 'value': 7})
            self.assertEqual(self.coordinator.execute(role, 'status', 'status')['result'], {'pid': pid, 'attached': True, 'loaded': True})
            self.assertEqual(self.coordinator.execute(role, 'detach', 'detach')['outcome'], 'applied')
        self.assertNotIn(('attach', 200), self.native['host'].calls)
        self.assertNotIn(('attach', 100), self.native['client'].calls)

    def test_retransmission_does_not_repeat_native_effects_and_identity_reuse_rejects(self):
        first = self.coordinator.execute('host', 'same', 'attach')
        again = self.coordinator.execute('host', 'same', 'attach')
        self.assertEqual(first, again)
        self.assertEqual(self.native['host'].calls.count(('attach', 100)), 1)
        rejected = self.coordinator.execute('host', 'same', 'status')
        self.assertEqual(rejected['outcome'], 'rejected')
        self.assertNotIn('result', rejected)

    def test_failures_return_receipts_without_corrupting_the_other_agent(self):
        rejected = self.coordinator.execute('client', 'early', 'rpc', {'method': 'echo', 'args': []})
        self.assertEqual(rejected['outcome'], 'rejected')
        self.assertEqual(self.coordinator.execute('host', 'host-status', 'status')['outcome'], 'applied')
        malformed = command('session', 'host', 'bad-rpc', 'rpc', {'method': 'echo'})
        host = self.coordinator.agents['host']
        self.assertEqual(host.execute(malformed)['outcome'], 'rejected')

    def test_foreign_session_and_unknown_agent_never_route(self):
        host = self.coordinator.agents['host']
        self.assertEqual(host.execute(command('other', 'host', 'foreign', 'status'))['outcome'], 'rejected')
        with self.assertRaisesRegex(ValueError, 'unknown local agent'):
            self.coordinator.execute('missing', 'none', 'status')


if __name__ == '__main__':
    unittest.main()
