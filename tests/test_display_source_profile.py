import json
import unittest
from pathlib import Path

from tools.display_source_profile import (SCHEMA, KNOWN_EFFECT_OIS, CUE_BUS_OI,
                                          FONT_QUALIFIER, build_profile, detect_resource,
                                          _ink_words, _effect_name, _effect_param_name,
                                          _is_qualifier, _qualifier_no, _target,
                                          _combat_driver, _loop_name)

ROOT = Path(__file__).resolve().parents[1]
DAT = ROOT / 'Blood root.dat'
ARTIFACT = ROOT / '_dev' / 'qoder' / 'm9-display' / 'display-source-catalog.json'


def ev(type=2, opcode=35, oi=8, parameters=(), flags2=0, offset=100):
    return {'type': type, 'opcode': opcode, 'oi': oi, 'parameters': list(parameters),
            'flags2': flags2, 'runtime_offset': offset, 'size': 14}


def int_token(value):
    return {'type': -1, 'opcode': 0, 'integer': value}


def str_token(value):
    return {'type': -1, 'opcode': 3, 'string': value}


def expr_param(code, tokens, comparison=0):
    return {'code': code, 'expression': {'comparison': comparison, 'tokens': tokens}}


def group(conditions=(), actions=(), flags=0, offset=90):
    return {'conditions': list(conditions), 'actions': list(actions), 'flags': flags,
            'runtime_offset': offset, 'size': 40}


def frame(groups, index=9, qualifiers=(), instances=(), objects=None):
    return {'index': index, 'name': 'synthetic', 'instances': list(instances),
            'events': {'groups': groups, 'qualifiers': [list(q) for q in qualifiers]}}


OBJECTS = {2603: {'name': 'Text2603', 'type': 3}, 937: {'name': 'pシス魔', 'type': 2},
           42: {'name': 'サウンド変数se', 'type': 2}, 530: {'name': 'Font Embed Object', 'type': 38}}


class DecodeTests(unittest.TestCase):
    def test_ink_words_set_and_clear(self):
        set_param = {'code': 47, 'raw_hex': '02003200000000000000'}
        clear_param = {'code': 47, 'raw_hex': '00003200000000000000'}
        self.assertEqual(_ink_words(set_param)['W0_effect'], 2)
        self.assertEqual(_ink_words(set_param)['W1_param'], 50)
        self.assertEqual(_ink_words(clear_param)['W0_effect'], 0)
        self.assertEqual(_ink_words(clear_param)['W1_param'], 50)
        self.assertIsNone(_ink_words({'code': 49, 'raw_hex': '02003200'}))

    def test_qualifier_recognition(self):
        self.assertTrue(_is_qualifier(32771))
        self.assertEqual(_qualifier_no(32771), 3)
        self.assertEqual(_qualifier_no(32790), FONT_QUALIFIER)
        self.assertFalse(_is_qualifier(2603))
        self.assertIsNone(_qualifier_no(2603))
        t = _target(32790, OBJECTS)
        self.assertEqual(t['label'], 'qualifier22')
        self.assertIsNone(t['type'])
        self.assertEqual(_target(2603, OBJECTS)['type'], 3)

    def test_shader_name_decode_and_none(self):
        dual = {'code': 64, 'raw_hex': '4400750061006c0047006c006f0077002e00660078000000'}
        self.assertEqual(_effect_name(dual), 'DualGlow.fx')
        self.assertEqual(_effect_name({'code': 64, 'raw_hex': '0000'}), '<none>')
        self.assertIsNone(_effect_name({'code': 45, 'raw_hex': '0000'}))

    def test_shader_param_name_from_code45_string(self):
        p = expr_param(45, [str_token('oradius')])
        self.assertEqual(_effect_param_name(p), 'oradius')
        self.assertIsNone(_effect_param_name({'code': 64, 'raw_hex': '0000'}))

    def test_loop_name(self):
        e = ev(type=-1, opcode=14, oi=0, parameters=[expr_param(2, [str_token('sound')])])
        self.assertEqual(_loop_name(e), 'sound')


