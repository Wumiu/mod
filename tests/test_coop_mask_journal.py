import json
import os
import tempfile
import unittest
from pathlib import Path

from coop.mask_journal import (IDENTITY_FIELDS, JournalFault, MaskJournal, restore_ops,
                               restore_probe_source, validate_identity, validate_snapshot)

ROOT = Path(__file__).resolve().parents[1]

PROGRAM = 0x10000000


def identity(**overrides):
    base = {'role': 'client', 'pid': 4321, 'process_started_100ns': 132500000000000000,
            'dat_sha256': 'a' * 64, 'program': PROGRAM, 'frame_resource': 10}
    base.update(overrides)
    return base


def snapshot():
    return {'masks': [{'offset': 0x100, 'value': 0x0000, 'source': 3},
                      {'offset': 0x200, 'value': 0x4000, 'source': 'world_unique:7'}],
            'conditions': [{'offset': 0x100, 'raw': [16, 0, 255, 255, 214, 255, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]}]}


class ValidateTests(unittest.TestCase):
    def test_identity_requires_exact_fields_and_types(self):
        self.assertEqual(validate_identity(identity())['pid'], 4321)
        for bad in ({**identity(), 'extra': 1}, {k: v for k, v in identity().items() if k != 'pid'},
                    identity(pid='4321'), identity(pid=0), identity(program=-1),
                    identity(frame_resource=8), identity(frame_resource=15),
                    identity(role='p2'), identity(dat_sha256='A' * 64), identity(dat_sha256='short')):
            with self.assertRaises(JournalFault):
                validate_identity(bad)

    def test_snapshot_derives_addresses_from_the_program_base(self):
        checked = validate_snapshot(snapshot(), PROGRAM)
        self.assertEqual(checked['masks'][0]['address'], PROGRAM + 0x100 + 4)
        self.assertEqual(checked['masks'][1]['address'], PROGRAM + 0x200 + 4)
        self.assertEqual(checked['conditions'][0]['address'], PROGRAM + 0x100)

    def test_bad_snapshot_rows_are_rejected(self):
        bad_rows = [
            {'masks': [{'offset': -1, 'value': 0, 'source': None}], 'conditions': []},
            {'masks': [{'offset': 0, 'value': 0x10000, 'source': None}], 'conditions': []},
            {'masks': [{'offset': 0, 'value': 0, 'source': None}, {'offset': 0, 'value': 0, 'source': None}], 'conditions': []},
            {'masks': [], 'conditions': [{'offset': 0, 'raw': [0] * 15}]},
            {'masks': [], 'conditions': [{'offset': 0, 'raw': [0] * 16 + [0]}]},
            {'masks': [], 'conditions': [{'offset': 0, 'raw': [256] + [0] * 15}]},
            {'masks': [], 'conditions': [] , 'extra': 1},
        ]
        for bad in bad_rows:
            with self.assertRaises(JournalFault):
                validate_snapshot(bad, PROGRAM)

    def test_restore_ops_preserve_the_original_mask_bit(self):
        ops = restore_ops(validate_snapshot(snapshot(), PROGRAM))
        self.assertEqual(ops[0]['kind'], 'condition')
        mask_ops = [op for op in ops if op['kind'] == 'mask']
        self.assertEqual(mask_ops[0]['value'], 0x0000)
        self.assertEqual(mask_ops[1]['value'], 0x4000)
        # The formula must keep an originally-set bit set, never blind-clear it.
        for op in mask_ops:
            for current in (0x0000, 0x4000, 0x4001, 0x0001):
                restored = (current & ~0x4000) | (op['value'] & 0x4000)
                self.assertEqual(restored & 0x4000, op['value'] & 0x4000)
                self.assertEqual(restored & ~0x4000, current & ~0x4000)


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, 'client-mask-journal.json')
        self.journal = MaskJournal(self.path)

    def tearDown(self):
        self.dir.cleanup()

    def test_no_journal_plans_none(self):
        self.assertEqual(self.journal.plan_recovery(identity())['action'], 'none')

    def test_record_then_restore_when_identity_matches(self):
        counts = self.journal.record(identity(), snapshot())
        self.assertEqual(counts, {'masks': 2, 'conditions': 1})
        plan = self.journal.plan_recovery(identity())
        self.assertEqual(plan['action'], 'restore')
        self.assertEqual(len(plan['ops']), 3)
        self.assertEqual(plan['identity'], identity())

    def test_cleared_journal_plans_none(self):
        self.journal.record(identity(), snapshot())
        self.journal.clear(identity())
        self.assertEqual(self.journal.plan_recovery(identity())['action'], 'none')

    def test_restarted_process_discards_without_restoring(self):
        self.journal.record(identity(), snapshot())
        for changed in (identity(pid=9999), identity(process_started_100ns=1),
                        identity(program=PROGRAM + 0x1000), identity(dat_sha256='b' * 64),
                        identity(frame_resource=11), identity(role='host')):
            plan = self.journal.plan_recovery(changed)
            self.assertEqual(plan['action'], 'discard')
            self.assertEqual(plan['code'], 'identity_mismatch')
            self.assertTrue(plan['differing'])
            self.assertNotIn('ops', plan)

    def test_corrupt_checksum_blocks(self):
        self.journal.record(identity(), snapshot())
        with open(self.path, encoding='utf-8') as stream:
            record = json.load(stream)
        record['payload']['snapshot']['masks'][0]['value'] = 0x4000
        with open(self.path, 'w', encoding='utf-8') as stream:
            json.dump(record, stream)
        plan = self.journal.plan_recovery(identity())
        self.assertEqual(plan['action'], 'blocked')
        self.assertEqual(plan['code'], 'journal_corrupt')

    def test_unreadable_and_bad_schema_block(self):
        for content in ('not json', json.dumps({'schema': 'other'}),
                        json.dumps({'schema': 'bloodroot.mask_journal.v1', 'status': 'weird'})):
            with open(self.path, 'w', encoding='utf-8') as stream:
                stream.write(content)
            self.assertEqual(self.journal.plan_recovery(identity())['action'], 'blocked')

    def test_record_is_atomic_and_cumulative(self):
        self.journal.record(identity(), snapshot())
        bigger = snapshot()
        bigger['masks'].append({'offset': 0x300, 'value': 0, 'source': None})
        self.journal.record(identity(), bigger)
        self.assertFalse(os.path.exists(self.path + '.tmp'))
        plan = self.journal.plan_recovery(identity())
        self.assertEqual(len(plan['snapshot']['masks']), 3)

    def test_probe_source_requires_a_restore_plan_and_uses_the_safe_formula(self):
        for action in ('none', 'discard', 'blocked'):
            with self.assertRaises(ValueError):
                restore_probe_source({'action': action})
        self.journal.record(identity(), snapshot())
        source = restore_probe_source(self.journal.plan_recovery(identity()))
        self.assertIn('(p.readU16()&~0x4000)|(m.value&0x4000)', source)
        self.assertIn('mask_recovery_applied', source)
        self.assertIn('conditions_ok', source)
        self.assertIn('masks_ok', source)


