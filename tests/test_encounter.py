from copy import deepcopy
import unittest

from coop.encounter import EncounterAuthority
from tools.encounter_profile import blood_knight_profile, validate_profile, constructor_manifest, rematch_applications
from tools.fusion_chunks import GameFile
from tools.native_profile import DAT_SHA256
from tools.role_trial_profile import compile_profile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def profile():
    return {
        'schema': 'bloodroot.encounter_profile.v1', 'encounter_id': 'blood-knight',
        'resource': 10, 'native_adapted': False, 'owned_ois': [812], 'gate_ois': [909, 1276],
        'transitions': [
            {'kind': kind, 'source_group': group, 'runtime_offset': group * 10,
             'writes': [{'index': 499, 'value': value, 'action_offset': group * 10 + 16}]}
            for kind, group, value in (('start', 13107, 1), ('boss_defeated', 13123, 2),
                                       ('players_defeated', 13605, 2), ('dialogue_completed', 13138, 4))],
    }


class EncounterAuthorityTests(unittest.TestCase):
    def setUp(self):
        self.encounter = EncounterAuthority('world', profile())
        self.encounter.observe_entry('host', True, 'entry-host-1')
        self.encounter.observe_entry('client', True, 'entry-client-1')

    def start(self):
        request = self.encounter.request_start('client', 'start-1')
        self.assertTrue(request['ready'])
        return self.encounter.observe_native(
            {'event_id': 'native-start-1', 'source_group': 13107, 'map_incarnation': 1})

    def test_either_player_can_request_but_native_start_waits_for_both_entries(self):
        encounter = EncounterAuthority('world', profile())
        encounter.observe_entry('client', True, 'client-inside')
        waiting = encounter.request_start('client', 'start-request')
        self.assertFalse(waiting['ready'])
        self.assertEqual(waiting['waiting_for'], ['host'])
        with self.assertRaises(ValueError):
            encounter.observe_native({'event_id': 'early', 'source_group': 13107, 'map_incarnation': 1})
        encounter.observe_entry('host', True, 'host-inside')
        self.assertEqual(encounter.summary()['phase'], 'ready')
        started = encounter.observe_native({'event_id': 'start', 'source_group': 13107, 'map_incarnation': 1})
        self.assertEqual(started['phase'], 'combat')
        self.assertEqual(started['gate_policy'], 'release_owned_instances_only')

    def test_boss_death_and_player_defeat_are_distinct_and_dialogue_is_once(self):
        for group, outcome in ((13123, 'boss_defeated'), (13605, 'players_defeated')):
            encounter = EncounterAuthority('world', profile())
            for player in ('host', 'client'):
                encounter.observe_entry(player, True, player + '-entry')
            encounter.request_start('host', 'request')
            encounter.observe_native({'event_id': 'start', 'source_group': 13107, 'map_incarnation': 1})
            resolved = encounter.observe_native({'event_id': 'outcome', 'source_group': group, 'map_incarnation': 1})
            self.assertEqual(resolved['outcome'], outcome)
            duplicate = encounter.observe_native({'event_id': 'outcome', 'source_group': group, 'map_incarnation': 1})
            self.assertEqual(duplicate, resolved)
            completed = encounter.observe_native({'event_id': 'dialogue', 'source_group': 13138, 'map_incarnation': 1})
            self.assertEqual(completed['phase'], 'completed')
            self.assertEqual(encounter.observe_native(
                {'event_id': 'dialogue', 'source_group': 13138, 'map_incarnation': 1}), completed)
            with self.assertRaises(ValueError):
                encounter.observe_native({'event_id': 'other-outcome', 'source_group': 13123, 'map_incarnation': 1})

    def test_checkpoint_keeps_receipts_and_late_adoption_cannot_replay_start(self):
        self.start()
        self.encounter.observe_native({'event_id': 'defeat', 'source_group': 13605, 'map_incarnation': 1})
        restored = EncounterAuthority.restore(self.encounter.checkpoint())
        self.assertEqual(restored.summary(), self.encounter.summary())
        self.assertEqual(restored.observe_native(
            {'event_id': 'defeat', 'source_group': 13605, 'map_incarnation': 1})['outcome'], 'players_defeated')
        with self.assertRaises(ValueError):
            restored.observe_native({'event_id': 'restart', 'source_group': 13107, 'map_incarnation': 2}, adopt_existing=True)
        broken = self.encounter.checkpoint(); broken['state']['revision'] += 1
        with self.assertRaises(ValueError):
            EncounterAuthority.restore(broken)

    def test_command_reuse_and_pointer_or_unverified_profile_are_rejected(self):
        first = self.encounter.request_start('host', 'same-command')
        self.assertEqual(self.encounter.request_start('host', 'same-command'), first)
        with self.assertRaises(ValueError):
            self.encounter.request_start('client', 'same-command')
        bad = profile(); bad['native_adapted'] = True
        with self.assertRaises(ValueError):
            validate_profile(bad)
        with self.assertRaises(ValueError):
            self.encounter.observe_native({'event_id': 'bad', 'source_group': 999, 'map_incarnation': 1})

    def test_ordinary_boss_declares_direct_completion_without_rescue_or_dialogue(self):
        simple = profile()
        simple['encounter_id'] = 'ordinary-boss'
        simple['transitions'] = simple['transitions'][:2]
        simple['transitions'][1].update(from_phase='combat', to_phase='completed')
        encounter = EncounterAuthority('ordinary-world', simple)
        for player in ('host', 'client'):
            encounter.observe_entry(player, True, player + '-simple-entry')
        encounter.request_start('host', 'simple-start-request')
        encounter.observe_native({'event_id': 'simple-start', 'source_group': 13107, 'map_incarnation': 1})
        result = encounter.observe_native({'event_id': 'simple-end', 'source_group': 13123, 'map_incarnation': 1})
        self.assertEqual(result['phase'], 'completed')
        self.assertNotIn('dialogue_completed', {row['kind'] for row in simple['transitions']})
        self.assertEqual(EncounterAuthority.restore(encounter.checkpoint()).summary(), encounter.summary())

    def test_rematch_restarts_from_dormant_combat_or_completed_without_relaxing_adopt_existing(self):
        encounter = EncounterAuthority('rematch-world', profile())
        first = encounter.observe_native(
            {'event_id': 'host:1:rematch:13144', 'source_group': 13107, 'map_incarnation': 1},
            adopt_existing=True, rematch=True)
        self.assertEqual(first['phase'], 'combat')
        self.assertEqual(first['revision'], 1)
        # Consecutive rematch (e.g. after a graduated rematch victory that never writes G499=2)
        second = encounter.observe_native(
            {'event_id': 'host:1:rematch:13147', 'source_group': 13107, 'map_incarnation': 1},
            adopt_existing=True, rematch=True)
        self.assertEqual(second['phase'], 'combat')
        self.assertEqual(second['revision'], 2)
        # Outcome -> completed, then rematch restarts cleanly and clears old outcome
        encounter.observe_native({'event_id': 'boss-dead', 'source_group': 13123, 'map_incarnation': 1})
        encounter.observe_native({'event_id': 'dialogue', 'source_group': 13138, 'map_incarnation': 1})
        self.assertEqual(encounter.summary()['phase'], 'completed')
        with self.assertRaises(ValueError):
            encounter.observe_native({'event_id': 'non-rematch', 'source_group': 13107, 'map_incarnation': 2}, adopt_existing=True)
        third = encounter.observe_native(
            {'event_id': 'host:2:rematch:13147', 'source_group': 13107, 'map_incarnation': 2},
            adopt_existing=True, rematch=True)
        self.assertEqual(third['phase'], 'combat')
        self.assertIsNone(third['outcome'])
        self.assertEqual(third['revision'], 5)


