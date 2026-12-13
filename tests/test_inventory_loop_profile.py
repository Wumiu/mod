import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.inventory_loop_profile import (SCHEMA, BANK_LO, BANK_HI, EXPR_LO, NO_GOOD,
                                          LOOP_POSSESSION, LOOP_START, LOOP_MAX,
                                          LOOP_REPLENISH, ITEM_VAR_OI, DROP_ITEM_OI,
                                          build_scan, build_artifact, scan_resource,
                                          extract_loops, event_sites, decode_code52, main)

ROOT = Path(__file__).resolve().parents[1]
DAT = ROOT / 'Blood root.dat'
PROOF = ROOT / '_dev' / 'qoder' / 'm5-inventory' / 'inventory-loop-proof.json'
PROSE = ROOT / '_dev' / 'qoder' / 'm8-save' / 'save-payload-sources.json'


def ev(**kw):
    base = {'type': -1, 'opcode': 3, 'oi': 0, 'oi_list': 0, 'flags': 0, 'flags2': 0,
            'parameters': [], 'runtime_offset': 100, 'offset': 100, 'size': 14}
    base.update(kw)
    return base


def param(code, tokens=None, index=None):
    row = {'code': code, 'raw_hex': '0000'}
    if index is not None:
        row['index'] = index
    if tokens is not None:
        row['expression'] = {'comparison': 0, 'tokens': tokens}
    return row


def int_tok(number):
    return {'type': -1, 'opcode': 0, 'integer': number, 'raw_hex': '', 'offset': 0}


def str_tok(text):
    return {'type': -1, 'opcode': 3, 'string': text, 'raw_hex': '', 'offset': 0}


def loop_tok():
    return {'type': -1, 'opcode': 46, 'raw_hex': '', 'offset': 0}


def plus_tok():
    return {'type': 0, 'opcode': 2, 'raw_hex': '', 'offset': 0}


def av_tok(oi, index):
    return {'type': 2, 'opcode': 16, 'oi': oi, 'oi_list': -1, 'alterable_index': index,
            'raw_hex': '', 'offset': 0}


def global_tok(number):
    return {'type': -1, 'opcode': 24, 'global_index': number, 'raw_hex': '', 'offset': 0}


def direct_write(index, opcode=3):
    return ev(opcode=opcode, parameters=[param(49, index=index)])


def expr_write(number, opcode=3):
    return ev(opcode=opcode, parameters=[param(52, tokens=[int_tok(number)])])


def dynamic_write(base, loop=LOOP_POSSESSION, opcode=5):
    return ev(opcode=opcode, parameters=[param(52, tokens=[loop_tok(), str_tok(loop),
                                                           plus_tok(), int_tok(base)])])


def start_loop(name, iterations=50):
    return ev(opcode=14, parameters=[param(22, tokens=[str_tok(name)]),
                                     param(22, tokens=[int_tok(iterations)])])


def on_loop(name):
    return ev(opcode=-16, parameters=[param(22, tokens=[str_tok(name)])])


def always():
    return ev(opcode=-1)


def group(conditions=(), actions=(), flags=0):
    return {'conditions': list(conditions), 'actions': list(actions), 'flags': flags,
            'runtime_offset': 0, 'offset': 0, 'size': 40}


def frame(groups):
    return {'index': 9, 'name': 'synthetic', 'events': {'groups': groups}}


def rows_by_index(result):
    return {row['index']: row for row in result['groups']}


