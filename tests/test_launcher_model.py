import unittest
from pathlib import Path
from tools.launcher_model import candidate_pids,expected_game,select_game,command


class LauncherModelTests(unittest.TestCase):
    def test_discovery_disambiguates_original_and_isolated_game_by_full_path(self):
        pids=candidate_pids('"Blood root.exe","12","Console"\n"Blood root.exe","15","Console"\nINFO: none')
        self.assertEqual(pids,[12,15])
        rows=[(12,expected_game('host')),(15,expected_game('client'))]
        self.assertEqual(select_game('host',rows),12);self.assertEqual(select_game('client',rows),15)
        with self.assertRaises(ValueError):select_game('host',rows+[(18,expected_game('host'))])
    def test_user_start_only_builds_adapter_supervisor_arguments_and_safe_stop_file(self):
        args=command('python.exe','client',15,'192.168.1.6',18772,'abcdefgh','reports','stop')
        self.assertIn('--stop-file',args);self.assertIn('15',args);self.assertIn('192.168.1.6',args)
        self.assertTrue(args[2].endswith('campaign_session.py'))
        self.assertNotIn(str(expected_game('client')),args)
        for code in ['','short','with spaces 123']:
            with self.assertRaises(ValueError):command('python','client',15,'host',18772,code,'reports','stop')
        with self.assertRaises(ValueError):command('python','host',12,'host',0,'abcdefgh','reports','stop')


if __name__=='__main__':unittest.main()
