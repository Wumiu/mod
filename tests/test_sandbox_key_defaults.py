"""Only temporary game folders are used here. No game process is required."""
from concurrent.futures import ThreadPoolExecutor
from configparser import ConfigParser
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest

from tools import launch_sandboxed_game as launcher


class SandboxControlTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / '联机 测试'
        self.path = self.root / 'data' / 'config.ini'
        self.path.parent.mkdir(parents=True)

    def settings(self):
        result = ConfigParser(interpolation=None)
        result.read_string(self.path.read_text(encoding='utf-8-sig'))
        return result

    def test_first_launch_matches_the_recorded_original_controls(self):
        self.path.parent.rmdir()
        self.assertTrue(launcher._seed_missing_controls(self.root))
        settings = self.settings()
        self.assertEqual(settings.sections(), ['key', 'joy'])
        self.assertEqual((settings['key']['y'], settings['key']['n'], settings['key']['b7']),
                         ('90', '88', '75'))
        self.assertEqual(settings['key']['wscl'], '4 numeric')
        trace = launcher.ROOT / '_dev/qoder/m8-save/save-file-structure.json'
        if trace.exists():
            # Only the two complete control sections of the original capture.
            raw = json.loads(trace.read_text(encoding='utf-8'))['control_config_ini']['plaintext_ascii']
            reference = ConfigParser(interpolation=None)
            reference.read_string(raw[raw.index('[key]'):raw.index('[sound]')])
            self.assertEqual(dict(settings['key']), dict(reference['key']))
            self.assertEqual(dict(settings['joy']), dict(reference['joy']))

    def test_unconfigured_game_keeps_original_bytes_and_saves(self):
        old = b'\xef\xbb\xbf[window]\r\nsize=3\r\n[other]\r\nwx=0\r\n[ss]\r\nno=8'
        self.path.write_bytes(old)
        save = self.path.with_name('save.sav')
        save.write_bytes(b'not a configuration')
        self.assertTrue(launcher._seed_missing_controls(self.root))
        new = self.path.read_bytes()
        self.assertTrue(new.startswith(old + b'\r\n'))
        self.assertEqual(self.settings()['ss']['no'], '8')
        self.assertFalse(launcher._seed_missing_controls(self.root))
        self.assertEqual(new, self.path.read_bytes())
        self.assertEqual(save.read_bytes(), b'not a configuration')

    def test_existing_key_section_including_partial_or_blank_is_untouched(self):
        for old in (b'[key]\nb1=66\n', b'\xef\xbb\xbf[Key]\ny=13\nn=27\n',
                    b'[other]\nwx=1\n [ KEY ] \n', b'[key]\r\n',
                    b'[other]\rwx=1\r[key]\ry=13\r'):
            with self.subTest(old=old):
                self.path.write_bytes(old)
                self.assertFalse(launcher._seed_missing_controls(self.root))
                self.assertEqual(self.path.read_bytes(), old)

    def test_preserves_custom_controller_and_comment(self):
        old = b'; [key] intentionally in comment\n[JOY]\ny=17\nxinput=1\n'
        self.path.write_bytes(old)
        self.assertTrue(launcher._seed_missing_controls(self.root))
        self.assertTrue(self.path.read_bytes().startswith(old))
        settings = self.settings()
        self.assertEqual(settings.sections(), ['JOY', 'key'])
        self.assertEqual(dict(settings['JOY']), {'y': '17', 'xinput': '1'})

    def test_unrecognized_encoding_and_linked_configuration_are_skipped(self):
        self.path.write_bytes('[key]\ny=77'.encode('utf-16'))
        self.assertFalse(launcher._seed_missing_controls(self.root))
        self.path.write_bytes(b'[window]\nsize=1\n')
        linked = self.root / 'linked.ini'
        os.link(self.path, linked)
        self.assertFalse(launcher._seed_missing_controls(self.root))
        self.assertEqual(linked.read_bytes(), b'[window]\nsize=1\n')

    def test_two_launchers_seed_once(self):
        self.path.write_bytes(b'[window]\r\nsize=3\r\n')
        start = threading.Barrier(2)

        def launch():
            start.wait(timeout=5)
            return launcher._seed_missing_controls(self.root)

        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(launch) for _ in range(2)]
            self.assertCountEqual([job.result(timeout=12) for job in jobs], [True, False])
        self.assertEqual(self.settings().sections(), ['window', 'key', 'joy'])
        self.assertEqual(self.path.read_bytes().count(b'[key]'), 1)
        self.assertFalse((self.path.parent / '.coop-controls.lck').exists())
