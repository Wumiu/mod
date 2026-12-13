import unittest

from coop.maps import MapCoordinator
from coop.statue import ATTRIBUTES, MENU_OPTIONS, StatueCoordinator


def profile(level=2, currency=500):
    return {'level': level, 'currency': currency, 'downed': False,
            'attributes': [3, 3, 3, 3, 3, 3],
            'hp': 300, 'max_hp': 300, 'mp': 100, 'max_mp': 100}


class StatueTests(unittest.TestCase):
    def setUp(self):
        self.profiles = {'p1': profile(), 'p2': profile(level=5, currency=1000)}
        self.calls = []
        self.coordinator = StatueCoordinator(self.profiles,
            begin_rest=lambda player, command: self.calls.append(('begin', player, command)) or ['reset-a'],
            end_rest=lambda player: self.calls.append(('end', player)) or True,
            cost=lambda profile, attribute, points: 100 * points)

    def open_level_up(self, player='p1'):
        self.coordinator.open(player, 'statue-1')
        self.coordinator.select(player, 'level_up')
        return player

    def test_all_known_options_are_exposed_and_selectable(self):
        menu = self.coordinator.open('p1', 'statue-1')
        self.assertEqual(menu['options'], ['restore', 'save', 'level_up', 'rest', 'leave'])
        self.assertEqual(set(MENU_OPTIONS), {'restore', 'save', 'level_up', 'rest', 'leave'})
        for option in ('restore', 'save', 'level_up'):
            self.coordinator.open('p2', 'statue-1')
            selected = self.coordinator.select('p2', option)
            self.assertEqual(selected['page'], MENU_OPTIONS[option]['page'])
            self.coordinator.close('p2')
        self.coordinator.close('p1')

    def test_cursor_moves_and_leave_closes(self):
        self.coordinator.open('p1', 'statue-1')
        self.coordinator.move('p1', 2)
        self.assertEqual(self.coordinator.state('p1')['cursor'], 2)
        self.coordinator.move('p1', 4)
        self.assertEqual(self.coordinator.state('p1')['cursor'], 4)
        self.assertTrue(self.coordinator.select('p1', 'leave')['closed'])
        self.assertIsNone(self.coordinator.state('p1'))

    def test_upgrade_commits_once_and_players_are_independent(self):
        self.open_level_up('p1')
        result = self.coordinator.upgrade('p1', 'vitality', 1, 'upgrade:1', expected_revision=0)
        self.assertTrue(result['applied'])
        self.assertEqual(result['before']['attribute'], 3)
        self.assertEqual(result['after']['attribute'], 4)
        self.assertEqual(result['after']['level'], 3)
        self.assertEqual(result['after']['currency'], 400)
        replay = self.coordinator.upgrade('p1', 'vitality', 1, 'upgrade:1', expected_revision=0)
        self.assertEqual(replay, result)
        self.assertEqual(self.profiles['p2']['attributes'][0], 3)
        self.assertEqual(self.profiles['p2']['currency'], 1000)
        self.assertEqual(self.profiles['p1']['attributes'][0], 4)

    def test_upgrade_requires_the_level_up_page(self):
        self.coordinator.open('p1', 'statue-1')
        with self.assertRaisesRegex(ValueError, 'level-up page'):
            self.coordinator.upgrade('p1', 'vitality', 1, 'upgrade:1')

    def test_upgrade_rejects_insufficient_currency_cap_and_stale_revision(self):
        self.profiles['p1']['currency'] = 50
        self.open_level_up('p1')
        with self.assertRaisesRegex(ValueError, 'insufficient'):
            self.coordinator.upgrade('p1', 'vitality', 1, 'upgrade:1')
        self.profiles['p1']['currency'] = 500
        self.profiles['p1']['attributes'][0] = 99
        with self.assertRaisesRegex(ValueError, 'cap'):
            self.coordinator.upgrade('p1', 'vitality', 1, 'upgrade:2')
        self.profiles['p1']['attributes'][0] = 3
        with self.assertRaisesRegex(ValueError, 'stale'):
            self.coordinator.upgrade('p1', 'vitality', 1, 'upgrade:3', expected_revision=4)

    def test_upgrade_command_reuse_with_other_fields_is_rejected(self):
        self.open_level_up('p1')
        self.coordinator.upgrade('p1', 'vitality', 1, 'upgrade:1')
        with self.assertRaisesRegex(ValueError, 'reused'):
            self.coordinator.upgrade('p1', 'spirit', 1, 'upgrade:1')

    def test_rest_is_deferred_while_the_other_player_is_active(self):
        maps = MapCoordinator('world-1')
        maps.enter('p1', 'map-a')
        maps.enter('p2', 'map-a')
        maps.publish('map-a', 0, 1, {'enemies': []})
        coordinator = StatueCoordinator(self.profiles,
            begin_rest=lambda player, command: maps.begin_rest(player, command),
            end_rest=lambda player: maps.end_rest(player))
        coordinator.open('p1', 'statue-1')
        first = coordinator.rest('p1', 'rest:1')
        self.assertEqual(first['reset_plans'], [])
        self.assertTrue(maps.view('map-a').reset_deferred)
        coordinator.open('p2', 'statue-1')
        second = coordinator.rest('p2', 'rest:2')
        self.assertEqual(len(second['reset_plans']), 1)
        self.assertEqual(second['reset_plans'][0].map_id, 'map-a')
        self.assertEqual(maps.view('map-a').population_epoch, 1)
        self.assertTrue(coordinator.finish_rest('p2'))

    def test_rest_command_is_idempotent(self):
        self.coordinator.open('p1', 'statue-1')
        first = self.coordinator.rest('p1', 'rest:1')
        second = self.coordinator.rest('p1', 'rest:1')
        self.assertEqual(first, second)
        self.assertEqual([call for call in self.calls if call[0] == 'begin'], [('begin', 'p1', 'rest:1')])

    def test_downed_or_duplicate_menu_is_rejected(self):
        self.profiles['p1']['downed'] = True
        with self.assertRaisesRegex(ValueError, 'downed'):
            self.coordinator.open('p1', 'statue-1')
        self.profiles['p1']['downed'] = False
        self.coordinator.open('p1', 'statue-1')
        with self.assertRaisesRegex(ValueError, 'already open'):
            self.coordinator.open('p1', 'statue-1')

    def test_view_is_read_only_and_reports_both_players(self):
        self.open_level_up('p1')
        view = self.coordinator.view()
        self.assertEqual(set(view['players']), {'p1', 'p2'})
        self.assertEqual(view['players']['p1']['menu']['page'], 'level_up')
        view['players']['p1']['attributes'][0] = 99
        self.assertEqual(self.profiles['p1']['attributes'][0], 3)


if __name__ == '__main__':
    unittest.main()
