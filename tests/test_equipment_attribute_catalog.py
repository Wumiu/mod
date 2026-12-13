import hashlib
import json
from pathlib import Path
import unittest

from tools.equipment_attribute_catalog import (ADMISSION, ATTRIBUTE_GROUP_COUNT, BOUNDARY,
                                               COUNTER_OIS, DAT, DOMAIN_SPLIT, FINALIZER_BLOCK,
                                               FINALIZERS_PATCH, ROOT, SCOPE, SCHEMA,
                                               assemble_payload, attribute_rows, catalog_digest,
                                               counter_rows, validate_catalog)
from tools.native_profile import DAT_SHA256

COUNTER_NAMES = {str(oi): 'counter%d' % oi for oi in COUNTER_OIS}


def fake_group(offset, flags=0):
    return {'size': 100, 'runtime_offset': offset, 'flags': flags, 'conditions': [], 'actions': []}


def fake_group_table(count=ATTRIBUTE_GROUP_COUNT):
    return [fake_group(0)] * 8701 + [fake_group(1000 + i * 100) for i in range(count)]


def fake_split(count=ATTRIBUTE_GROUP_COUNT):
    return {'groups': [{'group': 8701 + i, 'runtime_offset': 1000 + i * 100, 'flags': 0,
                        'verdict': 'pure-attribute', 'in_compiled_closure': i == 0}
                       for i in range(count)]}


def fake_admission(split, change_key='required_change'):
    rows = []
    for row in split['groups']:
        entry = {'group': row['group'], 'domain_verdict': row['verdict'],
                 'in_compiled_closure': row['in_compiled_closure'], 'group_flags': row['flags'],
                 'compiler_admits_group_today': True, 'refusal': None, 'phase': 0}
        entry[change_key] = 'none'
        rows.append(entry)
    return {'groups': rows,
            'reinforcement_counters': {
                'writer_groups_total': 57, 'writer_groups_admitted_today': [910, 941],
                'summary': {str(oi): {'writer_actions': 3, 'literal_zero_resets': 1,
                                      'real_value_writes': 2, 'reset_groups': [851],
                                      'value_groups': [881]} for oi in COUNTER_OIS}}}


def fake_block():
    return {'reinforcement_counter_writers': {str(oi): [{}, {}] for oi in COUNTER_OIS},
            'pipeline_objects': dict(COUNTER_NAMES)}


