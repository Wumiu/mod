import unittest
from tools.run_original_role_trial import choose_targets,shared_enemy_ids,shared_snapshot_entities


class EnrollmentTests(unittest.TestCase):
    def test_non_absorbable_enemy_and_boss_are_enrolled_by_source_admission(self):
        spawn={'kind':'dynamic','parent_id':'blood-knight','event_point':'native:13107:16','ordinal':0,'generation':1}
        boss={'id':'boss','oi':812,'x':100,'y':100,'hp':2000,'spawn':spawn}
        enemy={'id':'soldier','oi':779,'x':100,'y':100,'hp':38}
        state={role:{'pose':{'x':100,'y':100},'enemies':[dict(boss),dict(enemy)]}for role in ('host','client')}
        self.assertEqual(set(choose_targets(state,0,{'boss','soldier'})),{'boss','soldier'})
        self.assertEqual(choose_targets(state,0,set()),[])
        state['client']['enemies'][0]['spawn']={**spawn,'ordinal':9}
        self.assertEqual(choose_targets(state,0,{'boss','soldier'}),['soldier'])

    def test_absorption_does_not_filter_observation_or_snapshot_admission(self):
        config={'markers':[{'id':'soldier','coop_enabled':True,'capabilities':{'phases':True}}],
            'enemy_lifecycle':True,'absorption_proof':True,'death_config':{'absorption_ois':[781]}}
        self.assertEqual(shared_enemy_ids(object(),11,config,[]),{'soldier'})
        config['markers'][0]['capabilities']['phases']=False
        self.assertEqual(shared_enemy_ids(object(),11,config,[]),set())
    def test_observed_but_unsupported_family_does_not_block_an_admitted_encounter(self):
        class World:
            def snapshot_entities(self,resource):return [{'id':'admitted'},{'id':'observed-only'},{'id':'boss'}]
        config={'markers':[{'id':'admitted','coop_enabled':True},{'id':'observed-only','coop_enabled':False}],
            'encounter_events':True,'encounters':[{'native_plan':{'combat_ois':[812]}}]}
        rows=shared_snapshot_entities(World(),9,config,[{'id':'boss','oi':812,'spawn':{'kind':'dynamic'}}])
        self.assertEqual([r['id']for r in rows],['admitted','boss'])
    def test_shared_caster_can_be_outside_other_players_camera_and_range(self):
        enemy={'id':'caster','oi':781,'x':100,'y':100,'hp':68}
        state={r:{'pose':{'x':x,'y':100},'enemies':[dict(enemy)]}
               for r,x in (('host',100),('client',5000))}
        self.assertEqual(choose_targets(state,4),['caster'])
        state['client']['enemies']=[]
        self.assertEqual(choose_targets(state,4),[])
        state['client']['enemies']=[dict(enemy)]
        state['host']['pose']['x']=5000
        self.assertEqual(choose_targets(state,4),[])

    def test_observed_only_families_cannot_be_enrolled(self):
        enemy={'id':'other','oi':793,'x':100,'y':100,'hp':68}
        state={r:{'pose':{'x':100,'y':100},'enemies':[dict(enemy)]} for r in ('host','client')}
        self.assertEqual(choose_targets(state,4,set()),[])
        self.assertEqual(choose_targets(state,4,{'other'}),['other'])

    def test_dynamic_boss_requires_matching_provenance_on_both_native_records(self):
        spawn={'kind':'dynamic','parent_id':'blood-knight','event_point':'native:13107:16','ordinal':0,'generation':1}
        enemy={'id':'dynamic:dynamic:blood-knight:native:13107:16:0','oi':812,'x':100,'y':100,'hp':0.5,'spawn':spawn}
        state={role:{'pose':{'x':100,'y':100},'enemies':[dict(enemy)]} for role in ('host','client')}
        self.assertEqual(choose_targets(state,0,{enemy['id']}),[enemy['id']])
        state['client']['enemies'][0]['x']=500
        self.assertEqual(choose_targets(state,0,{enemy['id']}),[enemy['id']])
        state['client']['enemies'][0]['x']=100
        state['client']['enemies'][0]['spawn']={**spawn,'ordinal':1}
        self.assertEqual(choose_targets(state,0,{enemy['id']}),[])
        state['client']['enemies'][0]['spawn']=spawn
        state['client']['enemies'][0]['hp']=0
        self.assertEqual(choose_targets(state,0,{enemy['id']}),[])
        placed={'id':'static','oi':781,'x':100,'y':100,'hp':40}
        static={role:{'pose':{'x':100,'y':100},'enemies':[dict(placed)]} for role in ('host','client')}
        static['client']['enemies'][0]['x']=130
        self.assertEqual(choose_targets(static,0,{placed['id']}),[placed['id']])
        static['client']['enemies'][0]['oi']=779
        self.assertEqual(choose_targets(static,0,{placed['id']}),[])

    def test_zero_enrolls_every_verified_target_beyond_the_old_64_cap(self):
        enemies=[{'id':'spawn-%03d'%n,'oi':781,'x':100+n,'y':100,'hp':68}
                 for n in range(130)]
        state={role:{'resource':9,'pose':{'x':100,'y':100},'enemies':[dict(row) for row in enemies]}
               for role in ('host','client')}
        allowed={row['id'] for row in enemies}
        selected=choose_targets(state,0,allowed)
        self.assertEqual(len(selected),130)
        self.assertEqual(set(selected),allowed)
        self.assertEqual(len(choose_targets(state,65,allowed)),65)
        with self.assertRaises(ValueError):
            choose_targets(state,-1,allowed)


if __name__=='__main__':unittest.main()
