import unittest
from tools.ability_scopes import descendants,dispatch


class NativeAbilityScopeTests(unittest.TestCase):
    def graph(self):return {'scopes':[{'parent_group':0,'children':[{'group':1},{'group':1},{'group':2}]},
                                    {'parent_group':1,'children':[{'group':3}]}]}
    def test_or_duplicates_and_shared_descendants_are_not_replayed_twice(self):
        self.assertEqual(descendants(self.graph(),0,4),[0,1,2,3])
    def test_cycles_and_out_of_program_children_cannot_enable_a_replay_scope(self):
        g=self.graph();g['scopes'].append({'parent_group':3,'children':[{'group':0}]})
        with self.assertRaises(ValueError):descendants(g,0,4)
        with self.assertRaises(ValueError):descendants(self.graph(),0,3)
    def test_common_flag_conditions_on_an_extension_are_not_mistaken_for_extension_api_calls(self):
        self.assertEqual(dispatch(32,-24,'conditions'),'common_object')
        self.assertEqual(dispatch(32,-25,'conditions'),'common_object')
        self.assertEqual(dispatch(32,-81,'conditions'),'extension')
        self.assertEqual(dispatch(32,79,'actions'),'common_object')
        self.assertEqual(dispatch(32,80,'actions'),'extension')


if __name__=='__main__':unittest.main()
