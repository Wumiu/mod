import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import save_sandbox as sb


class SaveSandboxTests(unittest.TestCase):
    def test_import_vanilla_copies_read_only_and_never_touches_original(self):
        with tempfile.TemporaryDirectory() as base:
            root = Path(base)
            van = root / 'data'
            van.mkdir(parents=True)
            (van / 'save.sav').write_bytes(b'SAV1-BYTES')
            (van / 'save2.sav').write_bytes(b'SAV2-BYTES')
            (van / 'save.ini').write_bytes(b'INI-BYTES')
            (van / 'config.ini').write_bytes(b'CFG-UNTOUCHED')

            copied = sb.import_vanilla_saves('2', 'host', root=root)
            self.assertEqual(sorted(copied), ['save.ini', 'save.sav', 'save2.sav'])
            box = sb.sandbox_dir('2', 'host', root=root)
            self.assertEqual((box / 'save.sav').read_bytes(), b'SAV1-BYTES')
            self.assertEqual((box / 'save2.sav').read_bytes(), b'SAV2-BYTES')
            self.assertEqual((box / 'save.ini').read_bytes(), b'INI-BYTES')
            self.assertFalse((box / 'config.ini').exists())
            # Original vanilla directory stays untouched
            self.assertEqual((van / 'save.sav').read_bytes(), b'SAV1-BYTES')
            self.assertEqual((van / 'config.ini').read_bytes(), b'CFG-UNTOUCHED')

    def test_import_vanilla_raises_clear_error_when_no_sav_exists(self):
        with tempfile.TemporaryDirectory() as base:
            root = Path(base)
            with self.assertRaisesRegex(ValueError, 'save\\*.sav'):
                sb.import_vanilla_saves('1', 'client', root=root)

    def test_failed_import_preserves_existing_save_set(self):
        with tempfile.TemporaryDirectory() as base:
            root = Path(base)
            vanilla = root / 'data'
            vanilla.mkdir()
            (vanilla / 'save.sav').write_bytes(b'NEW')
            (vanilla / 'save2.sav').write_bytes(b'SECOND')
            box = sb.sandbox_dir('1', 'host', root=root)
            box.mkdir(parents=True)
            (box / 'save.sav').write_bytes(b'OLD')
            (box / 'save.ini').write_bytes(b'OLD INI')
            (box / 'note.txt').write_bytes(b'KEEP')

            copy_file = sb._atomic_copy
            rename = Path.rename

            def fail_second_copy(src, dst):
                if Path(src).name == 'save2.sav':
                    raise PermissionError('source locked')
                copy_file(src, dst)

            def fail_commit(src, dst):
                if src.name == 'incoming':
                    raise PermissionError('destination locked')
                return rename(src, dst)

            for failure in (patch.object(sb, '_atomic_copy', fail_second_copy),
                            patch.object(Path, 'rename', fail_commit)):
                with failure, self.assertRaises(PermissionError):
                    sb.import_vanilla_saves('1', 'host', root=root)
                self.assertEqual((box / 'save.sav').read_bytes(), b'OLD')
                self.assertEqual((box / 'save.ini').read_bytes(), b'OLD INI')
                self.assertEqual((box / 'note.txt').read_bytes(), b'KEEP')
                self.assertFalse((box / 'save2.sav').exists())

            sb.import_vanilla_saves('1', 'host', root=root)
            self.assertEqual((box / 'save.sav').read_bytes(), b'NEW')
            self.assertEqual((box / 'save2.sav').read_bytes(), b'SECOND')
            self.assertEqual((box / 'note.txt').read_bytes(), b'KEEP')
            self.assertFalse((box / 'save.ini').exists())

    def test_clone_and_clear_sandbox_never_affect_vanilla_or_other_slots(self):
        with tempfile.TemporaryDirectory() as base:
            root = Path(base)
            van = root / 'data'
            van.mkdir(parents=True)
            (van / 'save.sav').write_bytes(b'VANILLA')
            sb.import_vanilla_saves('1', 'host', root=root)
            host_dir = sb.sandbox_dir('1', 'host', root=root)
            (host_dir / 'save.sav').write_bytes(b'HOST-PROGRESSED')
            sb.import_vanilla_saves('2', 'host', root=root)

            cloned = sb.clone_host_to_client('1', root=root)
            self.assertEqual(cloned, ['save.sav'])
            self.assertEqual((sb.sandbox_dir('1', 'client', root=root) / 'save.sav').read_bytes(), b'HOST-PROGRESSED')

            removed = sb.clear_sandbox_slot('1', root=root)
            self.assertEqual(len(removed), 2)
            self.assertFalse((host_dir / 'save.sav').exists())
            self.assertFalse((sb.sandbox_dir('1', 'client', root=root) / 'save.sav').exists())
            self.assertTrue((sb.sandbox_dir('2', 'host', root=root) / 'save.sav').exists())
            self.assertEqual((van / 'save.sav').read_bytes(), b'VANILLA')

    def test_safety_guard_blocks_paths_outside_sandbox_or_in_vanilla_data(self):
        with tempfile.TemporaryDirectory() as base:
            root = Path(base)
            for bad in (root / 'data' / 'save.sav', root / '_mod_state' / 'saves', root / 'other.sav'):
                with self.assertRaisesRegex(ValueError, 'refusing'):
                    sb._assert_inside_saves_root(bad, root=root)

    def test_active_sandbox_registry_verifies_live_pids_and_prunes_stale(self):
        with tempfile.TemporaryDirectory() as base:
            root = Path(base)
            exe = root / 'Blood root.exe'
            exe.write_bytes(b'exe')
            other_exe = root / 'Other.exe'
            other_exe.write_bytes(b'exe')
            box_h = sb.sandbox_dir('1', 'host', root=root)
            box_c = sb.sandbox_dir('1', 'client', root=root)
            sb.write_active_record(101, 'host', '1', box_h, exe, started_100ns=1000, root=root)
            sb.write_active_record(102, 'client', '1', box_c, exe, started_100ns=2000, root=root)
            sb.write_active_record(103, 'host', '2', box_h, exe, started_100ns=3000, root=root)
            sb.write_active_record(104, 'client', '2', box_c, exe, started_100ns=4000, root=root)
            # 101 live & matching; 102 wrong exe; 103 dead PID; 104 recycled PID (wrong start time)
            active = sb.load_active_sandboxes([
                (101, exe, 1000),
                (102, other_exe, 2000),
                (104, exe, 9999),
            ], root=root)
            self.assertEqual([r['pid'] for r in active], [101])
            self.assertTrue((sb.active_dir(root) / '101.json').exists())
            for dead in (102, 103, 104):
                self.assertFalse((sb.active_dir(root) / ('%d.json' % dead)).exists())

    def test_spawn_sandboxed_game_uses_spawn_attach_load_resume_sequence_and_kills_on_error(self):
        with tempfile.TemporaryDirectory() as base:
            root = Path(base)
            exe = root / 'Blood root.exe'
            exe.write_bytes(b'MZ')
            box = sb.sandbox_dir('3', 'client', root=root)
            events = []

            class FakeScript:
                def on(self, name, cb):
                    events.append(('script_on', name))
                    self.message = cb
                def load(self):
                    events.append(('load',))
                    self.message({'type': 'send', 'payload': {'kind': 'save_redirect_ready', 'hooked': 1}}, None)
                def unload(self):
                    events.append(('unload',))

            class FakeSession:
                def on(self, name, cb):
                    events.append(('session_on', name))
                def create_script(self, src):
                    events.append(('create_script', 'SaveRedirectCore' in src and 'native_save_redirect' not in src or 'CreateFileW' in src))
                    return FakeScript()
                def detach(self):
                    events.append(('detach',))

            class FakeDevice:
                def spawn(self, argv, cwd=None):
                    events.append(('spawn', argv[0], cwd))
                    return 4321
                def attach(self, pid):
                    events.append(('attach', pid))
                    return FakeSession()
                def resume(self, pid):
                    events.append(('resume', pid))
                def kill(self, pid):
                    events.append(('kill', pid))

            class FakeFrida:
                @staticmethod
                def get_local_device():
                    return FakeDevice()

            out = sb.spawn_sandboxed_game(exe, box, 'client', '3', root=root, frida_module=FakeFrida)
            self.assertEqual(out['pid'], 4321)
            self.assertTrue(box.is_dir())
            self.assertEqual([e[0] for e in events],
                             ['spawn', 'attach', 'session_on', 'create_script', 'script_on', 'load', 'resume'])
            self.assertEqual(events[0][2], str(exe.parent.resolve()))

            # Error before resume kills the suspended child
            events.clear()
            class FailingScript(FakeScript):
                def load(self):
                    raise RuntimeError('load boom')
            FakeSession.create_script = lambda self, s: FailingScript()
            with self.assertRaisesRegex(RuntimeError, 'load boom'):
                sb.spawn_sandboxed_game(exe, box, 'client', '3', root=root, frida_module=FakeFrida)
            self.assertIn(('kill', 4321), events)
            self.assertIn(('detach',), events)

            # Frida can report a startup error without raising from load().
            events.clear()
            class UnreadyScript(FakeScript):
                def load(self):
                    self.message({'type': 'error', 'description': 'initialization failed'}, None)
            FakeSession.create_script = lambda self, s: UnreadyScript()
            with self.assertRaisesRegex(RuntimeError, 'initialization failed'):
                sb.spawn_sandboxed_game(exe, box, 'client', '3', root=root, frida_module=FakeFrida)
            self.assertIn(('kill', 4321), events)
            self.assertNotIn(('resume', 4321), events)

    def test_launch_sandboxed_game_cli_writes_ready_and_cleans_active_record(self):
        from tools import launch_sandboxed_game as cli

        with tempfile.TemporaryDirectory() as base:
            root = Path(base)
            exe = root / 'Blood root.exe'
            exe.write_bytes(b'MZ')
            ready = root / 'ready.json'
            state = {'active_during_wait': None}

            class FakeScript:
                def unload(self):
                    pass

            class FakeSession:
                def detach(self):
                    pass

            def fake_spawn(exe_path, box, role, slot, root=None, on_message=None, on_detached=None):
                def trigger_detach():
                    import time
                    time.sleep(0.05)
                    state['active_during_wait'] = (sb.active_dir(root) / '5555.json').is_file()
                    on_detached('process-terminated')
                import threading
                threading.Thread(target=trigger_detach, daemon=True).start()
                return {'pid': 5555, 'session': FakeSession(), 'script': FakeScript(),
                        'sandbox_dir': str(box), 'exe_path': str(exe_path)}

            class FakeProc:
                def __init__(self, pid):
                    self.pid = pid
                def __enter__(self):
                    return self
                def __exit__(self, *a):
                    pass
                def metadata(self):
                    return {'process_started_100ns': 987654}

            with patch.object(cli.sandbox, 'spawn_sandboxed_game', side_effect=fake_spawn), \
                    patch.object(cli, 'WindowsProcess', FakeProc), \
                    patch('sys.argv', ['launch_sandboxed_game.py', '--role', 'host', '--coop-slot', '2',
                                        '--exe', str(exe), '--root', str(root), '--ready-file', str(ready)]):
                cli.main()
            payload = json.loads(ready.read_text(encoding='utf-8'))
            self.assertTrue(payload['ok'])
            self.assertEqual(payload['pid'], 5555)
            self.assertEqual(payload['started_100ns'], 987654)
            self.assertTrue(state['active_during_wait'])
            self.assertFalse((sb.active_dir(root) / '5555.json').exists())

    def test_dead_supervisor_pid_prunes_active_sandbox_record(self):
        with tempfile.TemporaryDirectory() as base:
            root = Path(base)
            exe = root / 'Blood root.exe'
            exe.write_bytes(b'MZ')
            box = sb.sandbox_dir('1', 'host', root=root)
            sb.write_active_record(7001, 'host', '1', box, exe, started_100ns=123, root=root, supervisor_pid=8001)
            sb.write_active_record(7002, 'client', '1', sb.sandbox_dir('1', 'client', root=root), exe,
                                   started_100ns=456, root=root, supervisor_pid=8002)
            with patch.object(sb, '_pid_is_alive', side_effect=lambda p: p == 8001):
                active = sb.load_active_sandboxes([(7001, exe, 123), (7002, exe, 456)], root=root)
            self.assertEqual([row['pid'] for row in active], [7001])
            self.assertTrue((sb.active_dir(root) / '7001.json').is_file())
            self.assertFalse((sb.active_dir(root) / '7002.json').exists())


if __name__ == '__main__':
    unittest.main()
