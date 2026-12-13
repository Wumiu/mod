from pathlib import Path
import unittest
from coop.static_profile import get_static_game
from tools.enemy_provenance_profile import compile_profile,hp_placements,PLAYER_CONTEXT
from tools.native_profile import DAT_SHA256
from coop.character_fields import SKILL_GLOBALS
import json

ROOT=Path(__file__).resolve().parents[1]

class EnemySourceProfileTests(unittest.TestCase):
    def test_persisted_skill_fields_cover_every_censused_absorption_reward(self):
        report=json.loads((ROOT/'_dev/qoder/m45-rewards/absorption-lifecycle.json').read_text(encoding='utf-8-sig'))
        required={index for family in report['absorbable_enemy_families'] for index in family['skill_globals']}
        self.assertLessEqual(required,set(SKILL_GLOBALS))
    def test_all_gameplay_resources_use_the_existing_census_and_real_constructors(self):
        game=get_static_game(ROOT/'Blood root.dat',DAT_SHA256)
        for frame in game.frames(range(9,15),include_instances=True,copy=False):
            p=compile_profile(frame)
            self.assertEqual(len(p['families']),47)
            self.assertTrue(p['roots']);self.assertTrue(p['births'])
            self.assertTrue(all(row['parent_oi'] not in PLAYER_CONTEXT for row in p['births']))
            groups=frame['events']['groups']
            for spec in p['roots']+p['births']:
                source=groups[spec['group']]
                self.assertEqual(spec['group_offset'],source['runtime_offset'])
                action=next(a for a in source['actions'] if a['runtime_offset']==spec['action_offset'])
                self.assertTrue(any(v.get('created_object')=={'oi':spec['oi'],'hfii':spec['hfii']} and
                    v.get('position',{}).get('parent_oi')==spec['parent_oi'] for v in action['parameters']))

    def test_controller_and_hp_carrier_are_not_collapsed_by_the_family_census(self):
        frame=next(get_static_game(ROOT/'Blood root.dat',DAT_SHA256).frames([9],copy=False))
        p=compile_profile(frame)
        root=next(r for r in p['roots'] if r['oi']==785)
        family=next(f for f in p['families'] if f['family_id']==root['family_id'])
        self.assertEqual(family['hp_ois'],[1613]);self.assertNotIn(785,family['hp_ois'])
        self.assertTrue(any(b['oi']==1613 for b in p['births']))
        marker={'id':'source','oi':1280,'enemy_oi':785,'x':0,'y':0,'layer':6}
        hp=hp_placements([marker],p)
        self.assertEqual(len(hp),1);self.assertEqual(hp[0]['enemy_oi'],1613)
        self.assertTrue(hp[0]['requires_source_parent']);self.assertEqual(hp[0]['source_placement_id'],'source')

if __name__=='__main__':unittest.main()
