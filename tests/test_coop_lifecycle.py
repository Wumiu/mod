import json
import unittest

from coop.lifecycle import EnemyLifecycle, SCHEMA


class EnemyLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.world = 'sha256:' + 'a' * 64
        self.lifecycle = EnemyLifecycle(self.world)
        self.lifecycle.begin_epoch('sha256:' + 'b' * 64 + '/area:0/room:5676', 0)

    @property
    def map_id(self):
        return 'sha256:' + 'b' * 64 + '/area:0/room:5676'

    def register(self, **changes):
        values = dict(map_id=self.map_id, epoch=0, entity_id='sha256:' + 'c' * 64 + '/frame:9/instance:1808',
                      oi=781, spawn_generation=0, max_hp=68, current_hp=68, phase_id='phase:0',
                      x=944, y=767, layer=0, factor=1)
        values.update(changes)
        return self.lifecycle.register(**values)

    def test_register_is_idempotent_and_scales_at_source_once(self):
        first = self.register(factor=2)
        self.assertTrue(first['created'])
        self.assertEqual(first['entity']['maximum'], 136)
        self.assertEqual(first['entity']['hp'], 136)
        second = self.register(factor=2)
        self.assertFalse(second['created'])
        self.assertEqual(second['entity']['maximum'], 136)
        self.assertEqual(self.lifecycle.view(self.map_id)['revision'], 1)

    def test_duplicate_identity_with_changed_oi_is_rejected(self):
        self.register()
        with self.assertRaisesRegex(ValueError, 'identity changed'):
            self.register(oi=782)

    def test_damage_is_applied_once_per_command(self):
        self.register()
        hit = self.lifecycle.damage(self.map_id, 0, 'sha256:' + 'c' * 64 + '/frame:9/instance:1808', 'hit:1', 12)
        self.assertTrue(hit['applied'])
        self.assertEqual(hit['after'], 56)
        replay = self.lifecycle.damage(self.map_id, 0, 'sha256:' + 'c' * 64 + '/frame:9/instance:1808', 'hit:1', 12)
        self.assertEqual(replay, hit)
        self.assertEqual(self.lifecycle.view(self.map_id)['entities'][0]['hp'], 56)
        with self.assertRaisesRegex(ValueError, 'reused'):
            self.lifecycle.damage(self.map_id, 0, 'sha256:' + 'c' * 64 + '/frame:9/instance:1808', 'hit:1', 99)

    def test_kill_death_corpse_absorb_once(self):
        entity = 'sha256:' + 'c' * 64 + '/frame:9/instance:1808'
        self.register()
        killed = self.lifecycle.damage(self.map_id, 0, entity, 'hit:kill', 68)
        self.assertTrue(killed['killed'])
        self.assertEqual(killed['entity']['state'], 'dead')
        corpse = self.lifecycle.mark_corpse(self.map_id, 0, entity, 'corpse:1')
        self.assertTrue(corpse['applied'])
        replay = self.lifecycle.mark_corpse(self.map_id, 0, entity, 'corpse:1')
        self.assertEqual(replay, corpse)
        absorbed = self.lifecycle.absorb(self.map_id, 0, entity, 'absorb:p1', 'p1')
        self.assertTrue(absorbed['applied'])
        self.assertEqual(absorbed['consumed_by'], 'p1')
        second = self.lifecycle.absorb(self.map_id, 0, entity, 'absorb:p2', 'p2')
        self.assertFalse(second['applied'])
        self.assertEqual(second['reason'], 'already_absorbed')
        self.assertEqual(second['consumed_by'], 'p1')
        expired = self.lifecycle.expire(self.map_id, 0, entity, 'expire:1')
        self.assertTrue(expired['applied'])
        self.assertFalse(self.lifecycle.expire(self.map_id, 0, entity, 'expire:2')['applied'])

    def test_absorb_requires_a_defeated_enemy(self):
        self.register()
        with self.assertRaisesRegex(ValueError, 'defeated'):
            self.lifecycle.absorb(self.map_id, 0, 'sha256:' + 'c' * 64 + '/frame:9/instance:1808', 'absorb:early', 'p1')

    def test_phase_preserves_damaged_fraction_and_durability(self):
        entity = 'sha256:' + 'c' * 64 + '/frame:9/instance:1808'
        self.register(factor=2)
        self.lifecycle.damage(self.map_id, 0, entity, 'hit:1', 34)
        phase = self.lifecycle.set_phase(self.map_id, 0, entity, 'phase:1', 100, command_id='phase:cmd')
        self.assertTrue(phase['changed'])
        self.assertEqual(phase['entity']['maximum'], 200)
        self.assertEqual(phase['entity']['hp'], 150)
        replay = self.lifecycle.set_phase(self.map_id, 0, entity, 'phase:1', 100, command_id='phase:cmd')
        self.assertEqual(replay, phase)
        self.assertFalse(self.lifecycle.set_phase(self.map_id, 0, entity, 'phase:1', 100)['changed'])

    def test_scale_cannot_double_twice_and_cannot_shrink(self):
        entity = 'sha256:' + 'c' * 64 + '/frame:9/instance:1808'
        self.register()
        scaled = self.lifecycle.set_scale(self.map_id, 0, entity, 2, 'join:1')
        self.assertTrue(scaled['applied'])
        self.assertEqual(scaled['entity']['maximum'], 136)
        again = self.lifecycle.set_scale(self.map_id, 0, entity, 2, 'join:2')
        self.assertFalse(again['applied'])
        self.assertEqual(again['reason'], 'already_scaled')
        with self.assertRaisesRegex(ValueError, 'cannot decrease'):
            self.lifecycle.set_scale(self.map_id, 0, entity, 1, 'join:3')

    def test_old_epoch_and_unknown_entity_are_rejected(self):
        self.register()
        self.lifecycle.advance_epoch(self.map_id, 'checkpoint_rest:p1:1')
        with self.assertRaisesRegex(ValueError, 'obsolete'):
            self.lifecycle.damage(self.map_id, 0, 'sha256:' + 'c' * 64 + '/frame:9/instance:1808', 'hit:1', 1)
        with self.assertRaisesRegex(ValueError, 'unknown'):
            self.lifecycle.damage(self.map_id, 1, 'sha256:' + 'c' * 64 + '/frame:9/instance:1808', 'hit:1', 1)

    def test_pose_updates_revision_only_when_changed(self):
        entity = 'sha256:' + 'c' * 64 + '/frame:9/instance:1808'
        self.register()
        before = self.lifecycle.view(self.map_id)['revision']
        self.assertTrue(self.lifecycle.observe_pose(self.map_id, 0, entity, 945, 767, 0))
        self.assertFalse(self.lifecycle.observe_pose(self.map_id, 0, entity, 945, 767, 0))
        self.assertEqual(self.lifecycle.view(self.map_id)['revision'], before + 1)

    def test_snapshot_checksum_and_restore(self):
        entity = 'sha256:' + 'c' * 64 + '/frame:9/instance:1808'
        self.register(factor=2)
        self.lifecycle.damage(self.map_id, 0, entity, 'hit:1', 10)
        snapshot = self.lifecycle.snapshot(self.map_id)
        self.assertEqual(snapshot['schema'], SCHEMA)
        self.assertEqual(len(snapshot['sha256']), 64)
        other = EnemyLifecycle(self.world)
        self.assertTrue(other.restore(snapshot))
        self.assertEqual(other.view(self.map_id)['entities'][0]['hp'], 126)
        bad = dict(snapshot)
        bad['entities'] = []
        with self.assertRaisesRegex(ValueError, 'checksum'):
            other.restore(bad)
        foreign = EnemyLifecycle('sha256:' + 'd' * 64)
        with self.assertRaisesRegex(ValueError, 'another world'):
            foreign.restore(snapshot)

    def test_checkpoint_round_trip(self):
        self.register()
        checkpoint = self.lifecycle.checkpoint()
        restored = EnemyLifecycle.restore_checkpoint(checkpoint)
        self.assertEqual(restored.view(self.map_id)['entities'], self.lifecycle.view(self.map_id)['entities'])
        self.assertEqual(restored.checkpoint(), checkpoint)
        tampered = json.loads(json.dumps(checkpoint))
        tampered['maps'][self.map_id]['entities'][0]['hp'] = 1
        with self.assertRaisesRegex(ValueError, 'checksum'):
            EnemyLifecycle.restore_checkpoint(tampered)

    def test_bounds_are_rejected(self):
        with self.assertRaises(ValueError):
            self.lifecycle.register(map_id=self.map_id, epoch=0, entity_id='', oi=781, spawn_generation=0,
                                    max_hp=68, current_hp=68, phase_id='phase:0', x=1, y=1, layer=0)
        with self.assertRaises(ValueError):
            self.register(max_hp=0)
        with self.assertRaises(ValueError):
            self.register(current_hp=69)
        with self.assertRaises(ValueError):
            self.register(factor=3)
        with self.assertRaises(ValueError):
            self.register(layer=32)


if __name__ == '__main__':
    unittest.main()
