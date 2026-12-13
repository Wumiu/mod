import unittest
from pathlib import Path

from tools.death_chain_profile import (SCHEMA, SIGNATURES, build_profile,
                                       detect_resource, _is_action_strip,
                                       _is_down_latch, _is_grace_counter,
                                       _is_retry_reload, _is_statue_save)

ROOT = Path(__file__).resolve().parents[1]
DAT = ROOT / 'Blood root.dat'
RETAINED = ROOT / '_dev' / 'qoder' / 'm7-flow' / 'death-and-flow.json'


def ev(**kw):
    base = {'type': 2, 'opcode': 35, 'oi': 8, 'parameters': [],
            'runtime_offset': 100, 'size': 14, 'flags2': 0}
    base.update(kw)
    return base


def flag_action(oi, flag):
    return ev(opcode=35, oi=oi, parameters=[{'expression': {'tokens': [{'integer': flag}]}}])


def flag_cond(oi, flag, opcode):
    return ev(opcode=opcode, oi=oi, parameters=[{'expression': {'tokens': [{'integer': flag}]}}])


def gwrite(index):
    return ev(type=-1, opcode=3, oi=0, parameters=[{'code': 49, 'index': index}])


def lives_le0():
    return ev(type=-7, opcode=-3, oi=0,
              parameters=[{'expression': {'comparison': 2, 'tokens': [{'integer': 0}]}}])


def loop(name):
    return ev(type=-1, opcode=14, oi=0,
              parameters=[{'expression': {'tokens': [{'string': name}]}}])


def subevent():
    return ev(type=-1, opcode=43, oi=0)


def goto():
    return ev(type=-3, opcode=2, oi=0)


def set_reads(oi, opcode, index):
    return ev(opcode=opcode, oi=oi,
              parameters=[{'expression': {'tokens': [{'global_index': index}]}}])


def string_cond(string):
    return ev(opcode=-41, oi=93, parameters=[{'expression': {'tokens': [{'string': string}]}}])


def group(conditions=(), actions=(), flags=0, offset=90):
    return {'conditions': list(conditions), 'actions': list(actions), 'flags': flags,
            'runtime_offset': offset, 'size': 40}


def frame(groups):
    return {'events': {'groups': groups}}


class SignatureTests(unittest.TestCase):
    def test_down_latch_requires_all_three_writes(self):
        full = group(actions=[flag_action(8, 2), flag_action(727, 21), gwrite(15)])
        self.assertTrue(_is_down_latch(full))
        self.assertFalse(_is_down_latch(group(actions=[flag_action(8, 2), flag_action(727, 21)])))
        self.assertFalse(_is_down_latch(group(actions=[flag_action(8, 2), gwrite(15)])))
        self.assertFalse(_is_down_latch(group(actions=[flag_action(8, 3), flag_action(727, 21), gwrite(15)])))

    def test_action_strip(self):
        self.assertTrue(_is_action_strip(group(conditions=[lives_le0()], actions=[loop('行動全解除')])))
        self.assertFalse(_is_action_strip(group(actions=[loop('行動全解除')])))
        self.assertFalse(_is_action_strip(group(conditions=[lives_le0()], actions=[loop('other')])))

    def test_grace_counter(self):
        good = group(conditions=[lives_le0(), flag_cond(8, 2, -24)], actions=[subevent()])
        self.assertTrue(_is_grace_counter(good))
        # flag2 SET (not reset) is the down latch, not the grace counter
        self.assertFalse(_is_grace_counter(group(conditions=[lives_le0(), flag_cond(8, 2, -25)],
                                                 actions=[subevent()])))
        self.assertFalse(_is_grace_counter(group(conditions=[lives_le0(), flag_cond(8, 2, -24)],
                                                 actions=[loop('行動全解除')])))

    def test_retry_reload(self):
        good = group(conditions=[flag_cond(893, 13, -25)],
                     actions=[goto(), set_reads(122, 2, 93), set_reads(122, 3, 94), loop('引き継ぎフラグ')])
        self.assertTrue(_is_retry_reload(good))
        # missing the flag13 arm gate -> a level-start positioning group, not the death retry
        self.assertFalse(_is_retry_reload(group(actions=[goto(), set_reads(122, 2, 93),
                                                         set_reads(122, 3, 94), loop('引き継ぎフラグ')])))
        self.assertFalse(_is_retry_reload(group(conditions=[flag_cond(893, 13, -25)],
                                                actions=[goto(), loop('引き継ぎフラグ')])))

    def test_statue_save_marker(self):
        self.assertTrue(_is_statue_save(group(conditions=[string_cond('セーブカウント')])))
        self.assertFalse(_is_statue_save(group(conditions=[string_cond('other')])))
        self.assertFalse(_is_statue_save(group(conditions=[flag_cond(893, 23, -25)])))