class BloodKnightStaticProfileTests(unittest.TestCase):
    def test_real_dat_binds_native_application_to_exact_source_groups(self):
        with GameFile(ROOT / 'Blood root.dat') as game:
            frame = next(game.frames([10], include_instances=True))
            bound = blood_knight_profile(frame)
            previous=deepcopy(bound)
            manifest=constructor_manifest(frame,[bound])
            self.assertEqual(bound,previous)  # Existing sidecar profile/checksum stays valid.
            creations={row['source_group']:[(c['oi'],c['hfii'])for c in row['created']]for row in manifest}
            self.assertEqual(creations[13107],[(812,1802),(2086,830)])
            self.assertEqual(creations[13108],[(2189,3188)])
            self.assertEqual(creations[13121],[(909,365),(909,365)])
            self.assertEqual(creations[13123],[])
            gates=next(row for row in manifest if row['source_group']==13121)
            self.assertEqual([c['parent_oi']for c in gates['created']],[2136,2136])
            self.assertEqual(sum(i['oi']==2136 for i in frame['instances']),3)
            child=next(p['created_object']for a in frame['events']['groups'][13108]['actions']
                       for p in a['parameters']if p.get('created_object'))
            child.update(oi=812,hfii=1802)
            with self.assertRaisesRegex(ValueError,'ambiguous source groups'):
                constructor_manifest(frame,[bound])
        self.assertEqual(bound['resource'], 10)
        self.assertTrue(bound['native_adapted'])
        self.assertEqual(bound['native_plan']['start_gate_groups'], [13121, 13122])
        self.assertEqual([spec['source_group'] for spec in bound['native_plan']['rescue_hold_groups']], [13590, 13763, 13764])
        self.assertEqual(bound['native_plan']['applications'][0]['groups'][1]['source_group'], 13108)
        self.assertEqual({row['kind']: row['source_group'] for row in bound['transitions']}, {
            'start': 13107, 'boss_defeated': 13123,
            'players_defeated': 13605, 'dialogue_completed': 13138})
        self.assertEqual(bound['gate_ois'], [909, 1276])
        validate_profile(deepcopy(bound))

    def test_real_dat_rematch_applications_and_visual_companion_are_source_bound(self):
        with GameFile(ROOT / 'Blood root.dat') as game:
            frame = next(game.frames([10], include_instances=True))
            bound = blood_knight_profile(frame)
            before = deepcopy(bound)
            rematch = rematch_applications(frame, [bound])
            self.assertEqual(bound, before)  # Persisted encounter profile stays unchanged.
            self.assertEqual([row['source_group'] for row in rematch], [13144, 13147])
            self.assertEqual([[g['source_group'] for g in row['groups']] for row in rematch],
                             [[13144, 13145], [13147, 13148]])
            manifest = constructor_manifest(frame, [bound], rematch)
            creations = {row['source_group']: [(c['oi'], c['hfii']) for c in row['created']] for row in manifest}
            self.assertEqual(creations[13144], [(812, 1802)])
            self.assertEqual(creations[13145], [(2189, 3188)])
            self.assertEqual(creations[13147], [(812, 1802)])
            self.assertEqual(creations[13148], [(2189, 3188)])
            compiled = compile_profile(ROOT / 'Blood root.dat', 10)
            self.assertEqual([r['source_group'] for r in compiled['encounter_rematch_applications']], [13144, 13147])
            self.assertEqual([(c['source_group'], c['visual_oi'], c['hp_carrier_oi'])
                              for c in compiled['encounter_companion_groups']],
                             [(13524, 791, 793), (13528, 791, 793)])


if __name__ == '__main__':
    unittest.main()
