import contextlib
import ctypes
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import signal
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from tests.test_fusion_runtime import Memory, RUN
from tools import fusion_runtime as fusion
from tools.record_session import RuntimeSampler, drain_control, record, send_control, summarize, timeline
from tools.session_store import SessionWriter, export_pair, read_metadata, records, snapshots
from tools.windows_process import WindowsProcess


def row(generation=1, hp=100):
    return {'addr': 0x2000000, 'num': 1800, 'creation_id': generation, 'oi': 42, 'runhdr': RUN,
            'x': 100, 'runtime_values': {'status': 'candidate', 'values': [{'kind': 'integer', 'value': hp}]}}


def sample(sequence, objects=None, epoch=0):
    return {'sequence': sequence, 'started_ns': sequence * 1000000000,
            'finished_ns': sequence * 1000000000 + 100,
            'elapsed_seconds': float(sequence), 'wall_time': (datetime(2026, 10, 26, tzinfo=timezone.utc) + timedelta(seconds=sequence)).isoformat(),
            'frame_epoch': epoch, 'frame_stable': True,
            'frame': {'runhdr': RUN, 'frame_pointer_candidate': 0x7000000, 'width': 19200,
                      'height': 5120, 'loop_count_candidate': sequence + 1},
            'objects': [row()] if objects is None else objects}


def metadata():
    return {'capture_id': 'synthetic-session', 'started_ns': 0, 'process': {'pid': 123},
            'layout_profile': fusion.PROFILE, 'layout_verified_in_game': False}


