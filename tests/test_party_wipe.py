"""One character at 0 HP keeps the fight. Two real downs release the original approach."""
import unittest

from tools.run_original_role_trial import native_command_roles, rescue_prelude_commands, rescue_prelude_roles


def profile():
    return {'encounter_id': 'blood-knight', 'encounter_events': True,
            'transitions': [{'kind': 'players_defeated', 'source_group': 13605}],
            'native_plan': {'combat_ois': [812], 'rescue_hold_groups': [{'source_group': 13763}]}}


def configs():
    shared = {'frame_resource': 10, 'encounter_events': True, 'encounter_rendezvous': True,
              'encounters': [profile()]}
    return {'host': dict(shared), 'client': dict(shared)}


def snap(hp, enemies):
    return {'resource': 10, 'epoch': 1, 'character': {'hp': hp}, 'enemies': enemies}


class PartyWipeTests(unittest.TestCase):
    def setUp(self):
        self.world = type('World', (), {'encounter_summary': lambda self, resource, encounter: {
            'phase': 'combat', 'revision': 4}})()
        self.epochs = {'host': 1, 'client': 1}
        self.boss = [{'id': 'dynamic:dynamic:blood-knight:native:13107:16:0', 'oi': 812, 'hp': 800,
                      'spawn': {'kind': 'dynamic', 'parent_id': 'blood-knight',
                                'event_point': 'native:13107:16', 'ordinal': 0, 'generation': 1}}]

    def commands(self, host_hp, client_hp, host_enemies=None, client_enemies=None, epochs=None, pending=None, repeats=2):
        latest = {'host': snap(host_hp, self.boss if host_enemies is None else host_enemies),
                  'client': snap(client_hp, self.boss if client_enemies is None else client_enemies)}
        samples = {role: [latest[role]] * repeats for role in latest}
        return rescue_prelude_commands(self.world, 'session', configs(), latest, epochs or self.epochs, samples, pending)

    def test_one_knockout_does_not_open_the_rescue(self):
        self.assertEqual(self.commands(0, 120), [])
        self.assertEqual(self.commands(80, 0), [])
        self.assertEqual(self.commands(0, 0, host_enemies=[{**self.boss[0], 'hp': 0}]), [])
        self.world = type('World', (), {'encounter_summary': lambda self, resource, encounter: {
            'phase': 'aftermath', 'revision': 4}})()
        self.assertEqual(self.commands(0, 0), [])

    def test_both_knocked_out_releases_the_original_approach_on_both_machines(self):
        commands = self.commands(0, 0)
        self.assertEqual(len(commands), 1)
        command = commands[0]
        self.assertEqual(command['command_id'], 'rescue-prelude:10:blood-knight')
        self.assertNotIn('transition', command)
        self.assertEqual(sorted(command), ['client_epoch', 'command_id', 'encounter_id', 'generation', 'host_epoch', 'resource', 'session_id'])
        self.assertEqual(command['generation'], 5)
        self.assertEqual(rescue_prelude_roles(configs()), ['host', 'client'])
        self.assertEqual(native_command_roles({'transition': 'players_defeated', 'command_id': 'party-wipe:10:blood-knight'}, configs()), [])
        self.assertEqual(self.commands(0, 0, pending={command['command_id']: command}), [])
        self.assertEqual(self.commands(0, 0, epochs={'host': 1, 'client': 2}), [])

    def test_one_zero_sample_or_a_non_integer_does_not_release(self):
        self.assertEqual(self.commands(0, 0, repeats=1), [])
        latest = {'host': snap(0, self.boss), 'client': snap(0.0, self.boss)}
        samples = {role: [latest[role], latest[role]] for role in latest}
        self.assertEqual(rescue_prelude_commands(self.world, 'session', configs(), latest, self.epochs, samples), [])
        flickered = {'host': [snap(0, self.boss), snap(0, self.boss)],
                     'client': [snap(0, self.boss), snap(12, self.boss)]}
        self.assertEqual(rescue_prelude_commands(self.world, 'session', configs(), latest, self.epochs, flickered), [])

    def test_a_host_intro_is_mirrored_only_to_the_client(self):
        command = {'transition': 'start', 'command_id': 'host:1:10:start:abc'}
        self.assertEqual(native_command_roles(command, configs()), ['client'])
        rebuilt = {'transition': 'start', 'command_id': 'native-start:10:blood-knight'}
        self.assertEqual(native_command_roles(rebuilt, configs()), ['host', 'client'])

    def test_replica_boss_state_cannot_veto_authoritative_rescue(self):
        self.assertEqual(len(self.commands(0, 0, client_enemies=[])), 1)
        self.assertEqual(len(self.commands(0, 0, client_enemies=[{**self.boss[0], 'hp': 0}])), 1)
        self.assertEqual(self.commands(0, 10, client_enemies=[]), [])
        self.assertEqual(self.commands(0, 0, host_enemies=[]), [])


if __name__ == '__main__':
    unittest.main()