class DetectionChannelTests(unittest.TestCase):
    def test_direct_write_window(self):
        sites = event_sites(direct_write(1450), 'action', {})
        self.assertEqual([(s['channel'], s['decoded'], s['index_mode']) for s in sites],
                         [('global_write', 1450, 'direct')])
        self.assertEqual(event_sites(direct_write(1399), 'action', {}), [])
        self.assertEqual(event_sites(direct_write(1550), 'action', {}), [])

    def test_code52_single_integer_is_one_based_for_odd_and_even_opcodes(self):
        # Shared resolver VA 0x442150 decrements code-52 values for opcodes 3/5
        # exactly like the inline even-opcode handlers 0x442260 / 0x4424e0.
        for opcode in (3, 5, 28, 32):
            sites = event_sites(expr_write(1500, opcode=opcode), 'action', {})
            self.assertEqual([(s['channel'], s['decoded']) for s in sites],
                             [('global_write', 1499)], opcode)
        row = decode_code52(param(52, tokens=[int_tok(1400)]), {})
        self.assertEqual(row['source_index_number'], 1400)
        self.assertEqual(row['decoded'], 1399)
        self.assertEqual(event_sites(expr_write(1399), 'action', {}), [])

    def test_dynamic_loop_expression_decodes_to_range(self):
        sites = event_sites(dynamic_write(1400), 'action', {}, {LOOP_POSSESSION: 50})
        self.assertEqual([s['channel'] for s in sites], ['dynamic_index'])
        self.assertEqual(sites[0]['decoded_range'], [1399, 1448])
        self.assertEqual(sites[0]['bank_base_literal'], 1400)
        self.assertIsNone(sites[0]['decoded'])
        snapshot = event_sites(dynamic_write(1500), 'action', {}, {LOOP_POSSESSION: 50})
        self.assertEqual(snapshot[0]['decoded_range'], [1499, 1548])

    def test_global_compare_conditions(self):
        direct = ev(opcode=-8, parameters=[param(49, index=1463)])
        self.assertEqual([(s['channel'], s['decoded']) for s in event_sites(direct, 'condition', {})],
                         [('global_compare', 1463)])
        expression = ev(opcode=-8, parameters=[param(52, tokens=[int_tok(1463)])])
        self.assertEqual([(s['channel'], s['decoded']) for s in
                          event_sites(expression, 'condition', {})],
                         [('global_compare', 1462)])
        short28 = ev(opcode=-28, parameters=[param(49, index=1400)])
        self.assertEqual(event_sites(short28, 'condition', {})[0]['decoded'], 1400)
        below = ev(opcode=-8, parameters=[param(52, tokens=[int_tok(1399)])])
        self.assertEqual(event_sites(below, 'condition', {}), [])

    def test_expression_token_channel(self):
        event = ev(opcode=35, oi=ITEM_VAR_OI,
                   parameters=[param(22, tokens=[global_tok(1500)])])
        sites = event_sites(event, 'action', {})
        self.assertEqual([(s['channel'], s['decoded'], s['index_mode']) for s in sites],
                         [('expression_token', 1500, 'token_read')])
        outside = ev(opcode=35, oi=ITEM_VAR_OI, parameters=[param(22, tokens=[global_tok(1399)])])
        self.assertEqual(event_sites(outside, 'action', {}), [])

    def test_drop_key_reference_is_dynamic_index(self):
        event = ev(opcode=3, parameters=[param(52, tokens=[av_tok(DROP_ITEM_OI, 0)])])
        sites = event_sites(event, 'action', {})
        self.assertEqual([s['channel'] for s in sites], ['dynamic_index'])
        self.assertIn('ドロップアイテム.AV0', sites[0]['index_source'])


