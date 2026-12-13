from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch
from tools.run_original_role_trial import write_json


class TrialWriteTests(unittest.TestCase):
    def test_windows_reader_conflict_retries_atomic_replace(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'status.json'
            path.write_text('{"old":true}', encoding='utf-8')
            original = Path.replace
            calls = []

            def replace(temporary, target):
                calls.append(1)
                if len(calls) <= 2:
                    self.assertEqual(json.loads(path.read_text()), {'old': True})
                    error = PermissionError('held destination')
                    error.winerror = 5
                    raise error
                return original(temporary, target)

            with patch.object(Path, 'replace', replace), patch('tools.run_original_role_trial.time.sleep'):
                write_json(path, {'new': 3})
            self.assertEqual(len(calls), 3)
            self.assertEqual(json.loads(path.read_text()), {'new': 3})

    def test_permanent_conflict_keeps_previous_file_and_pending_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'status.json'
            path.write_text('{"old":true}', encoding='utf-8')
            error = PermissionError('held destination')
            error.winerror = 32
            with patch.object(Path, 'replace', side_effect=error) as replace, patch('tools.run_original_role_trial.time.sleep'):
                with self.assertRaises(PermissionError):
                    write_json(path, {'new': 3})
            self.assertEqual(replace.call_count, 20)
            self.assertEqual(json.loads(path.read_text()), {'old': True})
            self.assertEqual(json.loads(path.with_suffix('.json.pending').read_text()), {'new': 3})
