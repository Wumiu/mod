"""Bounds and reference tests for offline compiled event inspection."""
from pathlib import Path
import struct
import unittest
import zlib

from tools.fusion_chunks import (Chunk, GameFile, chunks, decode, event_groups,
                                 expression_tokens, inflate, parse_event, references, global_write, frame_instances,
                                 INSTANCE_SECTION_TRAILER)


def expression(kind=-1, opcode=0, payload=struct.pack('<i', 123)):
    return b'\0\0' + struct.pack('<hhH', kind, opcode, len(payload) + 6) + payload + bytes(4)


def event(condition=False, params=()):
    payload = b''.join(struct.pack('<HH', len(raw) + 4, code) + raw for code, raw in params)
    header = 16 if condition else 14
    raw = struct.pack('<HhhHhBBBB', header + len(payload), 2, -27 if condition else 31,
                      122, 0, 32 if condition else 0, 0, len(params), 0)
    return raw + (bytes(2) if condition else b'') + payload


def program(group):
    return (b'ER>>' + struct.pack('<3H', 20000, 1200, 1) + bytes(36) +
            b'ERev' + struct.pack('<I', len(group)) + group + b'<<ER')


class ChunkTests(unittest.TestCase):
    def test_strict_parent_boundary_and_short_header(self):
        raw = struct.pack('<HHI', 0x3333, 0, 2) + b'ab'
        self.assertEqual(list(chunks(raw, 0, 10)), [Chunk(0, 0x3333, 0, 2)])
        for broken in (raw[:-1], raw[:7]):
            with self.assertRaises(ValueError):
                list(chunks(broken, 0, len(broken)))

    def test_bounded_zlib_checks_eof_trailing_data_and_declared_size(self):
        stream = zlib.compress(b'hello')
        self.assertEqual(inflate(stream, 5), b'hello')
        for data, size in ((stream, 4), (stream, 6), (stream[:-1], 5), (stream + b'x', 5)):
            with self.assertRaises(ValueError):
                inflate(data, size)

    def test_chunk_compression_uses_explicit_sizes(self):
        stream = zlib.compress(b'xyz')
        raw = struct.pack('<II', 3, len(stream)) + stream
        data = bytes(8) + raw
        self.assertEqual(decode(data, Chunk(0, 0x3335, 1, len(raw))), b'xyz')
        with self.assertRaises(ValueError):
            decode(data, Chunk(0, 0x3335, 3, len(raw)))

    def test_expression_reads_include_object_generation_independent_handles(self):
        raw = expression(2, 16, struct.pack('<HHH', 727, 0, 7))
        decoded = expression_tokens(raw)
        self.assertEqual(decoded['tokens'][0]['alterable_index'], 7)
        e = {'type': 2, 'oi': 122, 'parameters': [
            {'code': 22, 'expression': decoded}, {'code': 49, 'index': 61}]}
        self.assertEqual(references(e), ({122, 727}, {61}))

    def test_named_global_and_unicode_string(self):
        token = expression_tokens(expression(-1, 24, struct.pack('<I H', 0, 63)))['tokens'][0]
        self.assertEqual(token['global_index'], 63)
        raw = expression(-1, 3, ('自機\0').encode('utf-16le'))
        self.assertEqual(expression_tokens(raw)['tokens'][0]['string'], '自機')

    def test_object_expression_offsets_do_not_turn_math_operators_into_objects(self):
        raw = (expression(2,16,struct.pack('<HHH',629,65,24))[:-4] +
               struct.pack('<hhH',0,6,6) + expression()[2:])
        tokens = expression_tokens(raw)['tokens']
        self.assertEqual([(t['offset'],t['oi']) for t in tokens if 'oi' in t], [(2,629)])
        self.assertEqual(tokens[1]['offset'],14)
        self.assertNotIn('oi',tokens[1])

    def test_expression_truncation_and_zero_size_do_not_loop(self):
        for raw in (expression()[:-1], expression() + b'x', b'\0\0' + struct.pack('<hhH', -1, 0, 0)):
            with self.assertRaises(ValueError):
                expression_tokens(raw)

    def test_compiled_six_byte_named_variable_parameter(self):
        raw = event(params=[(50, struct.pack('<HI', 12, 0)), (22, expression())])
        e, end = parse_event(raw, 0, len(raw), False)
        self.assertEqual(end, len(raw))
        self.assertEqual(e['parameters'][0]['index'], 12)
        self.assertEqual(e['parameters'][1]['expression']['tokens'][0]['integer'], 123)

    def test_position_and_creation_dependencies_are_not_lost(self):
        position = struct.pack('<HHhhhhIhhh', 937, 4, 0, -15, 0, 0, 0, 2, 0, 6)
        raw = event(params=[(9, position + struct.pack('<HHI', 6136, 1631, 0) + b'\0\0')])
        decoded, _ = parse_event(raw, 0, len(raw), False)
        decoded.update(type=-5, oi=0)
        self.assertEqual(references(decoded)[0], {937, 1631})
        self.assertEqual(decoded['parameters'][0]['created_object'], {'oi': 1631, 'hfii': 6136})
        self.assertEqual(decoded['parameters'][0]['position']['y'], -15)

    def test_collision_qualifier_and_optimized_selection_are_dependencies(self):
        selection = struct.pack('<IHHHH', 2, 122, 0, 703, 0) + b'\xff' * 4
        raw = event(params=[(1, struct.pack('<hHhH', 0, 0x8050, 2, 0)), (69, selection)])
        decoded, _ = parse_event(raw, 0, len(raw), False)
        self.assertEqual(references(decoded)[0], {122, 703, 0x8050})
        self.assertEqual(len(decoded['parameters'][1]['selection_objects']), 2)

    def test_absolute_positions_and_private_selection_formats_are_preserved(self):
        position = struct.pack('<HHhhhhIhhh', 0xFFFF, 0, 10, 20, 0, 0, 0, -1, 0, 0)
        raw = event(params=[(16, position + bytes(2)), (69, b'private!')])
        decoded, _ = parse_event(raw, 0, len(raw), False)
        self.assertEqual(references(decoded)[0], {122})
        self.assertEqual(decoded['parameters'][1]['raw_hex'], b'private!'.hex())
        self.assertNotIn('selection_objects', decoded['parameters'][1])

    def test_two_byte_variable_index_is_searchable(self):
        raw = event(params=[(49, struct.pack('<H', 351))])
        decoded, _ = parse_event(raw, 0, len(raw), False)
        self.assertEqual(references(decoded)[1], {351})

    def test_optimized_global_add_uses_one_based_expression_index(self):
        raw = event(params=[(52, expression(payload=struct.pack('<i', 352))), (22, expression())])
        decoded, _ = parse_event(raw, 0, len(raw), False)
        decoded.update(type=-1, opcode=32, oi=0)
        self.assertEqual(references(decoded)[1], {351})
        write = global_write(decoded)
        self.assertEqual((write['operation'], write['index'], write['source_index_number']), ('add', 351, 352))

    def test_dynamic_global_index_is_not_assigned_an_invented_owner(self):
        raw = event(params=[(52, expression(2, 16, struct.pack('<HHH', 629, 0, 7)))])
        decoded, _ = parse_event(raw, 0, len(raw), False)
        decoded.update(type=-1, opcode=36, oi=0)
        self.assertIsNone(global_write(decoded)['index'])
        self.assertEqual(global_write(decoded)['operation'], 'subtract')
        self.assertEqual(references(decoded)[0], {629})

    def test_direct_index_zero_and_engine_special_indexes_remain_distinct(self):
        direct = {'type': -1, 'opcode': 31, 'parameters': [{'code': 49, 'index': 0}]}
        self.assertEqual(global_write(direct)['index'], 0)
        raw = event(params=[(52, expression(payload=struct.pack('<i', -100)))])
        special, _ = parse_event(raw, 0, len(raw), False)
        special.update(type=-1, opcode=28)
        self.assertIsNone(global_write(special)['index'])
        self.assertTrue(global_write(special)['engine_special_or_invalid_index'])
        special.update(type=2)
        self.assertIsNone(global_write(special))

    def test_unrecognized_expression_retains_bytes_without_guessing(self):
        raw = event(params=[(22, b'bad')])
        e, _ = parse_event(raw, 0, len(raw), False)
        self.assertEqual(e['parameters'][0]['raw_hex'], b'bad'.hex())
        self.assertIn('expression_error', e['parameters'][0])

    def test_parameter_cannot_escape_event(self):
        raw = bytearray(event(params=[(22, expression())]))
        struct.pack_into('<H', raw, 14, 1000)
        with self.assertRaises(ValueError):
            parse_event(raw, 0, len(raw), False)

    def test_compiled_build_295_group_header_and_records(self):
        condition, action = event(True), event()
        group = struct.pack('<hBBHhii', -(16 + len(condition) + len(action)), 1, 1, 0, 0, 0, 0) + condition + action
        result = event_groups(program(group))
        self.assertEqual(result['players'], 1)
        self.assertEqual(result['groups'][0]['actions'][0]['oi'], 122)
        with self.assertRaises(ValueError):
            event_groups(program(group)[:-1])

    def test_multiple_event_sections_have_contiguous_runtime_offsets(self):
        condition, action = event(True), event()
        group = struct.pack('<hBBHhii', -(16 + len(condition) + len(action)), 1, 1, 0, 0, 0, 0) + condition + action
        data = program(group)[:-4] + b'ERev' + struct.pack('<I', len(group)) + group + b'<<ER'
        first, second = event_groups(data)['groups']
        self.assertEqual(second['offset'] - first['offset'], len(group) + 8)
        self.assertEqual((first['runtime_offset'], second['runtime_offset']), (0, len(group)))
        self.assertEqual(second['conditions'][0]['runtime_offset'], len(group) + 16)
        self.assertEqual(second['actions'][0]['runtime_offset'], len(group) + 16 + len(condition))

    def test_bad_group_size_and_qualifier_count_are_rejected(self):
        for group in (struct.pack('<h', 0) + bytes(14), struct.pack('<h', -300) + bytes(14)):
            with self.assertRaises(ValueError):
                event_groups(program(group))
        raw = bytearray(program(b''))
        struct.pack_into('<H', raw, 44, 999)
        with self.assertRaises(ValueError):
            event_groups(raw)

    def test_frame_instances_preserve_editor_handle_separately_from_record_order(self):
        raw = struct.pack('<IHHiiHHHH', 1, 1808, 1282, -16, 767, 0, 0, 6, 0) + INSTANCE_SECTION_TRAILER
        row = frame_instances(raw, {1282})[0]
        self.assertEqual((row['handle'], row['source_record_index'], row['x'], row['layer']), (1808, 0, -16, 6))

    def test_frame_instance_boundaries_unknown_objects_and_duplicate_handles_are_rejected(self):
        row = struct.pack('<HHiiHHHH', 1808, 1282, 944, 767, 0, 0, 6, 0)
        for raw in [b'', struct.pack('<I', 1) + row[:-1] + INSTANCE_SECTION_TRAILER,
                    struct.pack('<I', 0) + row + INSTANCE_SECTION_TRAILER,
                    struct.pack('<I', 2) + row * 2 + INSTANCE_SECTION_TRAILER,
                    struct.pack('<I', 1) + row + b'junk']:
            with self.subTest(raw=raw[:4]), self.assertRaises(ValueError): frame_instances(raw)
        with self.assertRaises(ValueError): frame_instances(struct.pack('<I', 1) + row + INSTANCE_SECTION_TRAILER, {781})
        self.assertEqual(frame_instances(bytes(4) + INSTANCE_SECTION_TRAILER), [])


