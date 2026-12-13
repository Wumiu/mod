from pathlib import Path
import tempfile
import unittest

from tools.entry_gate import (LEGACY_MODULES, LEGACY_SCRIPTS, LegacyEntry, assert_entry,
                              explain, inspect_processes, inspect_root)


class EntryGateTests(unittest.TestCase):
    def test_current_entry_is_allowed(self):
        result = assert_entry('tools/run_original_role_trial.py',
                              ['--host-pid', '1'], processes=[])
        self.assertTrue(result['allowed'])

    def test_each_retired_script_is_rejected(self):
        for name in sorted(LEGACY_SCRIPTS):
            with self.assertRaises(LegacyEntry) as caught:
                assert_entry(name)
            self.assertEqual(caught.exception.code, 'retired_replica_entry')
            self.assertIn(name, str(caught.exception))

    def test_legacy_module_in_arguments_is_rejected(self):
        for module in sorted(LEGACY_MODULES):
            with self.assertRaises(LegacyEntry):
                assert_entry('tools/run_original_role_trial.py', ['-m', module])

    def test_running_legacy_process_is_rejected_with_pid_evidence(self):
        rows = [(4242, 'python.exe -B D:/game2/blood root/mod/tools/campaign_session.py --role host')]
        with self.assertRaises(LegacyEntry) as caught:
            assert_entry('tools/run_original_role_trial.py', processes=rows)
        self.assertEqual(caught.exception.evidence[0]['pid'], 4242)
        self.assertIn('campaign_session.py', caught.exception.evidence[0]['entry'])

    def test_current_trial_process_is_not_mistaken_for_legacy(self):
        rows = [(7, 'python.exe tools/run_original_role_trial.py --host-pid 1')]
        self.assertEqual(inspect_processes(rows), [])

    def test_root_inspection_reports_but_does_not_block_history_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'Start-LocalP2.ps1').write_text('legacy', encoding='utf-8')
            state = inspect_root(root)
            self.assertEqual(len(state['legacy_files']), 1)
            result = assert_entry('tools/run_trial_sessions.py', root=root)
            self.assertTrue(result['allowed'])
            self.assertEqual(len(result['legacy_files']), 1)

    def test_stop_files_are_visible_to_the_operator(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            target = root / '_dev' / 'coop-session'
            target.mkdir(parents=True)
            (target / 'host.stop').write_text('cancel', encoding='utf-8')
            state = inspect_root(root)
            self.assertEqual(len(state['stale_stop_files']), 1)

    def test_explanation_names_the_current_entry(self):
        message = explain()
        self.assertIn('run_original_role_trial.py', message)
        self.assertIn('campaign_session.py', message)

    def test_executable_legacy_entries_invoke_the_hard_gate(self):
        # The gate module alone is not enough: each runnable retired entry must
        # call block_retired in main(), or it can still start the old route
        # directly (native_replica_client.py was ungated before this guard).
        entries = ['tools/campaign_session.py', 'tools/local_player_probe.py',
                   'tools/run_native_coop_test.py', 'tools/native_replica_client.py']
        root = Path(__file__).resolve().parents[1]
        for entry in entries:
            source = (root / entry).read_text(encoding='utf-8')
            self.assertIn("block_retired('%s')" % entry, source, entry)


if __name__ == '__main__':
    unittest.main()
