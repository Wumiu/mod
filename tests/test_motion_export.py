import json
from pathlib import Path
import tempfile
import unittest

from tests.test_session_recording import metadata, row, sample
from tools.export_motion import blocks, export, pages, trajectories
from tools.session_store import SessionWriter


def moving(sequence, x, generation=1, epoch=0):
    obj = dict(row(generation), x=x, y=20, runtime_values={'status': 'unavailable'})
    return sample(sequence, [obj], epoch)


class MotionTests(unittest.TestCase):
    def test_unreadable_values_do_not_hide_moving_entity_and_reuse_is_separate(self):
        batch = [moving(0, 0), moving(1, 10), moving(2, 100, 2), moving(3, 120, 2)]
        tracks, _ = trajectories(batch)
        self.assertEqual([t['positions'] for t in tracks],
                         [[[0, 0, 20], [1, 10, 20]], [[2, 100, 20], [3, 120, 20]]])
        vanished = trajectories([moving(0, 0), sample(1, []), moving(2, 100)])[0]
        self.assertEqual(vanished, [])  # no invented movement across a disappearance

    def test_gap_epoch_unstable_and_loop_reset_break_comparison(self):
        samples = [moving(i, i) for i in range(7)]
        samples[2]['frame_stable'] = False
        samples[4]['frame_epoch'] = 1
        samples[5]['frame_epoch'] = 1
        samples[5]['frame']['loop_count_candidate'] = 0
        events = [{'kind': 'snapshot', 'snapshot': s} for s in samples]
        events.insert(1, {'kind': 'gap'})
        result = [[s['sequence'] for s in block] for block in blocks(events)]
        self.assertEqual(result, [[0], [1], [3], [4], [5], [6]])

    def test_export_replays_delta_sanitizes_paths_and_retains_camera(self):
        with tempfile.TemporaryDirectory() as temporary:
            session, output = Path(temporary) / 'session', Path(temporary) / 'export'
            meta = metadata()
            meta['process']['image_path'] = 'PRIVATE_MACHINE_PATH'
            writer = SessionWriter(session, meta)
            for i in range(3):
                state = moving(i, i * 10)
                state['frame']['camera_x_candidate'] = i * 10
                writer.snapshot(state)
            writer.finish('user_stopped')
            manifest = export(session, output)
            data = (output / manifest['files'][0]['name']).read_text()
            self.assertNotIn('PRIVATE_MACHINE_PATH', data)
            block = json.loads(data)
            self.assertEqual(len(block['tracks']), 1)
            self.assertEqual(block['samples'][2]['frame']['camera_x_candidate'], 20)
            with self.assertRaises(FileExistsError):
                export(session, output)

    def test_pages_preserve_all_tracks_and_enforce_limit(self):
        tracks = [{'positions': [[i, 2, 3]]} for i in range(30)]
        result = list(pages({'schema': 'test'}, tracks, max_bytes=200))
        self.assertTrue(all(len(data) <= 200 for data in result))
        self.assertEqual([t for data in result for t in json.loads(data)['tracks']], tracks)


if __name__ == '__main__':
    unittest.main()
