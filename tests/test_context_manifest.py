import unittest
from tools.context_manifest import build_manifest, effects


def event(kind, opcode, oi=0, parameters=()):
    return {'type': kind, 'opcode': opcode, 'oi': oi, 'parameters': list(parameters)}


def string(value):
    return {'code': 22, 'expression': {'tokens': [{'string': value}]}}


def group(conditions=(), actions=(), offset=0):
    return {'offset': offset, 'conditions': list(conditions), 'actions': list(actions)}


class ContextManifestTests(unittest.TestCase):
    def test_world_actions_do_not_become_private_by_connectivity(self):
        frame = {'index': 9, 'events': {'groups': [group([event(2, -25, 122)], [event(2, 33, 0x8003)]),
            group([event(2, -42, 0x8003)], [event(2, 31, 777)])]}}
        result = build_manifest(frame, {122})
        self.assertEqual(result['seeds'], [122])
        self.assertEqual(len(result['groups']), 1)
        self.assertEqual(result['groups'][0]['nonseed_object_actions'], [0x8003])
        self.assertIn('qualifier_membership_requires_resolution', result['groups'][0]['flags'])

    def test_created_objects_have_separate_candidate_and_consumer_records(self):
        creation = {'code': 9, 'created_object': {'oi': 778, 'hfii': 165}, 'position': {'parent_oi': 122}}
        frame = {'index': 9, 'events': {'groups': [group(actions=[event(-5, 0, parameters=[creation])]),
            group([event(2, -42, 778)], [event(2, 33, 0x8003)])]}}
        result = build_manifest(frame, {122})
        self.assertEqual(result['owner_created_candidates'][0]['oi'], 778)
        self.assertFalse(result['owner_created_candidates'][0]['ownership_verified'])
        self.assertEqual([g['category'] for g in result['groups']], ['seed_boundary', 'created_object_consumer'])
        self.assertEqual(result['seeds'], [122])

    def test_literal_loop_calls_link_to_all_matching_entries(self):
        frame = {'index': 9, 'events': {'groups': [group([event(2, -25, 122)],
                [event(-1, 14, parameters=[string('x移動')])]),
            group([event(-1, -16, parameters=[string('x移動')])]),
            group([event(-1, -16, parameters=[string('x移動')])])]}}
        edge = build_manifest(frame, {122})['loop_edges'][0]
        self.assertEqual(edge['condition_groups'], [1, 2])
        self.assertTrue(edge['resolved_literal_name'])

    def test_dynamic_globals_and_loop_names_are_not_guessed(self):
        raw = {'code': 52, 'raw_hex': 'deadbeef'}
        row = group([event(2, -25, 122)], [event(-1, 28, parameters=[raw]),
            event(-1, 14, parameters=[raw]), event(-7, 2, 0)])
        result = build_manifest({'index': 9, 'events': {'groups': [row]}}, {122})
        data = result['groups'][0]
        self.assertIsNone(data['global_writes'][0]['index'])
        self.assertEqual(data['global_writes'][0]['raw_hex'], 'deadbeef')
        self.assertIn('dynamic_loop_name', data['flags'])
        self.assertIn('native_player_slot_actions', data['flags'])

    def test_condition_targets_are_reads_not_actions(self):
        row = effects(group([event(2, -4, 122, [{'code': 1, 'object_reference': {'oi': 0x8050}}])]))
        self.assertEqual(row['references'], {122, 0x8050})
        self.assertEqual(row['object_actions'], set())

    def test_optimized_absorption_write_is_included_in_context_boundaries(self):
        target = {'code': 52, 'expression': {'tokens': [{'integer': 352}]}}
        row = effects(group([event(2, -42, 781)], [event(-1, 32, parameters=[target])]))
        self.assertEqual(row['global_writes'][0]['index'], 351)
        self.assertEqual(row['global_references'], {351})


if __name__ == '__main__': unittest.main()
