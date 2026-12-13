import unittest

from tools.spawn_catalog import catalog_frame, match_live_markers, placement_key


class SpawnCatalogTests(unittest.TestCase):
    def fixture(self):
        marker = {'handle': 1808, 'oi': 1282, 'x': 944, 'y': 767, 'layer': 6}
        template = {'handle': 332, 'oi': 781, 'x': 364, 'y': 5471, 'layer': 6}
        loop = {'type': 2, 'opcode': -41, 'parameters': [{'expression': {'tokens': [{'string': '敵生成'}]}}]}
        action = {'type': -5, 'opcode': 0, 'runtime_offset': 116, 'parameters': [{
            'created_object': {'oi': 781, 'hfii': 332},
            'position': {'parent_oi': 1282, 'flags': 8, 'x': 0, 'y': 0, 'layer': 0}}]}
        group = {'offset': 2000, 'runtime_offset': 100, 'conditions': [loop], 'actions': [action]}
        return {'index': 9, 'instances': [marker, template], 'events': {'groups': [group]}}

    def live(self):
        return {'num': 340, 'creation_id': 341, 'oi': 1282, 'hfii': 1808, 'x': 944, 'y': 767, 'layer': 6}

    def test_spawn_origin_is_the_marker_not_the_shared_creation_template(self):
        result = catalog_frame(self.fixture(), 'a' * 64)
        self.assertEqual(result['marker_ois'], [1282])
        self.assertEqual([r['handle'] for r in result['marker_placements']], [1808])
        site = result['spawn_sites'][0]
        self.assertEqual((site['runtime_offset'], site['action_runtime_offset']), (100, 116))
        self.assertEqual(site['template_hfii'], 332)
        self.assertTrue(site['template_matches_object'])

    def test_unrelated_named_loops_and_extension_actions_are_not_enemy_spawn_sites(self):
        for change in ['name', 'action_type']:
            frame = self.fixture()
            group = frame['events']['groups'][0]
            if change == 'name': group['conditions'][0]['parameters'][0]['expression']['tokens'][0]['string'] = 'x移動'
            else: group['actions'][0]['type'] = 41
            with self.subTest(change=change): self.assertEqual(catalog_frame(frame, 'a' * 64)['spawn_sites'], [])

    def test_qualifier_parent_remains_unresolved(self):
        frame = self.fixture()
        frame['events']['groups'][0]['actions'][0]['parameters'][0]['position']['parent_oi'] = 0x802E
        result = catalog_frame(frame, 'a' * 64)
        self.assertEqual(result['marker_placements'], [])
        self.assertEqual(len(result['unresolved_parent_sites']), 1)

    def test_live_marker_requires_unique_handle_type_position_and_layer(self):
        catalog = catalog_frame(self.fixture(), 'a' * 64)
        live = self.live()
        matched = match_live_markers(catalog, [live])[0]
        self.assertTrue(matched['verified'])
        self.assertEqual(matched['placement_key'], placement_key('a' * 64, 9, 1808))
        for field, value, reason in [('hfii', 99, 'no_compiled_placement'),
                                     ('x', 943, 'placement_geometry_changed'),
                                     ('layer', 5, 'placement_geometry_changed')]:
            broken = dict(live, **{field: value})
            with self.subTest(field=field):
                row = match_live_markers(catalog, [broken])[0]
                self.assertFalse(row['verified'])
                self.assertIsNone(row['placement_key'])
                self.assertEqual(row['reason'], reason)

    def test_dynamic_marker_clone_cannot_claim_the_same_placement(self):
        catalog = catalog_frame(self.fixture(), 'a' * 64)
        rows = match_live_markers(catalog, [self.live(), dict(self.live(), num=800, creation_id=801)])
        self.assertEqual([r['reason'] for r in rows], ['duplicate_live_placement'] * 2)
        self.assertFalse(any(r['verified'] for r in rows))

    def test_placement_identity_is_scoped_to_build_and_frame(self):
        first = placement_key('a' * 64, 9, 1808)
        self.assertNotEqual(first, placement_key('b' * 64, 9, 1808))
        self.assertNotEqual(first, placement_key('a' * 64, 10, 1808))


if __name__ == '__main__': unittest.main()