class DetectResourceTests(unittest.TestCase):
    def test_semi_transparency_counts_all_object_types(self):
        groups = [group(actions=[ev(opcode=39, oi=937, parameters=[expr_param(0, [int_token(50)])]),
                                 ev(opcode=39, oi=937, parameters=[expr_param(0, [int_token(20)])]),
                                 ev(type=3, opcode=39, oi=2603, parameters=[expr_param(0, [int_token(0)])]),
                                 ev(type=7, opcode=39, oi=145, parameters=[expr_param(0, [int_token(10)])])])]
        row = detect_resource(frame(groups), OBJECTS)
        semi = row['semi_transparency']
        self.assertEqual(semi['count'], 4)
        self.assertEqual(semi['by_type'], {'2:39': 2, '3:39': 1, '7:39': 1})
        self.assertEqual(semi['per_oi_top10'][0], {'oi': 937, 'label': 'pシス魔', 'count': 2})
        self.assertEqual(semi['known_effect_oi_hits'], {'937': 2})

    def test_font_classification_qualifier_vs_direct(self):
        groups = [group(actions=[ev(type=3, opcode=50, oi=32790,
                                    parameters=[expr_param(2, [str_token('文字化け回避日本語')])])]),
                  group(actions=[ev(type=3, opcode=50, oi=2603,
                                    parameters=[expr_param(2, [str_token('Arial')])])])]
        row = detect_resource(frame(groups, qualifiers=[(22, 3)]), OBJECTS)
        font = row['dynamic_font']
        self.assertEqual(len(font['qualifier_sites']), 1)
        self.assertEqual(font['qualifier_sites'][0]['class'], 'qualifier22_language_switch')
        self.assertEqual(font['qualifier_sites'][0]['qualifier_type'], 3)
        self.assertEqual(len(font['direct_sites']), 1)
        self.assertEqual(font['direct_sites'][0]['class'], 'direct_oi')
        self.assertEqual(font['direct_sites'][0]['oi'], 2603)
        self.assertEqual(font['opcode_census'], {'3:50': 2})

    def test_sound_opcode_census(self):
        groups = [group(actions=[ev(type=-2, opcode=11, oi=0), ev(type=-2, opcode=11, oi=0),
                                 ev(type=-2, opcode=6, oi=0)]),
                  group(conditions=[ev(type=-2, opcode=-8, oi=0)])]
        row = detect_resource(frame(groups), OBJECTS)
        self.assertEqual(row['sound']['opcode_census'], {11: 2, 6: 1, -8: 1})

    def test_oi42_writer_and_reader_detection(self):
        groups = [group(actions=[ev(opcode=35, oi=CUE_BUS_OI, parameters=[expr_param(0, [int_token(6)])])]),
                  group(conditions=[ev(opcode=-27, oi=CUE_BUS_OI, parameters=[expr_param(0, [int_token(1)])])])]
        row = detect_resource(frame(groups), OBJECTS)
        oi42 = row['sound']['oi42']
        self.assertEqual(oi42['write_events'], 1)
        self.assertEqual(oi42['writer_groups'], 1)
        self.assertEqual(oi42['reader_groups_conditions'], 1)

    def test_sync_tag_rule_combat_driver(self):
        combat = group(conditions=[ev(opcode=-25, oi=8, parameters=[expr_param(0, [int_token(21)])])],
                       actions=[ev(opcode=35, oi=CUE_BUS_OI, parameters=[expr_param(0, [int_token(6)])])])
        plain = group(actions=[ev(opcode=35, oi=CUE_BUS_OI, parameters=[expr_param(0, [int_token(6)])])])
        self.assertTrue(_combat_driver(combat))
        self.assertFalse(_combat_driver(plain))
        row = detect_resource(frame([combat, plain]), OBJECTS)
        tags = {s['source_group']: s['sync_tag'] for s in row['sound']['oi42']['cue_samples']}
        self.assertEqual(tags[0], 'sync_needed')
        self.assertEqual(tags[1], 'unresolved')

    def test_fast_loop_sound_related(self):
        groups = [group(actions=[ev(type=-1, opcode=14, oi=0,
                                    parameters=[expr_param(2, [str_token('sound')]),
                                                expr_param(0, [int_token(1)])])]),
                  group(conditions=[ev(type=-1, opcode=-16, oi=0,
                                       parameters=[expr_param(2, [str_token('sound')])])])]
        row = detect_resource(frame(groups), OBJECTS)
        loops = row['sound']['fast_loops']
        self.assertEqual(loops['sound_starts'][0]['name'], 'sound')
        self.assertEqual(loops['sound_handlers'][0]['name'], 'sound')

    def test_ink_site_full_evidence(self):
        groups = [group(conditions=[ev(opcode=-25, oi=32771, parameters=[expr_param(0, [int_token(3)])])],
                        actions=[ev(opcode=38, oi=32771,
                                    parameters=[{'code': 47, 'raw_hex': '02003200000000000000'}])])]
        row = detect_resource(frame(groups), OBJECTS)
        site = row['ink_effect_sites'][0]
        self.assertEqual(site['qualifier_no'], 3)
        self.assertEqual(site['ink_words'][0]['W0_effect'], 2)
        self.assertEqual(site['sync_tag'], 'local_display')
        self.assertIn('conditions', site['gates'])
        self.assertEqual(site['source_group'], 0)
        self.assertEqual(site['side'], 'actions')


