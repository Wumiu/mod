"""Synthetic regression cases; these do not establish the game's actual layout."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from tools import fusion_runtime as fusion
from tools.capture_evidence import collect


ADDRESS = 0x02000000
COMMON = 0x04000000
RUN = 0x05000000
VALUES = 0x06000000


def header(number=1800, generation=17, x=-320, run=RUN, common=COMMON):
    data = bytearray(fusion.HEADER_SIZE)
    struct.pack_into('<h', data, 0, number)
    struct.pack_into('<II', data, 4, 0x300, run)
    struct.pack_into('<I', data, 0x0C, ADDRESS)
    struct.pack_into('<h', data, 0x12, 42)
    struct.pack_into('<hH', data, 0x18, 2, generation)
    struct.pack_into('<I', data, 0x44, common)
    struct.pack_into('<i', data, 0x4C, x)
    struct.pack_into('<i', data, 0x54, 1024)
    struct.pack_into('<i', data, 0x80, 0x100)
    return data


def cvalues(hp=75):
    data = bytearray(26 * 16)
    struct.pack_into('<i', data, 8, hp)
    return data


class Memory:
    def __init__(self):
        obj = bytearray(0x2000)
        obj[:fusion.HEADER_SIZE] = header()
        struct.pack_into('<I', obj, 0x100, VALUES)
        common = bytearray(0x80)
        struct.pack_into('<I', common, 0, len(common))
        struct.pack_into('<H', common, 0x26, 0x40)
        struct.pack_into('<Hii', common, 0x40, 2, 100, 5)
        run = bytearray(0xE0)
        struct.pack_into('<I', run, 0x1C, 0x07000000)
        struct.pack_into('<4i', run, 0xA8, 19200, 5120, 917, 448)
        struct.pack_into('<II', run, 0xD0, 1000, 2000)
        self.segments = {ADDRESS: obj, COMMON: common, RUN: run, VALUES: cvalues()}

    def read(self, address, length):
        for base, data in self.segments.items():
            if base <= address and address + length <= base + len(data):
                return bytes(data[address - base:address - base + length])
        return None

    def regions(self):
        return [fusion.Region(ADDRESS, len(self.segments[ADDRESS]), 0x04)]


def install_slot_table(memory, rows):
    run = bytearray(0x127C)
    run[:0xE0] = memory.segments[RUN]
    struct.pack_into('<I', run, 0x18, 0x09000000)
    struct.pack_into('<II', run, 0x3C, len(rows), 2048)
    struct.pack_into('<I', run, 0x1278, 0x08000000)
    table = bytearray(2048 * 8)
    for row in rows:
        struct.pack_into('<I', table, row['num'] * 8, row['addr'])
    memory.segments[RUN] = run
    memory.segments[0x08000000] = table


def snapshot(row, loop=1000):
    return {'frame_epoch': 0, 'frame_stable': True,
            'frame': {'runhdr': RUN, 'frame_pointer_candidate': 0x07000000,
                      'width': 19200, 'height': 5120, 'loop_count_candidate': loop},
            'objects': [row]}


def capture():
    memory = Memory()
    a = fusion.observe_object(memory, fusion.parse_header(header(), ADDRESS))
    struct.pack_into('<i', memory.segments[VALUES], 8, 50)
    b = fusion.observe_object(memory, fusion.parse_header(header(), ADDRESS))
    return {'schema': 'bloodroot.evidence.v1', 'snapshots': [snapshot(a), snapshot(b, 1010)]}


class RuntimeTests(unittest.TestCase):
    def test_high_slots_negative_coordinates_and_high_pointers(self):
        rows = fusion.scan_block(header(number=2109, x=-1000, run=0x90000000, common=0xA0000000), ADDRESS)
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]['num'], rows[0]['x'], rows[0]['runhdr']), (2109, -1000, 0x90000000))
        self.assertEqual(fusion.scan_block(header(number=32767), ADDRESS)[0]['num'], 32767)

    def test_block_boundary_object_is_found_once(self):
        memory = Memory()
        data = bytearray(0x4000)
        data[0xFFC:0xFFC + fusion.HEADER_SIZE] = header()
        memory.segments[ADDRESS] = data
        rows = fusion.scan_objects(memory, RUN, block_size=0x1000)
        self.assertEqual([r['addr'] for r in rows], [ADDRESS + 0xFFC])

    def test_bad_page_does_not_hide_readable_pages(self):
        memory = Memory()
        original_read = memory.read
        memory.read = lambda address, size: None if size > 0x1000 else original_read(address, size)
        self.assertEqual([r['num'] for r in fusion.scan_objects(memory, RUN)], [1800])

    def test_page_fallback_preserves_a_cross_page_object_header(self):
        memory = Memory()
        data = bytearray(0x2000)
        data[0xFFC:0xFFC + fusion.HEADER_SIZE] = header()
        memory.segments[ADDRESS] = data
        original_read = memory.read
        memory.read = lambda address, size: None if size > 0x1000 else original_read(address, size)
        self.assertEqual([r['addr'] for r in fusion.scan_objects(memory, RUN)], [ADDRESS + 0xFFC])

    def test_discovery_does_not_require_dense_small_numbers(self):
        memory = Memory()
        rows = [fusion.parse_header(header(), ADDRESS)]
        hypotheses = fusion.discover_runheaders(memory, rows, minimum_objects=1)
        self.assertEqual(hypotheses[0]['runhdr'], RUN)
        self.assertEqual(hypotheses[0]['frame']['camera_x_candidate'], 917)

    def test_destroyed_objects_do_not_keep_old_runheaders_in_discovery(self):
        memory = Memory()
        row = fusion.parse_header(header(), ADDRESS)
        row['flags'] = 1
        self.assertEqual(fusion.discover_runheaders(memory, [row], minimum_objects=1), [])

    def test_strict_discovery_requires_the_native_table(self):
        memory = Memory()
        row = fusion.parse_header(header(), ADDRESS)
        self.assertEqual(fusion.discover_runheaders(memory, [row], 1, require_native_table=True), [])
        install_slot_table(memory, [row])
        found = fusion.discover_runheaders(memory, [row], 1, require_native_table=True)
        self.assertEqual(found[0]['discovery_evidence'], 'native_slot_table')

    def test_stale_duplicate_scan_headers_do_not_hide_a_live_context(self):
        memory = Memory()
        row = fusion.parse_header(header(), ADDRESS)
        install_slot_table(memory, [row])
        old = [dict(row, addr=ADDRESS + 0x400 + i * 0x100) for i in range(12)]
        found = fusion.discover_runheaders(memory, old + [row], 1, require_native_table=True)
        self.assertEqual((found[0]['objects'], found[0]['unique_slots']), (1, 1))

    def test_first_expired_common_pointer_does_not_reject_the_whole_context(self):
        memory = Memory()
        first = header(number=1799, common=0x0A000000)
        memory.segments[ADDRESS][:fusion.HEADER_SIZE] = first
        address = ADDRESS + 0x400
        second = header()
        struct.pack_into('<I', second, 0x0C, address)
        memory.segments[ADDRESS][0x400:0x400 + len(second)] = second
        rows = [fusion.parse_header(first, ADDRESS), fusion.parse_header(second, address)]
        install_slot_table(memory, rows)
        self.assertEqual(len(fusion.discover_runheaders(memory, rows, 1, require_native_table=True)), 1)

    def test_empty_native_table_rejects_old_heap_headers(self):
        memory = Memory()
        row = fusion.parse_header(header(), ADDRESS)
        install_slot_table(memory, [])
        self.assertEqual(fusion.discover_runheaders(memory, [row], 1, require_native_table=True), [])

    def test_object_generation_reuse_during_discovery_is_rejected(self):
        memory = Memory()
        row = fusion.parse_header(header(), ADDRESS)
        install_slot_table(memory, [row])
        struct.pack_into('<H', memory.segments[ADDRESS], 0x1A, row['creation_id'] + 1)
        self.assertEqual(fusion.discover_runheaders(memory, [row], 1, require_native_table=True), [])

    def test_native_table_replacement_during_discovery_is_rejected(self):
        memory = Memory()
        row = fusion.parse_header(header(), ADDRESS)
        install_slot_table(memory, [row])
        original_read = memory.read
        reads = 0
        def read(address, length):
            nonlocal reads
            if address == RUN and length == 0x127C:
                reads += 1
                if reads == 2:
                    struct.pack_into('<I', memory.segments[RUN], 0x1278, 0x0B000000)
            return original_read(address, length)
        memory.read = read
        self.assertEqual(fusion.discover_runheaders(memory, [row], 1, require_native_table=True), [])

    def test_shared_initial_defaults_are_not_current_instance_values(self):
        memory = Memory()
        row = fusion.observe_object(memory, fusion.parse_header(header(), ADDRESS))
        self.assertEqual(row['initial_values']['values'][0], 100)
        self.assertEqual(row['runtime_values']['values'][0], {'kind': 'integer', 'value': 75})
        self.assertFalse(row['runtime_values']['layout_verified_in_game'])

    def test_invalid_value_offset_is_not_dereferenced(self):
        memory = Memory()
        struct.pack_into('<i', memory.segments[ADDRESS], 0x80, 0x301)
        row = fusion.observe_object(memory, fusion.parse_header(header(), ADDRESS))
        self.assertEqual(row['runtime_values']['status'], 'unavailable')
        self.assertEqual(row['runtime_values']['reason'], 'hoOffsetValue outside object')

    def test_cvalue_types_and_fractional_double(self):
        data = cvalues(-20)
        struct.pack_into('<I', data, 16, 2)
        struct.pack_into('<d', data, 24, 1.25)
        struct.pack_into('<I', data, 32, 1)
        struct.pack_into('<I', data, 40, 0x12345678)
        decoded = fusion.decode_cvalues(data)
        self.assertEqual(decoded[0]['value'], -20)
        self.assertEqual(decoded[1]['value'], 1.25)
        self.assertEqual(decoded[2], {'kind': 'string_pointer', 'address': 0x12345678})

    def test_corrupt_tags_truncation_and_nonfinite_values_are_rejected(self):
        for value in [cvalues()[:-1], None]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                fusion.decode_cvalues(value)
        data = cvalues()
        struct.pack_into('<I', data, 0, 123)
        with self.assertRaisesRegex(ValueError, 'unknown CValue'):
            fusion.decode_cvalues(data)
        struct.pack_into('<I', data, 0, 2)
        struct.pack_into('<d', data, 8, float('nan'))
        with self.assertRaisesRegex(ValueError, 'non-finite'):
            fusion.decode_cvalues(data)

    def test_reuse_during_capture_discards_object(self):
        memory = Memory()
        original_read = memory.read
        reads = 0
        def read(address, length):
            nonlocal reads
            if address == ADDRESS and length == fusion.HEADER_SIZE:
                reads += 1
                if reads == 2:
                    struct.pack_into('<H', memory.segments[ADDRESS], 0x1A, 18)
            return original_read(address, length)
        memory.read = read
        self.assertIsNone(fusion.observe_object(memory, fusion.parse_header(header(), ADDRESS)))

    def test_destroyed_object_is_not_observed(self):
        memory = Memory()
        struct.pack_into('<H', memory.segments[ADDRESS], 0x7C, 1)
        self.assertIsNone(fusion.observe_object(memory, fusion.parse_header(header(), ADDRESS)))

    def test_real_change_and_static_defaults_stay_separate(self):
        evidence = capture()
        result = fusion.compare_snapshots(evidence, 0, 1)
        self.assertEqual(result['matched_instances'], 1)
        self.assertEqual(len(result['numeric_changes']), 1)
        self.assertEqual((result['numeric_changes'][0]['before'], result['numeric_changes'][0]['after']), (75, 50))
        self.assertEqual(evidence['snapshots'][0]['objects'][0]['initial_values'], evidence['snapshots'][1]['objects'][0]['initial_values'])

    def test_same_address_reused_for_same_type_is_new_instance(self):
        evidence = capture()
        evidence['snapshots'][1]['objects'][0]['creation_id'] += 1
        result = fusion.compare_snapshots(evidence, 0, 1)
        self.assertEqual((result['matched_instances'], result['gone'], result['new']), (0, 1, 1))
        self.assertEqual(result['numeric_changes'], [])

    def test_same_dimensions_do_not_make_maps_equal(self):
        evidence = capture()
        evidence['snapshots'][1]['frame']['frame_pointer_candidate'] += 0x100
        with self.assertRaisesRegex(ValueError, 'different frame'):
            fusion.compare_snapshots(evidence, 0, 1)

    def test_loop_reset_epoch_change_and_unstable_capture_refuse_comparison(self):
        for field, value in [('frame_epoch', 1), ('frame_stable', False)]:
            evidence = capture()
            evidence['snapshots'][1][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                fusion.compare_snapshots(evidence, 0, 1)
        evidence = capture()
        evidence['snapshots'][1]['frame']['loop_count_candidate'] = 1
        with self.assertRaisesRegex(ValueError, 'loop counter reset'):
            fusion.compare_snapshots(evidence, 0, 1)

    def test_legacy_baselines_are_not_accepted_as_live_evidence(self):
        with self.assertRaisesRegex(ValueError, 'legacy baselines'):
            fusion.compare_snapshots({'objects': []}, 0, 1)

    def test_cli_replays_evidence_and_refuses_reused_frame(self):
        repo = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'capture.json'
            evidence = capture()
            path.write_text(json.dumps(evidence), encoding='utf-8-sig')
            command = [sys.executable, 'tools/compare_evidence.py', str(path)]
            result = subprocess.run(command, cwd=repo, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)['numeric_changes'][0]['after'], 50)
            evidence['snapshots'][1]['frame_epoch'] = 1
            path.write_text(json.dumps(evidence), encoding='utf-8')
            result = subprocess.run(command, cwd=repo, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('comparison refused', result.stderr)

    def test_collector_metadata_hash_samples_and_layout_label(self):
        memory = Memory()
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / 'synthetic-target.exe'
            image.write_bytes(b'not a real executable; metadata fixture')
            memory.metadata = lambda: {'image_path': str(image), 'pid': 123, 'process_started_100ns': 456}
            with contextlib.redirect_stderr(io.StringIO()):
                evidence = collect(memory, 2, 0, RUN)
            self.assertEqual(evidence['process']['image_sha256'], hashlib.sha256(image.read_bytes()).hexdigest())
            self.assertEqual(len(evidence['snapshots']), 2)
            self.assertFalse(evidence['layout_verified_in_game'])
            self.assertTrue(all(s['frame_stable'] for s in evidence['snapshots']))
            self.assertEqual(fusion.compare_snapshots(evidence, 0, 1)['matched_instances'], 1)

    def test_collector_detects_transition_during_object_reads(self):
        memory = Memory()
        original_read = memory.read
        frame_reads = 0
        def read(address, length):
            nonlocal frame_reads
            if address == RUN and length == 0xE0:
                frame_reads += 1
                if frame_reads == 2:
                    struct.pack_into('<I', memory.segments[RUN], 0x1C, 0x08000000)
            return original_read(address, length)
        memory.read = read
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / 'synthetic-target.exe'
            image.write_bytes(b'fixture')
            memory.metadata = lambda: {'image_path': str(image)}
            with contextlib.redirect_stderr(io.StringIO()):
                evidence = collect(memory, 2, 0, RUN)
            self.assertFalse(evidence['snapshots'][0]['frame_stable'])
            self.assertEqual(evidence['snapshots'][1]['frame_epoch'], 1)
            with self.assertRaises(ValueError):
                fusion.compare_snapshots(evidence, 0, 1)


if __name__ == '__main__':
    unittest.main()
