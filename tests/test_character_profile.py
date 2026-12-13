import json
from pathlib import Path
import unittest
from tools.character_profile import compile_profile, expression
from tools.fusion_chunks import GameFile

ROOT=Path(__file__).resolve().parents[1]
GRAPH=ROOT/'_dev/verification/native-main-and-child-event-scopes-20261028-v2.json'


@unittest.skipUnless(GRAPH.exists(),'local native scope evidence absent')
class OriginalCharacterProfileTests(unittest.TestCase):
    def test_actual_second_map_native_scopes_preserve_character_semantics_with_a_different_definition_actor(self):
        other=ROOT/'_dev/verification/enemy-story-host-native-scopes-20261030.json'
        with GameFile(ROOT/'Blood root.dat')as game:
            frames={f['index']:f for f in game.frames([9,10])}
        old=compile_profile(frames[9],json.loads(GRAPH.read_text())['graph'])
        new=compile_profile(frames[10],json.loads(other.read_text())['graph'])
        self.assertEqual(len(new['groups']),166)
        self.assertIn(2162,new['actors']);self.assertNotIn(1633,new['actors'])
        for key in ('level','cost','stats','statue_qualifier','actor_writes','global_writes','special_values'):
            # The definition actor is different, while real player fields,
            # caps, costs, formula inputs and native write destinations agree.
            if key=='actor_writes':
                canonical={('1633'if oi=='2162'else oi):indices for oi,indices in new[key].items()}
                self.assertEqual(canonical,old[key])
            else:self.assertEqual(new[key],old[key])
    def test_original_status_rings_level_cost_and_statue_category_are_profiled_together(self):
        with GameFile(ROOT/'Blood root.dat')as game:
            frame=next(game.frames([9]));profile=compile_profile(frame,json.loads(GRAPH.read_text())['graph'])
        self.assertEqual(len(profile['groups']),166)
        self.assertEqual(len(profile['finalizers']),1)
        self.assertIn(681,profile['actors'])
        self.assertEqual(len(profile['stats']),6)
        self.assertEqual(profile['statue_qualifier'],93)
        self.assertEqual(profile['cost'][0],'floor')  # SDK opcode 31 is Floor, not Ceil.
        self.assertIn('指輪効果',profile['loops'])
        self.assertEqual(profile['special_values'],[[605,24],[646,13],[647,13],[650,13],[672,13]])

    def test_unknown_math_does_not_silently_use_an_approximation(self):
        with self.assertRaisesRegex(ValueError,'unsupported'):
            expression({'expression':{'tokens':[{'type':32,'opcode':80}]}})


if __name__=='__main__':unittest.main()