class DetectResourceTests(unittest.TestCase):
    def test_unique_signatures_carry_specs(self):
        groups = [group(actions=[flag_action(8, 2), flag_action(727, 21), gwrite(15)]),
                  group(conditions=[lives_le0()], actions=[loop('行動全解除')], offset=200),
                  group(conditions=[lives_le0(), flag_cond(8, 2, -24)], actions=[subevent()], offset=300),
                  group(conditions=[flag_cond(893, 13, -25)],
                        actions=[goto(), set_reads(122, 2, 93), set_reads(122, 3, 94), loop('引き継ぎフラグ')],
                        offset=400)]
        result = detect_resource(frame(groups))
        for index, name in enumerate(SIGNATURES):
            self.assertEqual(result[name]['groups'], [index])
            self.assertTrue(result[name]['unique'])
            self.assertTrue(result[name]['present'])
            self.assertEqual(result[name]['spec']['source_group'], index)
            self.assertIn('offset', result[name]['spec'])

    def test_checkpoint_classification(self):
        groups = [group(actions=[gwrite(93), gwrite(94), gwrite(95)],
                        conditions=[string_cond('セーブカウント')]),
                  group(actions=[gwrite(93), gwrite(94), gwrite(95)],
                        conditions=[ev(type=-1, opcode=-2, oi=0)], offset=200),
                  group(actions=[gwrite(93), gwrite(94), gwrite(95)], flags=0x8000, offset=300)]
        ckpt = detect_resource(frame(groups))['checkpoint_writer']
        kinds = {c['source_group']: c['kind'] for c in ckpt['candidates']}
        self.assertEqual(kinds, {0: 'live', 1: 'never_twin', 2: 'no_good'})
        self.assertEqual(ckpt['statue_save_groups'], [0])
        self.assertTrue(ckpt['unique_statue'])
        self.assertEqual(ckpt['live_groups'], [0])

    def test_absent_signatures_report_not_present(self):
        result = detect_resource(frame([group(actions=[gwrite(1)])]))
        for name in SIGNATURES:
            self.assertFalse(result[name]['present'])
            self.assertFalse(result[name]['unique'])
            self.assertEqual(result[name]['groups'], [])
        self.assertFalse(result['checkpoint_writer']['present'])


@unittest.skipUnless(DAT.exists(), 'immutable local DAT absent')
class RealDatTests(unittest.TestCase):
    def test_resource_9_matches_hand_audited_anchors(self):
        profile = build_profile(DAT, resources=[9])
        row = profile['resources'][0]
        self.assertEqual(row['down_latch']['groups'], [9581])
        self.assertEqual(row['action_strip']['groups'], [9580])
        self.assertEqual(row['grace_counter']['groups'], [9575])
        self.assertEqual(row['retry_reload']['groups'], [729])
        self.assertEqual(row['checkpoint_writer']['statue_save_groups'], [741])

    def test_every_gameplay_resource_has_unique_chain(self):
        profile = build_profile(DAT)
        self.assertEqual(profile['schema'], SCHEMA)
        self.assertEqual(profile['activation'], 'offline_detection_only_never_mutates')
        self.assertEqual([r['resource'] for r in profile['resources']], list(range(9, 15)))
        for row in profile['resources']:
            for name in SIGNATURES:
                self.assertTrue(row[name]['present'], (row['resource'], name))
                self.assertTrue(row[name]['unique'], (row['resource'], name))
            self.assertTrue(row['checkpoint_writer']['unique_statue'], row['resource'])

    def test_agrees_with_retained_resource_9_closure(self):
        import json
        retained = json.loads(RETAINED.read_text(encoding='utf-8'))
        death_steps = {step['group'] for step in retained['death_closure']['steps']}
        retry_ticks = {tick['group'] for tick in retained['retry_reload']['ticks']}
        profile = build_profile(DAT, resources=[9])['resources'][0]
        self.assertIn(profile['down_latch']['groups'][0], death_steps)
        self.assertIn(profile['action_strip']['groups'][0], death_steps)
        self.assertIn(profile['grace_counter']['groups'][0], death_steps)
        self.assertIn(profile['retry_reload']['groups'][0], retry_ticks)
        self.assertIn(str(profile['checkpoint_writer']['statue_save_groups'][0]),
                      retained['checkpoint_writers']['groups'])

    def test_module_is_detection_only(self):
        source = (ROOT / 'tools' / 'death_chain_profile.py').read_text(encoding='utf-8')
        self.assertNotIn('run_original_role_trial', source)
        self.assertNotIn('native_role_trial', source)
        self.assertNotIn('writeByteArray', source)


if __name__ == '__main__':
    unittest.main()