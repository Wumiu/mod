import json
from pathlib import Path
import unittest

from coop.transition import (TransitionBlocked, TransitionCoordinator, TransitionGraph,
                             TransitionRejected)

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / '_dev/qoder/m7-flow/resource-transitions.json'


class TransitionGraphTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = TransitionGraph.from_path(REPORT)

    def test_pinned_graph_shape(self):
        self.assertEqual(len(self.graph.resources), 21)
        self.assertEqual(len(self.graph.warp), 6)
        self.assertIn(22, self.graph.dangling)
        self.assertTrue(self.graph.resources[9]['gameplay'])
        self.assertFalse(self.graph.resources[20]['has_event_program'])
        self.assertIn('resource:9', self.graph.resource_id(9))

    def test_playable_targets_and_invalid_dangling_targets(self):
        self.assertEqual(self.graph.validate(9, 100, 100)['name'], '下層入口')
        self.assertEqual(self.graph.validate(14, 100, 100)['name'], '時計塔')
        for resource in (22, 20, 15, 4):
            with self.assertRaises(TransitionRejected):
                self.graph.validate(resource, 0, 0)
        with self.assertRaises(TransitionRejected):
            self.graph.validate(9, 19200, 0)
        with self.assertRaises(TransitionRejected):
            self.graph.validate(9, 0, 5120)

    def test_warp_dispatch_resolves_and_refuses_ambiguity(self):
        self.assertEqual(self.graph.warp_target(9, 0), (10, 1680, 1204, 822))
        with self.assertRaisesRegex(TransitionRejected, 'ambiguous'):
            self.graph.warp_target(9, 3)
        self.assertEqual(self.graph.warp_target(9, 3, landing_x=1680, landing_y=1204),
                         (10, 1680, 1204, 842))
        with self.assertRaisesRegex(TransitionRejected, 'no dispatch'):
            self.graph.warp_target(9, 1)
        with self.assertRaisesRegex(TransitionRejected, 'no dispatch'):
            self.graph.warp_target(9, 11)
        with self.assertRaises(TransitionRejected):
            self.graph.warp_target(9, 15)


class TransitionCoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.graph = TransitionGraph.from_path(REPORT)
        self.now = 100.0
        self.coordinator = TransitionCoordinator(self.graph, lambda: self.now)

    def begin(self, **changes):
        values = dict(command_id='travel:1', from_resource=9, target_resource=10,
                      landing_x=1680, landing_y=1204, epoch=0,
                      players=('p1', 'p2'), deadline_seconds=30)
        values.update(changes)
        return self.coordinator.begin(**values)

    def test_both_players_must_confirm_before_commit(self):
        plan = self.begin()
        self.assertEqual(plan['kind'], 'transition_plan')
        first = self.coordinator.confirm('p1', plan['target_map'], 1680, 1204, 0)
        self.assertFalse(first['committed'])
        self.assertEqual(first['confirmed'], ['p1'])
        second = self.coordinator.confirm('p2', plan['target_map'], 1680, 1204, 0)
        self.assertTrue(second['committed'])
        result = self.coordinator.finish()
        self.assertEqual(result['kind'], 'transition_committed')
        self.assertEqual(result['landing'], [1680, 1204])
        self.assertFalse(self.coordinator.blocked())

    def test_barrier_blocks_any_second_command(self):
        self.begin()
        self.assertTrue(self.coordinator.blocked())
        with self.assertRaises(TransitionBlocked):
            self.coordinator.guard('interact:1')
        with self.assertRaises(TransitionBlocked):
            self.begin(command_id='travel:2')

    def test_wrong_landing_map_or_epoch_is_rejected(self):
        plan = self.begin()
        cases = ((plan['target_map'], 1681, 1204, 0),
                 (plan['target_map'], 1680, 1205, 0),
                 ('other-map', 1680, 1204, 0),
                 (plan['target_map'], 1680, 1204, 1))
        for target_map, landing_x, landing_y, epoch in cases:
            with self.assertRaises(TransitionRejected):
                self.coordinator.confirm('p1', target_map, landing_x, landing_y, epoch)
        self.assertEqual(self.coordinator.status()['confirmed'], [])

    def test_unknown_player_and_partial_finish_are_rejected(self):
        plan = self.begin()
        with self.assertRaises(TransitionRejected):
            self.coordinator.confirm('p3', plan['target_map'], 1680, 1204, 0)
        self.coordinator.confirm('p1', plan['target_map'], 1680, 1204, 0)
        with self.assertRaises(TransitionBlocked):
            self.coordinator.finish()
        self.assertEqual(self.coordinator.status()['confirmed'], ['p1'])

    def test_timeout_aborts_without_partial_state(self):
        plan = self.begin()
        self.coordinator.confirm('p1', plan['target_map'], 1680, 1204, 0)
        self.now = 131.0
        self.assertTrue(self.coordinator.expire())
        self.assertFalse(self.coordinator.blocked())
        self.assertEqual(self.coordinator.last()['kind'], 'transition_aborted')
        with self.assertRaises(TransitionBlocked):
            self.coordinator.confirm('p2', plan['target_map'], 1680, 1204, 0)

    def test_pause_barrier_blocks_commands_until_resumed(self):
        self.coordinator.pause()
        self.assertTrue(self.coordinator.blocked())
        with self.assertRaises(TransitionBlocked):
            self.coordinator.guard('attack:1')
        self.coordinator.resume()
        self.assertFalse(self.coordinator.blocked())
        with self.assertRaises(TransitionBlocked):
            self.coordinator.resume()

    def test_same_command_cannot_replay_a_transition(self):
        self.begin()
        self.coordinator.abort('operator cancelled')
        with self.assertRaisesRegex(TransitionRejected, 'already used'):
            self.begin()

    def test_single_player_transition_commits_after_one_confirmation(self):
        plan = self.begin(command_id='travel:solo', players=('p1',))
        status = self.coordinator.confirm('p1', plan['target_map'], 1680, 1204, 0)
        self.assertTrue(status['committed'])

    def test_invalid_landing_is_rejected_before_the_barrier(self):
        with self.assertRaises(TransitionRejected):
            self.begin(target_resource=10, landing_x=12800, landing_y=0)
        with self.assertRaises(TransitionRejected):
            self.begin(target_resource=22, landing_x=0, landing_y=0)
        with self.assertRaises(TransitionRejected):
            self.begin(target_resource=4, landing_x=0, landing_y=0)


if __name__ == '__main__':
    unittest.main()
