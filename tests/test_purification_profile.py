import json
from pathlib import Path
import unittest
from tools.fusion_chunks import GameFile
from tools.purification_profile import compile_profile

ROOT=Path(__file__).resolve().parents[1]
GRAPH=ROOT/'_dev/verification/native-main-and-child-event-scopes-20261028-v2.json'


@unittest.skipUnless(GRAPH.exists(),'native scope evidence absent')
class PurificationSourceTests(unittest.TestCase):
    def test_native_purification_and_all_six_corpse_grants_have_source_backed_limits(self):
        with GameFile(ROOT/'Blood root.dat')as game:
            profile=compile_profile(next(game.frames([9])),json.loads(GRAPH.read_text())['graph'])
        self.assertEqual((profile['threshold'],profile['reset'],profile['cost']),(75,15,20))
        self.assertEqual(profile['created'],{'oi':1408,'hfii':4439})
        self.assertEqual(len(profile['members']),2)
        self.assertEqual(sorted(r['index']for r in profile['grants']),[351,353,354,356,357,358])
        self.assertTrue(all(r['amount']==20 for r in profile['grants']))
        self.assertEqual(len(profile['actor_groups']),3)
