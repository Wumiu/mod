"""Reproduce a saved ready-room journal followed by a new original session."""
import unittest
from coop.role_world import HostWorldRuntime
from tools.run_original_role_trial import (encounter_runtime_id, confirm_encounter_start, resumed_encounter_starts,
                                           encounter_bodies_ready, encounter_recipients)
from tests.test_world_encounter import profile


class EncounterReconnectTests(unittest.TestCase):
    def test_completed_rescue_retries_only_for_the_original_recipient_lifetime(self):
        roles = ['host', 'client']
        end = dict(resource=10, encounter_id='blood-knight', generation=7,
                   transition='dialogue_completed', host_epoch=3, client_epoch=5)
        completed = {(10, 'blood-knight'): end}
        # A live intro, a prelude release, the observed rescue and the closing
        # dialogue all belong to the original scene. Either role can leave first.
        prelude = dict(end, generation=5)
        del prelude['transition']
        for command in (dict(end, transition='start', generation=4), prelude,
                        dict(end, transition='players_defeated', generation=6), end):
            with self.subTest(command=command):
                self.assertEqual(encounter_recipients(command, roles, {'host': 3, 'client': 5}, completed), roles)
                self.assertEqual(encounter_recipients(command, roles, {'host': 4, 'client': 5}, completed), ['client'])
                self.assertEqual(encounter_recipients(command, roles, {'host': 3, 'client': 6}, completed), ['host'])
                self.assertEqual(encounter_recipients(command, roles, {'host': 4, 'client': 6}, completed), [])
                self.assertEqual(encounter_recipients(command, ['client'], {'host': 3, 'client': 6}, completed), [])

    def test_incomplete_fights_other_encounters_and_new_rematches_still_reconstruct(self):
        epochs = {'host': 4, 'client': 6}
        end = dict(resource=10, encounter_id='blood-knight', generation=7,
                   transition='dialogue_completed', host_epoch=3, client_epoch=5)
        completed = {(10, 'blood-knight'): end}
        start = dict(end, transition='start', generation=4)
        self.assertEqual(encounter_recipients(start, ['host','client'], epochs, {}), ['host','client'])
        for command in (dict(start, resource=11), dict(start, encounter_id='another'),
                        dict(start, generation=8, source_group=13147)):
            self.assertEqual(encounter_recipients(command, ['client'], epochs, completed), ['client'])

    def test_reconstruction_waits_for_initialized_bodies_before_restoring_saved_hp(self):
        p={'native_plan':{'combat_ois':[812]}}
        receipt={'created':[{'oi':812,'id':'boss'},{'oi':2189,'id':'bar'}]}
        self.assertFalse(encounter_bodies_ready(p,receipt,{'enemies':[]}))
        self.assertFalse(encounter_bodies_ready(p,receipt,{'enemies':[{'id':'other'}]}))
        self.assertTrue(encounter_bodies_ready(p,receipt,{'enemies':[{'id':'boss'}]}))
        self.assertFalse(encounter_bodies_ready(p,{'created':[]},{'enemies':[{'id':'boss'}]}))
    def restarted(self):
        world=HostWorldRuntime('world',{10:set()},{10:[profile()]})
        world.presence('host',10,1);world.presence('client',10,1)
        for role in('host','client'):
            world.observe_encounter_entry(10,'blood-knight',role,False,role+':1:blood-knight:1')
            world.observe_encounter_entry(10,'blood-knight',role,True,role+':1:blood-knight:2')
        world.request_encounter_start(10,'blood-knight','host','old-request')
        self.assertEqual(world.encounter_summary(10,'blood-knight')['phase'],'ready')
        restored=HostWorldRuntime.restore(world.checkpoint())
        restored.reset_encounter_admission();restored.bind_native_execution(10,1)
        self.assertEqual(restored.encounter_summary(10,'blood-knight')['inside'],[])
        self.assertEqual(restored.encounter_summary(10,'blood-knight')['phase'],'dormant')
        return restored

    def enter(self,world):
        for role in('host','client'):
            original=role+':1:blood-knight:1'
            scoped=encounter_runtime_id('new-session',role,1,10,'entry',original)
            world.observe_encounter_entry(10,'blood-knight',role,True,scoped)
            if role=='host':world.request_encounter_start(10,'blood-knight','host','new-request')
        self.assertEqual(world.encounter_summary(10,'blood-knight')['phase'],'ready')

    def test_reused_native_counter_from_an_old_connection_cannot_abort_new_admission(self):
        world=self.restarted();self.enter(world)
        self.assertNotEqual(encounter_runtime_id('old','host',1,10,'entry','first'),
                            encounter_runtime_id('new','host',1,10,'entry','first'))

    def test_private_host_start_receipt_commits_combat_and_allows_the_later_boss_outcome(self):
        world=self.restarted();self.enter(world)
        command={'transition':'start','encounter_id':'blood-knight','command_id':'start-native'}
        receipt={'writes':{'499':1}}
        result=confirm_encounter_start(world,'new-session',10,1,command,receipt,[profile()])
        self.assertEqual(result['phase'],'combat')
        revision=world.ledger(10).revision
        confirm_encounter_start(world,'new-session',10,1,command,receipt,[profile()])
        self.assertEqual(world.ledger(10).revision,revision)
        world.observe_encounter_native(10,'blood-knight',{
            'event_id':'real-source-boss-death','source_group':13123,'map_incarnation':1})
        world.reset_encounter_admission()
        state=world.encounter_summary(10,'blood-knight')
        self.assertEqual(state['phase'],'aftermath');self.assertEqual(state['outcome'],'boss_defeated')

    def test_unverified_start_readback_cannot_advance_the_authority(self):
        world=self.restarted();self.enter(world)
        command={'transition':'start','encounter_id':'blood-knight','command_id':'start-native'}
        for writes in({}, {'499':0}):
            with self.assertRaisesRegex(ValueError,'write receipt differs'):
                confirm_encounter_start(world,'new-session',10,1,command,{'writes':writes},[profile()])
        self.assertEqual(world.encounter_summary(10,'blood-knight')['phase'],'ready')

    def test_saved_active_fight_reconstructs_after_both_fresh_native_lifetimes_report(self):
        world=self.restarted();self.enter(world)
        command={'transition':'start','encounter_id':'blood-knight','command_id':'first-start'}
        confirm_encounter_start(world,'first-session',10,1,command,{'writes':{'499':1}},[profile()])
        world=HostWorldRuntime.restore(world.checkpoint());world.reset_encounter_admission()
        configs={r:{'frame_resource':10,'encounter_events':True,'encounter_rendezvous':True,'encounters':[profile()]}for r in ('host','client')}
        epochs={'host':2,'client':3};latest={r:{'resource':10,'epoch':epochs[r]}for r in configs}
        self.assertEqual(resumed_encounter_starts(world,'new',configs,{'host':latest['host']},epochs),[])
        commands=resumed_encounter_starts(world,'new',configs,latest,epochs)
        self.assertEqual(len(commands),1);self.assertEqual(commands[0]['transition'],'start')
        before=world.checkpoint()
        result=confirm_encounter_start(world,'new',10,2,commands[0],{'writes':{'499':1}},[profile()])
        self.assertTrue(result['reconstructed']);self.assertEqual(world.checkpoint(),before)
        latest['client']['epoch']=1
        self.assertEqual(resumed_encounter_starts(world,'new',configs,latest,epochs),[])

    def test_a_live_intro_is_not_rebuilt_at_the_same_revision(self):
        world=self.restarted();self.enter(world)
        command={'transition':'start','encounter_id':'blood-knight','command_id':'host:1:10:13107:1'}
        confirm_encounter_start(world,'new-session',10,1,command,{'writes':{'499':1}},[profile()])
        configs={r:{'frame_resource':10,'encounter_events':True,'encounter_rendezvous':True,'encounters':[profile()]}for r in ('host','client')}
        epochs={'host':1,'client':1};latest={r:{'resource':10,'epoch':1}for r in configs}
        revision=world.encounter_summary(10,'blood-knight')['revision']
        live={'session_id':'new','resource':10,'host_epoch':1,'client_epoch':1,'generation':revision,
              'command_id':'host:1:10:13107:1','encounter_id':'blood-knight','transition':'start'}
        self.assertEqual(resumed_encounter_starts(world,'new',configs,latest,epochs,{live['command_id']:live}),[])
        rebuilt=resumed_encounter_starts(world,'new',configs,latest,epochs)
        self.assertEqual(len(rebuilt),1);self.assertEqual(rebuilt[0]['generation'],revision)
        # A rematch waits for host interaction on return; never auto-spawn a phantom Boss.
        self.assertEqual(resumed_encounter_starts(world,'new',configs,latest,epochs,rematched={(10,'blood-knight')}),[])


if __name__=='__main__':unittest.main()
