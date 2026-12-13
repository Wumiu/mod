"""Build-locked static DAT profiles, separate from native runtime bindings.

The disk cache contains only source-derived JSON. Process addresses, object
identities and native epochs are deliberately rejected. A second in-memory
catalog parses each gameplay frame once per coordinator/worker process.
"""
from copy import deepcopy
from contextlib import contextmanager, suppress
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import threading
import time

from tools.fusion_chunks import GameFile
from tools.gameplay_frames import GAMEPLAY_FRAMES, binary_signature, frame_dimensions
from tools.runtime_map import digest

SCHEMA = 'bloodroot.static_profile_cache.v1'
RUNTIME_KEYS = {'addr', 'address', 'body', 'frame', 'global_owner', 'pid', 'process',
                'process_started_100ns', 'program', 'runheader', 'visual'}
SOURCE_FILES = (
    'coop/static_profile.py', 'tools/fusion_chunks.py', 'tools/runtime_map.py',
    'tools/gameplay_frames.py', 'tools/spawn_catalog.py', 'tools/role_trial_profile.py',
    'tools/role_effect_profile.py', 'tools/interest_profile.py', 'tools/target_profile.py',
    'tools/enemy_target_profile.py', 'tools/world_fact_guard.py', 'tools/shared_grant_profile.py', 'tools/progress_profile.py',
    'tools/character_profile.py', 'tools/encounter_profile.py','tools/encounter_dependencies.py','tools/role_restoration_profile.py','tools/event_scopes.py',
    'tools/enemy_provenance_profile.py','tools/family_evidence_profile.py','tools/wave_spawner_profile.py','tools/normal_boss_profile.py','tools/save_guard_profile.py','tools/data/enemy_families.json','tools/data/reward_inventory.json',
)


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False)


def source_fingerprint(root):
    root = Path(root)
    result = sha256()
    for name in SOURCE_FILES:
        path = root / name
        result.update(name.encode('utf-8') + b'\0' + path.read_bytes() + b'\0')
    return result.hexdigest()


def _reject_runtime(value, path='$'):
    if isinstance(value, dict):
        for key, row in value.items():
            if key in RUNTIME_KEYS:
                raise ValueError('runtime binding leaked into static profile at ' + path + '.' + key)
            _reject_runtime(row, path + '.' + str(key))
    elif isinstance(value, list):
        for index, row in enumerate(value):
            _reject_runtime(row, path + '[' + str(index) + ']')


def _stat_key(stat):
    # Include file identity as well as timestamps to notice atomic replacements.
    # On Python 3.12+ Windows, os.stat().st_ctime_ns is CreationTime while
    # os.fstat().st_ctime_ns is ChangeTime; st_birthtime_ns matches across both.
    birth = getattr(stat, 'st_birthtime_ns', stat.st_ctime_ns)
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, birth)


class StaticGameCatalog:
    """Hash-verified resources 9..14, parsed lazily with caller-owned copies.

    No file or mmap survives construction or a frame read. A stale catalog must
    be reacquired through get_static_game, which verifies the entire DAT again.
    """

    def __init__(self, path, expected_sha256):
        self.path = Path(path).resolve()
        self._frames = {}
        self._lock = threading.RLock()
        self.stats = {'frames_parsed': 0, 'frame_reads': 0}
        with GameFile(self.path) as game:
            self.stat = _stat_key(os.fstat(game.file.fileno()))
            actual = sha256(game.data).hexdigest()
            if actual != expected_sha256:
                raise ValueError('unsupported DAT')
            self.dat_sha256 = actual
            self.build = game.build
            self.objects = deepcopy(game.objects)
            self._dimensions = frame_dimensions(game)
            self._require_fresh(game)

    def fresh(self):
        try:
            return _stat_key(self.path.stat()) == self.stat
        except OSError:
            return False

    def _require_fresh(self, game=None):
        if (not self.fresh() or
                (game is not None and _stat_key(os.fstat(game.file.fileno())) != self.stat)):
            raise ValueError('static DAT changed; reacquire with get_static_game')

    def candidate_indices(self, dimensions):
        """Return dimension candidates without parsing any event programs."""
        self._require_fresh()
        dimensions = tuple(dimensions)
        return tuple(index for index, size in self._dimensions.items() if size == dimensions)

    @contextmanager
    def raw_game(self):
        """Short-lived verified GameFile for raw chunk reads, never retained.

        Compilers that need undecoded container bytes (object-common banks, the
        raw event program) borrow the cached parsed frame for structure and open
        this only for the bytes, so a cold build still avoids a second parse.
        """
        self._require_fresh()
        with GameFile(self.path) as game:
            self._require_fresh(game)
            yield game
            self._require_fresh(game)

    def frames(self, indices=None, include_instances=False, copy=True):
        selected = GAMEPLAY_FRAMES if not indices else indices
        for index in selected:
            with self._lock:
                self._require_fresh()
                if index not in self._dimensions:
                    continue
                if index not in self._frames:
                    with GameFile(self.path) as game:
                        self._require_fresh(game)
                        frame = next(game.frames([index], include_instances=True))
                        frame['_static_digest'] = digest(frame['events']['groups'])
                        frame['_binary_sig'] = binary_signature(frame['events']['groups'])
                        self._require_fresh(game)
                    # Close the mapping before caching/yielding, even if the caller
                    # stops consuming this generator after its first frame.
                    self._frames[index] = frame
                    self.stats['frames_parsed'] += 1
                self.stats['frame_reads'] += 1
                # copy=False is an explicit read-only borrow for native matching.
                # Keep instances in the cached frame regardless of this read's flag,
                # as before, so later compilers never need to reparse that resource.
                frame = self._frames[index]
            yield deepcopy(frame) if copy else frame


