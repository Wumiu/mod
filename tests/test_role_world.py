import unittest

from coop.role_world import HostWorldRuntime
from coop.world_ledger import WorldLedger, dynamic_source, placement_source


STATIC = 'sha256:test/frame:9/instance:10'


def enemy(hp=67.5, state=None, **changes):
    row = {'id': STATIC, 'hp': hp, 'x': 10, 'y': 20, 'phase': 0,
           'flags': 16 if state == 'corpse' else 0, 'absorbed': int(state == 'absorbed')}
    if state is not None:
        row['state'] = state
    row.update(changes)
    return row


class HostWorldRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.world = HostWorldRuntime('session', {9: {STATIC}, 10: {'other'}})
        self.world.presence('host', 9, 1)
        self.world.observe(9, [enemy()])

    def test_host_observation_preserves_fractional_hp_and_stable_identity(self):
        ledger = self.world.ledger(9)
        key = self.world.identities[9][STATIC]
        self.assertEqual(ledger.entities[key]['hp'], 67.5)
        self.assertIn(placement_source(STATIC), key)
        revision = ledger.revision
        self.world.observe(9, [enemy(x=100, y=200)])
        self.assertEqual(self.world.identities[9][STATIC], key)
        self.assertGreater(ledger.revision, revision)

    def test_native_overkill_observation_is_recorded_as_death(self):
        ledger = self.world.ledger(9)
        key = self.world.identities[9][STATIC]
        self.world.observe(9, [enemy(-26, 'dead')])
        self.assertEqual(ledger.entities[key]['hp'], 0)
        self.assertTrue(ledger.entities[key]['dead'])
        # A first sighting of a natively-killed enemy registers dead, not as an
        # invalid observation that would abort the coordinator.
        fresh_id = 'sha256:test/frame:9/instance:11'
        self.world.static_identities[9] = {STATIC, fresh_id}
        self.world.observe(9, [enemy(-14, 'dead', id=fresh_id)])
        fresh_key = self.world.identities[9][fresh_id]
        self.assertEqual(ledger.entities[fresh_key]['hp'], 0)
        self.assertTrue(ledger.entities[fresh_key]['dead'])
        self.assertEqual(ledger.entities[fresh_key]['maximum'], 1)

    def test_reentry_waits_for_native_baseline_before_accepting_fresh_spawn_values(self):
        self.world.bind_native_execution(9,1)
        self.world.observe(9,[enemy(0,'absorbed')])
        self.world.release_native_execution(9,1)
        self.world.bind_native_execution(10,2)
        self.world.release_native_execution(10,2)
        self.world.bind_native_execution(9,3)
        revision=self.world.ledger(9).revision
        self.world.observe(9,[enemy(68,'alive',x=999)])
        row=self.world.snapshot_entities(9)[0]
        self.assertEqual(row['hp'],0);self.assertTrue(row['absorbed']);self.assertEqual(row['x'],10)
        self.assertEqual(self.world.ledger(9).revision,revision)
        self.assertEqual(self.world.reconciliation_required(9), [])
        with self.assertRaisesRegex(ValueError,'another execution scope'):
            self.world.complete_native_baseline(9,2)
        self.assertTrue(self.world.complete_native_baseline(9,3))
        self.world.observe(9,[enemy(68,'alive')])
        self.assertEqual(self.world.reconciliation_required(9), [STATIC])
        self.assertEqual(self.world.snapshot_entities(9)[0], row)
        self.assertEqual(self.world.ledger(9).revision, revision)

    def test_cold_restore_cannot_overwrite_injured_enemy_before_native_ack(self):
        restored=HostWorldRuntime.restore(self.world.checkpoint())
        restored.bind_native_execution(9,1)
        restored.observe(9,[enemy(68,x=999)])
        self.assertEqual(restored.snapshot_entities(9)[0]['hp'],67.5)
        restored.complete_native_baseline(9,1);restored.observe(9,[enemy(60)])
        self.assertEqual(restored.snapshot_entities(9)[0]['hp'],60)

    def test_native_absorption_grant_survives_body_removal_before_next_snapshot(self):
        self.world.bind_native_execution(9,1)
        self.world.commit_absorption(9,STATIC)
        revision=self.world.ledger(9).revision
        self.world.commit_absorption(9,STATIC);self.world.observe(9,[])
        self.assertEqual(self.world.ledger(9).revision,revision)
        row=HostWorldRuntime.restore(self.world.checkpoint()).snapshot_entities(9)[0]
        self.assertEqual((row['hp'],row['dead'],row['corpse'],row['absorbed']),(0,True,True,True))

    def test_travel_and_return_do_not_refresh_or_revive(self):
        key = self.world.identities[9][STATIC]
        self.world.observe(9, [enemy(0, 'corpse')])
        self.world.observe(9, [enemy(0, 'absorbed')])
        epoch = self.world.ledger(9).population_epoch
        self.world.presence('client', 10, 1)
        self.world.presence('host', 10, 2)
        self.world.presence('host', 9, 3)
        self.assertEqual(self.world.ledger(9).population_epoch, epoch)
        rows = self.world.snapshot_entities(9)
        self.assertEqual((rows[0]['dead'], rows[0]['corpse'], rows[0]['absorbed']), (True, True, True))
        self.world.observe(9, [enemy(20, 'alive')])
        self.assertEqual(self.world.reconciliation_required(9), [STATIC])
        self.assertEqual(self.world.snapshot_entities(9), rows)
        self.assertEqual(self.world.ledger(9).entities[key]['hp'], 0)

    def test_unrested_native_reappearance_preserves_all_dead_world_facts(self):
        identity = 'sha256:test/frame:11/instance:779'
        for state in ('dead', 'corpse', 'absorbed'):
            with self.subTest(state=state):
                world = HostWorldRuntime('session', {11: {identity}})
                world.presence('host', 11, 1)
                world.observe(11, [enemy(id=identity)])
                world.observe(11, [enemy(0, state, id=identity, phase=2)])
                ledger = world.ledger(11)
                key = world.identities[11][identity]
                before = world.checkpoint()
                for reported_state in ('alive', 'corpse', 'absorbed', 'alive'):
                    world.observe(11, [enemy(120, reported_state, id=identity,
                                             phase=7, x=999, y=888, absorbed=1)])
                    self.assertEqual(world.identities[11][identity], key)
                    self.assertEqual(ledger.population_epoch, 1)
                    self.assertEqual(ledger.entities[key]['maximum'], 67.5)
                    self.assertEqual(ledger.entities[key]['hp'], 0)
                    self.assertEqual(world.checkpoint(), before)
                    self.assertEqual(world.reconciliation_required(11), [identity])

    def test_reconciliation_is_sorted_resource_scoped_and_session_local(self):
        identities = [STATIC, 'a-placement', 'z-placement']
        self.world.register_resource(9, identities)
        self.world.observe(9, [enemy(0, 'corpse', id=identity) for identity in identities])
        self.world.observe(10, [enemy(0, 'corpse', id='other')])
        before = self.world.checkpoint()
        for _ in range(2):
            self.world.observe(9, [enemy(120, 'alive', id=identity)
                                   for identity in reversed(identities)])
            self.world.observe(10, [enemy(120, 'alive', id='other')])
        requested = self.world.reconciliation_required(9)
        self.assertEqual(requested, sorted(identities))
        requested.clear()
        self.assertEqual(self.world.reconciliation_required(9), sorted(identities))
        self.assertEqual(self.world.reconciliation_required(10), ['other'])
        self.assertEqual(self.world.reconciliation_required(11), [])
        self.world.observe(9, [])
        self.world.observe(9, [enemy(0, 'corpse')])
        self.assertEqual(self.world.reconciliation_required(9), sorted(identities))
        self.world.snapshot_entities(9)
        checkpoint = self.world.checkpoint()
        self.assertEqual(checkpoint, before)
        self.assertNotIn('_reconciliation', checkpoint)
        restored = HostWorldRuntime.restore(checkpoint)
        self.assertEqual(restored.reconciliation_required(9), [])
        self.assertEqual(restored.reconciliation_required(10), [])
        self.assertEqual(self.world.reconciliation_required(9), sorted(identities))

    def test_only_current_scope_baseline_receipt_clears_resource_reconciliation(self):
        self.world.observe(9, [enemy(0, 'absorbed')])
        self.world.observe(10, [enemy(0, 'absorbed', id='other')])
        self.world.observe(9, [enemy(120, 'alive')])
        self.world.observe(10, [enemy(120, 'alive', id='other')])
        self.world.bind_native_execution(9, 1)
        before = self.world.checkpoint()
        self.world.snapshot_entities(9)
        for resource, epoch in ((9, 0), (9, 2), (10, 1)):
            with self.subTest(resource=resource, epoch=epoch):
                with self.assertRaisesRegex(ValueError, 'another execution scope'):
                    self.world.complete_native_baseline(resource, epoch)
                self.assertEqual(self.world.reconciliation_required(9), [STATIC])
                self.assertEqual(self.world.reconciliation_required(10), ['other'])
        # Drift can require a baseline without any map re-entry pending. Keep
        # the existing return value while accepting the current scope receipt.
        self.assertFalse(self.world.complete_native_baseline(9, 1))
        self.assertEqual(self.world.reconciliation_required(9), [])
        self.assertEqual(self.world.reconciliation_required(10), ['other'])
        self.assertEqual(self.world.checkpoint(), before)
        self.world.observe(9, [enemy(120, 'alive')])
        self.assertEqual(self.world.reconciliation_required(9), [STATIC])
        self.assertEqual(self.world.checkpoint(), before)

    def test_pending_baseline_retains_reconciliation_until_matching_receipt(self):
        self.world.bind_native_execution(9, 1)
        self.world.observe(9, [enemy(0, 'absorbed')])
        self.world.observe(9, [enemy(120, 'alive')])
        self.world.release_native_execution(9, 1)
        with self.assertRaisesRegex(ValueError, 'another execution scope'):
            self.world.complete_native_baseline(9, 1)
        self.assertEqual(self.world.reconciliation_required(9), [STATIC])
        self.world.bind_native_execution(9, 2)
        before = self.world.checkpoint()
        self.world.observe(9, [enemy(120, 'alive', phase=7)])
        self.assertEqual(self.world.reconciliation_required(9), [STATIC])
        with self.assertRaisesRegex(ValueError, 'another execution scope'):
            self.world.complete_native_baseline(9, 1)
        self.assertEqual(self.world.reconciliation_required(9), [STATIC])
        self.assertTrue(self.world.complete_native_baseline(9, 2))
        self.assertEqual(self.world.reconciliation_required(9), [])
        self.assertEqual(self.world.checkpoint(), before)

    def test_real_rest_clears_reconciliation_and_allows_new_population(self):
        self.world.observe(9, [enemy(0, 'absorbed')])
        self.world.observe(9, [enemy(120, 'alive')])
        self.world.presence('client', 10, 1)
        self.world.observe(10, [enemy(0, 'dead', id='other')])
        self.world.observe(10, [enemy(120, 'alive', id='other')])
        ledger = self.world.ledger(9)
        old_key = self.world.identities[9][STATIC]
        self.assertEqual(self.world.reconciliation_required(9), [STATIC])
        changed = self.world.rest('host', 9, 1, 1)
        self.assertEqual([row['population_epoch'] for row in changed], [2])
        self.assertEqual(self.world.reconciliation_required(9), [])
        self.assertEqual(self.world.reconciliation_required(10), ['other'])
        self.world.observe(9, [enemy(120, 'alive')])
        new_key = self.world.identities[9][STATIC]
        self.assertNotEqual(new_key, old_key)
        self.assertEqual(ledger.entities[new_key]['maximum'], 120)
        self.assertEqual(ledger.entities[new_key]['hp'], 120)
        self.assertFalse(ledger.entities[new_key]['dead'])
        self.assertFalse(ledger.entities[new_key]['corpse'])
        self.assertFalse(ledger.entities[new_key]['absorbed'])
        self.assertEqual(self.world.reconciliation_required(9), [])

    def test_only_verified_rest_advances_epoch_and_old_rest_cannot_repeat(self):
        self.assertTrue(self.world.can_open(9))
        changed = self.world.rest('host', 9, 1, 1)
        self.assertEqual([row['population_epoch'] for row in changed], [2])
        self.assertEqual(self.world.ledger(9).entities, {})
        self.assertEqual(self.world.rest('host', 9, 1, 1), [])
        self.world.end_rest('host')
        self.assertEqual(self.world.rest('host', 9, 1, 1), [])
        self.assertEqual(self.world.ledger(9).population_epoch, 2)
        changed = self.world.rest('host', 9, 1, 2)
        self.assertEqual([row['population_epoch'] for row in changed], [3])

    def test_active_peer_defers_refresh_until_both_rest(self):
        self.world.presence('client', 9, 1)
        self.assertEqual(self.world.rest('host', 9, 1, 1), [])
        self.assertFalse(self.world.can_open(9))
        changed = self.world.rest('client', 9, 1, 1)
        self.assertEqual(len(changed), 1)
        self.assertEqual(self.world.ledger(9).population_epoch, 2)
        self.world.observe(9, [enemy()])
        self.assertTrue(self.world.can_open(9))

    def test_host_rest_respawn_during_deferred_reset_does_not_revive_dead(self):
        self.world.presence('client', 9, 1)
        self.world.observe(9, [enemy(0, 'dead')])
        key = self.world.identities[9][STATIC]
        self.assertTrue(self.world.ledger(9).entities[key]['dead'])
        # The host rests alone: its native map respawns at once, but the shared
        # refresh waits for the client. The revived host body must neither crash
        # the ledger nor revive the dead entity while the reset is deferred.
        self.assertEqual(self.world.rest('host', 9, 1, 1), [])
        self.assertTrue(self.world.maps.reset_deferred('resource-9'))
        before = self.world.checkpoint()
        for _ in range(2):
            self.world.observe(9, [enemy(120, 'alive', phase=7, x=999, absorbed=1)])
            self.assertEqual(self.world.checkpoint(), before)
            self.assertEqual(self.world.reconciliation_required(9), [])
        self.assertTrue(self.world.ledger(9).entities[key]['dead'])
        self.assertEqual(self.world.ledger(9).population_epoch, 1)
        # Once the client also rests, the population refreshes and the respawned
        # enemy registers fresh at the new epoch.
        changed = self.world.rest('client', 9, 1, 1)
        self.assertEqual([row['population_epoch'] for row in changed], [2])
        self.world.observe(9, [enemy(67.5, 'alive')])
        new_key = self.world.identities[9][STATIC]
        self.assertNotEqual(new_key, key)
        self.assertFalse(self.world.ledger(9).entities[new_key]['dead'])
        self.assertTrue(self.world.can_open(9))

    def test_deferred_reset_does_not_add_or_clear_existing_reconciliation(self):
        self.world.register_resource(9, ['second-placement'])
        self.world.presence('client', 9, 1)
        self.world.observe(9, [enemy(0, 'dead'), enemy(0, 'dead', id='second-placement')])
        self.world.observe(9, [enemy(120, 'alive')])
        self.assertEqual(self.world.rest('host', 9, 1, 1), [])
        before = self.world.checkpoint()
        self.world.observe(9, [enemy(120, 'alive'), enemy(120, 'alive', id='second-placement')])
        self.assertEqual(self.world.reconciliation_required(9), [STATIC])
        self.assertEqual(self.world.checkpoint(), before)
        self.world.rest('client', 9, 1, 1)
        self.assertEqual(self.world.reconciliation_required(9), [])

    def test_invalid_hp_is_rejected_even_when_dead_observation_would_be_skipped(self):
        invalid_values = (None, True, False, '68', float('nan'), float('inf'),
                          float('-inf'), 10000001)
        for mode in ('ordinary', 'baseline', 'deferred'):
            world = HostWorldRuntime('session', {9: {STATIC}})
            world.presence('host', 9, 1)
            world.observe(9, [enemy(0, 'dead')])
            if mode == 'baseline':
                world.bind_native_execution(9, 1)
                world.release_native_execution(9, 1)
                world.bind_native_execution(9, 2)
            elif mode == 'deferred':
                world.presence('client', 9, 1)
                world.rest('host', 9, 1, 1)
            before = world.checkpoint()
            for hp in invalid_values:
                with self.subTest(mode=mode, hp=hp):
                    with self.assertRaisesRegex(ValueError, 'invalid observed HP'):
                        world.observe(9, [enemy(hp, 'alive')])
                    self.assertEqual(world.reconciliation_required(9), [])
                    self.assertEqual(world.checkpoint(), before)

    def test_complete_observation_crosses_old_64_entity_boundary(self):
        identities = {'sha256:test/frame:9/instance:%d' % i for i in range(130)}
        world = HostWorldRuntime('session', {9: identities})
        rows = [enemy(id=identity) for identity in sorted(identities)]
        world.observe(9, rows)
        self.assertEqual(len(world.snapshot_entities(9)), 130)
        self.assertEqual(len(world.ledger(9).entities), 130)

    def test_split_maps_keep_cached_state_but_only_host_scope_can_simulate(self):
        self.world.bind_native_execution(9, 1)
        self.world.observe(9, [enemy(hp=60)])
        with self.assertRaisesRegex(ValueError, 'does not own this resource'):
            self.world.observe(10, [enemy(id='other')])
        self.world.presence('client', 10, 1)
        self.assertEqual(self.world.snapshot_entities(10), [])
        self.world.release_native_execution(9, 1)
        with self.assertRaisesRegex(ValueError, 'does not own this resource'):
            self.world.observe(9, [enemy(hp=50)])
        self.world.bind_native_execution(10, 2)
        self.world.observe(10, [enemy(id='other')])
        self.assertEqual(self.world.snapshot_entities(9)[0]['hp'], 60)
        self.assertEqual(self.world.snapshot_entities(10)[0]['hp'], 67.5)
        self.world.release_native_execution(10, 2)
        with self.assertRaisesRegex(ValueError, 'stale'):
            self.world.bind_native_execution(9, 1)

    def test_dynamic_identity_requires_complete_matching_provenance(self):
        source = dynamic_source('parent', 'event:17', 2)
        row = enemy(id='dynamic:' + source,
                    spawn={'kind': 'dynamic', 'parent_id': 'parent', 'event_point': 'event:17',
                           'ordinal': 2, 'generation': 4})
        self.world.observe(9, [row])
        key = self.world.identities[9][row['id']]
        self.assertTrue(key.endswith('/' + source + '/4'))
        self.world.observe(9, [{**row, 'hp': 0, 'state': 'dead'}])
        before = self.world.checkpoint()
        for change in ({'ordinal': 3}, {'event_point': 'other'}, {'generation': 5},
                       {'generation': -1}, {'generation': True}, {'kind': 'unknown'}):
            broken = enemy(id=row['id'], spawn={**row['spawn'], **change})
            with self.assertRaises(ValueError):
                self.world.observe(9, [broken])
            self.assertEqual(self.world.reconciliation_required(9), [])
            self.assertEqual(self.world.checkpoint(), before)
        with self.assertRaises(ValueError):
            self.world.observe(9, [enemy(id='unverified-coordinate-identity')])
        self.world.observe(9, [row])
        self.assertEqual(self.world.reconciliation_required(9), [row['id']])
        self.assertEqual(self.world.checkpoint(), before)

    def test_unchanged_observe_and_presence_skip_redundant_checkpoint_publish(self):
        self.world.presence('host', 9, 1)
        self.world.observe(9, [enemy(60, 'alive')])
        publishes = []
        orig = self.world.maps.publish
        def spy(*args, **kwargs):
            publishes.append(args)
            return orig(*args, **kwargs)
        self.world.maps.publish = spy
        for _ in range(10):
            self.world.presence('host', 9, 1)
            self.world.observe(9, [enemy(60, 'alive')])
        self.assertEqual(len(publishes), 0)
        self.world.observe(9, [enemy(55, 'alive')])
        self.assertEqual(len(publishes), 1)


class WorldLedgerRegressionTests(unittest.TestCase):
    def test_direct_observation_still_rejects_reviving_dead_entity(self):
        ledger = WorldLedger('world', 'map')
        key = ledger.register(placement_source(STATIC), 68, 67.5)
        ledger.death(key)
        before = ledger.checkpoint()
        with self.assertRaisesRegex(ValueError, 'cannot revive'):
            ledger.observe(key, 999, 888, 68)
        self.assertEqual(ledger.checkpoint(), before)

    def test_fractional_hp_and_idempotent_lifecycle_survive_checkpoint(self):
        ledger = WorldLedger('world', 'map')
        key = ledger.register(placement_source(STATIC), 68, 67.5)
        ledger.death(key); ledger.death(key); ledger.corpse(key); ledger.corpse(key)
        ledger.absorb(key); ledger.absorb(key)
        restored = WorldLedger.restore(ledger.checkpoint())
        self.assertTrue(restored.entities[key]['absorbed'])
        self.assertEqual(restored.revision, ledger.revision)


if __name__ == '__main__':
    unittest.main()
