import copy
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from tests.test_fusion_runtime import Memory, ADDRESS, VALUES
from tools import fusion_runtime as fusion
from tools.read_stats import blocks, capture, find_runs, inspect_evidence, inspect_window, module_location, SCHEMA, STRIDE


ANCHORS = [311.0, 100.0, 50.0, 35.0, 70.0, 80.0]


def fill_stats(data, payload, values=ANCHORS, count=26):
    for index in range(count):
        struct.pack_into('<II', data, payload - 8 + index * 16, 2, 0)
        struct.pack_into('<d', data, payload + index * 16, values[index] if index < len(values) else 0.0)


class StatEvidenceTests(unittest.TestCase):
    def test_all_four_alignment_phases_and_multiple_hits_per_region(self):
        for phase in (0, 4, 8, 12):
            with self.subTest(phase=phase):
                data = bytearray(2048)
                fill_stats(data, 64 + phase)
                fill_stats(data, 1024 + phase)
                self.assertEqual(find_runs(data, 0x10000, ANCHORS), [0x10000 + 64 + phase, 0x10000 + 1024 + phase])

    def test_last_possible_complete_anchor_run_is_not_skipped(self):
        span = (len(ANCHORS) - 1) * 16 + 8
        data = bytearray(64 + span)
        for index, value in enumerate(ANCHORS):
            struct.pack_into('<d', data, 64 + index * 16, value)
        self.assertEqual(find_runs(data, 0x10000, ANCHORS), [0x10040])

    def test_known_anchors_exclude_plausible_but_unrelated_positive_stats(self):
        data = bytearray(512)
        fill_stats(data, 64, [100, 200, 300, 400, 500, 600])
        self.assertEqual(find_runs(data, 0x10000, ANCHORS), [])

    def test_suffix_marker_pattern_also_matches_the_existing_sdk_layout(self):
        data = bytearray(512)
        fill_stats(data, 40)
        candidate = {'payload_address': 0x10028, 'window': {'base': 0x10000, 'size': len(data), 'hex': data.hex()}}
        observed = inspect_window(candidate, ANCHORS)
        self.assertTrue(observed['sdk_prefix']['all_double_tags'])
        self.assertTrue(observed['payload_first_suffix']['all_double_tags'])
        self.assertEqual(observed['values'], ANCHORS)
        decoded = fusion.decode_cvalues(bytes(data[32:32 + 26 * 16]))
        self.assertEqual([value['value'] for value in decoded[:6]], ANCHORS)

    def test_truncated_bytes_and_invalid_anchor_queries_are_rejected(self):
        for anchors in ([1, 2, 3], [1, 1, 1, 1], [1, 2, 3, float('nan')]):
            with self.subTest(anchors=anchors), self.assertRaises(ValueError):
                find_runs(b'\0' * 512, 0x10000, anchors)
        with self.assertRaises(ValueError):
            inspect_window({'payload_address': 0x10040, 'window': {'base': 0x10000, 'size': 64, 'hex': '00'}}, ANCHORS)

    def test_bounded_scanner_finds_a_stat_run_across_block_boundary(self):
        memory = Memory()
        data = bytearray(1024)
        fill_stats(data, 252)
        memory.segments = {0x10000: data}
        memory.regions = lambda: [fusion.Region(0x10000, len(data), 4)]
        statistics = {'bytes_read': 0, 'block_read_failures': 0, 'unreadable_pages': 0}
        found = set()
        for base, block in blocks(memory, len(ANCHORS) * 16, statistics, block_size=256):
            found.update(find_runs(block, base, ANCHORS))
        self.assertEqual(found, {0x10000 + 252})

    def evidence(self, temporary):
        memory = Memory()
        data = bytearray(64 + 32 * 16)
        fill_stats(data, 72, count=32)
        memory.segments.pop(VALUES)
        memory.segments[VALUES - 64] = data
        memory.regions = lambda: [fusion.Region(base, len(block), 4) for base, block in memory.segments.items()]
        image = Path(temporary) / 'synthetic.exe'
        image.write_bytes(b'synthetic metadata file, not a game')
        memory.metadata = lambda: {'pid': 123, 'image_path': str(image), 'modules': [{'name': 'Blood root.exe', 'base': 0xFF0000, 'size': 978944, 'path': str(image)}]}
        return capture(memory, ANCHORS, references=True)

    def test_small_raw_artifact_links_candidate_array_to_an_instance_pointer(self):
        with tempfile.TemporaryDirectory() as temporary:
            evidence = self.evidence(temporary)
            self.assertEqual(evidence['schema'], SCHEMA)
            self.assertEqual(len(evidence['candidates']), 1)
            candidate = evidence['candidates'][0]
            self.assertEqual(candidate['payload_address'], VALUES + 8)
            self.assertEqual(candidate['owners'][0]['slot_address'], ADDRESS + 0x100)
            self.assertEqual(candidate['owners'][0]['sdk_prefix_index'], 0)
            self.assertTrue(any(ref['address'] == ADDRESS + 0x100 and ref['target'] == VALUES for ref in candidate['references']))
            self.assertTrue(inspect_evidence(evidence)['candidates'][0]['owners'][0]['pointer_relationship_consistent'])
            checked = inspect_evidence(evidence)['candidates'][0]['owners'][0]
            self.assertEqual([v['value'] for v in checked['runtime_values_candidate'][:6]], ANCHORS)
            self.assertFalse(checked['array_length_verified'])
            self.assertNotIn('image_path', evidence['process'])
            self.assertNotIn('path', evidence['process']['modules'][0])
            self.assertLess(len(json.dumps(evidence).encode()), 200 * 1024)

    def test_inspector_recomputes_values_instead_of_trusting_reported_analysis(self):
        with tempfile.TemporaryDirectory() as temporary:
            evidence = self.evidence(temporary)
            evidence['candidates'][0]['analysis']['values'] = [999] * 6
            checked = inspect_evidence(evidence)
            self.assertEqual(checked['candidates'][0]['analysis']['values'], ANCHORS)
            altered = copy.deepcopy(evidence)
            altered['candidates'][0]['owners'][0]['values_pointer'] += 4
            with self.assertRaisesRegex(ValueError, 'raw bytes'):
                inspect_evidence(altered)

    def test_inspect_cli_replays_bom_json_without_any_windows_api(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'evidence.json'
            path.write_text(json.dumps(self.evidence(temporary)), encoding='utf-8-sig')
            result = subprocess.run([sys.executable, 'tools/read_stats.py', 'inspect', str(path)], cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(json.loads(result.stdout)['candidates'][0]['analysis']['anchors_match'])

    def test_old_absolute_function_address_is_not_in_current_reported_executable(self):
        modules = [{'name': 'Blood root.exe', 'base': 0xFF0000, 'size': 978944}]
        self.assertIsNone(module_location(0x78A7E0, modules))
        self.assertEqual(module_location(0xFF1000, modules), {'module': 'Blood root.exe', 'rva': 0x1000})

    def test_returned_game_bytes_link_panel_hp_to_instance_value_twelve(self):
        path = Path(__file__).resolve().parents[1] / 'collab/shared/dumps/002-stats-idle.json'
        evidence = json.loads(path.read_text(encoding='utf-8-sig'))
        candidate = evidence['candidates'][0]
        owner = candidate['owners'][0]
        self.assertEqual(owner['sdk_prefix_index'], 12)
        self.assertEqual(candidate['payload_address'] - owner['values_pointer'], 12 * STRIDE + 8)
        self.assertEqual(owner['initial_values']['values'], [0] * 31)
        self.assertTrue(inspect_evidence(evidence)['candidates'][0]['analysis']['anchors_match'])


if __name__ == '__main__':
    unittest.main()
