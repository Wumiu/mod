"""An authority error must still drain native cleanup, not rerun game events."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from tools import run_original_role_trial as runner
from tests.test_continuous_role_session import FakeDevice,FakeScript


class CoordinatorFailureCleanupTests(unittest.TestCase):
    def test_queued_encounter_errors_cannot_interrupt_cleanup_a_second_time(self):
        device=FakeDevice();original_load=FakeScript.load
        def load(script):
            original_load(script)
            script.emit({'kind':'native_encounter_entry','role':script.role,'epoch':1,
                'resource':9,'encounter_id':'unknown-encounter','inside':True,'observation_id':'first'})
        def prepare(role,pid,trial,seconds,*args):
            return {'role':role,'trial':trial,'frame_resource':9,'max_ms':0},{},{}
        with tempfile.TemporaryDirectory(prefix='encounter-failure-cleanup-')as base:
            folder=Path(base)/'trial'
            argv=['trial','--host-pid','101','--client-pid','202','--seconds','0','--rediscover','--output',str(folder)]
            with patch.object(runner,'prepare',prepare), \
                    patch.object(runner,'PreparationExecutor',ThreadPoolExecutor), \
                    patch.object(runner,'warm_static_catalog',lambda:{}), \
                    patch.object(runner,'warm_static_profiles',lambda *args:{}), \
                    patch.object(FakeScript,'load',load), \
                    patch.dict(sys.modules,{'frida':SimpleNamespace(get_local_device=lambda:device)}), \
                    patch.object(sys,'argv',argv):
                with self.assertRaises(SystemExit)as caught:runner.main()
            self.assertEqual(caught.exception.code,1)
            report=json.loads((folder/'result.json').read_text())
            self.assertIn('unknown encounter',report['error'])
            self.assertEqual(report['cleanup_state']['state'],'clean')
            self.assertEqual(set(report['completions']),{'host','client'})
            self.assertTrue(all(not s.loaded for s in device.current.values()))


if __name__=='__main__':unittest.main()