class LoopAndClassificationTests(unittest.TestCase):
    def test_extract_loops(self):
        loops = extract_loops([group(actions=[start_loop(LOOP_POSSESSION)]),
                               group(conditions=[on_loop(LOOP_POSSESSION)])])
        row = loops[LOOP_POSSESSION]
        self.assertEqual(row['iterations'], [50])
        self.assertEqual(row['start_groups'], [0])
        self.assertEqual(row['handler_groups'], [1])

    def test_no_good_group_is_debug(self):
        result = scan_resource(frame([group(actions=[direct_write(1450)], flags=NO_GOOD)]), {})
        row = result['groups'][0]
        self.assertEqual(row['classification'], 'debug')
        self.assertTrue(row['no_good'])

    def test_activation_classification_and_value_source(self):
        activation = group(conditions=[always()],
                           actions=[ev(opcode=3, parameters=[param(52, tokens=[int_tok(1500)]),
                                                             param(22, tokens=[av_tok(ITEM_VAR_OI, 1)])])])
        result = scan_resource(frame([activation]), {})
        row = result['groups'][0]
        self.assertEqual(row['classification'], 'activation')
        detail = row['activation_details'][0]
        self.assertEqual((detail['raw_target'], detail['decoded_target']), (1500, 1499))
        self.assertEqual(detail['value_source']['oi'], ITEM_VAR_OI)
        self.assertEqual(detail['value_source']['alterable_index'], 1)

    def test_loop_association_includes_load_handler_without_sites(self):
        groups = [group(actions=[start_loop(LOOP_START)]),
                  group(conditions=[on_loop(LOOP_START)],
                        actions=[ev(type=2, opcode=31, oi=ITEM_VAR_OI,
                                    parameters=[param(50, index=50), param(22, tokens=[int_tok(1)])])])]
        rows = rows_by_index(scan_resource(frame(groups), {}))
        self.assertIn(1, rows)
        self.assertEqual(rows[1]['channels'], ['loop_association'])
        self.assertEqual(rows[1]['classification'], 'load')

    def test_possession_handler_classification(self):
        groups = [group(actions=[start_loop(LOOP_POSSESSION)]),
                  group(conditions=[on_loop(LOOP_POSSESSION)], actions=[dynamic_write(1400)]),
                  group(conditions=[on_loop(LOOP_POSSESSION)], actions=[dynamic_write(1500)]),
                  group(conditions=[on_loop(LOOP_POSSESSION)],
                        actions=[ev(type=-5, opcode=0, oi=DROP_ITEM_OI), dynamic_write(1400)])]
        rows = rows_by_index(scan_resource(frame(groups), {}))
        self.assertEqual(rows[1]['classification'], 'quantity_bank')
        self.assertEqual(rows[2]['classification'], 'snapshot')
        self.assertEqual(rows[3]['classification'], 'spill')

    def test_main_refuses_overwrite_without_force(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'proof.json'
            output.write_text('sentinel', encoding='utf-8')
            argv = ['inventory_loop_profile.py', '--output', str(output), '--dat', str(DAT)]
            with mock.patch.object(sys, 'argv', argv):
                with self.assertRaises(SystemExit):
                    main()
            self.assertEqual(output.read_text(encoding='utf-8'), 'sentinel')


class StaticSourceGuardTests(unittest.TestCase):
    def test_role_persistence_window_aligned_to_runtime_banks(self):
        # The original possession loop runs at G1399..1448 / G1499..1548, so the
        # co-op observe/restore window is base 1399 (150 cells 1399..1548) and
        # item_state adds no separate restore over the snapshot cells.
        source = (ROOT / 'coop' / 'role_persistence.py').read_text(encoding='utf-8')
        self.assertIn("{str(1399 + index): value for index, value in enumerate(character['inventory'])}",
                      source)
        self.assertNotIn("add('item_state', 'global', value", source)
        self.assertIn("len(character['inventory']) != 150", source)
        self.assertIn("len(character['item_state']) != 50", source)
        bundle = (ROOT / 'coop' / 'profile_bundle.py').read_text(encoding='utf-8')
        self.assertIn('1399 <= int(key) <= 1548', bundle)
        trial = (ROOT / 'tools' / 'native_role_trial.js').read_text(encoding='utf-8')
        # The third argument zero-pads only the unallocated tail on a fresh
        # character. Keep the two complete wire windows and fallback readers.
        self.assertIn('const inv=g.range?g.range(1399,150,true):Array.from({length:150},(_,i)=>g(1399+i));',trial)
        self.assertIn('const ist=g.range?g.range(1499,50,true):Array.from({length:50},(_,i)=>g(1499+i));',trial)
        self.assertTrue('inventory:inv,item_state:ist' in trial, 'both banks must reach the character snapshot')
        grant = (ROOT / 'tools' / 'shared_grant_profile.py').read_text(encoding='utf-8')
        self.assertIn('range(1399, 1549)', grant)
        banks = set(range(1399, 1449)) | set(range(1449, 1499)) | set(range(1499, 1549))
        self.assertEqual(set(range(1399, 1549)), banks)

    def test_build_deliverables_still_hardcodes_prose(self):
        source = (ROOT / '_dev' / 'qoder' / 'm8-save' / 'build_deliverables.py').read_text(
            encoding='utf-8')
        self.assertIn("'inventory_1400_1500': {", source)
        self.assertIn("'index_base_convention':", source)
        self.assertIn('unresolved off-by-one', source)

    def test_profiler_is_detection_only(self):
        source = (ROOT / 'tools' / 'inventory_loop_profile.py').read_text(encoding='utf-8')
        for marker in ('frida', 'subprocess', 'run_original_role_trial', 'writeByteArray',
                       'build_coverage'):
            self.assertNotIn(marker, source)


@unittest.skipUnless(DAT.exists(), 'immutable local DAT absent')
class RealDatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scan = build_scan(DAT)
        cls.r9 = next(r for r in cls.scan['resources'] if r['resource'] == 9)
        cls.rows = rows_by_index(cls.r9)

    def test_resource_9_loop_anchors(self):
        loops = self.r9['loops']
        possession = loops[LOOP_POSSESSION]
        self.assertEqual(possession['iterations'], [50])
        self.assertEqual(possession['handler_groups'], [77, 78, 79])
        self.assertEqual(possession['start_groups'],
                         [19, 69, 237, 741, 1291, 1292, 1293, 6357, 25994])
        self.assertEqual(loops[LOOP_REPLENISH]['handler_groups'], [73])
        self.assertEqual(loops[LOOP_REPLENISH]['start_groups'], [741, 25994])
        self.assertEqual(loops[LOOP_REPLENISH]['iterations'], [50])
        self.assertEqual(loops[LOOP_START]['handler_groups'], [70])
        self.assertEqual(loops[LOOP_MAX]['handler_groups'], [71, 72])
        self.assertEqual(loops[LOOP_MAX]['start_groups'], [67])

    def test_resource_9_classifications_and_decoded_ranges(self):
        self.assertEqual(self.rows[77]['classification'], 'quantity_bank')
        self.assertEqual(self.rows[77]['global_sites'][0]['decoded_range'], [1399, 1448])
        self.assertEqual(self.rows[78]['classification'], 'snapshot')
        self.assertEqual(self.rows[78]['global_sites'][0]['decoded_range'], [1499, 1548])
        self.assertEqual(self.rows[79]['classification'], 'spill')
        self.assertEqual(self.rows[70]['classification'], 'load')
        self.assertEqual(self.rows[73]['classification'], 'replenish')
        self.assertEqual(self.rows[25994]['classification'], 'debug')
        self.assertTrue(self.rows[25994]['no_good'])
        for number, target in ((6415, 1399), (13020, 1499), (13021, 1399)):
            row = self.rows[number]
            self.assertEqual(row['classification'], 'activation', number)
            self.assertEqual(row['activation_details'][0]['decoded_target'], target)
        self.assertEqual(self.rows[6415]['activation_details'][0]['value_source']['oi'],
                         ITEM_VAR_OI)

    def test_every_gameplay_resource_has_full_inventory_machinery(self):
        for row in self.scan['resources']:
            if row['resource'] not in range(9, 15):
                continue
            loops = row['loops']
            for name in (LOOP_POSSESSION, LOOP_START, LOOP_MAX, LOOP_REPLENISH):
                self.assertEqual(loops[name]['iterations'], [50], (row['resource'], name))
            kinds = {g['classification'] for g in row['groups']}
            self.assertTrue({'quantity_bank', 'snapshot', 'load', 'replenish', 'spill',
                             'activation'} <= kinds, row['resource'])

    def test_artifact_matches_fresh_scan(self):
        self.assertTrue(PROOF.exists(), 'run tools/inventory_loop_profile.py first')
        retained = json.loads(PROOF.read_text(encoding='utf-8'))
        fresh = build_artifact(self.scan, PROSE)
        self.assertEqual(retained['schema'], SCHEMA)
        self.assertEqual(retained['dat_sha256'],
                         '2dff5608144a3cd95f454c865243a55931e8fc3a790792931f5473656858d4f2')
        self.assertEqual(retained['bank_range'], [BANK_LO, BANK_HI])
        self.assertEqual(retained['detection_window']['code52_decoded'], [EXPR_LO, BANK_HI])
        self.assertEqual([r['resource'] for r in retained['resources']],
                         [r['resource'] for r in fresh['resources']])
        for kept, new in zip(retained['resources'], fresh['resources']):
            self.assertEqual([g['index'] for g in kept['groups']],
                             [g['index'] for g in new['groups']], kept['resource'])
        conflicts = [c for c in retained['activation_same_target_writers'] if c['resource'] == 9]
        self.assertEqual(conflicts[0]['groups'], [6415, 13021])
        self.assertEqual(conflicts[0]['decoded_target'], 1399)


if __name__ == '__main__':
    unittest.main()
