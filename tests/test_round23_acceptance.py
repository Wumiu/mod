from pathlib import Path
import tempfile
import unittest

from tools.round23_acceptance import FEATURES, REQUIRED_FILES, inspect, manifest

ROOT = Path(__file__).resolve().parents[1]


class AcceptanceAuditTests(unittest.TestCase):
    def test_current_workspace_has_all_offline_delivery_evidence(self):
        report = inspect(ROOT)
        self.assertTrue(report['passed'])
        self.assertEqual(len(report['checks']), 27)
        self.assertTrue(all(row['passed'] for row in report['checks']))
        self.assertEqual(report['schema'], 'bloodroot.round23_acceptance.v1')

    def test_manifest_names_flags_launcher_and_legacy_boundary(self):
        data = manifest()
        self.assertIn('tools/start_coop.ps1', data['launcher'])
        self.assertEqual(set(data['candidate_flags']), set(FEATURES))
        self.assertIn('run_original_role_trial.py', data['baseline_command'])
        self.assertIn('proxy damage is not forwarded', ' '.join(data['operator_checks']))
        self.assertIn('retired', data['legacy'])

    def test_missing_workspace_fails_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            report = inspect(Path(folder))
            self.assertFalse(report['passed'])
            self.assertEqual(len(report['checks']), 27)
            self.assertTrue(any(not row['passed'] for row in report['checks']))

    def test_required_files_include_the_native_candidates_and_report(self):
        self.assertIn('tools/native_dual_target.js', REQUIRED_FILES)
        self.assertIn('tools/native_switch_facts.js', REQUIRED_FILES)
        self.assertIn('docs/ROUND23_OFFLINE.md', REQUIRED_FILES)
        self.assertIn('docs/ACCEPTANCE_ROUND23.md', REQUIRED_FILES)
        self.assertIn('启动联机.vbs', REQUIRED_FILES)


if __name__ == '__main__':
    unittest.main()