class StaticSourceGuardTests(unittest.TestCase):
    def test_replica_core_rejects_shader_pointer(self):
        src = (ROOT / 'tools' / 'replica_core.js').read_text(encoding='utf-8')
        self.assertIn('(p.effect&0xfff)===13', src)
        self.assertIn('shader pointer is not portable', src)

    def test_native_sprite_presentation_refuses_shader_overwrite(self):
        src = (ROOT / 'tools' / 'native_sprite_presentation.js').read_text(encoding='utf-8')
        self.assertIn('Preserve a valid, independently constructed local shader', src)
        self.assertIn('if(shader||localShader){', src)
        self.assertIn('shaderMismatch.add(record.oi)', src)

    def test_profiler_is_detection_only(self):
        src = (ROOT / 'tools' / 'display_source_profile.py').read_text(encoding='utf-8')
        for forbidden in ('writeByteArray', 'native_role_trial', 'run_original_role_trial',
                          'coop_launcher', 'NativeFunction'):
            self.assertNotIn(forbidden, src)


@unittest.skipUnless(DAT.exists(), 'immutable local DAT absent')
class RealDatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = build_profile(DAT)

    def test_schema_and_pin(self):
        self.assertEqual(self.profile['schema'], SCHEMA)
        self.assertEqual(self.profile['dat_sha256'],
                         '2dff5608144a3cd95f454c865243a55931e8fc3a790792931f5473656858d4f2')
        self.assertTrue(self.profile['readonly'])
        self.assertEqual([r['resource'] for r in self.profile['resources']], list(range(9, 15)))

    def test_resource_9_ink_anchors(self):
        r9 = self.profile['resources'][0]
        sites = r9['ink_effect_sites']
        self.assertEqual(len(sites), 4)
        self.assertEqual([s['source_group'] for s in sites], [8850, 8851, 8853, 8854])
        self.assertEqual([s['qualifier_no'] for s in sites], [3, 3, 4, 4])
        self.assertEqual([s['ink_words'][0]['W0_effect'] for s in sites], [2, 0, 2, 0])
        self.assertTrue(all(s['ink_words'][0]['W1_param'] == 50 for s in sites))

    def test_font_direct_sites_only_r11_r14(self):
        direct = [(r['resource'], s['source_group'], s['oi'])
                  for r in self.profile['resources'] for s in r['dynamic_font']['direct_sites']]
        self.assertEqual(direct, [(11, 30599, 2603), (14, 28963, 2603)])
        qual = [s for r in self.profile['resources'] for s in r['dynamic_font']['qualifier_sites']]
        self.assertEqual(len(qual), 18)
        self.assertTrue(all(s['qualifier_no'] == FONT_QUALIFIER for s in qual))
        r9qual = [s['source_group'] for s in self.profile['resources'][0]['dynamic_font']['qualifier_sites']]
        self.assertEqual(r9qual, [16328, 16329, 16330])

    def test_semi_transparency_per_resource_counts(self):
        counts = [r['semi_transparency']['count'] for r in self.profile['resources']]
        self.assertEqual(counts, [395, 371, 477, 402, 440, 489])
        self.assertEqual(sum(counts), 2574)
        top = self.profile['resources'][0]['semi_transparency']['per_oi_top10']
        self.assertEqual((top[0]['oi'], top[0]['count']), (937, 42))
        self.assertEqual((top[1]['oi'], top[1]['count']), (145, 20))

    def test_shader_cross_reference_binds_names_and_params(self):
        g = self.profile['global']['shader_cross_reference']
        self.assertEqual(len(g['dat_bound_names']), 10)
        self.assertIn('<none>', g['dat_bound_names'])
        self.assertEqual(g['names_not_in_retained'], [])
        self.assertEqual(g['dat_distinct_param_names'], 22)
        fx = [n for n in g['dat_bound_names'] if n.endswith('.fx')]
        self.assertEqual(len(fx), 7)

    def test_sound_and_cue_bus_anchors(self):
        r9 = self.profile['resources'][0]
        self.assertEqual(r9['sound']['opcode_census'][11], 90)
        oi42 = r9['sound']['oi42']
        self.assertGreater(oi42['writer_groups'], 700)
        self.assertGreater(oi42['reader_groups_conditions'], 60)
        starts = {l['source_group'] for l in r9['sound']['fast_loops']['sound_starts']}
        handlers = {l['source_group'] for l in r9['sound']['fast_loops']['sound_handlers']}
        self.assertTrue({26181, 26184} <= starts)
        self.assertTrue({26185, 26186} <= handlers)

    def test_font_embed_object_enumerated(self):
        embed = self.profile['global']['font_embed_objects']
        self.assertEqual([(e['oi'], e['type']) for e in embed], [(530, 38)])

    @unittest.skipUnless(ARTIFACT.exists(), 'generated artifact absent')
    def test_artifact_agrees_with_fresh_scan(self):
        artifact = json.loads(ARTIFACT.read_text(encoding='utf-8'))
        # JSON object keys are strings; round-trip the fresh scan so the comparison
        # is artifact == serialized(fresh build), exactly what main() writes.
        fresh = json.loads(json.dumps(self.profile))
        self.assertEqual(artifact['schema'], SCHEMA)
        self.assertEqual(artifact['dat_sha256'], fresh['dat_sha256'])
        for saved, new in zip(artifact['resources'], fresh['resources']):
            self.assertEqual(saved['resource'], new['resource'])
            self.assertEqual(len(saved['ink_effect_sites']), len(new['ink_effect_sites']))
            self.assertEqual(saved['semi_transparency']['count'], new['semi_transparency']['count'])
            self.assertEqual(len(saved['dynamic_font']['sites']), len(new['dynamic_font']['sites']))
            self.assertEqual(saved['sound']['opcode_census'], new['sound']['opcode_census'])
        self.assertEqual(artifact['global']['shader_cross_reference']['dat_distinct_param_names'],
                         fresh['global']['shader_cross_reference']['dat_distinct_param_names'])


if __name__ == '__main__':
    unittest.main()