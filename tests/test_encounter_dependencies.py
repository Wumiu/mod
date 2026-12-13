from copy import deepcopy
from pathlib import Path
import unittest
from tools.fusion_chunks import GameFile
from tools.encounter_profile import blood_knight_profile
from tools.encounter_dependencies import compile_dependencies


class EncounterDependencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with GameFile(Path(__file__).resolve().parents[1]/'Blood root.dat')as game:
            cls.frame=next(game.frames([10],include_instances=True))
        # These native child links were independently read from resource 10.
        cls.graph={'frame_resource':10,'scopes':[
            {'parent_group':17462,'children':[{'group':17463},{'group':17464}]},
            {'parent_group':17477,'children':[{'group':17478},{'group':17479}]}]}

    def test_data_query_closure_keeps_conditions_and_excludes_world_debug_creation(self):
        profile=blood_knight_profile(self.frame);old=deepcopy(profile)
        rows=compile_dependencies(self.frame,self.graph,[profile]);self.assertEqual(profile,old)
        self.assertEqual(len(rows),1);row=rows[0]
        self.assertEqual(row['source_group'],13107)
        self.assertEqual(row['actor_ois'],[158,2162])
        self.assertEqual({g['source_group']for g in row['groups']},{17462,17463,17464,17477,17478,17479})
        self.assertEqual(row['blocked_loops'],['デバッグ増幅光'])

    def test_different_native_resource_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'another resource'):
            compile_dependencies(self.frame,{**self.graph,'frame_resource':9},[blood_knight_profile(self.frame)])

    def test_unexpected_lookup_creation_is_refused(self):
        frame=deepcopy(self.frame)
        frame['events']['groups'][17477]['actions'][0]['parameters'].append({'code':9,'created_object':{'oi':123}})
        with self.assertRaisesRegex(ValueError,'world mutation'):
            compile_dependencies(frame,self.graph,[blood_knight_profile(frame)])
