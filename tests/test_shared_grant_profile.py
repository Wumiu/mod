from copy import deepcopy
from pathlib import Path
import unittest

from tools.fusion_chunks import GameFile
from tools.shared_grant_profile import (SCHEMA, DENIED, ALLOW, MAP_INDICES, MAP_ITEM_KEYS,
                                        _map_display_indices, compile_grants, host_grant, validate_grants)

EXPECTED_MAP_INDICES = [1799, 1804, 1805, 1819, 1820, 1821, 1822, 1823]

ROOT = Path(__file__).resolve().parents[1]
DAT = ROOT / 'Blood root.dat'


class SharedGrantProfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.resource10 = validate_grants(compile_grants(DAT, 10))
        cls.resource9 = validate_grants(compile_grants(DAT, 9))

    def test_resource_10_forwards_the_pickup_stack_and_not_absorption_or_story(self):
        adds = [row['index'] for row in self.resource10['actions'] if row['operation'] == 'add']
        self.assertIn(1479, adds)
        self.assertEqual(self.resource10['schema'], SCHEMA)
        self.assertTrue(all(row['operation'] != 'subtract' for row in self.resource10['actions']))
        self.assertFalse(any(row['index'] in (351, 499, 500, 501, 61) for row in self.resource10['actions']))

    def test_resource_9_has_a_chest_pickup_grant(self):
        granted = [row for row in self.resource9['actions']
                   if row['operation'] == 'add' and isinstance(row['index'], int)
                   and (1399 <= row['index'] < 1549 or row['index'] in (2, 50, 51, 96, 489))]
        self.assertTrue(granted)
        self.assertEqual(self.resource9['switch_oi'], 1806)

    def test_map_rights_come_from_all_audited_defaults_not_the_display_range(self):
        self.assertEqual(self.resource9['map_indices'], EXPECTED_MAP_INDICES)
        self.assertEqual(self.resource10['map_indices'], EXPECTED_MAP_INDICES)
        self.assertEqual(list(MAP_INDICES), EXPECTED_MAP_INDICES)
        self.assertEqual(MAP_ITEM_KEYS[2641] - 1, 1819)
        self.assertEqual(sorted(key - 1 for key in MAP_ITEM_KEYS.values()), EXPECTED_MAP_INDICES)
        self.assertNotIn(1800, self.resource9['map_indices'])
        self.assertNotIn(1400, self.resource9['map_indices'])  # OI2244 is an inventory item.
        self.assertFalse(set(EXPECTED_MAP_INDICES) & (ALLOW | DENIED))

    def test_map_profile_validation_is_exact_and_requires_integer_indices(self):
        for maps in (None, [], tuple(EXPECTED_MAP_INDICES), [True], [1819],
                     list(reversed(EXPECTED_MAP_INDICES)),
                     EXPECTED_MAP_INDICES + [1823], EXPECTED_MAP_INDICES + [1824],
                     [float(index) for index in EXPECTED_MAP_INDICES],
                     [str(index) for index in EXPECTED_MAP_INDICES],
                     [1400] + EXPECTED_MAP_INDICES, [501] + EXPECTED_MAP_INDICES):
            with self.subTest(maps=maps), self.assertRaises(ValueError):
                validate_grants({**self.resource9, 'map_indices': maps})
        old = dict(self.resource9)
        del old['map_indices']
        with self.assertRaises(ValueError):
            validate_grants(old)

    def test_map_coordinator_gate_requires_canonical_rights_commands(self):
        good = {'session_id': 'trial', 'epoch': 1, 'resource': 11, 'command_id': 'grant:map:1819',
                'index': 1819, 'operation': 'set', 'before': 0, 'after': 1, 'delta': 1, 'source_group': None}
        command = host_grant(good, 'trial')
        self.assertEqual(command['command_id'], 'grant:map:1819')
        self.assertIsNone(command['source_group'])
        self.assertEqual(host_grant({**good, 'epoch': 15, 'resource': 14}, 'trial')['command_id'],
                         command['command_id'])
        for patch in ({'index': 1400}, {'index': 1800}, {'index': 1824}, {'index': 501},
                      {'index': 1819.0}, {'operation': 'add'}, {'before': 1, 'after': 2},
                      {'after': 2, 'delta': 2}, {'source_group': 5},
                      {'command_id': 'grant:map:01819'}, {'command_id': 'grant:map:1819:1'},
                      {'command_id': 'grant:11:1:1'}):
            with self.subTest(patch=patch):
                self.assertIsNone(host_grant({**good, **patch}, 'trial'))
        del good['source_group']
        self.assertIsNone(host_grant(good, 'trial'))

    def test_a_bad_host_grant_is_ignored(self):
        good = {'session_id': 'trial', 'epoch': 1, 'resource': 10, 'command_id': 'grant:10:1:1',
                'index': 1479, 'operation': 'add', 'before': 0, 'after': 1, 'delta': 1}
        self.assertEqual(host_grant(good, 'trial')['index'], 1479)
        self.assertIsNone(host_grant({**good, 'index': 499}, 'trial'))
        self.assertIsNone(host_grant({**good, 'index': 351}, 'trial'))
        self.assertIsNone(host_grant({**good, 'delta': 5}, 'trial'))
        self.assertIsNone(host_grant({**good, 'operation': 'subtract', 'after': 0, 'delta': 1}, 'trial'))
        self.assertIsNone(host_grant({**good, 'session_id': 'other'}, 'trial'))

    def test_story_progress_globals_are_denied_at_the_coordinator_gate(self):
        # 499/500/501 drive each player's own boss/dialogue advance. Copying the
        # host's value would replay story events onto the client, so the grant
        # channel must refuse them even when the arithmetic is otherwise valid.
        self.assertTrue({499, 500, 501}.issubset(DENIED))
        good = {'session_id': 'trial', 'epoch': 1, 'resource': 10, 'command_id': 'grant:10:1:1',
                'index': 1479, 'operation': 'add', 'before': 0, 'after': 1, 'delta': 1}
        for index in (499, 500, 501):
            self.assertIsNone(host_grant({**good, 'index': index}, 'trial'))


class StoryGlobalCompilerBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profiles = {resource: validate_grants(compile_grants(DAT, resource))
                        for resource in range(11, 15)}

    def test_permanent_map_rights_do_not_depend_on_the_current_resource(self):
        for resource, profile in self.profiles.items():
            with self.subTest(resource=resource):
                self.assertEqual(profile['map_indices'], EXPECTED_MAP_INDICES)

    def test_no_gameplay_resource_forwards_a_story_global(self):
        for resource, profile in self.profiles.items():
            with self.subTest(resource=resource):
                forwarded = {row['index'] for row in profile['actions'] if isinstance(row['index'], int)}
                self.assertFalse(forwarded & {499, 500, 501},
                                 'resource %d forwards a story progress global' % resource)


class MapDisplayProofTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with GameFile(DAT) as game:
            groups = next(game.frames([9]))['events']['groups']
            cls.groups = [groups[i] for i in list(range(25601, 25609)) + [25721, 25722]]

    def test_display_domain_is_proven_but_not_wholly_granted(self):
        displayed = _map_display_indices(self.groups)
        self.assertTrue(set(EXPECTED_MAP_INDICES) < displayed)
        self.assertIn(1800, displayed)
        self.assertNotIn(1400, displayed)
        self.assertNotIn(1824, displayed)  # G19=12 only generates five pieces.

    def test_display_index_or_loop_bound_drift_fails_closed(self):
        changed = deepcopy(self.groups)
        read = next(c for c in changed[-1]['conditions'] if c['opcode'] == -8)
        read['parameters'][0]['expression']['tokens'][0]['integer'] = 1801
        with self.assertRaises(ValueError):
            _map_display_indices(changed)
        changed = deepcopy(self.groups)
        changed[0]['actions'][0]['parameters'][1]['expression']['tokens'][0]['integer'] = 8
        with self.assertRaises(ValueError):
            _map_display_indices(changed)
        with self.assertRaises(ValueError):
            _map_display_indices(self.groups[:-1])


if __name__ == '__main__':
    unittest.main()