class LocalGameTests(unittest.TestCase):
    @unittest.skipUnless(Path('Blood root.dat').is_file(), 'local game is not distributed with tests')
    def test_known_spawn_marker_matches_compiled_placement_and_runtime_offset(self):
        with GameFile('Blood root.dat') as game:
            if game.build != 295: self.skipTest('golden observations target local build 295')
            frame = next(game.frames([9], include_instances=True))
            marker = next(row for row in frame['instances'] if row['handle'] == 1808)
            self.assertEqual((marker['oi'], marker['x'], marker['y'], marker['layer']), (1282, 944, 767, 6))
            self.assertNotEqual(marker['source_record_index'], marker['handle'])
            group = frame['events']['groups'][14886]
            self.assertEqual(group['runtime_offset'], 0x367FF4)
            self.assertNotEqual(group['offset'] - frame['events']['groups'][0]['offset'], group['runtime_offset'])

    @unittest.skipUnless(Path('Blood root.dat').is_file(), 'local game is not distributed with tests')
    def test_real_encoded_frames_have_complete_event_boundaries(self):
        with GameFile('Blood root.dat') as game:
            if game.build != 295:
                self.skipTest('golden observations target local build 295')
            self.assertEqual(len(game.objects), 3607)
            self.assertEqual(game.objects[122]['name'], '自機')
            frames = list(game.frames())
            self.assertEqual(len(frames), 21)
            self.assertEqual((frames[9]['width'], frames[9]['height']), (19200, 5120))
            self.assertEqual(len(frames[9]['events']['groups']), 26192)
            # Real event bytes validate the metadata-derived decoding, zlib
            # checksums, per-record boundaries and all group counts together.
            self.assertGreater(sum(len(f.get('events', {}).get('groups', [])) for f in frames), 150000)
            # Reserve native Lives slot 1 only for this build: original compiled
            # player events and expressions all refer to player zero.
            for frame in frames:
                for group in frame.get('events', {}).get('groups', []):
                    for category in ('conditions', 'actions'):
                        for event in group[category]:
                            if event['type'] == -7: self.assertEqual(event['oi'], 0)
                            for parameter in event['parameters']:
                                for token in parameter.get('expression', {}).get('tokens', []):
                                    if token['type'] == -7:
                                        # Native player expressions read the first signed WORD;
                                        # the following WORD can carry compiler/runtime metadata.
                                        self.assertEqual(struct.unpack_from('<h', bytes.fromhex(token['raw_hex']))[0], 0)


if __name__ == '__main__':
    unittest.main()
