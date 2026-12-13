from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from coop import static_profile
from coop.static_profile import SCHEMA, SOURCE_FILES, StaticGameCatalog, StaticProfileCache, get_static_game, source_fingerprint
from tests.test_gameplay_frames import sample_dat
from tools.fusion_chunks import GameFile
from tools.runtime_map import digest


class StaticProfileCacheTests(unittest.TestCase):
    def make_root(self, base):
        root = Path(base) / 'source'
        for name in SOURCE_FILES:
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name, encoding='utf-8')
        return root

    def cache(self, root, base):
        return StaticProfileCache(root, Path(base) / 'cache', 'd' * 64, 'e' * 64)

    def test_hit_miss_corruption_and_mutable_isolation(self):
        with tempfile.TemporaryDirectory() as base:
            root = self.make_root(base); cache = self.cache(root, base); calls = []
            def build():
                calls.append(1)
                return {'markers': [{'id': 'a'}]}
            first = cache.load_or_build('role', 9, {'all': False}, build)
            first['markers'][0]['id'] = 'changed'
            second = cache.load_or_build('role', 9, {'all': False}, build)
            self.assertEqual(second['markers'][0]['id'], 'a')
            self.assertEqual(len(calls), 1)
            self.assertEqual((cache.stats['misses'], cache.stats['hits']), (1, 1))
            path = next((Path(base) / 'cache').glob('*.json'))
            path.write_text('{broken', encoding='utf-8')
            self.assertEqual(cache.load_or_build('role', 9, {'all': False}, build), second)
            self.assertEqual(cache.stats['rebuilt_corrupt'], 1)

    def test_source_feature_and_build_changes_invalidate(self):
        with tempfile.TemporaryDirectory() as base:
            root = self.make_root(base); cache = self.cache(root, base)
            build = lambda: {'ok': True}
            cache.load_or_build('role', 9, {}, build)
            cache.load_or_build('role', 9, {'different': True}, build)
            changed = StaticProfileCache(root, Path(base) / 'cache', '0' * 64, 'e' * 64)
            changed.load_or_build('role', 9, {}, build)
            (root / SOURCE_FILES[0]).write_text('changed generator', encoding='utf-8')
            newer = self.cache(root, base)
            newer.load_or_build('role', 9, {}, build)
            self.assertEqual(newer.stats['misses'], 1)
            self.assertNotEqual(source_fingerprint(root), cache.fingerprint)

    def test_runtime_addresses_never_publish(self):
        with tempfile.TemporaryDirectory() as base:
            root = self.make_root(base); cache = self.cache(root, base)
            with self.assertRaisesRegex(ValueError, 'runtime binding'):
                cache.load_or_build('bad', 9, {}, lambda: {'runheader': 1234})
            self.assertEqual(list((Path(base) / 'cache').glob('*.json')), [])

    def test_verified_memory_hits_skip_json_and_runtime_walk_but_isolate_callers(self):
        with tempfile.TemporaryDirectory() as base:
            cache = self.cache(self.make_root(base), base)
            payload = {'markers': [{'id': 'original'}]}
            cache.load_or_build('role', 9, {}, lambda: payload)
            payload['markers'][0]['id'] = 'builder changed'
            with patch.object(static_profile.json, 'loads', wraps=json.loads) as loads, \
                    patch.object(static_profile, '_reject_runtime', wraps=static_profile._reject_runtime) as reject:
                first = cache.load_or_build('role', 9, {}, lambda: self.fail('unexpected rebuild'))
                first['markers'][0]['id'] = 'caller changed'
                walks = reject.call_count
                for _ in range(3):
                    row = cache.load_or_build('role', 9, {}, lambda: self.fail('unexpected rebuild'))
                    self.assertEqual(row, {'markers': [{'id': 'original'}]})
                    row['markers'].clear()
                self.assertEqual(loads.call_count, 1)
                self.assertGreater(walks, 0)
                self.assertEqual(reject.call_count, walks)
                path = next(cache.cache_root.glob('*.json'))
                stamp = path.stat()
                os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 1_000_000_000))
                cache.load_or_build('role', 9, {}, lambda: self.fail('stat change alone is not corruption'))
                self.assertEqual(loads.call_count, 2)
                self.assertGreater(reject.call_count, walks)

    def test_warm_memory_never_hides_missing_replaced_or_tampered_disk_cache(self):
        with tempfile.TemporaryDirectory() as base:
            cache = self.cache(self.make_root(base), base)
            calls = []
            def build():
                calls.append(1)
                return {'ok': True}
            for damage in ('missing', 'identity', 'runtime', 'replacement', 'malformed'):
                with self.subTest(damage=damage):
                    cache.load_or_build(damage, 11, {}, build)
                    cache.load_or_build(damage, 11, {}, build)  # Prime verified memory.
                    key, _ = cache._key(damage, 11, {})
                    path = cache._path(key)
                    stamp = path.stat()
                    data = json.loads(path.read_text(encoding='utf-8'))
                    if damage == 'missing':
                        path.unlink()
                    elif damage == 'replacement':
                        replacement = path.with_suffix('.replacement')
                        replacement.write_text('x' * stamp.st_size, encoding='utf-8')
                        os.utime(replacement, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
                        os.replace(replacement, path)
                    else:
                        if damage == 'identity':
                            data['identity']['schema'] = SCHEMA + '.tampered'
                        elif damage == 'runtime':
                            data['payload'] = {'nested': [{'runheader': 1234}]}
                        path.write_text('{broken' if damage == 'malformed' else json.dumps(data), encoding='utf-8')
                        os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 1_000_000_000))
                    before = len(calls)
                    self.assertEqual(cache.load_or_build(damage, 11, {}, build), {'ok': True})
                    self.assertEqual(len(calls), before + 1)
            self.assertEqual(cache.stats['rebuilt_corrupt'], 4)
            self.assertEqual(cache.stats['misses'], 10)

    def test_stat_change_during_disk_read_does_not_publish_verified_memory(self):
        with tempfile.TemporaryDirectory() as base:
            cache = self.cache(self.make_root(base), base)
            cache.load_or_build('role', 9, {}, lambda: {'ok': True})
            path = next(cache.cache_root.glob('*.json'))
            original = Path.read_text
            def changing_read(target, *args, **kwargs):
                text = original(target, *args, **kwargs)
                if target == path:
                    stamp = path.stat()
                    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 1_000_000_000))
                return text
            with patch.object(Path, 'read_text', changing_read):
                self.assertEqual(cache.load_or_build('role', 9, {}, lambda: {'rebuilt': True}), {'rebuilt': True})
            self.assertEqual(cache.stats['rebuilt_corrupt'], 1)
            self.assertEqual(cache._verified, {})

    def test_transient_replace_conflict_retries_and_publishes_once(self):
        with tempfile.TemporaryDirectory() as base:
            cache = self.cache(self.make_root(base), base)
            replace = os.replace
            calls = []
            def busy_once(source, destination):
                calls.append(source)
                if len(calls) == 1:
                    raise PermissionError('shared by another reader')
                return replace(source, destination)
            with patch.object(static_profile.os, 'replace', side_effect=busy_once):
                value = cache.load_or_build('world_fact_guard', 10, {}, lambda: {'ok': 1})
            self.assertEqual(len(calls), 2)
            self.assertEqual(cache.stats['writes'], 1)
            self.assertEqual(cache.load_or_build('world_fact_guard', 10, {}, self.fail), value)
            self.assertFalse(list(cache.cache_root.glob('*.pending')))

    def test_busy_cache_does_not_break_preparation_or_hide_bad_profiles(self):
        with tempfile.TemporaryDirectory() as base:
            cache = self.cache(self.make_root(base), base)
            payload = {'items': [1]}
            with patch.object(static_profile.os, 'replace', side_effect=PermissionError('busy')) as replace:
                result = cache.load_or_build('world_fact_guard', 10, {}, lambda: payload)
                self.assertLessEqual(replace.call_count, 5)
                self.assertEqual(result, payload)
                result['items'].clear()
                self.assertEqual(payload['items'], [1])
                self.assertEqual(cache.stats['writes'], 0)
                self.assertEqual(cache.stats['write_failures'], 1)
                self.assertFalse(list(cache.cache_root.iterdir()))
                with self.assertRaisesRegex(ValueError, 'runtime binding'):
                    cache.load_or_build('bad', 10, {}, lambda: {'pid': 1})
                with self.assertRaisesRegex(PermissionError, 'source'):
                    cache.load_or_build('bad', 10, {}, self.denied_builder)
            cache.load_or_build('world_fact_guard', 10, {}, lambda: payload)
            self.assertEqual(cache.stats['writes'], 1)

    @staticmethod
    def denied_builder():
        raise PermissionError('source')

    @unittest.skipUnless(os.name == 'nt', 'Windows file sharing semantics')
    def test_windows_reader_held_across_rebuild_and_next_map(self):
        with tempfile.TemporaryDirectory() as base:
            cache = self.cache(self.make_root(base), base)
            key, _ = cache._key('world_fact_guard', 9, {})
            path = cache._path(key)
            path.parent.mkdir()
            path.write_bytes(b'{broken')
            def build(resource):
                return cache.load_or_build('world_fact_guard', resource, {}, lambda: {'map': resource})
            with path.open('rb') as reader:
                self.assertEqual(build(9), {'map': 9})
                self.assertEqual(reader.read(), b'{broken')
                self.assertEqual(build(10), {'map': 10})
            self.assertEqual(build(9), {'map': 9})
            self.assertEqual(json.loads(path.read_text())['payload'], {'map': 9})
            self.assertFalse(list(cache.cache_root.glob('*.pending')))

    def test_prune_stale_removes_obsolete_fingerprints_only(self):
        with tempfile.TemporaryDirectory() as base:
            root = self.make_root(base)
            cache = self.cache(root, base)
            cache_dir = cache.cache_root
            cache_dir.mkdir(parents=True, exist_ok=True)
            old_file = cache_dir / 'obsolete.json'
            old_file.write_text('{"identity":{"generator":"deadbeef"},"payload":{}}', encoding='utf-8')
            pending = cache_dir / 'leftover.json.pending'
            pending.write_text('{}', encoding='utf-8')
            old = time.time() - 86400
            os.utime(pending, (old, old))
            in_progress = cache_dir / 'another.json.0123456789abcdef.pending'
            in_progress.write_text('{}', encoding='utf-8')
            built = cache.load_or_build('sample', 9, {'f': True}, lambda: {'ok': 1})
            self.assertEqual(built, {'ok': 1})
            self.assertFalse(old_file.exists())
            self.assertFalse(pending.exists())
            self.assertTrue(in_progress.exists())
            self.assertEqual(len(list(cache_dir.glob('*.json'))), 1)
            self.assertGreaterEqual(cache.stats['pruned'], 2)


class StaticGameCatalogTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / 'fixture.dat'
        self.source = sample_dat()
        self.path.write_bytes(self.source)
        self.expected = sha256(self.source).hexdigest()
        catalogs = patch.dict(static_profile._CATALOGS, clear=True)
        catalogs.start()
        self.addCleanup(catalogs.stop)
        self.opened, self.requests = [], []
        opened, requests = self.opened, self.requests
        class TrackedGameFile(GameFile):
            def __init__(self, path):
                super().__init__(path)
                opened.append(self)

            def frames(self, indices=None, include_instances=False):
                requests.append(tuple(indices) if indices is not None else None)
                return super().frames(indices, include_instances)
        files = patch.object(static_profile, 'GameFile', TrackedGameFile)
        files.start()
        self.addCleanup(files.stop)

    def touch(self):
        stamp = self.path.stat()
        os.utime(self.path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 1_000_000_000))

    def assert_closed(self):
        self.assertTrue(self.opened)
        self.assertTrue(all(game.file.closed and game.data.closed for game in self.opened))

    def test_initialization_only_hashes_and_indexes_headers(self):
        catalog = get_static_game(self.path, self.expected)
        self.assertEqual(catalog.dat_sha256, sha256(self.source).hexdigest())
        self.assertEqual(catalog.stats, {'frames_parsed': 0, 'frame_reads': 0})
        self.assertEqual(catalog._frames, {})
        self.assertEqual(self.requests, [])
        self.assertEqual(catalog.candidate_indices((1011, 500)), (11,))
        self.assertEqual(catalog.candidate_indices((1, 1)), ())
        self.assertIs(get_static_game(self.path, self.expected), catalog)
        self.assertEqual(len(self.opened), 1)
        self.assert_closed()
        self.path.unlink()  # No dangling mmap prevents deletion on Windows.
        self.assertFalse(catalog.fresh())

    def test_cached_frames_are_isolated_and_digest_is_computed_once(self):
        catalog = get_static_game(self.path, self.expected)
        with patch.object(static_profile, 'digest', wraps=digest) as digests:
            first = next(catalog.frames([11]))
            first['events']['groups'].clear()
            first['instances'].append({'changed': True})
            first['_static_digest'] = 'changed'
            second = next(catalog.frames([11], include_instances=True))
            self.assertTrue(second['events']['groups'])
            self.assertEqual(second['instances'], [])
            self.assertEqual(second['_static_digest'], digest(second['events']['groups']))
            shared = next(catalog.frames([11], copy=False))
            self.assertIs(shared, catalog._frames[11])
            self.assertEqual(digests.call_count, 1)
        self.assertEqual(self.requests, [(11,)])
        self.assertEqual(catalog.stats, {'frames_parsed': 1, 'frame_reads': 3})
        self.assert_closed()

    def test_generator_parses_only_consumed_explicit_frames_and_closes_before_yield(self):
        catalog = get_static_game(self.path, self.expected)
        frames = catalog.frames([11, 12])
        self.assertEqual(catalog.stats['frames_parsed'], 0)
        self.assertEqual(next(frames)['index'], 11)
        self.assertEqual(set(catalog._frames), {11})
        self.assert_closed()
        self.assertEqual(next(frames)['index'], 12)
        self.assertEqual(set(catalog._frames), {11, 12})
        self.assert_closed()
        self.assertEqual(list(catalog.frames([0, 8, 15, 100])), [])
        self.assertEqual(self.requests, [(11,), (12,)])

    def test_default_and_empty_selection_keep_existing_all_gameplay_semantics(self):
        catalog = get_static_game(self.path, self.expected)
        self.assertEqual([f['index'] for f in catalog.frames()], list(range(9, 15)))
        self.assertEqual([f['index'] for f in catalog.frames([])], list(range(9, 15)))
        self.assertEqual(catalog.stats, {'frames_parsed': 6, 'frame_reads': 12})
        self.assert_closed()

    def test_stat_change_reacquires_and_rehashes_without_eager_parsing(self):
        catalog = get_static_game(self.path, self.expected)
        next(catalog.frames([11]))
        self.touch()
        self.assertFalse(catalog.fresh())
        with self.assertRaisesRegex(ValueError, 'reacquire'):
            next(catalog.frames([11]))
        with self.assertRaisesRegex(ValueError, 'reacquire'):
            catalog.candidate_indices((1011, 500))
        with patch.object(static_profile, 'sha256', wraps=sha256) as hashes:
            newer = get_static_game(self.path, self.expected)
            self.assertEqual(hashes.call_count, 1)
        self.assertIsNot(newer, catalog)
        self.assertEqual(newer.stats['frames_parsed'], 0)
        self.assertEqual(next(newer.frames([11]))['index'], 11)
        self.assertEqual(self.requests, [(11,), (11,)])
        self.assert_closed()

    def test_replacement_with_same_size_and_mtime_invalidates_file_identity(self):
        catalog = get_static_game(self.path, self.expected)
        stamp = self.path.stat()
        replacement = self.path.with_suffix('.replacement')
        replacement.write_bytes(self.source)
        os.utime(replacement, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        os.replace(replacement, self.path)
        self.assertFalse(catalog.fresh())
        self.assertIsNot(get_static_game(self.path, self.expected), catalog)
        self.assert_closed()

    def test_changed_non_frame_bytes_still_fail_whole_dat_hash_and_missing_is_not_a_hit(self):
        catalog = get_static_game(self.path, self.expected)
        next(catalog.frames([11]))
        self.path.write_bytes(b'X' + self.source[1:])  # Outside frame metadata/events.
        self.touch()
        with self.assertRaisesRegex(ValueError, 'unsupported DAT'):
            get_static_game(self.path, self.expected)
        self.assertEqual(static_profile._CATALOGS, {})
        self.assert_closed()
        self.path.unlink()
        self.assertFalse(catalog.fresh())
        with self.assertRaises(FileNotFoundError):
            get_static_game(self.path, self.expected)
        with self.assertRaisesRegex(ValueError, 'reacquire'):
            next(catalog.frames([11]))

    def test_wrong_hash_and_parse_failure_close_resources_without_caching_frames(self):
        with self.assertRaisesRegex(ValueError, 'unsupported DAT'):
            StaticGameCatalog(self.path, '0' * 64)
        self.assertEqual(self.requests, [])
        self.assert_closed()
        source = sample_dat(programs={11: b'bad event program'})
        self.path.write_bytes(source)
        catalog = StaticGameCatalog(self.path, sha256(source).hexdigest())
        with self.assertRaises(ValueError):
            next(catalog.frames([11]))
        self.assertEqual(catalog._frames, {})
        self.assertEqual(catalog.stats, {'frames_parsed': 0, 'frame_reads': 0})
        self.assert_closed()

    def test_stat_changes_during_hash_or_lazy_parse_are_rejected_and_closed(self):
        def changing_hash(data):
            result = sha256(data)
            self.touch()
            return result
        with patch.object(static_profile, 'sha256', changing_hash):
            with self.assertRaisesRegex(ValueError, 'reacquire'):
                StaticGameCatalog(self.path, self.expected)
        self.assert_closed()
        catalog = get_static_game(self.path, self.expected)
        def changing_digest(groups):
            self.touch()
            return digest(groups)
        with patch.object(static_profile, 'digest', changing_digest):
            with self.assertRaisesRegex(ValueError, 'reacquire'):
                next(catalog.frames([11]))
        self.assertEqual(catalog._frames, {})
        self.assertEqual(catalog.stats['frames_parsed'], 0)
        self.assert_closed()


if __name__ == '__main__':
    unittest.main()