class WiringGuardTests(unittest.TestCase):
    def test_native_publishes_and_clears_the_journal(self):
        source = (ROOT / 'tools' / 'native_role_trial.js').read_text(encoding='utf-8')
        self.assertIn('function publishMaskJournal()', source)
        self.assertIn("kind:'mask_journal'", source)
        self.assertIn("kind:'mask_journal_cleared'", source)
        # The publish must run in the game-thread loop after arming, and the clear
        # must follow the proven mask/condition restore in cleanup.
        self.assertIn('else activate();\n  publishMaskJournal();', source)
        self.assertIn('for(const b of conditionBackups)b.p.writeByteArray(b.raw);\n send({kind:\'mask_journal_cleared\'', source)

    def test_runner_gates_recovery_before_script_load(self):
        source = (ROOT / 'tools' / 'run_original_role_trial.py').read_text(encoding='utf-8')
        self.assertIn('from coop.mask_journal import MaskJournal,JournalFault,restore_probe_source', source)
        self.assertIn('def recover_leaked_masks(role,session,local):', source)
        self.assertIn('recover_leaked_masks(role,sessions[role],local=not(role==\'client\'and remote is not None))', source)
        self.assertIn("if kind=='mask_journal':", source)
        self.assertIn("if kind=='mask_journal_cleared':", source)
        # Recovery must precede the main script compile/load in attach().
        self.assertLess(source.index('recover_leaked_masks(role,sessions[role]'),
                        source.index("with event_log.timed_stage('script_compile_check'"))


if __name__ == '__main__':
    unittest.main()