class StorageTests(unittest.TestCase):
    def test_full_delta_spawn_despawn_and_reuse_reconstruct_exact_states(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / 'session'
            writer = SessionWriter(directory, metadata())
            expected = [sample(0), sample(1, [row(hp=75)]), sample(2, []), sample(3, [row(2, 80)])]
            for snapshot in expected:
                writer.snapshot(snapshot)
            writer.finish('user_stopped')
            self.assertEqual(list(snapshots(directory)), expected)
            self.assertEqual([r['mode'] for r in records(directory) if r['kind'] == 'snapshot'], ['full', 'delta', 'delta', 'delta'])
            evidence = export_pair(directory, 0, 1)
            self.assertEqual(fusion.compare_snapshots(evidence, 0, 1)['numeric_changes'][0]['after'], 75)

    def test_every_sealed_part_can_start_replay_with_a_full_snapshot(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / 'session'
            writer = SessionWriter(directory, metadata(), segment_bytes=1)
            expected = [sample(n, [row(hp=100 - n)]) for n in range(5)]
            for snapshot in expected:
                writer.snapshot(snapshot)
            writer.finish('user_stopped')
            self.assertEqual(list(snapshots(directory)), expected)
            self.assertTrue(all(r['mode'] == 'full' for r in records(directory) if r['kind'] == 'snapshot'))
            self.assertFalse(list(directory.glob('*.jsonl')))
            self.assertGreater(len(list(directory.glob('*.gz'))), 1)

    def test_checkpoint_epoch_and_gap_force_independent_full_snapshots(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / 'session'
            writer = SessionWriter(directory, metadata(), checkpoint_seconds=2)
            writer.snapshot(sample(0))
            writer.snapshot(sample(1))
            writer.snapshot(sample(2))
            writer.snapshot(sample(3, epoch=1))
            writer.event('gap', error='loading')
            writer.snapshot(sample(4, epoch=2))
            writer.finish('user_stopped')
            modes = [r['mode'] for r in records(directory) if r['kind'] == 'snapshot']
            self.assertEqual(modes, ['full', 'delta', 'full', 'full', 'full'])
            self.assertEqual(len(list(snapshots(directory))), 5)

    def test_existing_directory_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / 'session'
            directory.mkdir()
            sentinel = directory / 'keep.txt'
            sentinel.write_text('user file')
            with self.assertRaises(FileExistsError):
                SessionWriter(directory, metadata())
            self.assertEqual(sentinel.read_text(), 'user file')

    def test_actual_abrupt_process_exit_preserves_complete_lines(self):
        repo = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / 'crashed'
            fixture = Path(temporary) / 'input.json'
            expected = [sample(0), sample(1, [row(hp=25)])]
            fixture.write_text(json.dumps(expected), encoding='utf-8')
            script = '''
import json,os,sys
from tools.session_store import SessionWriter
w=SessionWriter(sys.argv[1], {'capture_id':'crash','started_ns':0,'process':{},'layout_profile':'test'})
for s in json.load(open(sys.argv[2],encoding='utf-8')): w.snapshot(s)
w.output.write('{"unfinished":')
w.output.flush()
os.fsync(w.output.fileno())
os._exit(7)
'''
            result = subprocess.run([sys.executable, '-c', script, str(directory), str(fixture)], cwd=repo, capture_output=True, text=True)
            self.assertEqual(result.returncode, 7, result.stderr)
            self.assertEqual(list(snapshots(directory)), expected)
            self.assertEqual(read_metadata(directory)['status'], 'recording')
            self.assertEqual(summarize(directory)['snapshots'], 2)
            self.assertEqual(export_pair(directory, 0, 1)['snapshots'], expected)

    def test_compression_commit_window_does_not_duplicate_plain_part(self):
        with tempfile.TemporaryDirectory() as temporary:
            import gzip
            directory = Path(temporary) / 'session'
            writer = SessionWriter(directory, metadata())
            writer.snapshot(sample(0))
            writer.close_unsealed()
            plain = directory / 'part-000001.jsonl'
            with gzip.open(str(plain) + '.gz', 'wb') as target:
                target.write(plain.read_bytes())
            self.assertEqual(len(list(snapshots(directory))), 1)

    def test_missing_part_or_changed_sequence_does_not_silently_replay_delta(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / 'session'
            writer = SessionWriter(directory, metadata())
            writer.snapshot(sample(0))
            writer.snapshot(sample(1))
            writer.close_unsealed()
            path = directory / 'part-000001.jsonl'
            lines = path.read_text().splitlines(keepends=True)
            path.write_text(lines[1], encoding='utf-8')
            with self.assertRaises(ValueError):
                list(snapshots(directory))

    def test_missing_whole_part_is_reported_even_when_next_part_is_full(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / 'session'
            writer = SessionWriter(directory, metadata(), segment_bytes=1)
            writer.snapshot(sample(0))
            writer.snapshot(sample(1))
            writer.finish('user_stopped')
            (directory / 'part-000001.jsonl.gz').unlink()
            with self.assertRaisesRegex(ValueError, 'missing'):
                list(snapshots(directory))

    def test_stop_marker_and_timeline_retain_user_labels_and_numeric_changes(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / 'session'
            writer = SessionWriter(directory, metadata())
            writer.snapshot(sample(0))
            send_control(directory, 'marker', '这里被打中')
            stop = threading.Event()
            drain_control(writer, stop)
            writer.snapshot(sample(1, [row(hp=75)]))
            send_control(directory, 'stop_request')
            drain_control(writer, stop)
            self.assertTrue(stop.is_set())
            writer.finish('user_stopped')
            self.assertEqual(summarize(directory)['markers'][0]['label'], '这里被打中')
            self.assertEqual(summarize(directory)['actual_interval_seconds']['mean'], 1.0)
            self.assertEqual(summarize(directory)['samples_with_runtime_candidates'], 2)
            output = Path(temporary) / 'timeline.jsonl'
            timeline(directory, output)
            events = [json.loads(line) for line in output.read_text(encoding='utf-8').splitlines()]
            self.assertIn('marker', [event['kind'] for event in events])
            self.assertEqual([event for event in events if event['kind'] == 'snapshot_summary'][-1]['numeric_changes'][0]['after'], 75)
            with self.assertRaisesRegex(ValueError, 'already stopped'):
                send_control(directory, 'marker', 'late')

    def test_export_cli_and_existing_comparator_work_together(self):
        repo = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / 'session'
            writer = SessionWriter(directory, metadata())
            writer.snapshot(sample(0))
            writer.snapshot(sample(1, [row(hp=50)]))
            writer.finish('user_stopped')
            output = Path(temporary) / 'pair.json'
            result = subprocess.run([sys.executable, 'tools/record_session.py', 'export', str(directory), '--before', '0', '--after', '1', '--output', str(output)], cwd=repo, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            compared = subprocess.run([sys.executable, 'tools/compare_evidence.py', str(output)], cwd=repo, capture_output=True, text=True)
            self.assertEqual(compared.returncode, 0, compared.stderr)
            self.assertEqual(json.loads(compared.stdout)['numeric_changes'][0]['after'], 50)


class ContinuousTests(unittest.TestCase):
    def memory(self, directory):
        memory = Memory()
        image = Path(directory) / 'fixture.exe'
        image.write_bytes(b'test-only image metadata')
        memory.metadata = lambda: {'image_path': str(image), 'pid': 123}
        return memory

    def test_continuous_recorder_stops_on_game_exit_and_keeps_snapshots(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = self.memory(temporary)
            memory.is_running = unittest.mock.Mock(side_effect=[True, True, False])
            directory = Path(temporary) / 'session'
            hypotheses = [{'runhdr': RUN}]
            with patch.object(fusion, 'discover_runheaders', return_value=hypotheses), contextlib.redirect_stderr(io.StringIO()):
                metadata = record(memory, directory, interval=0)
            self.assertEqual(metadata['stop_reason'], 'game_exited')
            self.assertEqual(len(list(snapshots(directory))), 2)

    def test_gap_recovery_follows_new_runheader_without_reusing_old_frame(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = self.memory(temporary)
            sampler = RuntimeSampler(memory)
            with patch.object(fusion, 'discover_runheaders', return_value=[{'runhdr': RUN}]):
                first = sampler.sample(0, 0)
            with patch.object(fusion, 'discover_runheaders', return_value=[]):
                with self.assertRaises(ValueError):
                    sampler.sample(1, 0)
            sampler.gap()
            new_run = RUN + 0x1000
            memory.segments[new_run] = memory.segments.pop(RUN)
            struct.pack_into('<I', memory.segments[0x02000000], 8, new_run)
            with patch.object(fusion, 'discover_runheaders', return_value=[{'runhdr': new_run}]):
                after = sampler.sample(1, 0)
            self.assertEqual(after['frame']['runhdr'], new_run)
            self.assertGreater(after['frame_epoch'], first['frame_epoch'])
            with self.assertRaises(ValueError):
                fusion.compare_snapshots({'schema': 'bloodroot.evidence.v1', 'snapshots': [first, after]}, 0, 1)

    def test_recorder_persists_gap_then_continues_and_honors_control_stop(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = self.memory(temporary)
            directory = Path(temporary) / 'session'
            rounds = 0
            def running():
                nonlocal rounds
                rounds += 1
                if rounds == 3:
                    send_control(directory, 'marker', '结束前受伤')
                    send_control(directory, 'stop_request')
                return True
            memory.is_running = running
            with patch.object(fusion, 'discover_runheaders', side_effect=[[], [{'runhdr': RUN}], [{'runhdr': RUN}]]), contextlib.redirect_stderr(io.StringIO()):
                result = record(memory, directory, interval=0)
            self.assertEqual(result['stop_reason'], 'user_stopped')
            self.assertEqual(result['counts']['gaps'], 1)
            self.assertEqual(result['counts']['snapshots'], 2)
            self.assertEqual(result['counts']['markers'], 1)
            self.assertEqual(len(list(snapshots(directory))), 2)

    def test_continuous_mode_has_no_old_240_sample_limit(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = self.memory(temporary)
            memory.is_running = unittest.mock.Mock(side_effect=[True] * 260 + [False])
            directory = Path(temporary) / 'session'
            with patch.object(RuntimeSampler, 'sample', side_effect=lambda sequence, started: sample(sequence)), contextlib.redirect_stderr(io.StringIO()):
                result = record(memory, directory, interval=0)
            self.assertEqual(result['counts']['snapshots'], 260)
            self.assertEqual(len(list(snapshots(directory))), 260)

    @unittest.skipIf(os.name == 'nt', 'POSIX SIGINT subprocess check; actual Windows console delivery needs local verification')
    def test_cli_sigint_finishes_real_child_process_without_losing_saved_samples(self):
        repo = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / 'session'
            image = Path(temporary) / 'fixture.exe'
            image.write_bytes(b'fixture')
            script = '''
import sys
from tests.test_session_recording import sample
from tools import record_session as r
class Process:
 def __init__(self,pid): pass
 def __enter__(self): return self
 def __exit__(self,*args): pass
 def metadata(self): return {'image_path':sys.argv[2]}
 def is_running(self): return True
class Sampler:
 def __init__(self,*args): pass
 def sample(self,sequence,started): return sample(sequence)
r.WindowsProcess=Process
r.RuntimeSampler=Sampler
raise SystemExit(r.main(['record','--pid','123','--interval','0.05','--output',sys.argv[1]]))
'''
            child = subprocess.Popen([sys.executable, '-c', script, str(directory), str(image)], cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                deadline = time.monotonic() + 5
                ready = False
                while time.monotonic() < deadline and child.poll() is None:
                    active = directory / 'part-000001.jsonl'
                    if active.exists() and active.read_text().count('"kind":"snapshot"') >= 2:
                        ready = True
                        break
                    time.sleep(0.01)
                self.assertTrue(ready, 'child did not write samples before SIGINT')
                child.send_signal(signal.SIGINT)
                stdout, stderr = child.communicate(timeout=5)
                self.assertEqual(child.returncode, 0, stderr)
                self.assertIn('Saved', stdout)
                self.assertEqual(read_metadata(directory)['stop_reason'], 'user_stopped')
                self.assertGreaterEqual(len(list(snapshots(directory))), 2)
            finally:
                if child.poll() is None:
                    child.kill()
                    child.communicate()


class WindowsRegionBoundaryTests(unittest.TestCase):
    def test_target_address_ceiling_ends_scan_without_hiding_low_address_errors(self):
        process = WindowsProcess.__new__(WindowsProcess)
        process.handle = 1
        class API:
            def VirtualQueryEx(self, handle, address, target, size):
                if not address.value:
                    target._obj.BaseAddress = 0
                    target._obj.RegionSize = 0x7FFF0000
                    return size
                return 0
        process.api = API()
        with patch.object(ctypes, 'get_last_error', return_value=87, create=True):
            self.assertEqual(list(process.regions()), [])
        process.api.VirtualQueryEx = lambda *args: 0
        with patch.object(ctypes, 'get_last_error', return_value=5, create=True), patch.object(ctypes, 'WinError', side_effect=lambda code: OSError(code, 'denied'), create=True):
            with self.assertRaises(OSError):
                list(process.regions())


class RunheaderChoiceTests(unittest.TestCase):
    """A resident splash frame must not starve the real game frame of samples."""

    def test_splash_margin_is_accepted_and_reported(self):
        from tools.record_session import choose_runheader
        chosen, ambiguous = choose_runheader([
            {'runhdr': 0x1D06E330, 'objects': 1954},
            {'runhdr': 0x0DC3DE98, 'objects': 35},
        ])
        self.assertEqual(chosen[0]['runhdr'], 0x1D06E330)
        self.assertTrue(ambiguous)

    def test_similar_candidate_counts_stay_ambiguous(self):
        from tools.record_session import choose_runheader
        with self.assertRaises(ValueError):
            choose_runheader([
                {'runhdr': 1, 'objects': 40},
                {'runhdr': 2, 'objects': 20},
            ])

    def test_empty_candidates_raise(self):
        from tools.record_session import choose_runheader
        with self.assertRaises(ValueError):
            choose_runheader([])

    def test_single_candidate_is_not_reported_ambiguous(self):
        from tools.record_session import choose_runheader
        chosen, ambiguous = choose_runheader([{'runhdr': 7, 'objects': 300}])
        self.assertEqual(chosen[0]['runhdr'], 7)
        self.assertFalse(ambiguous)

    def test_cached_address_reuse_is_recorded_as_a_new_instance_without_full_rescan(self):
        memory = Memory()
        sampler = RuntimeSampler(memory, rescan_seconds=60)
        with patch.object(fusion, 'discover_runheaders', return_value=[{'runhdr': RUN}]), patch.object(fusion, 'scan_objects', wraps=fusion.scan_objects) as scans:
            first = sampler.sample(0, 0)
            struct.pack_into('<H', memory.segments[0x02000000], 0x1A, 18)
            second = sampler.sample(1, 0)
        self.assertEqual(scans.call_count, 1)
        self.assertEqual(second['objects'][0]['creation_id'], 18)
        self.assertFalse(second['object_discovery']['full_rescan'])
        changes = fusion.compare_snapshots({'schema': 'bloodroot.evidence.v1', 'snapshots': [first, second]}, 0, 1)
        self.assertEqual((changes['matched_instances'], changes['gone'], changes['new']), (0, 1, 1))

    def test_explicit_hint_keeps_other_candidates_visible_and_does_not_claim_unique(self):
        memory = Memory()
        sampler = RuntimeSampler(memory, runheader=RUN)
        hypotheses = [{'runhdr': RUN, 'objects': 1954}, {'runhdr': RUN + 0x1000, 'objects': 35}]
        with patch.object(fusion, 'discover_runheaders', return_value=hypotheses):
            snapshot = sampler.sample(0, 0)
        self.assertTrue(snapshot['runheader_choice_ambiguous'])
        self.assertEqual(snapshot['runheader_selection'], 'explicit_hint')
        self.assertEqual(len(snapshot['runheader_candidate_counts']), 2)

    def test_full_scan_period_starts_after_scan_finishes(self):
        memory = Memory()
        sampler = RuntimeSampler(memory, rescan_seconds=1)
        # The first full scan consumes two seconds; it should not be immediately
        # repeated just because the scan took longer than the configured period.
        with patch.object(fusion, 'discover_runheaders', return_value=[{'runhdr': RUN}]), patch.object(fusion, 'scan_objects', wraps=fusion.scan_objects) as scans, patch('tools.record_session.time.monotonic', side_effect=[10.0, 12.0, 12.01, 12.1, 12.2]):
            sampler.sample(0, 0)
            sampler.sample(1, 0)
        self.assertEqual(scans.call_count, 1)


if __name__ == '__main__':
    unittest.main()
