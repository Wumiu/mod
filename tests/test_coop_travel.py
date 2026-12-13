from pathlib import Path
import unittest

from coop.maps import MapCoordinator
from coop.transition import TransitionBlocked, TransitionGraph, TransitionRejected
from coop.travel import TravelSession

ROOT = Path(__file__).resolve().parents[1]
GRAPH = TransitionGraph.from_path(ROOT / '_dev/qoder/m7-flow/resource-transitions.json')
WORLD = 'world-1'
SOURCE = GRAPH.resource_id(9)
TARGET = GRAPH.resource_id(10)


class TravelSessionTests(unittest.TestCase):
    def setUp(self):
        self.maps = MapCoordinator(WORLD)
        self.maps.enter('p1', SOURCE)
        self.maps.enter('p2', SOURCE)
        self.now = 100.0
        self.travel = TravelSession(GRAPH, self.maps, lambda: self.now)

    def test_both_confirmations_move_both_players_atomically(self):
        self.travel.begin('travel:1', SOURCE, 9, 10, 1680, 1204, 0)
        self.assertEqual(self.maps.view(TARGET).occupants, ())
        first = self.travel.confirm('p1', TARGET, 1680, 1204, 0)
        self.assertFalse(first['committed'])
        self.assertEqual(self.maps.view(TARGET).occupants, ())
        second = self.travel.confirm('p2', TARGET, 1680, 1204, 0)
        self.assertTrue(second['committed'])
        result = self.travel.finish()
        self.assertTrue(self.travel.finished)
        self.assertEqual(self.maps.view(TARGET).occupants, ('p1', 'p2'))
        self.assertEqual(self.maps.view(SOURCE).occupants, ())
        self.assertIn('reset_plans', result)

    def test_partial_confirmation_cannot_mutate_maps(self):
        self.travel.begin('travel:1', SOURCE, 9, 10, 1680, 1204, 0)
        self.travel.confirm('p1', TARGET, 1680, 1204, 0)
        with self.assertRaises(TransitionBlocked):
            self.travel.finish()
        self.assertEqual(self.maps.view(SOURCE).occupants, ('p1', 'p2'))
        self.assertEqual(self.maps.view(TARGET).occupants, ())

    def test_abort_leaves_both_players_and_no_staged_state(self):
        self.travel.begin('travel:1', SOURCE, 9, 10, 1680, 1204, 0)
        self.travel.confirm('p1', TARGET, 1680, 1204, 0)
        self.travel.abort('operator cancelled')
        self.assertEqual(self.maps.view(SOURCE).occupants, ('p1', 'p2'))
        self.assertIsNone(self.travel.staged)
        with self.assertRaises(TransitionBlocked):
            self.travel.confirm('p2', TARGET, 1680, 1204, 0)

    def test_wrong_landing_or_absent_player_is_rejected_before_staging(self):
        with self.assertRaises(TransitionRejected):
            self.travel.begin('travel:1', SOURCE, 9, 10, 12800, 0, 0)
        self.maps.leave('p2')
        with self.assertRaisesRegex(TransitionRejected, 'not present'):
            self.travel.begin('travel:2', SOURCE, 9, 10, 1680, 1204, 0)

    def test_timeout_is_reported_without_moving_players(self):
        self.travel.begin('travel:1', SOURCE, 9, 10, 1680, 1204, 0)
        self.now = 131.0
        self.assertTrue(self.travel.transition.expire())
        self.assertFalse(self.travel.transition.blocked())
        self.assertEqual(self.maps.view(SOURCE).occupants, ('p1', 'p2'))

    def test_duplicate_session_or_bad_source_is_rejected(self):
        self.travel.begin('travel:1', SOURCE, 9, 10, 1680, 1204, 0)
        with self.assertRaises(TransitionBlocked):
            self.travel.begin('travel:2', SOURCE, 9, 10, 1680, 1204, 0)
        other = TravelSession(GRAPH, self.maps, lambda: 100.0)
        with self.assertRaises(TransitionRejected):
            other.begin('travel:3', 'missing-map', 9, 10, 1680, 1204, 0)


if __name__ == '__main__':
    unittest.main()