def fake_manifest():
    groups = [{'group': i, 'runtime_offset': i * 100, 'size': 100, 'flags': 0} for i in range(335)]
    digest = hashlib.sha256(json.dumps(groups, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()
    return {'schema': 'bloodroot.weapon_data_scope.v1', 'root_group': 1513, 'group_count': 335,
            'runtime_offsets': [row['runtime_offset'] for row in groups], 'groups': groups,
            'digest': digest,
            'domain': {'members': 335, 'actors': 16, 'depth': 335,
                       'limits': {'members': 512, 'actors': 64, 'depth': 512}},
            'constructors': [{}] * 9, 'anchors': [{}] * 5, 'q3_count': 0}


def fake_payload():
    split = fake_split()
    admission = fake_admission(split)
    groups = fake_group_table()
    attr = attribute_rows(groups, split, admission)
    counters = counter_rows(admission, fake_block())
    return assemble_payload(fake_manifest(), 'e' * 64, attr, counters, admission, [])


class AttributeRowTests(unittest.TestCase):
    def setUp(self):
        self.split = fake_split()
        self.admission = fake_admission(self.split)
        self.groups = fake_group_table()

    def test_rows_bind_offset_flags_and_digest(self):
        rows = attribute_rows(self.groups, self.split, self.admission)
        self.assertEqual(len(rows), ATTRIBUTE_GROUP_COUNT)
        self.assertEqual(rows[0]['group'], 8701)
        self.assertEqual(rows[0]['runtime_offset'], 1000)
        self.assertEqual(len(rows[0]['event_digest']), 64)
        self.assertIs(rows[0]['replay_enabled'], False)
        self.assertTrue(rows[0]['in_compiled_closure'])
        self.assertFalse(rows[1]['in_compiled_closure'])

    def test_offset_drift_is_refused(self):
        self.groups[8704]['runtime_offset'] += 1
        with self.assertRaises(ValueError):
            attribute_rows(self.groups, self.split, self.admission)

    def test_flag_drift_is_refused(self):
        self.groups[8704]['flags'] = 64
        with self.assertRaises(ValueError):
            attribute_rows(self.groups, self.split, self.admission)

    def test_verdict_disagreement_between_sources_is_refused(self):
        self.admission['groups'][2]['domain_verdict'] = 'world'
        with self.assertRaises(ValueError):
            attribute_rows(self.groups, self.split, self.admission)

    def test_closure_disagreement_between_sources_is_refused(self):
        self.admission['groups'][2]['in_compiled_closure'] = True
        with self.assertRaises(ValueError):
            attribute_rows(self.groups, self.split, self.admission)

    def test_refused_rows_normalize_the_change_key(self):
        admission = fake_admission(self.split, change_key='change')
        rows = attribute_rows(self.groups, self.split, admission)
        self.assertEqual(rows[0]['required_change'], 'none')

    def test_missing_change_verdict_is_refused(self):
        del self.admission['groups'][0]['required_change']
        with self.assertRaises(ValueError):
            attribute_rows(self.groups, self.split, self.admission)

    def test_group_count_change_is_refused(self):
        split = fake_split(ATTRIBUTE_GROUP_COUNT - 1)
        with self.assertRaises(ValueError):
            attribute_rows(fake_group_table(ATTRIBUTE_GROUP_COUNT - 1), split, fake_admission(split))


class CounterRowTests(unittest.TestCase):
    def test_counters_bind_names_and_writer_summaries(self):
        admission = fake_admission(fake_split())
        rows = counter_rows(admission, fake_block())
        self.assertEqual([row['oi'] for row in rows], list(COUNTER_OIS))
        self.assertEqual(rows[0]['name'], COUNTER_NAMES['666'])
        self.assertEqual(rows[0]['writer_sites'], 2)
        self.assertEqual(rows[0]['reset_groups'], [851])
        self.assertIs(rows[0]['replay_enabled'], False)
        self.assertIs(rows[0]['forced_zero_in_replica'], True)

    def test_missing_counter_evidence_is_refused(self):
        admission = fake_admission(fake_split())
        del admission['reinforcement_counters']['summary']['983']
        with self.assertRaises(ValueError):
            counter_rows(admission, fake_block())


class ValidateCatalogTests(unittest.TestCase):
    def setUp(self):
        self.payload = fake_payload()

    def test_valid_catalog_passes(self):
        self.assertIs(validate_catalog(self.payload), self.payload)

    def test_top_level_replay_activation_is_refused(self):
        with self.assertRaises(ValueError):
            validate_catalog({**self.payload, 'replay_enabled': True})

    def test_row_level_replay_activation_is_refused(self):
        rows = [dict(row) for row in self.payload['attribute_pipeline']['rows']]
        rows[0]['replay_enabled'] = True
        pipeline = {**self.payload['attribute_pipeline'], 'rows': rows}
        with self.assertRaises(ValueError):
            validate_catalog({**self.payload, 'attribute_pipeline': pipeline})

    def test_digest_tampering_is_refused(self):
        rows = [dict(row) for row in self.payload['attribute_pipeline']['rows']]
        rows[0]['runtime_offset'] += 1
        pipeline = {**self.payload['attribute_pipeline'], 'rows': rows}
        with self.assertRaises(ValueError):
            validate_catalog({**self.payload, 'attribute_pipeline': pipeline})

    def test_foreign_schema_is_refused(self):
        with self.assertRaises(ValueError):
            validate_catalog({**self.payload, 'schema': 'bloodroot.other.v1'})
        with self.assertRaises(ValueError):
            validate_catalog({**self.payload, 'dat_sha256': '0' * 64})

    def test_counter_set_change_is_refused(self):
        counters = {**self.payload['reinforcement_counters'], 'counter_ois': list(COUNTER_OIS[:-1])}
        with self.assertRaises(ValueError):
            validate_catalog({**self.payload, 'reinforcement_counters': counters})


class StaticSourceGuardTests(unittest.TestCase):
    """Lock the live-code decisions this catalog must NOT change silently."""

    def test_finalizer_filter_still_admits_one_shape(self):
        text = (ROOT / 'tools/character_profile.py').read_text(encoding='utf-8')
        self.assertIn("if len(finalizers)!=1:raise ValueError('original percentage-to-multiplier finalization is ambiguous')", text)
        self.assertIn("'pending_counters':[666,667,668,669,686,687,983,986,987]", text)

    def test_finalizers_patch_remains_unapplied(self):
        text = (ROOT / 'tools/character_profile.py').read_text(encoding='utf-8')
        self.assertNotIn('FINALIZER_SHAPES', text)
        self.assertTrue(FINALIZERS_PATCH.exists())

    def test_replica_still_zeroes_pending_counters(self):
        text = (ROOT / 'tools/character_core.js').read_text(encoding='utf-8')
        self.assertIn('for(const oi of profile.pending_counters)if(this.state.values[oi])this.state.values[oi][2]=0;', text)

    def test_event_domain_default_limits_unchanged(self):
        text = (ROOT / 'tools/native_event_domain.js').read_text(encoding='utf-8')
        self.assertIn('const DEFAULT_LIMITS={members:128,actors:128,depth:144};', text)


INPUTS = (DAT, SCOPE, BOUNDARY, DOMAIN_SPLIT, FINALIZER_BLOCK, ADMISSION)


@unittest.skipUnless(all(path.exists() for path in INPUTS), 'pinned DAT or retained inputs not available')
class RealDatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tools.equipment_attribute_catalog import build_catalog
        cls.payload = build_catalog()

    def test_weapon_manifest_is_persisted_and_bound(self):
        manifest = self.payload['weapon_manifest']
        self.assertEqual(manifest['group_count'], 335)
        self.assertEqual(manifest['root_group'], 1513)
        self.assertEqual(len(manifest['anchors']), 5)
        self.assertEqual(len(manifest['constructors']), 9)
        self.assertEqual(manifest['domain']['limits'], {'members': 512, 'actors': 64, 'depth': 512})
        self.assertEqual(self.payload['dat_sha256'], DAT_SHA256)
        self.assertEqual(len(self.payload['frame_events_sha256']), 64)

    def test_attribute_block_anchors(self):
        pipeline = self.payload['attribute_pipeline']
        self.assertEqual(pipeline['group_count'], 39)
        self.assertEqual(pipeline['verdict_counts'],
                         {'pure-attribute': 27, 'world': 6, 'mixed': 4, 'character-only': 2})
        self.assertEqual(pipeline['in_compiled_closure'], [8701, 8705, 8710, 8748])
        self.assertEqual(pipeline['admits_today_pure_attribute'], 17)
        self.assertEqual(pipeline['admits_today_total'], 22)
        self.assertEqual(pipeline['rows'][0]['group'], 8701)
        self.assertEqual(pipeline['rows'][-1]['group'], 8759)

    def test_counter_anchors(self):
        counters = self.payload['reinforcement_counters']
        self.assertEqual(counters['counter_ois'], list(COUNTER_OIS))
        self.assertEqual(counters['writer_groups_total'], 57)
        self.assertEqual(counters['writer_groups_admitted_today'], [910, 941])
        self.assertTrue(all(row['name'] for row in counters['rows']))

    def test_catalog_validates_and_digest_is_stable(self):
        self.assertIs(validate_catalog(self.payload), self.payload)
        self.assertEqual(catalog_digest(self.payload), self.payload['digest'])

    def test_retained_artifact_matches_fresh_build(self):
        artifact = ROOT / '_dev/qoder/m3-equipment/equipment-attribute-catalog.json'
        if not artifact.exists():
            self.skipTest('artifact not generated yet')
        retained = json.loads(artifact.read_text(encoding='utf-8'))
        self.assertEqual(retained['digest'], self.payload['digest'])
        self.assertIs(validate_catalog(retained), retained)


if __name__ == '__main__':
    unittest.main()