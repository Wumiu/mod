from pathlib import Path
import json
import unittest
from tools.fusion_chunks import GameFile
from tools.weapon_event_profile import compile_profile


ROOT=Path(__file__).resolve().parents[1]


@unittest.skipUnless((ROOT/'_dev/verification/native-main-and-child-event-scopes-20261028-v2.json').exists(),'local read-only scope graph absent')
class NativeWeaponConstructorProfileTests(unittest.TestCase):
    def test_native_subtree_reuses_nine_original_constructor_families_without_shared_global_writes(self):
        graph=json.loads((ROOT/'_dev/verification/native-main-and-child-event-scopes-20261028-v2.json').read_text())['graph']
        with GameFile(ROOT/'Blood root.dat')as game:
            frame=next(game.frames([9]));profile=compile_profile(frame,game.objects,graph,703)
        self.assertEqual(profile['source_root'],3963);self.assertEqual(len(profile['members']),40)
        self.assertEqual(len(profile['constructor_types']),9);self.assertIn(349,profile['weapon_ids'])
        self.assertEqual(profile['stage'],{'actor_oi':122,'field':0,'source_oi':490,'source_field':4})
        self.assertEqual(profile['globals'],[6,34])


if __name__=='__main__':unittest.main()
