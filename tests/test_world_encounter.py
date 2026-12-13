import unittest

from coop.role_world import HostWorldRuntime


def profile():
    return {'schema': 'bloodroot.encounter_profile.v1', 'encounter_id': 'blood-knight',
            'resource': 10, 'native_adapted': False, 'owned_ois': [812], 'gate_ois': [909, 1276],
            'transitions': [
                {'kind': kind, 'source_group': group, 'runtime_offset': group * 10,
                 'writes': [{'index': 499, 'value': value, 'action_offset': group * 10 + 16}]}
                for kind, group, value in (('start', 13107, 1), ('boss_defeated', 13123, 2),
                                           ('players_defeated', 13605, 2), ('dialogue_completed', 13138, 4))]}


class WorldEncounterIntegrationTests(unittest.TestCase):
    def test_entering_a_new_resource_registers_its_encounter_without_resetting_it(self):
        world=HostWorldRuntime('world',{9:set()})
        self.assertEqual(world.encounter_summaries(),[])
        world.register_resource(10,{'new-placement'},[profile()])
        world.observe_encounter_entry(10,'blood-knight','host',True,'host-entry')
        saved=world.encounter_summary(10,'blood-knight')
        world.register_resource(10,{'another-placement'},[profile()])
        self.assertEqual(world.encounter_summary(10,'blood-knight'),saved)
        self.assertEqual(world.static_identities[10],{'new-placement','another-placement'})
        changed=profile();changed['transitions'][0]['writes'][0]['value']=99
        with self.assertRaises(ValueError):world.register_resource(10,{'bad'},[changed])
        self.assertNotIn('bad',world.static_identities[10])

    def world(self):
        world = HostWorldRuntime('world', {10: set()}, {10: [profile()]})
        world.presence('host', 10, 1)
        world.presence('client', 10, 1)
        world.observe_encounter_entry(10, 'blood-knight', 'host', True, 'host-entry')
        world.observe_encounter_entry(10, 'blood-knight', 'client', True, 'client-entry')
        return world

    def start(self, world):
        request = world.request_encounter_start(10, 'blood-knight', 'client', 'start-request')
        self.assertTrue(request['ready'])
        world.observe_encounter_native(10, 'blood-knight', {
            'event_id': 'start', 'source_group': 13107, 'map_incarnation': 1})

    def test_player_defeat_is_not_boss_kill_and_completion_survives_restore(self):
        world = self.world(); self.start(world)
        world.observe_encounter_native(10, 'blood-knight', {
            'event_id': 'rescue', 'source_group': 13605, 'map_incarnation': 1})
        self.assertNotIn('blood-knight', world.maps.view('resource-10').defeated_bosses)
        world.observe_encounter_native(10, 'blood-knight', {
            'event_id': 'dialogue', 'source_group': 13138, 'map_incarnation': 1})
        view = world.maps.view('resource-10')
        self.assertEqual(view.snapshot['encounters'][0]['phase'], 'completed')
        restored = HostWorldRuntime.restore(world.checkpoint())
        self.assertEqual(restored.encounter_summaries(), world.encounter_summaries())
        self.assertEqual(restored.maps.view('resource-10').defeated_bosses, frozenset())
        duplicate = restored.observe_encounter_native(10, 'blood-knight', {
            'event_id': 'dialogue', 'source_group': 13138, 'map_incarnation': 1})
        revision = restored.ledger(10).revision
        restored.observe_encounter_native(10, 'blood-knight', {
            'event_id': 'dialogue', 'source_group': 13138, 'map_incarnation': 1})
        self.assertEqual(restored.ledger(10).revision, revision)
        self.assertEqual(duplicate['phase'], 'completed')

    def test_boss_death_has_one_persistent_world_fact(self):
        world = self.world(); self.start(world)
        world.observe_encounter_native(10, 'blood-knight', {
            'event_id': 'boss-death', 'source_group': 13123, 'map_incarnation': 1})
        self.assertEqual(world.maps.view('resource-10').defeated_bosses, frozenset({'blood-knight'}))
        restored = HostWorldRuntime.restore(world.checkpoint())
        self.assertEqual(restored.maps.view('resource-10').defeated_bosses, frozenset({'blood-knight'}))
        self.assertEqual(restored.encounter_summaries()[0]['outcome'], 'boss_defeated')

    def test_v1_world_checkpoint_remains_restorable(self):
        world = HostWorldRuntime('world', {9: set()})
        world.presence('host', 9, 1)
        old = world.checkpoint()
        old['schema'] = 'bloodroot.host_world_runtime.v1'
        del old['encounters']
        restored = HostWorldRuntime.restore(old)
        self.assertEqual(restored.encounter_summaries(), [])


if __name__ == '__main__':
    unittest.main()