_CATALOGS = {}


def get_static_game(path, expected_sha256):
    path = Path(path).resolve()
    key = (str(path), expected_sha256)
    cached = _CATALOGS.get(key)
    if cached is not None and cached.fresh():
        return cached
    _CATALOGS.pop(key, None)
    catalog = StaticGameCatalog(path, expected_sha256)
    _CATALOGS[key] = catalog
    return catalog


class StaticProfileCache:
    def __init__(self, root, cache_root, dat_sha256, exe_sha256):
        self.root = Path(root)
        self.cache_root = Path(cache_root)
        self.dat_sha256 = dat_sha256
        self.exe_sha256 = exe_sha256
        self.fingerprint = source_fingerprint(self.root)
        self._verified = {}
        self._pruned = False
        self._lock = threading.RLock()
        self.stats = {'hits': 0, 'misses': 0, 'rebuilt_corrupt': 0, 'writes': 0,
                      'write_failures': 0, 'pruned': 0}

    def prune_stale(self):
        """Remove obsolete static-profile JSON files from older source fingerprints."""
        removed = 0
        if not self.cache_root.is_dir():
            return 0
        marker = ('"generator":"' + self.fingerprint + '"').encode('ascii')
        for item in list(self.cache_root.glob('*.json')):
            try:
                with item.open('rb') as stream:
                    head = stream.read(1024)
                if marker not in head:
                    item.unlink()
                    removed += 1
            except OSError:
                pass
        # A different process can be between closing its file and os.replace.
        abandoned_before = time.time() - 3600
        for pending in list(self.cache_root.glob('*.pending')):
            try:
                if pending.stat().st_mtime < abandoned_before:
                    pending.unlink()
                    removed += 1
            except OSError:
                pass
        self.stats['pruned'] += removed
        self._pruned = True
        return removed

    def _key(self, kind, resource, features):
        if not isinstance(kind, str) or not kind or type(resource) is not int:
            raise ValueError('invalid static profile identity')
        identity = {'schema': SCHEMA, 'dat_sha256': self.dat_sha256,
                    'exe_sha256': self.exe_sha256, 'generator': self.fingerprint,
                    'kind': kind, 'resource': resource, 'features': features}
        return sha256(_canonical(identity).encode('utf-8')).hexdigest(), identity

    def _path(self, key):
        return self.cache_root / (key + '.json')

    def _publish(self, path, encoded):
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + '.' + secrets.token_hex(8) + '.pending')
        stream = temporary.open('xb')
        try:
            with stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            # Windows readers may briefly deny replacement of the destination.
            for attempt in range(4):
                try:
                    os.replace(temporary, path)
                    return
                except OSError as error:
                    if attempt == 3 or not (isinstance(error, PermissionError) or
                                            getattr(error, 'winerror', None) in (5, 32, 33)):
                        raise
                    time.sleep(0.01 * (2 ** attempt))
        finally:
            with suppress(OSError):
                temporary.unlink()

    def load_or_build(self, kind, resource, features, builder):
        with self._lock:
            key, identity = self._key(kind, resource, features)
            path = self._path(key)
            try:
                stamp = _stat_key(path.stat())
                cached = self._verified.get(key)
                if cached is not None and cached[0] == stamp:
                    self.stats['hits'] += 1
                    return deepcopy(cached[1])
                self._verified.pop(key, None)
                data = json.loads(path.read_text(encoding='utf-8'))
                if _stat_key(path.stat()) != stamp:
                    raise ValueError('static cache changed while reading')
                if not isinstance(data, dict) or set(data) != {'identity', 'payload'} or data['identity'] != identity:
                    raise ValueError('static cache identity differs')
                _reject_runtime(data['payload'])
                # Memoize only validated disk bytes, never a builder-owned object.
                self._verified[key] = (stamp, data['payload'])
                self.stats['hits'] += 1
                return deepcopy(data['payload'])
            except FileNotFoundError:
                pass
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                self.stats['rebuilt_corrupt'] += 1
            self._verified.pop(key, None)
            self.stats['misses'] += 1
            payload = builder()
            _reject_runtime(payload)
            # Validate that the result is bounded, plain JSON before publishing it.
            encoded = _canonical({'identity': identity, 'payload': payload}).encode('utf-8')
            if len(encoded) > 32 * 1024 * 1024:
                raise ValueError('static profile exceeds cache bound')
            try:
                self._publish(path, encoded)
            except OSError:
                # The profile is already validated. Optional disk persistence
                # must never take down a travel worker during initialization.
                self.stats['write_failures'] += 1
            else:
                self.stats['writes'] += 1
                if not self._pruned:
                    with suppress(OSError):
                        self.prune_stale()
            return deepcopy(payload)
