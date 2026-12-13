"""Exercise the real coordinator's output contract without a game or Frida."""
import argparse
from pathlib import Path
import json
import struct
import tempfile
import unittest
from unittest.mock import patch

from tools import run_original_role_trial as runner
from tools import trial_launcher_model as model


class LauncherRunnerContractTests(unittest.TestCase):
    def test_warm_peer_uses_saved_visual_pose_instead_of_stale_preflight_body(self):
        cfg={'trial':'t','role':'host','frame_resource':10,
             'body':{'x':1644,'y':1216},'visual':{'x':1654,'y':1177},
             'role_restore':{'plan':{'operations':[{'kind':'native_pose',
                 'value':{'map_id':'resource-10','x':2223,'y':313}}]}}}
        state=runner.preflight_peer_state(cfg,1)
        self.assertEqual((state['pose']['x'],state['pose']['y']),(2223,313))
        cfg['role_restore']['plan']['operations'][0]['value']['map_id']='resource-9'
        state=runner.preflight_peer_state(cfg,2)
        self.assertEqual((state['pose']['x'],state['pose']['y']),(1654,1177))

    def test_real_prepare_only_accepts_launcher_paths_containing_spaces(self):
        with tempfile.TemporaryDirectory(prefix='blood root launcher ') as base:
            paths = model.trial_paths(model.new_folder(base))
            paths['log'].write_text('', encoding='utf-8')
            command = model.build_trial_command('python', 10, 20, paths['output'], 30)

            def prepare(role, *args):
                return {'role': role, 'frame_resource': 9}, {}, {}

            with patch.object(runner, 'prepare', prepare), \
                    patch('sys.argv', [str(model.TRIAL), *command[3:], '--prepare-only']), \
                    patch.dict('sys.modules', {'frida': None}):
                runner.main()
            output = paths['output']
            self.assertTrue((output / 'host-source.js').is_file())
            self.assertTrue((output / 'client-source.js').is_file())
            proof = json.loads((output / 'startup.json').read_text(encoding='utf-8'))
            self.assertEqual(proof['stage'], 'prepared')
            self.assertIs(proof['native_attach_attempted'], False)
            self.assertEqual(model.cleanup_verdict(output)['state'], 'not_attached')

    def test_remote_prepare_only_runs_real_coordinator_over_tcp_without_local_client_pid(self):
        import socket
        import threading
        import time
        from coop.local_agent import LocalFridaOperations
        from coop.remote_agent import RemoteAgentWorker, worker_connect

        probe = socket.socket()
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
        probe.close()
        prepared = []
        failures = []

        def remote_prepare(options, epoch, previous):
            prepared.append((options, epoch, previous))
            self.assertIsNone(previous)
            self.assertNotIn('state_root', options)
            self.assertNotIn('original_save', options)
            return {'config': {'role': 'client', 'frame_resource': 9, 'epoch': epoch},
                    'process': {'pid': 234, 'computer': 'remote'},
                    'profile': {'remote': True}, 'source': '// remote client source'}

        def work():
            deadline = time.monotonic() + 3
            while True:
                try:
                    stream, session = worker_connect('127.0.0.1', port, 'remote-code',
                        {'exe': runner.EXE_SHA256, 'dat': runner.DAT_SHA256})
                    break
                except ConnectionRefusedError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(.01)
            try:
                operations = LocalFridaOperations(234, 'awaiting source')
                RemoteAgentWorker(stream, session, operations, remote_prepare).serve()
            except Exception as error:
                failures.append(error)

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory(prefix='blood root remote launcher ') as base:
                paths = model.trial_paths(model.new_folder(base))
                command = model.build_trial_command('python', 10, 0, paths['output'], 30,
                    remote={'listen': '127.0.0.1', 'port': port, 'join_code': 'remote-code'})

                def prepare(role, *args):
                    self.assertEqual(role, 'host')
                    return {'role': role, 'frame_resource': 9, 'epoch': 1}, {}, {}

                with patch.object(runner, 'prepare', prepare), \
                        patch('sys.argv', [str(model.TRIAL), *command[3:], '--prepare-only']), \
                        patch.dict('sys.modules', {'frida': None}):
                    runner.main()
                thread.join(timeout=3)
                self.assertFalse(thread.is_alive())
                self.assertEqual(failures, [])
                self.assertEqual(len(prepared), 1)
                self.assertEqual(prepared[0][1], 1)
                client = json.loads((paths['output'] / 'client-preflight.json').read_text(encoding='utf-8'))
                self.assertEqual(client['process']['computer'], 'remote')
                self.assertEqual(client['config']['role'], 'client')
                self.assertNotIn('--client-pid', command)
                self.assertEqual(json.loads((paths['output'] / 'startup.json').read_text())['stage'], 'prepared')
        finally:
            thread.join(timeout=1)

    def test_real_failed_preflight_leaves_an_explicit_no_attach_record(self):
        with tempfile.TemporaryDirectory() as base:
            paths = model.trial_paths(model.new_folder(base))
            command = model.build_trial_command('python', 10, 20, paths['output'], 30)
            with patch.object(runner, 'prepare', side_effect=ValueError('not in gameplay')), \
                    patch('sys.argv', [str(model.TRIAL), *command[3:]]), \
                    patch.dict('sys.modules', {'frida': None}):
                with self.assertRaisesRegex(ValueError, 'not in gameplay'):
                    runner.main()
            self.assertEqual(model.cleanup_verdict(paths['output'])['state'], 'not_attached')
            self.assertFalse((paths['output'] / 'result.json').exists())

    def test_launcher_evidence_merges_after_child_exit(self):
        from coop.event_log import TrialEventLog
        with tempfile.TemporaryDirectory() as base:
            session = model.new_folder(base)
            paths = model.trial_paths(session)
            paths['output'].mkdir()
            trial = 'a' * 32
            (paths['output'] / 'startup.json').write_text(json.dumps({'trial': trial}), encoding='utf-8')
            main = TrialEventLog(paths['output'] / 'events.jsonl', trial)
            main.emit('coordinator', 'preflight_start', monotonic_time=2.0)
            launcher = TrialEventLog(session / 'launcher-events.jsonl', 'launcher')
            launcher.emit('launcher', 'launcher_child_exit', monotonic_time=3.0, payload={'exit_code': 0})
            result = model.merge_launcher_evidence(session)
            self.assertEqual(result['merged'], 1)
            rows = [json.loads(line) for line in (paths['output'] / 'events.jsonl').read_text().splitlines()]
            self.assertEqual(rows[-1]['kind'], 'launcher_child_exit')
            self.assertEqual(rows[-1]['session_id'], trial)
            self.assertTrue((paths['output'] / 'summary.json').is_file())

    def test_unlimited_non_resource_9_uses_source_bound_death_without_fake_absorption(self):
        with tempfile.TemporaryDirectory(prefix='blood root travel ') as base:
            paths = model.trial_paths(model.new_folder(base))
            command = model.build_trial_command(
                'python', 10, 20, paths['output'], 0,
                flags={'allow_death': True, 'absorption_proof': True})
            self.assertIn('--absorption-optional', command)

            def prepare(role, pid, trial, seconds, *args):
                self.assertEqual(seconds, 0)
                return {'role': role, 'trial': trial, 'frame_resource': 10, 'max_ms': 0}, {}, {}

            class Profiles:
                def load_or_build(self, kind, resource, options, build):
                    assert resource == 10
                    assert kind == 'death_absorption'
                    assert options == {}
                    return build()
            with patch.object(runner, 'prepare', prepare), \
                    patch.object(runner, 'static_profiles', Profiles), \
                    patch('tools.role_trial_profile.death_profile', return_value={
                        'resource': 10, 'death_enabled': True, 'absorption_enabled': False}), \
                    patch('sys.argv', [str(model.TRIAL), *command[3:], '--prepare-only']), \
                    patch.dict('sys.modules', {'frida': None}):
                runner.main()
            for role in ('host', 'client'):
                config = json.loads((paths['output'] / (role + '-preflight.json')).read_text(encoding='utf-8'))['config']
                self.assertEqual(config['frame_resource'], 10)
                self.assertEqual(config['max_ms'], 0)
                self.assertTrue(config['allow_death'])
                self.assertFalse(config['absorption_proof'])
                self.assertEqual(config['death_config']['resource'], 10)
                self.assertFalse(config['death_config']['absorption_enabled'])
                self.assertNotIn('death_grants', config)
                self.assertNotIn('absorption_switch', config)

    def test_every_map_without_an_absorption_chain_degrades_only_optional_absorption(self):
        from types import SimpleNamespace
        class Profiles:
            def load_or_build(self, kind, resource, options, build):
                return {'resource': resource, 'death_enabled': True, 'absorption_enabled': False}
        for resource in range(10, 15):
            with self.subTest(resource=resource), tempfile.TemporaryDirectory() as base:
                args = SimpleNamespace(rediscover=False, host_runheader=None, client_runheader=None,
                    seconds=0, attack_replay=False, all_enemy_families=False, dual_target=False,
                    world_facts=False, client_npc_attacks=False, enemy_attack_replay=False,
                    max_targets=0, boss_bars=False, encounter_events=False, enemy_lifecycle=False,
                    allow_death=True, absorption_proof=True, absorption_optional=True, state_root=None)
                cfg = {'role': 'host', 'trial': 'trial', 'frame_resource': resource, 'max_ms': 0}
                with patch.object(runner, 'prepare', return_value=(cfg, {}, {})), \
                        patch.object(runner, 'static_profiles', Profiles):
                    configured, _, _, _ = runner.prepare_lifetime(
                        'host', 123, 'trial', args, Path(base), 2)
                self.assertTrue(configured['allow_death'])
                self.assertFalse(configured['absorption_proof'])
                self.assertEqual(configured['absorption_unavailable'], 'no_source_audited_OI781_chain')
                self.assertNotIn('absorption_switch', configured)
                if resource == 10:
                    args.absorption_optional = False
                    with patch.object(runner, 'prepare', return_value=(cfg, {}, {})), \
                            patch.object(runner, 'static_profiles', Profiles):
                        with self.assertRaisesRegex(ValueError, 'no source-audited'):
                            runner.prepare_lifetime('host', 123, 'trial', args, Path(base), 2)

    def test_encounter_observer_is_host_only_and_adapter_is_in_both_real_source_bundles(self):
        with tempfile.TemporaryDirectory(prefix='blood root encounter ') as base:
            paths = model.trial_paths(model.new_folder(base))
            command = model.build_trial_command('python', 10, 20, paths['output'], 0,
                                                flags={'encounter_events': True})
            encounter = {'encounter_id': 'blood-knight', 'resource': 10, 'native_adapted': False,
                         'transitions': [{'kind': 'start', 'source_group': 13107,
                                          'writes': [{'index': 499, 'value': 1, 'action_offset': 16}]}]}
            def prepare(role, pid, trial, seconds, *args):
                return {'role': role, 'trial': trial, 'frame_resource': 10, 'max_ms': 0,
                        'markers': [], 'encounters': [encounter]}, {}, {}
            with patch.object(runner, 'prepare', prepare), \
                    patch('sys.argv', [str(model.TRIAL), *command[3:], '--prepare-only']), \
                    patch.dict('sys.modules', {'frida': None}):
                runner.main()
            host = (paths['output'] / 'host-source.js').read_text(encoding='utf-8')
            client = (paths['output'] / 'client-source.js').read_text(encoding='utf-8')
            host_cfg = json.loads((paths['output'] / 'host-preflight.json').read_text(encoding='utf-8'))['config']
            client_cfg = json.loads((paths['output'] / 'client-preflight.json').read_text(encoding='utf-8'))['config']
            self.assertTrue(host_cfg['encounter_events'])
            self.assertTrue(client_cfg['encounter_events'])
            self.assertIn('root.NativeEncounterObserver=api', host)
            self.assertNotIn('root.NativeEncounterObserver=api', client)
            self.assertIn('root.NativeEncounterAdapter=api', host)
            self.assertIn('root.NativeEncounterAdapter=api', client)
            self.assertEqual(host.count('root.NativeEventDomain=api'), 1)
            self.assertEqual(client.count('root.NativeEventDomain=api'), 1)

    def test_non_boss_map_can_receive_a_cross_map_rendezvous_without_local_encounter_adapter(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory(prefix='blood root rendezvous ') as base:
            args = SimpleNamespace(rediscover=False, host_runheader=None, client_runheader=None,
                seconds=0, attack_replay=False, all_enemy_families=False, dual_target=False,
                world_facts=False, client_npc_attacks=False, enemy_attack_replay=False,
                max_targets=0, boss_bars=False, encounter_events=True, enemy_lifecycle=False,
                allow_death=False, absorption_proof=False, state_root=None)
            cfg = {'frame_resource': 9, 'markers': [], 'encounters': []}
            with patch.object(runner, 'prepare', return_value=(dict(cfg), {}, {})):
                configured, _, _, source = runner.prepare_lifetime('client', 123, 'trial', args, Path(base), 1)
            self.assertTrue(configured['encounter_rendezvous'])
            self.assertFalse(configured['encounter_events'])
            self.assertIn('root.NativeEventCore=api', source)
            self.assertNotIn('root.NativeEncounterAdapter=api', source)

    def test_restoration_refuses_a_pose_from_another_map_before_any_native_binding(self):
        plan = {'operations': [{'key': 'pose', 'field': 'pose', 'kind': 'native_pose',
                                'value': {'map_id': 'resource-10', 'x': 1388, 'y': 313}}]}
        with self.assertRaisesRegex(ValueError, 'resource-10.*resource-9'):
            runner.native_restoration_from_plan(123, plan, {'frame_resource': 9})

    def test_restoration_binding_runs_when_the_pose_map_matches_the_prepared_frame(self):
        plan = {'operations': [{'key': 'pose', 'field': 'pose', 'kind': 'native_pose',
                                'value': {'map_id': 'resource-9', 'x': 1388, 'y': 313}}]}

        class Profiles:
            def load_or_build(self, *args):
                return {}

        bound = {'plan': plan, 'map_id': 'resource-9'}
        with patch.object(runner, 'static_profiles', Profiles), \
                patch('tools.role_restoration_profile.bind_plan', return_value=bound) as bind:
            result = runner.native_restoration_from_plan(123, plan, {'frame_resource': 9})
        self.assertEqual(result, bound)
        bind.assert_called_once()

    def test_sidecar_map_target_reads_each_roles_pose_map(self):
        args = argparse.Namespace(state_root=Path('state'), coop_slot='1',
                                  original_save=Path('save'), original_save_slot='2')
        with patch('coop.role_persistence.RolePersistence') as persistence:
            persistence.return_value.data = None
            self.assertIsNone(runner.sidecar_map_target(args, 'trial', 'host'))
            persistence.assert_called_once_with(Path('state').resolve(), 'sha256:' + runner.DAT_SHA256,
                '1', Path('save').resolve(), '2', runner.DAT_SHA256, 'trial')
        with patch('coop.role_persistence.RolePersistence') as persistence:
            persistence.return_value.data = {'players': {
                'p1': {'pose': {'map_id': 'resource-10'}}, 'p2': {'pose': {'map_id': 'resource-13'}}}}
            self.assertEqual(runner.sidecar_map_target(args, 'trial', 'host'), 10)
            self.assertEqual(runner.sidecar_map_target(args, 'trial', 'client'), 13)
        with patch('coop.role_persistence.RolePersistence') as persistence:
            persistence.return_value.data = {'players': {'p1': {'pose': {'map_id': 'resource-8'}}}}
            with self.assertRaisesRegex(ValueError, 'resource-8'):
                runner.sidecar_map_target(args, 'trial', 'host')
        with patch('coop.role_persistence.RolePersistence') as persistence:
            persistence.return_value.data = {'players': {}}
            self.assertIsNone(runner.sidecar_map_target(args, 'trial', 'host'))
        absent = argparse.Namespace(state_root=None, coop_slot='1',
                                    original_save=None, original_save_slot='1')
        self.assertIsNone(runner.sidecar_map_target(absent, 'trial', 'host'))

    def navigation_fixture(self, engine_messages, settled_resource, current_resource=9):
        live_base, old_rh, new_rh = 0x400000, 0x1111, 0x2222
        profile, match_calls, scripts, sessions = {'live_base': live_base}, [], [], []

        def match_live_frame(process, runheader, game):
            match_calls.append(runheader)
            frame_index = current_resource if runheader == old_rh else settled_resource
            return {'index': frame_index}, None, 0x4444

        def read_exact(process, address, size):
            if address == live_base + 0x9e5dc:
                return struct.pack('<I', new_rh)
            if address == old_rh + 0x1c:
                return struct.pack('<I', 0x3333)
            raise AssertionError('unexpected native read at ' + hex(address))

        class FakeScript:
            def __init__(self, source):
                self.source, self.handlers, self.unloaded = source, {}, []
            def on(self, name, handler):
                self.handlers[name] = handler
            def load(self):
                for message in engine_messages:
                    self.handlers['message'](message, None)
            def unload(self):
                self.unloaded.append(True)

        class FakeSession:
            def __init__(self, pid):
                self.pid, self.detached = pid, False
            def create_script(self, source):
                script = FakeScript(source)
                scripts.append(script)
                return script
            def detach(self):
                self.detached = True

        class FakeDevice:
            def attach(self, pid):
                session = FakeSession(pid)
                sessions.append(session)
                return session

        class FakeFrida:
            @staticmethod
            def get_local_device():
                return FakeDevice()

        return {'profile': profile, 'old_rh': old_rh, 'new_rh': new_rh, 'match_calls': match_calls,
                'scripts': scripts, 'sessions': sessions, 'match_live_frame': match_live_frame,
                'read_exact': read_exact, 'frida': FakeFrida}

    def run_navigation(self, fixture, target, role='host', pid=50):
        printed = []
        patches = [
            patch.object(runner, 'get_static_game', lambda path, sha: object()),
            patch.object(runner, 'WindowsProcess'),
            patch.object(runner, 'process_metadata', lambda process: {}),
            patch.object(runner, 'verify_native_profile', lambda process, meta: fixture['profile']),
            patch.object(runner, 'bind_current_runheader', lambda p, profile, game: (fixture['old_rh'], 'current_context', fixture['match_live_frame'](p, fixture['old_rh'], game))),
            patch.object(runner, 'match_live_frame', fixture['match_live_frame']),
            patch.object(runner, 'read_exact', fixture['read_exact']),
            patch.dict('sys.modules', {'frida': fixture['frida']}),
        ]
        with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5], patches[6], patches[7]:
            result = runner.navigate_role_to_sidecar_map(role, pid, target, 'trial',
                lambda value, **options: printed.append(value))
        return result, printed

    def test_navigation_returns_without_frida_when_already_on_the_sidecar_map(self):
        fixture = self.navigation_fixture([], settled_resource=10, current_resource=10)
        result, printed = self.run_navigation(fixture, 10)
        self.assertIs(result, False)
        self.assertEqual(fixture['match_calls'], [fixture['old_rh']])
        self.assertEqual(fixture['scripts'], [])
        self.assertEqual(printed, [])

    def test_navigation_drives_the_engine_jump_and_waits_for_the_new_map(self):
        applied = {'payload': {'kind': 'startup_navigation_applied', 'role': 'host',
                               'resource': 10, 'from_resource': 9}}
        fixture = self.navigation_fixture([applied], settled_resource=10)
        result, printed = self.run_navigation(fixture, 10)
        self.assertIs(result, True)
        self.assertEqual(len(fixture['scripts']), 1)
        script = fixture['scripts'][0]
        prefix, rest = script.source.split(';\n', 1)
        config = json.loads(prefix[len('const CONFIG='):])
        self.assertEqual(config, {'role': 'host', 'resource': 10, 'runheader': fixture['old_rh'],
                                  'frame': 0x3333, 'from_resource': 9})
        self.assertIn('NativeEventCore', rest)
        self.assertIn('startup_navigation_applied', rest)
        self.assertEqual([json.loads(value)['kind'] for value in printed],
                         ['startup_navigation_begin', 'startup_navigation_applied',
                          'startup_navigation_settled'])
        self.assertEqual(fixture['match_calls'],
                         [fixture['old_rh'], fixture['new_rh'], fixture['new_rh']])
        self.assertEqual(script.unloaded, [True])
        self.assertTrue(fixture['sessions'][0].detached)

    def test_navigation_reports_the_engine_refusal_and_detaches(self):
        failed = {'payload': {'kind': 'startup_navigation_failed', 'role': 'host',
                              'resource': 10, 'error': 'engine says no'}}
        fixture = self.navigation_fixture([failed], settled_resource=10)
        with self.assertRaisesRegex(ValueError, '自动导航失败.*engine says no'):
            self.run_navigation(fixture, 10)
        self.assertEqual(fixture['scripts'][0].unloaded, [True])
        self.assertTrue(fixture['sessions'][0].detached)

    def test_navigation_confirms_the_target_gameplay_child_while_the_outer_menu_is_current(self):
        applied={'payload':{'kind':'startup_navigation_applied','role':'host','resource':10,'from_resource':9}}
        fixture=self.navigation_fixture([applied],settled_resource=10)
        calls=[]
        def match(process,rh,game):
            calls.append(rh)
            if rh==fixture['new_rh']:
                raise ValueError('current event program is not one unique verified gameplay resource')
            return {'index':9 if len(calls)==1 else 10},None,0x4444
        fixture['match_live_frame']=match
        with patch.object(runner,'enumerate_table',return_value={
                'context_stable':True,'objects':[{'oi':122},{'oi':937}]}):
            result,printed=self.run_navigation(fixture,10)
        self.assertTrue(result)
        self.assertEqual(json.loads(printed[-1])['kind'],'startup_navigation_settled')
        self.assertEqual(len(fixture['scripts']),1,'the automatic return still runs exactly once')
        self.assertEqual(fixture['scripts'][0].unloaded,[True])
        self.assertTrue(fixture['sessions'][0].detached)

    def test_navigation_times_out_when_the_engine_never_reaches_the_map(self):
        fixture = self.navigation_fixture([], settled_resource=9)
        with patch.object(runner, 'STARTUP_NAVIGATION_SECONDS', 0.05), \
                patch.object(runner.time, 'sleep', lambda seconds: None):
            with self.assertRaisesRegex(ValueError, '等待进入联机地图超时'):
                self.run_navigation(fixture, 10)
        self.assertEqual(fixture['scripts'][0].unloaded, [True])
        self.assertTrue(fixture['sessions'][0].detached)

    def test_navigation_explains_a_menu_or_loading_screen_before_preflight(self):
        fixture = self.navigation_fixture([], settled_resource=10)
        printed = []
        with patch.object(runner, 'get_static_game', lambda path, sha: object()), \
                patch.object(runner, 'WindowsProcess'), \
                patch.object(runner, 'process_metadata', lambda process: {}), \
                patch.object(runner, 'verify_native_profile', lambda process, meta: fixture['profile']), \
                patch.object(runner, 'bind_current_runheader',
                    side_effect=ValueError('expected exactly one current gameplay context, found []')), \
                patch.dict('sys.modules', {'frida': fixture['frida']}):
            with self.assertRaisesRegex(ValueError, '找不到正在运行的游戏画面'):
                runner.navigate_role_to_sidecar_map('host', 50, 10, 'trial',
                    lambda value, **options: printed.append(value))
        self.assertEqual(fixture['scripts'], [])

    def test_real_prepare_only_keeps_the_continued_map_and_binding(self):
        with tempfile.TemporaryDirectory(prefix='blood root nav launcher ') as base:
            paths = model.trial_paths(model.new_folder(base))
            paths['log'].write_text('', encoding='utf-8')
            persistence = {'state_root': str(Path(base) / 'state'),
                           'original_save': str(Path(base) / 'save.sav'),
                           'coop_slot': '1', 'original_save_slot': '1'}
            command = model.build_trial_command('python', 10, 20, paths['output'], 30,
                                                persistence=persistence)
            command = [value for value in command if value != '--rediscover']
            command += ['--host-runheader', str(0x1111)]
            navigated, prepare_calls = [], []

            def prepare(role, pid, trial, seconds, rediscover, attack_replay, runheader,
                        all_enemy_families, dual_target, world_facts):
                prepare_calls.append((role, rediscover, runheader))
                return {'role': role, 'frame_resource': 10, 'epoch': 1}, {}, {}

            with patch.object(runner, 'prepare', prepare), \
                    patch.object(runner, 'native_restoration', return_value=None), \
                    patch.object(runner, 'sidecar_map_target', return_value=10), \
                    patch.object(runner, 'navigate_role_to_sidecar_map',
                        side_effect=lambda role, pid, target, trial, print_event:
                            navigated.append((role, pid, target)) or True), \
                    patch('sys.argv', [str(model.TRIAL), *command[3:], '--prepare-only']), \
                    patch.dict('sys.modules', {'frida': None}):
                runner.main()
            self.assertEqual(navigated, [])
            self.assertEqual([call[:2] for call in prepare_calls],
                             [('host', False), ('client', False)])
            self.assertEqual([call[2] for call in prepare_calls], [0x1111, None])
            proof = json.loads((paths['output'] / 'startup.json').read_text(encoding='utf-8'))
            self.assertEqual(proof['stage'], 'prepared')

    def test_real_lifetime_bundle_loads_native_restoration_before_the_game_loop(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory(prefix='blood root restoration ') as base:
            folder = Path(base)
            args = SimpleNamespace(rediscover=False, host_runheader=None, client_runheader=None,
                seconds=0, attack_replay=False, all_enemy_families=False, dual_target=False,
                world_facts=False, client_npc_attacks=False, enemy_attack_replay=False,
                max_targets=0, boss_bars=False, encounter_events=False, enemy_lifecycle=False,
                allow_death=False, absorption_proof=False, state_root=Path('sidecar'))
            cfg = {'role': 'host', 'trial': 'trial', 'frame_resource': 9, 'max_ms': 0}
            restore = {'plan': {'restore_id': 'restore:test'}, 'profile': {'source_groups': [1]},
                       'actors': [], 'map_id': 'map:9'}
            with patch.object(runner, 'prepare', return_value=(cfg, {}, {})), \
                    patch.object(runner, 'native_restoration', return_value=restore):
                configured, _, _, source = runner.prepare_lifetime('host', 123, 'trial', args, folder, 1)
            self.assertIs(configured['role_restore'], restore)
            self.assertEqual(source.count('root.NativeRoleRestoration='), 1)
            self.assertLess(source.index('root.CharacterCore=api'), source.index('root.NativeRoleRestoration='))
            self.assertLess(source.index('root.NativeRoleRestoration='), source.index('roleRestoration.restore()'))
            self.assertTrue((folder / 'host-source.js').is_file())

    def test_sync_mode_propagates_to_remote_options_native_bundle_and_distinct_pid_check(self):
        from types import SimpleNamespace
        from tools import remote_role_agent
        self.assertIn('sync_mode', remote_role_agent.OPTION_KEYS)
        args = SimpleNamespace(rediscover=False, host_runheader=None, client_runheader=None,
            seconds=0, attack_replay=False, all_enemy_families=False, dual_target=False,
            world_facts=True, client_npc_attacks=False, enemy_attack_replay=False,
            max_targets=0, boss_bars=False, encounter_events=False, enemy_lifecycle=False,
            allow_death=False, absorption_proof=False, state_root=None, sync_mode='shared')
        remote_opts = runner.remote_trial_options(args)
        self.assertEqual(remote_opts['sync_mode'], 'shared')
        self.assertEqual(set(remote_opts), remote_role_agent.OPTION_KEYS - {'role_restore_plan'})
        cfg = {'role': 'client', 'trial': 'trial', 'frame_resource': 9, 'max_ms': 0, 'global_owner': 1,
               'switch_bank': {'addr': 1, 'num': 0, 'oi': 1806, 'creation_id': 1}, 'fact_max_index': 1104,
               'chest_switches': [], 'chest_dynamic_groups': [],
               'save_guard': {'schema': 'bloodroot.save_guard.v1', 'resource': 9, 'entry': 0x40ab0,
                              'save_loop_offsets': [178748], 'story_globals': [499, 500, 501]}}
        with tempfile.TemporaryDirectory() as base, \
                patch.object(runner, 'prepare', return_value=(cfg, {}, {})):
            configured, _, _, source = runner.prepare_lifetime('client', 123, 'trial', args, Path(base), 1)
        self.assertEqual(configured['sync_mode'], 'shared')
        self.assertEqual(configured['enemy_hp_scale'], 2)
        self.assertIn('root.NativeSaveGuard=', source)
        self.assertIn("CONFIG.sync_mode==='shared'", source)
        # Also verify enemy_hp_scale=1 and coop mode propagate cleanly
        args_coop = SimpleNamespace(**{**vars(args), 'sync_mode': 'coop', 'enemy_hp_scale': 1})
        self.assertEqual(runner.remote_trial_options(args_coop)['enemy_hp_scale'], 1)
        with tempfile.TemporaryDirectory() as base, \
                patch.object(runner, 'prepare', return_value=(dict(cfg), {}, {})):
            configured_coop, _, _, _ = runner.prepare_lifetime('client', 123, 'trial', args_coop, Path(base), 1)
        self.assertEqual(configured_coop['sync_mode'], 'coop')
        self.assertEqual(configured_coop['enemy_hp_scale'], 1)
        with self.assertRaises(SystemExit), \
                patch('sys.argv', [str(model.TRIAL), '--host-pid', '55', '--client-pid', '55', '--output', 'out']):
            runner.main()

    def test_prepare_accepts_sandboxed_root_exe_for_local_client(self):
        fake_meta = {'image_path': str(runner.ROOT / 'Blood root.exe'), 'process_started_100ns': 12345}
        fake_frame = {'index': 9, 'width': 1000, 'height': 1000,
                      'events': {'groups': []}, 'instances': []}
        fake_pool = {'context_stable': True, 'before': {'frame': 0x1000},
                     'objects': [{'oi': 122, 'layer': 6, 'num': 1, 'creation_id': 1, 'addr': 1},
                                 {'oi': 937, 'layer': 6, 'num': 2, 'creation_id': 1, 'addr': 2},
                                 {'oi': 718, 'layer': 6, 'num': 3, 'creation_id': 1, 'addr': 3},
                                 {'oi': 893, 'layer': 6, 'num': 4, 'creation_id': 1, 'addr': 4}]}
        with patch.object(runner, 'get_static_game', return_value=SimpleNamespace(stats={'frames_parsed': 0, 'frame_reads': 0}) if hasattr(runner, 'SimpleNamespace') else type('G', (), {'stats': {'frames_parsed': 0, 'frame_reads': 0}})()), \
                patch.object(runner, 'static_profiles', return_value=type('C', (), {'stats': {}, 'load_or_build': lambda self, *a: {'markers': [], 'rest_actions': [1]}})()), \
                patch.object(runner, 'WindowsProcess'), \
                patch.object(runner, 'process_metadata', return_value=fake_meta), \
                patch.object(runner, 'verify_native_profile', return_value={'live_base': 0x400000}), \
                patch.object(runner, 'bind_current_runheader', return_value=(0x2000, 'current_context', (fake_frame, None, 0x3000))), \
                patch.object(runner, 'enumerate_table', return_value=fake_pool), \
                patch.object(runner, 'owner_chain', return_value=[{'app': 0x4000}]), \
                patch.object(runner, 'read_exact', side_effect=[
                    b'\x00\x50\x00\x00',
                    b'\x00\x30\x00\x00',
                    b'\xe8\x03\x00\x00\xe8\x03\x00\x00',
                    b'\x00\x10\x00\x00',
                ]):
            cfg, meta, _ = runner.prepare('client', 222, 'trial', 0, rediscover=True)
        self.assertEqual(meta['image_path'], fake_meta['image_path'])
        self.assertEqual(cfg['frame_resource'], 9)
