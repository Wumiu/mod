"""Batch continuous-travel test using real TCP and a synthetic native adapter."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from tools import run_original_role_trial as runner
from tools import trial_launcher_model as model


class FakeExports:
    def __init__(self, script):
        self.script = script

    def accept(self, data):
        self.script.accepted.append(data)
        return True

    def cooperateRest(self, command):
        self.script.commands.append(('cooperateRest', command))
        return True

    def control(self, command):
        self.script.controls.append(command)
        self.script.commands.append(('control', command))
        return True

    def presence(self, command):
        self.script.presences.append(command)
        self.script.session.device.presence.append((self.script.role, command))
        return True

    def combat(self, command):
        self.script.combats.append(command)
        self.script.commands.append(('combat', command))
        return True

    def worldSnapshot(self, command):
        self.script.snapshots.append(command)
        pages = self.script.snapshot_pages.setdefault(command['generation'], [])
        pages.append(command)
        if len(pages) < command['chunk_count']:
            return True
        entities = [row for page in sorted(pages, key=lambda row: row['chunk_index']) for row in page['entities']]
        del self.script.snapshot_pages[command['generation']]
        self.assert_snapshot_complete(command, entities)
        if self.script.session.device.reapply_snapshots:
            self.script.reapply_snapshot(command, entities)
        bound = [{'id': row['id'], 'slot': index + 1, 'creation_id': 2}
                 for index, row in enumerate(entities)]
        self.script.pending_snapshot_acks.append({
            'kind': 'trial_snapshot_applied', 'role': self.script.role,
            'generation': command['generation'], 'resource': command['resource'],
            'world_revision': command['world_revision'],
            'population_epoch': command['population_epoch'],
            'host_epoch': command['host_epoch'], 'client_epoch': command['client_epoch'],
            'session_id': command['session_id'], 'checksum': command['checksum'], 'bound': bound})
        if not self.script.defer_snapshot_acks:
            self.script.acknowledge_snapshot()
        return True

    @staticmethod
    def assert_snapshot_complete(command, entities):
        if len(entities) != command['total_entities'] or len({row['id'] for row in entities}) != len(entities):
            raise ValueError('synthetic snapshot is incomplete')

    def sharedGrant(self, command):
        self.script.shared_grants_received.append(command)
        return True

    def cancel(self):
        self.script.cancel_calls += 1
        self.script.complete('cancelled')

    def stop(self):
        return {'hooks_detached': True}


class FakeScript:
    def __init__(self, session, source):
        self.session = session
        self.role = session.role
        end = source.index(';\n', len('const CONFIG='))
        self.config = json.loads(source[len('const CONFIG='):end])
        self.exports_sync = FakeExports(self)
        self.accepted = []
        self.controls = []
        self.presences = []
        self.combats = []
        self.commands = []
        self.snapshots = []
        self.snapshot_pages = {}
        self.pending_snapshot_acks = []
        self.shared_grants_received = []
        self.defer_snapshot_acks = False
        self.cancel_calls = 0
        self.state_sequence = 0
        self.native_enemies = {}
        self.loaded = False

    def on(self, name, callback):
        self.callback = callback

    def emit(self, payload):
        self.callback({'type': 'send', 'payload': payload}, None)

    def emit_state(self):
        self.state_sequence += 1
        self.emit({'kind': 'trial_state', 'state': {
            'role': self.role, 'epoch': self.config['epoch'], 'resource': self.config['frame_resource'],
            'sequence': self.state_sequence, 'pose': {'x': 10, 'y': 20}, 'character': {'hp': 100},
            'enemies': [dict(row) for row in self.native_enemies.values()], 'active_keys': []}})

    def set_enemies(self, rows):
        self.native_enemies = {row['id']: dict(row) for row in rows}
        self.emit_state()

    def acknowledge_snapshot(self):
        pending, self.pending_snapshot_acks = self.pending_snapshot_acks, []
        for ack in pending:
            self.emit(ack)

    def reapply_snapshot(self, command, entities):
        for row in entities:
            known = self.native_enemies.get(row['id'], {})
            self.native_enemies[row['id']] = {
                'id': row['id'], 'oi': known.get('oi', 0), 'hp': row['hp'],
                'x': row['x'], 'y': row['y'], 'phase': row['phase'],
                'state': 'dead' if row['dead'] else 'alive'}
        self.emit_state()

    def load(self):
        self.loaded = True
        self.session.device.current[self.role] = self
        self.emit({'kind': 'ready', 'role': self.role})
        self.emit_state()

    def complete(self, reason):
        self.emit({'kind': 'complete', 'role': self.role, 'reason': reason,
                   'owned_remaining': 0, 'restored_groups': True, 'restored_health': True,
                   'restored_conditions': True, 'restored_phase': True,
                   'epoch': self.config['epoch'], 'hit_sequence': 5, 'attack_sequence': 6,
                   'enemy_attack_ack': 4, 'encounter': {'ack': 5}})

    def travel(self):
        self.complete('native travel')

    def unload(self):
        self.loaded = False


class FakeSession:
    def __init__(self, device, role):
        self.device = device
        self.role = role

    def on(self, name, callback):
        self.detached = callback

    def compile_script(self, source):
        return source

    def create_script(self, source):
        self.script = FakeScript(self, source)
        return self.script

    def detach(self):
        return None


class FakeDevice:
    def __init__(self):
        self.current = {}
        self.epochs = {'host': 0, 'client': 0}
        self.sessions = []
        self.presence = []
        self.reapply_snapshots = False

    def attach(self, pid):
        role = 'host' if pid == 101 else 'client'
        session = FakeSession(self, role)
        self.sessions.append(session)
        return session


class ContinuousRoleSessionTests(unittest.TestCase):
    def test_six_travels_keep_one_tcp_pair_and_restore_first_packets(self):
        device = FakeDevice()
        resources = {'host': [9, 10, 11, 9], 'client': [9, 10, 11, 9]}
        calls = {'host': 0, 'client': 0}
        retried = set()
        servers = []
        clients = []
        real_server = runner.InputServer
        real_client = runner.InputClient

        def prepare(role, pid, trial, seconds, *args):
            index = calls[role]
            # Exercise a not-yet-ready map without turning it into a disconnect.
            if role == 'host' and index == 1 and role not in retried:
                retried.add(role)
                raise ValueError('synthetic map still loading')
            calls[role] += 1
            resource = resources[role][index]
            return {'role': role, 'trial': trial, 'frame_resource': resource, 'max_ms': 0}, {}, {}

        def make_server(*args):
            server = real_server(*args)
            servers.append(server)
            return server

        def make_client(*args):
            client = real_client(*args)
            clients.append(client)
            return client

        with tempfile.TemporaryDirectory(prefix='continuous-role-') as base, ExitStack() as cleanup:
            output = Path(base) / 'trial'
            argv = [str(model.TRIAL), '--host-pid', '101', '--client-pid', '202',
                    '--seconds', '0', '--output', str(output), '--rediscover']
            failure = []
            session_ids = []

            def run():
                try:
                    with patch.object(runner, 'prepare', prepare), \
                            patch.object(runner, 'PreparationExecutor', ThreadPoolExecutor), \
                            patch.object(runner, 'warm_static_catalog', lambda: {}), \
                            patch.object(runner, 'warm_static_profiles', lambda *args: {}), \
                            patch.object(runner, 'InputServer', make_server), \
                            patch.object(runner, 'InputClient', make_client), \
                            patch.object(runner, 'TRAVEL_RETRY_SECONDS', 0.03), \
                            patch.dict(sys.modules, {'frida': SimpleNamespace(get_local_device=lambda: device)}), \
                            patch.object(sys, 'argv', argv):
                        runner.main()
                except BaseException as error:
                    failure.append(error)

            thread = threading.Thread(target=run, daemon=True)
            thread.start()

            def stop_coordinator():
                if thread.is_alive():
                    if (output / 'control.json').exists():
                        model.control_phase(output, 'stop')
                    thread.join(15)

            cleanup.callback(stop_coordinator)

            def wait_for(predicate, message):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    if failure:
                        self.fail('coordinator failed: %r' % failure[0])
                    if predicate():
                        return
                    time.sleep(0.01)
                evidence = (output / 'status.json').read_text(encoding='utf-8') if (output / 'status.json').exists() else '{}'
                self.fail('timed out: ' + message + '; status=' + evidence)

            wait_for(lambda: set(device.current) == {'host', 'client'}, 'initial lifetimes')
            wait_for(lambda: all(client.welcome is not None for client in clients), 'TCP handshake')
            session_ids = [client.welcome['session'] for client in clients]

            model.control_phase(output, 'shared')
            wait_for(lambda: all(any(c.get('open') for c in device.current[role].combats) for role in ('host', 'client')),
                     'combat barrier open on both sides')
            generations = {c['generation'] for role in ('host', 'client') for c in device.current[role].combats if c.get('open')}
            self.assertEqual(len(generations), 1)

            device.current['host'].emit({'kind': 'native_statue_accepted', 'role': 'host',
                                         'epoch': 1, 'resource': 9, 'serial': 1})
            wait_for(lambda: all(any(c.get('open') is False for c in device.current[role].combats)
                                 for role in ('host', 'client')), 'one resting player closes combat without refreshing an occupied map')
            self.assertTrue(all(device.current[role].snapshots[-1]['population_epoch'] == 1 for role in ('host', 'client')))
            device.current['client'].emit({'kind': 'native_statue_accepted', 'role': 'client',
                                           'epoch': 1, 'resource': 9, 'serial': 1})
            wait_for(lambda: all(any(c.get('open') and c['generation'] >= 2 for c in device.current[role].combats)
                                 for role in ('host', 'client')), 'both accepted rests refresh and reopen one generation')
            self.assertTrue(all(device.current[role].snapshots[-1]['population_epoch'] == 2 for role in ('host', 'client')))
            self.assertEqual([client.welcome['session'] for client in clients], session_ids)

            scenarios = [('host', 2, 10), ('client', 2, 10), ('host', 3, 11),
                         ('client', 3, 11), ('host', 4, 9), ('client', 4, 9)]
            for role, epoch, resource in scenarios:
                device.current[role].travel()
                wait_for(lambda role=role, epoch=epoch: device.current[role].config['epoch'] == epoch,
                         role + ' epoch ' + str(epoch))
                other = 'client' if role == 'host' else 'host'
                wait_for(lambda role=role, epoch=epoch, resource=resource, other=other:
                         any(p.get('role') == role and p.get('epoch') == epoch and p.get('resource') == resource
                             for p in device.current[other].accepted), 'first packet reached persistent peer')
                self.assertEqual(len(servers), 2)
                self.assertEqual(len(clients), 2)
                self.assertEqual([client.welcome['session'] for client in clients], session_ids)

            self.assertTrue(any(command['present'] is False for _, command in device.presence))
            self.assertTrue(any(command.get('peer_state') for _, command in device.presence))
            # Two previously visited empty maps refresh immediately. Their
            # refreshes must not swallow the pending rest on the occupied map.
            wait_for(lambda: all(any(c.get('open') for c in device.current[role].combats)
                                 for role in ('host', 'client')), 'combat after returning to R9')
            device.current['host'].emit({'kind': 'native_statue_accepted', 'role': 'host',
                                         'epoch': 4, 'resource': 9, 'serial': 1})
            wait_for(lambda: all(device.current[role].snapshots[-1]['population_epoch'] == 3
                                 and device.current[role].combats[-1].get('open')
                                 for role in ('host', 'client')), 'one player rests and both resume')
            self.assertEqual([c for k,c in device.current['client'].commands if k == 'cooperateRest'],
                             [{'resource': 9, 'epoch': 4}])
            self.assertFalse(any(k == 'cooperateRest' for k,c in device.current['host'].commands))
            stop_coordinator()
            self.assertFalse(thread.is_alive(), 'coordinator did not stop')
            self.assertEqual(failure, [])
            report = json.loads((output / 'result.json').read_text(encoding='utf-8'))
            self.assertIsNone(report['error'])
            self.assertEqual(report['counts']['travels'], 6)
            self.assertEqual(report['counts']['population_refreshes'], 4)
            self.assertEqual(len(report['lifetimes']), 6)
            self.assertEqual(report['resources'] if 'resources' in report else
                             {role: report['preflight'][role]['config']['frame_resource'] for role in resources},
                             {'host': 9, 'client': 9})
            self.assertEqual(model.cleanup_verdict(output)['state'], 'clean')
            self.assertEqual(len(servers), 2)
            self.assertEqual(len(clients), 2)
            self.assertTrue(all(server.summary()['connections'] == 1 for server in servers))
            self.assertEqual([client.welcome['session'] for client in clients], session_ids)
            for role in ('host', 'client'):
                source = (output / (role + '-source-epoch2.js')).read_text(encoding='utf-8')
                config = json.loads(source[len('const CONFIG='):source.index(';\n', len('const CONFIG='))])
                self.assertNotIn('initial_hit_sequence', config)
                self.assertNotIn('initial_attack_sequence', config)
                self.assertNotIn('initial_enemy_attack_ack', config)
                self.assertNotIn('initial_hit_ack', config)


    def test_dead_reappearance_reconciles_and_reenrolls_without_absorption(self):
        device = FakeDevice()
        device.reapply_snapshots = True
        markers = [{'id': '779:a', 'oi': 779, 'coop_enabled': True},
                   {'id': '781:b', 'oi': 781, 'coop_enabled': True}]
        enemies = [
            {'id': '779:a', 'oi': 779, 'hp': 38, 'x': 10, 'y': 20, 'phase': 0, 'state': 'alive'},
            {'id': '781:b', 'oi': 781, 'hp': 50, 'x': 30, 'y': 40, 'phase': 0, 'state': 'alive'}]

        def prepare(role, pid, trial, seconds, *args):
            return {'role': role, 'trial': trial, 'frame_resource': 11, 'max_ms': 0,
                    'markers': deepcopy(markers)}, {}, {}

        with tempfile.TemporaryDirectory(prefix='continuous-role-reconcile-') as base:
            output = Path(base) / 'trial'
            argv = [str(model.TRIAL), '--host-pid', '101', '--client-pid', '202',
                    '--seconds', '0', '--output', str(output), '--rediscover']
            failure = []

            def run():
                try:
                    with patch.object(runner, 'prepare', prepare), \
                            patch.object(runner, 'PreparationExecutor', ThreadPoolExecutor), \
                            patch.object(runner, 'warm_static_catalog', lambda: {}), \
                            patch.object(runner, 'warm_static_profiles', lambda *args: {}), \
                            patch.dict(sys.modules, {'frida': SimpleNamespace(get_local_device=lambda: device)}), \
                            patch.object(sys, 'argv', argv):
                        runner.main()
                except BaseException as error:
                    failure.append(error)

            thread = threading.Thread(target=run, daemon=True)
            thread.start()
            try:
                def wait_for(predicate, message):
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline:
                        if failure:
                            self.fail('coordinator failed: %r' % failure[0])
                        if predicate():
                            return
                        time.sleep(0.01)
                    evidence = (output / 'status.json').read_text(encoding='utf-8') if (output / 'status.json').exists() else '{}'
                    self.fail('timed out: ' + message + '; status=' + evidence)

                wait_for(lambda: set(device.current) == {'host', 'client'}, 'initial lifetimes')
                for role in ('host', 'client'):
                    device.current[role].set_enemies(deepcopy(enemies))
                model.control_phase(output, 'shared')
                wait_for(lambda: all(any(c.get('open') for c in device.current[role].combats)
                                     for role in ('host', 'client')), 'combat barrier open on both sides')
                wait_for(lambda: all({'779:a', '781:b'} <= {t for c in device.current[role].controls for t in c['targets']}
                                     for role in ('host', 'client')),
                         'non-absorbable OI779 and neighbor enroll without any absorption chain')

                dead = deepcopy(enemies)
                dead[0]['hp'] = 0
                dead[0]['state'] = 'dead'
                device.current['host'].set_enemies(dead)
                reborn = deepcopy(enemies)
                device.current['host'].set_enemies(reborn)
                wait_for(lambda: all(any(c.get('open') and c['generation'] >= 2 for c in device.current[role].combats)
                                     for role in ('host', 'client')),
                         'dead-entity reappearance reconciles through a new snapshot barrier instead of disconnecting')
                for role in ('host', 'client'):
                    snapshot = device.current[role].snapshots[-1]
                    self.assertEqual(snapshot['population_epoch'], 1, 'reconciliation is not a population refresh')
                    self.assertEqual(snapshot['generation'], 2)
                    rows = {row['id']: row for row in snapshot['entities']}
                    self.assertEqual(rows['779:a']['hp'], 0)
                    self.assertTrue(rows['779:a']['dead'])
                    self.assertEqual(rows['781:b']['hp'], 50)
                    self.assertFalse(rows['781:b']['dead'])
                wait_for(lambda: all(device.current[role].controls[-1]['targets'] == ['781:b']
                                     for role in ('host', 'client')),
                         'the surviving enemy is reenrolled after the barrier reopens')

                device.current['host'].emit({'kind': 'trial_state', 'state': {
                    'role': 'host', 'epoch': 99, 'resource': 11, 'sequence': 10 ** 6,
                    'pose': {'x': 10, 'y': 20}, 'character': {'hp': 100},
                    'enemies': [{'id': '779:a', 'oi': 779, 'hp': 999999, 'x': 10, 'y': 20,
                                 'phase': 0, 'state': 'alive'}], 'active_keys': []}})

                def stale_state_ignored():
                    path = output / 'status.json'
                    if not path.exists():
                        return False
                    data = json.loads(path.read_text(encoding='utf-8'))
                    role = data.get('roles', {}).get('host')
                    return (role is not None and role['epoch'] == 1
                            and role['sequence'] == device.current['host'].state_sequence)

                wait_for(stale_state_ignored, 'old-epoch high-sequence state never overwrites the latest observation')
                self.assertEqual(failure, [])
                self.assertTrue(all(any(c.get('open') and c['generation'] == 2 for c in device.current[role].combats)
                                    for role in ('host', 'client')))
                model.control_phase(output, 'stop')
                thread.join(5)
                self.assertFalse(thread.is_alive(), 'coordinator did not stop')
                self.assertEqual(failure, [])
                report = json.loads((output / 'result.json').read_text(encoding='utf-8'))
                self.assertIsNone(report['error'])
                self.assertEqual(report['counts']['population_refreshes'], 0)
                self.assertEqual(model.cleanup_verdict(output)['state'], 'clean')
                events = [json.loads(line) for line in (output / 'events.jsonl').read_text(encoding='utf-8').splitlines()]
                self.assertTrue(any(row.get('kind') == 'native_population_reconciliation_required' for row in events))
            finally:
                if thread.is_alive():
                    try:
                        model.control_phase(output, 'stop')
                    except OSError:
                        pass
                    thread.join(5)


    def test_map_rights_replay_after_client_reincarnation_and_ignore_stale_acks(self):
        device = FakeDevice()

        def prepare(role, pid, trial, seconds, *args):
            return {'role': role, 'trial': trial, 'frame_resource': 9, 'max_ms': 0}, {}, {}

        with tempfile.TemporaryDirectory(prefix='continuous-role-map-') as base:
            output = Path(base) / 'trial'
            argv = [str(model.TRIAL), '--host-pid', '101', '--client-pid', '202',
                    '--seconds', '0', '--output', str(output), '--rediscover']
            failure = []

            def run():
                try:
                    with patch.object(runner, 'prepare', prepare), \
                            patch.object(runner, 'PreparationExecutor', ThreadPoolExecutor), \
                            patch.object(runner, 'warm_static_catalog', lambda: {}), \
                            patch.object(runner, 'warm_static_profiles', lambda *args: {}), \
                            patch.dict(sys.modules, {'frida': SimpleNamespace(get_local_device=lambda: device)}), \
                            patch.object(sys, 'argv', argv):
                        runner.main()
                except BaseException as error:
                    failure.append(error)

            thread = threading.Thread(target=run, daemon=True)
            thread.start()
            try:
                def wait_for(predicate, message):
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline:
                        if failure:
                            self.fail('coordinator failed: %r' % failure[0])
                        if predicate():
                            return
                        time.sleep(0.01)
                    self.fail('timed out: ' + message)

                def ack(epoch, index=1819):
                    device.current['client'].emit({
                        'kind': 'trial_shared_grant_applied', 'role': 'client', 'session_id': trial,
                        'epoch': epoch, 'resource': 9, 'command_id': 'grant:map:1819',
                        'index': index, 'operation': 'set', 'wrote': True})

                wait_for(lambda: set(device.current) == {'host', 'client'}, 'initial lifetimes')
                trial = device.current['host'].config['trial']
                device.current['host'].emit({'kind': 'trial_shared_grant', 'role': 'host',
                    'session_id': trial, 'resource': 9, 'epoch': 1, 'command_id': 'grant:map:1819',
                    'index': 1819, 'operation': 'set', 'before': 0, 'after': 1, 'delta': 1,
                    'source_group': None})
                wait_for(lambda: device.current['client'].shared_grants_received, 'map right delivered')
                command = device.current['client'].shared_grants_received[0]
                self.assertEqual(command['command_id'], 'grant:map:1819')
                self.assertEqual(command['client_epoch'], 1)

                ack(99)
                ack(1, index=1800)
                time.sleep(0.8)
                self.assertEqual(failure, [])
                self.assertGreaterEqual(len(device.current['client'].shared_grants_received), 2,
                                        'stale-epoch and wrong-index acks must not silence the retry')

                ack(1)
                time.sleep(0.1)
                count = len(device.current['client'].shared_grants_received)
                deadline = time.monotonic() + 0.8
                while time.monotonic() < deadline:
                    if failure:
                        self.fail('coordinator failed: %r' % failure[0])
                    time.sleep(0.05)
                self.assertEqual(len(device.current['client'].shared_grants_received), count,
                                 'a current-epoch ack stops the retry loop')

                device.current['client'].travel()
                wait_for(lambda: device.current['client'].config['epoch'] == 2, 'client epoch 2')
                wait_for(lambda: any(c['client_epoch'] == 2 for c in device.current['client'].shared_grants_received),
                         'the permanent map right replays to the new client incarnation despite the old ack')
                ack(2)
                model.control_phase(output, 'stop')
                thread.join(5)
                self.assertFalse(thread.is_alive(), 'coordinator did not stop')
                self.assertEqual(failure, [])
                report = json.loads((output / 'result.json').read_text(encoding='utf-8'))
                self.assertIsNone(report['error'])
                self.assertEqual(model.cleanup_verdict(output)['state'], 'clean')
            finally:
                if thread.is_alive():
                    try:
                        model.control_phase(output, 'stop')
                    except OSError:
                        pass
                    thread.join(5)


if __name__ == '__main__':
    unittest.main()
