import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from coop.event_log import TrialEventLog


class EventLogTests(unittest.TestCase):
    def test_schema_and_summary(self):
        with tempfile.TemporaryDirectory() as base:
            log = TrialEventLog(Path(base) / 'events.jsonl', 'session')
            log.emit('coordinator', 'preflight_start', key=True)
            log.emit('coordinator', 'presence_sent', role='client', resource=9,
                     payload={'present': False})
            log.emit('client', 'trial_peer_present', role='client', resource=9,
                     payload={'rendezvous_id': 'r1'})
            log.emit('coordinator', 'combat_open', combat_generation=1,
                     payload={'rendezvous_id': 'r1', 'tcp_connections': 1})
            log.emit('coordinator', 'trial_peer_present', payload={'rendezvous_id': 'r1'})
            summary = log.summary()
            self.assertFalse(summary['evidence_incomplete'])
            self.assertIn('r1', summary['groups'])
            rows = [json.loads(line) for line in (Path(base) / 'events.jsonl').read_text().splitlines()]
            self.assertEqual(rows[0]['event_index'], 1)
            self.assertEqual(rows[0]['session_id'], 'session')

    def test_key_write_failure_marks_incomplete(self):
        with tempfile.TemporaryDirectory() as base:
            path = Path(base) / 'events.jsonl'
            log = TrialEventLog(path, 'session')
            path.unlink()
            path.mkdir()
            self.assertIsNone(log.emit('coordinator', 'presence_sent'))
            self.assertTrue(log.evidence_incomplete)
            self.assertTrue(log.close()['evidence_incomplete'])

    def test_append_and_ingest_preserve_launcher_timeline(self):
        with tempfile.TemporaryDirectory() as base:
            main_path = Path(base) / 'events.jsonl'
            launcher_path = Path(base) / 'launcher-events.jsonl'
            main = TrialEventLog(main_path, 'session')
            main.emit('coordinator', 'preflight_start', monotonic_time=10.0)
            main.close()
            launcher = TrialEventLog(launcher_path, 'launcher')
            launcher.emit('launcher', 'launcher_start', monotonic_time=9.0,
                          payload={'pid': 123})
            launcher.emit('launcher', 'launcher_child_exit', monotonic_time=11.0,
                          payload={'exit_code': 0})
            launcher.close()
            merged = TrialEventLog(main_path, 'session', append=True)
            self.assertEqual(merged.ingest(launcher_path), 2)
            merged.emit('coordinator', 'finished', monotonic_time=12.0)
            rows = [json.loads(line) for line in main_path.read_text().splitlines()]
            self.assertEqual([row['event_index'] for row in rows], [1, 2, 3, 4])
            self.assertEqual(rows[1]['session_id'], 'session')
            self.assertEqual(rows[1]['monotonic_time'], 9.0)
            self.assertEqual(rows[1]['payload'], {'pid': 123})

    def test_summary_never_raises(self):
        with tempfile.TemporaryDirectory() as base:
            log = TrialEventLog(Path(base) / 'events.jsonl', 'session')
            with patch.object(log, '_events', None):
                summary = log.summary()
            self.assertTrue(summary['evidence_incomplete'])

    def test_latency_stage_preserves_attempts_and_failures(self):
        with tempfile.TemporaryDirectory() as base:
            clock = [10.0]
            log = TrialEventLog(Path(base) / 'events.jsonl', 's', monotonic=lambda: clock[0])
            with self.assertRaisesRegex(ValueError, 'loading'):
                with log.timed_stage('prepare_lifetime', 'client', 2):
                    clock[0] += .25
                    raise ValueError('loading')
            with log.timed_stage('prepare_lifetime', 'client', 2):
                clock[0] += .5
            rows = log.summary()['latency_stages']
            self.assertEqual([r['duration_ms'] for r in rows], [250, 500])
            self.assertEqual([r['outcome'] for r in rows], ['failed', 'ok'])
            self.assertEqual(rows[0]['error'], 'loading')
            self.assertEqual(rows[1]['local_epoch'], 2)
            self.assertEqual(TrialEventLog.summarize_file(log.path)['latency_stages'], rows)

    def test_latency_log_failure_does_not_replace_operation_error(self):
        with tempfile.TemporaryDirectory() as base:
            path = Path(base) / 'events.jsonl'
            log = TrialEventLog(path, 's')
            path.unlink(); path.mkdir()
            with self.assertRaisesRegex(RuntimeError, 'original'):
                with log.timed_stage('script_load', 'host', 1):
                    raise RuntimeError('original')
            self.assertTrue(log.evidence_incomplete)


if __name__ == '__main__':
    unittest.main()
