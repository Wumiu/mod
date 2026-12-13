from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import unittest

from coop.maps import MapCoordinator


class MapAuthorityTests(unittest.TestCase):
    def setUp(self):
        self.world = MapCoordinator('local-world')
        self.world.enter('p1', 'lower-entrance')
        self.population = {'entities': {
            'enemy-a': {'hp': 26, 'phase': 'alive'},
            'enemy-b': {'hp': -11, 'phase': 'absorbable'},
            'drop-1': {'phase': 'available'}}, 'camera_independent': True}
        self.world.publish('lower-entrance', 0, 1, self.population)

    def test_arriving_player_reuses_damaged_enemies_corpses_and_drops(self):
        self.world.enter('p2', 'other-map')
        result = self.world.enter('p2', 'lower-entrance')
        self.assertEqual(result.mode, 'reuse')
        self.assertEqual(result.view.population_epoch, 0)
        self.assertEqual(result.view.snapshot, self.population)
        self.assertEqual(result.view.snapshot['entities']['enemy-b']['phase'], 'absorbable')
        self.assertEqual(result.reset_plans, ())

    def test_leaving_and_returning_to_empty_map_does_not_itself_reset(self):
        self.world.leave('p1')
        result = self.world.enter('p2', 'lower-entrance')
        self.assertEqual(result.mode, 'restore')
        self.assertEqual(result.view.snapshot, self.population)
        self.assertEqual(result.view.population_epoch, 0)

    def test_duplicate_enter_preserves_rest_state_and_population(self):
        self.world.enter('p2', 'lower-entrance')
        self.world.begin_rest('p1', 'rest-1')  # Deferred because p2 is active.
        result = self.world.enter('p1', 'lower-entrance')
        self.assertEqual(result.mode, 'already_present')
        self.assertEqual(result.view.resting_players, ('p1',))
        self.assertEqual(result.view.population_epoch, 0)

    def test_checkpoint_rest_defers_another_occupied_map(self):
        self.world.enter('p2', 'other-map')
        self.world.publish('other-map', 0, 1, {'entities': {'enemy-c': {'hp': 17}}})
        plans = self.world.begin_rest('p1', 'rest-1')
        self.assertEqual([p.map_id for p in plans], ['lower-entrance'])
        other = self.world.view('other-map')
        self.assertTrue(other.reset_deferred)
        self.assertEqual(other.snapshot['entities']['enemy-c']['hp'], 17)
        arrival = self.world.enter('p1', 'other-map')
        self.assertEqual(arrival.mode, 'reuse')
        self.assertEqual(arrival.view.population_epoch, 0)

    def test_last_active_player_leaving_releases_a_deferred_reset(self):
        self.world.enter('p2', 'lower-entrance')
        self.assertEqual(self.world.begin_rest('p1', 'rest-1'), ())
        plans = self.world.leave('p2')
        self.assertEqual(len(plans), 1)
        view = self.world.view('lower-entrance')
        self.assertEqual(view.population_epoch, 1)
        self.assertTrue(view.needs_population)
        self.assertEqual(view.resting_players, ('p1',))

    def test_solo_rest_can_reset_the_map_containing_the_statue(self):
        plans = self.world.begin_rest('p1', 'rest-1')
        self.assertEqual(len(plans), 1)
        self.assertEqual(plans[0].population_epoch, 1)
        self.assertTrue(self.world.view('lower-entrance').needs_population)

    def test_two_resting_players_can_reset_together_and_requests_coalesce(self):
        self.world.enter('p2', 'lower-entrance')
        self.assertEqual(self.world.begin_rest('p1', 'rest-1'), ())
        plans = self.world.begin_rest('p2', 'rest-2')
        self.assertEqual(len(plans), 1)
        self.assertEqual(self.world.begin_rest('p2', 'rest-2'), ())
        self.assertEqual(self.world.begin_rest('p1', 'held-rest-key'), ())
        self.assertEqual(self.world.view('lower-entrance').population_epoch, 1)

    def test_old_rest_packet_cannot_refresh_a_new_population(self):
        self.world.begin_rest('p1', 'rest-1')
        self.world.publish('lower-entrance', 1, 1, {'entities': {'fresh': {'hp': 68}}})
        self.world.end_rest('p1')
        self.assertEqual(self.world.begin_rest('p1', 'rest-1'), ())
        self.assertEqual(self.world.view('lower-entrance').population_epoch, 1)
        self.assertEqual(len(self.world.begin_rest('p1', 'rest-2')), 1)

    def test_snapshots_from_old_population_cannot_undo_a_reset(self):
        self.world.begin_rest('p1', 'rest-1')
        with self.assertRaises(ValueError): self.world.publish('lower-entrance', 0, 9, self.population)
        self.assertTrue(self.world.publish('lower-entrance', 1, 1, {'entities': {}}))

    def test_snapshot_duplicates_are_idempotent_and_conflicts_are_rejected(self):
        self.assertFalse(self.world.publish('lower-entrance', 0, 1, self.population))
        with self.assertRaises(ValueError): self.world.publish('lower-entrance', 0, 1, {'entities': {}})
        self.world.publish('lower-entrance', 0, 3, self.population)
        with self.assertRaises(ValueError): self.world.publish('lower-entrance', 0, 2, self.population)

    def test_mutating_inputs_or_views_cannot_edit_authority_state(self):
        self.population['entities']['enemy-a']['hp'] = 999
        view = self.world.view('lower-entrance')
        self.assertEqual(view.snapshot['entities']['enemy-a']['hp'], 26)
        view.snapshot['entities'].clear()
        self.assertIn('enemy-b', self.world.view('lower-entrance').snapshot['entities'])

    def test_chests_boss_flags_and_shared_unlocks_survive_population_reset(self):
        self.assertTrue(self.world.record_chest_open('lower-entrance', 'persistent-chest-1'))
        self.assertFalse(self.world.record_chest_open('lower-entrance', 'persistent-chest-1'))
        self.world.record_boss_defeated('lower-entrance', 'boss-1')
        self.world.record_shared_unlock('weapon-unique-1')
        self.world.begin_rest('p1', 'rest-1')
        view = self.world.view('lower-entrance')
        self.assertIn('persistent-chest-1', view.opened_chests)
        self.assertIn('boss-1', view.defeated_bosses)
        self.assertIn('weapon-unique-1', self.world.shared_unlocks())

    def test_simultaneous_chest_records_have_one_winner(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.world.record_chest_open('lower-entrance', 'chest-1'), range(32)))
        self.assertEqual(sum(results), 1)

    def test_normal_host_restore_preserves_cached_population_without_old_connections(self):
        checkpoint = self.world.checkpoint()
        restored, plans = MapCoordinator.restore(checkpoint, expected_world_id='local-world')
        self.assertEqual(plans, ())
        self.assertEqual(restored.view('lower-entrance').occupants, ())
        arrival = restored.enter('p2', 'lower-entrance')
        self.assertEqual(arrival.mode, 'restore')
        self.assertEqual(arrival.view.snapshot['entities']['enemy-a']['hp'], 26)

    def test_ending_previous_host_session_resolves_prior_deferred_rest_before_join(self):
        self.world.enter('p2', 'lower-entrance')
        self.world.begin_rest('p1', 'rest-1')
        restored, plans = MapCoordinator.restore(self.world.checkpoint())
        self.assertEqual(len(plans), 1)
        self.assertEqual(restored.view('lower-entrance').population_epoch, 1)
        arrival = restored.enter('p2', 'lower-entrance')
        self.assertEqual(arrival.mode, 'initialize')
        self.assertEqual(arrival.view.population_epoch, 1)

    def test_checkpoint_validation_rejects_inconsistent_or_wrong_world_state(self):
        valid = self.world.checkpoint()
        with self.assertRaises(ValueError): MapCoordinator.restore(valid, expected_world_id='other-world')
        for field, value in [('population_epoch', -1), ('revision', True), ('populated', False),
                             ('snapshot', None), ('pending_reset', 12), ('opened_chests', 'not-a-list')]:
            broken = deepcopy(valid)
            broken['maps']['lower-entrance'][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError): MapCoordinator.restore(broken)

    def test_invalid_identifiers_snapshots_and_version_numbers_are_rejected(self):
        with self.assertRaises(ValueError): self.world.enter('', 'map')
        with self.assertRaises(ValueError): self.world.begin_rest('absent', 'rest-1')
        with self.assertRaises(ValueError): self.world.publish('map', 0, True, {})
        with self.assertRaises(ValueError): self.world.publish('map', 0, 1, [])
        with self.assertRaises(ValueError): self.world.publish('map', 0, 1, {'hp': float('nan')})


if __name__ == '__main__': unittest.main()
