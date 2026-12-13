from copy import deepcopy
import unittest
from tools.presentation_evidence import PresentationEvidence


def packet(i):
    return {'revision': i, 'data': {'tick': i * 6, 'world': {'schema': 1,
        'entities': [{'id': 10, 'oi': 781, 'x': i}], 'transients': [{'id': 20}], 'stats': {'visible': 1}}}}


class PresentationEvidenceTests(unittest.TestCase):
    def test_compaction_never_changes_the_live_packet(self):
        r = PresentationEvidence(2, 2); r.state(packet(0)); live = packet(1); before = deepcopy(live)
        record = r.state(live)
        self.assertEqual(live, before); self.assertNotIn('entities', record['data']['world'])
        self.assertEqual(record['data']['world']['entity_ids'], [[10, 781]])
        self.assertEqual(record['data']['world']['transient_count'], 1)

    def test_periodic_complete_snapshots_and_recent_failure_context_remain_bounded(self):
        r = PresentationEvidence(3, 2); rows = [r.state(packet(i)) for i in range(10)]
        self.assertIn('entities', rows[0]['data']['world']); self.assertIn('entities', rows[3]['data']['world'])
        recent = r.snapshot()['recent_full_states']; self.assertEqual([p['revision'] for p in recent], [8, 9])
        self.assertTrue(all('entities' in p['data']['world'] for p in recent))

    def test_native_errors_and_non_presentation_events_are_preserved(self):
        r = PresentationEvidence(); message = {'type': 'send', 'payload': {'kind': 'probe_error', 'error': 'native fault'}}
        self.assertEqual(r.message(message), message); self.assertEqual(r.snapshot()['states'], 0)


if __name__ == '__main__': unittest.main()
