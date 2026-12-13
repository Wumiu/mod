import copy
from hashlib import sha256
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib

from coop.static_profile import StaticGameCatalog
from tools.fusion_chunks import GameFile, INSTANCE_SECTION_TRAILER, chunks, event_groups
from tools.gameplay_frames import GAMEPLAY_FRAMES, frame_dimensions, map_id, match_live_frame, template_profile
from tools.native_profile import DAT_SHA256
from tools.runtime_map import digest


def sample_program(opcode=31):
    condition = struct.pack('<HhhHhBBBBH', 16, 2, -27, 122, 0, 32, 0, 0, 0, 0)
    action = struct.pack('<HhhHhBBBB', 14, 2, opcode, 727, 0, 0, 0, 0, 0)
    raw = struct.pack('<hBBHHII', -(16 + len(condition) + len(action)), 1, 1, 0, 0, 0, 0) + condition + action
    return b'ERev' + struct.pack('<I', len(raw)) + raw + b'<<ER'


def chunk_bytes(kind, payload, flags=0):
    if flags == 1:
        compressed = zlib.compress(payload)
        payload = struct.pack('<II', len(payload), len(compressed)) + compressed
    return struct.pack('<HHI', kind, flags, len(payload)) + payload


def sample_dat(dimensions=None, programs=None):
    """Small valid container exercising the real chunk/header/event parser."""
    dimensions, programs = dimensions or {}, programs or {}
    header = bytes(32) + b'PAMU' + bytes(8) + struct.pack('<I', 295)
    metadata = b''.join(chunk_bytes(kind, ('metadata\0').encode('utf-16le'))
                        for kind in (0x2224, 0x223B, 0x222E))
    objects = (chunk_bytes(0x2253, struct.pack('<HhIII', 122, 2, 0, 0, 0)) +
               chunk_bytes(0x2254, 'player\0'.encode('utf-16le')))
    frames = []
    for index in range(15):
        body = (chunk_bytes(0x7777, b'variable padding' * (index + 1)) +
                chunk_bytes(0x3334, struct.pack('<2I', *dimensions.get(index, (1000 + index, 500))), 1) +
                chunk_bytes(0x3335, ('resource' + str(index) + '\0').encode('utf-16le')) +
                chunk_bytes(0x3338, bytes(4) + INSTANCE_SECTION_TRAILER) +
                chunk_bytes(0x333D, programs.get(index, sample_program(31 + index)), 1))
        frames.append(chunk_bytes(0x3333, body))
    return header + metadata + objects + b''.join(frames)


class FrameProcess:
    def __init__(self, resource=11):
        self.dimensions = (1000 + resource, 500)
        self.raw = sample_program(31 + resource)[8:-4]
        self.program = 0x2000
        self.reads = []

    def read(self, address, count):
        self.reads.append((address, count))
        if address == 0x10a8:
            return struct.pack('<II', *self.dimensions)
        if address == 0x1088:
            return struct.pack('<I', self.program)
        if address == self.program:
            return self.raw[:count]
        return None


class FrameMatchingTests(unittest.TestCase):
    def fixture(self):
        # One condition and one action, with real build-295 event headers.
        program = sample_program()
        raw = program[8:-4]
        groups = event_groups(program)['groups']
        frame = {'index': 10, 'width': 1000, 'height': 500, 'events': {'groups': groups}, 'instances': []}
        class Process:
            def read(self, address, count):
                if address == 0x10a8: return struct.pack('<II', 1000, 500)
                if address == 0x1088: return struct.pack('<I', 0x2000)
                if address == 0x2000: return raw[:count]
                return None
        class Game:
            build = 295
            def fresh(self): return True
            def frames(self, selected, include_instances, copy=True):
                assert copy is False, 'live matching must use the read-only catalog'
                return iter([frame])
        return Process(), Game(), frame

    def test_resource_identity_requires_the_entire_program_not_only_dimensions(self):
        process, game, frame = self.fixture()
        self.assertEqual(match_live_frame(process, 0x1000, game)[0]['index'], 10)
        frame['events']['groups'][0]['conditions'][0]['opcode'] = -28
        with self.assertRaises(ValueError): match_live_frame(process, 0x1000, game)

    def test_ambiguous_resources_are_rejected_before_native_setup(self):
        process, game, frame = self.fixture()
        game.frames = lambda *args, **kwargs: iter([frame, copy.deepcopy(frame)])
        with self.assertRaises(ValueError): match_live_frame(process, 0x1000, game)

    def test_map_identity_has_build_and_resource_and_rejects_non_gameplay(self):
        self.assertNotEqual(map_id(DAT_SHA256, 9), map_id(DAT_SHA256, 10))
        for index in [8, 15, True, '9']:
            with self.assertRaises(ValueError): map_id(DAT_SHA256, index)
        with self.assertRaises(ValueError): map_id('other-build', 9)


class LazyFrameMatchingTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / 'fixture.dat'
        self.path.write_bytes(sample_dat())

    def catalog(self):
        return StaticGameCatalog(self.path, sha256(self.path.read_bytes()).hexdigest())

    def test_metadata_uses_decoded_headers_without_events_or_instances(self):
        self.path.write_bytes(sample_dat(programs={i: b'invalid events' for i in range(15)}))
        with GameFile(self.path) as game, patch.object(GameFile, 'frames', side_effect=AssertionError('eager parse')):
            self.assertEqual(frame_dimensions(game), {i: (1000 + i, 500) for i in GAMEPLAY_FRAMES})
            self.assertEqual(frame_dimensions(game, [11]), {11: (1011, 500)})
            self.assertEqual(frame_dimensions(game, []), {})
            self.assertEqual(len(frame_dimensions(game, None)), 15)

    def test_metadata_rejects_unsupported_or_broken_chunk_headers(self):
        for raw in (chunk_bytes(0x3333, b'encoded', 2),
                    chunk_bytes(0x3333, chunk_bytes(0x3334, b'short')),
                    chunk_bytes(0x3333, chunk_bytes(0x3335, b'no header')),
                    chunk_bytes(0x3333, struct.pack('<HHI', 0x3334, 0, 100))):
            game = SimpleNamespace(data=raw, items=list(chunks(raw, 0, len(raw))), table=None, build=295)
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                frame_dimensions(game, [0])

    def test_plain_gamefile_only_parses_dimension_candidates_without_new_kwargs(self):
        original = GameFile.frames
        requests = []
        def track(game, indices=None, include_instances=False):
            requests.append((tuple(indices), include_instances))
            return original(game, indices, include_instances)
        with GameFile(self.path) as game, patch.object(GameFile, 'frames', track):
            frame, live, program = match_live_frame(FrameProcess(), 0x1000, game)
            self.assertEqual(frame['index'], 11)
            self.assertEqual(digest(live), digest(frame['events']['groups']))
            self.assertEqual(program, 0x2000)
            self.assertEqual(requests, [((11,), True)])
            # Ordinary direct callers still get independent, freshly parsed rows.
            first = next(game.frames([11]))
            first['events']['groups'].clear()
            self.assertTrue(next(game.frames([11]))['events']['groups'])

    def test_no_dimension_candidates_never_invokes_frames_even_for_plain_gamefile(self):
        process = FrameProcess()
        process.dimensions = (1, 1)
        catalog = self.catalog()
        with GameFile(self.path) as plain:
            for game in (catalog, plain):
                with self.subTest(game=type(game).__name__), patch.object(game, 'frames') as frames:
                    with self.assertRaisesRegex(ValueError, 'unique verified'):
                        match_live_frame(process, 0x1000, game)
                    frames.assert_not_called()
        self.assertEqual(catalog.stats['frames_parsed'], 0)
        self.assertFalse(any(address == process.program for address, _ in process.reads))

    def test_catalog_parses_only_candidates_and_revalidates_live_opcodes_on_hits(self):
        game, process = self.catalog(), FrameProcess()
        first = match_live_frame(process, 0x1000, game)[0]
        self.assertEqual(first['index'], 11)
        self.assertEqual(set(game._frames), {11})
        self.assertEqual(game.stats['frames_parsed'], 1)
        self.assertIs(match_live_frame(process, 0x1000, game)[0], first)
        self.assertEqual(game.stats['frames_parsed'], 1)
        process.raw = sample_program(99)[8:-4]  # Same structure, different opcode.
        with self.assertRaisesRegex(ValueError, 'unique verified'):
            match_live_frame(process, 0x1000, game)
        process.raw = process.raw[:-1]
        with self.assertRaises(ValueError):
            match_live_frame(process, 0x1000, game)
        self.assertEqual(game.stats['frames_parsed'], 1)
        self.assertEqual(sum(address == process.program for address, _ in process.reads), 4)
        self.assertNotIn('program', first)
        self.assertNotIn('runheader', first)

    def test_shared_dimensions_parse_every_candidate_and_still_reject_ambiguity(self):
        process = FrameProcess()
        self.path.write_bytes(sample_dat(dimensions={10: process.dimensions},
                                         programs={10: sample_program(42)}))
        game = self.catalog()
        with self.assertRaisesRegex(ValueError, 'unique verified'):
            match_live_frame(process, 0x1000, game)
        self.assertEqual(set(game._frames), {10, 11})
        self.assertEqual(game.stats['frames_parsed'], 2)
        self.assertEqual(game.candidate_indices(process.dimensions), (10, 11))

    def test_same_dimensions_different_opcodes_resolve_unique_resource(self):
        self.path.write_bytes(sample_dat(dimensions={10: (1011, 500)}))
        game = self.catalog()
        self.assertEqual(match_live_frame(FrameProcess(), 0x1000, game)[0]['index'], 11)
        self.assertEqual(game.stats['frames_parsed'], 2)

    def test_live_header_must_remain_stable_and_catalog_must_remain_fresh(self):
        for changing_address in (0x10a8, 0x1088):
            process, game = FrameProcess(), self.catalog()
            original = process.read
            def change(address, count):
                if address == changing_address and any(a == address for a, _ in process.reads):
                    return bytes(count)
                return original(address, count)
            with self.subTest(address=changing_address), patch.object(process, 'read', change):
                with self.assertRaisesRegex(ValueError, 'native resource changed'):
                    match_live_frame(process, 0x1000, game)
        game, process = self.catalog(), FrameProcess()
        match_live_frame(process, 0x1000, game)
        with patch.object(game, 'fresh', return_value=False):
            with self.assertRaisesRegex(ValueError, 'static DAT changed'):
                match_live_frame(process, 0x1000, game)
        original = process.read
        def change_dat(address, count):
            if address == process.program:
                self.path.unlink()
            return original(address, count)
        with patch.object(process, 'read', change_dat):
            with self.assertRaisesRegex(ValueError, 'static DAT changed'):
                match_live_frame(process, 0x1000, game)

    def test_binary_event_verifier_rejects_oi_and_size_tampering(self):
        game, process = self.catalog(), FrameProcess()
        match_live_frame(process, 0x1000, game)
        valid_raw = bytearray(process.raw)
        # Tamper OI inside the first condition (offset 16 + 6)
        tampered_oi = bytearray(valid_raw)
        struct.pack_into('<H', tampered_oi, 16 + 6, 999)
        process.raw = bytes(tampered_oi)
        with self.assertRaisesRegex(ValueError, 'unique verified'):
            match_live_frame(process, 0x1000, game)
        # Tamper group size header
        tampered_sz = bytearray(valid_raw)
        struct.pack_into('<h', tampered_sz, 0, -16)
        process.raw = bytes(tampered_sz)
        with self.assertRaisesRegex(ValueError, 'unique verified'):
            match_live_frame(process, 0x1000, game)


@unittest.skipUnless((Path(__file__).resolve().parents[1] / 'Blood root.dat').exists(), 'local immutable game asset absent')
class OriginalGameplayProfileTests(unittest.TestCase):
    def test_all_six_regions_resolve_their_own_original_movement_and_attack_templates(self):
        with GameFile(Path(__file__).resolve().parents[1] / 'Blood root.dat') as game:
            dimensions = frame_dimensions(game)
            rows = [template_profile(f, game.objects) for f in game.frames(GAMEPLAY_FRAMES, include_instances=True)]
        self.assertEqual(dimensions, {r['frame_resource']: (r['width'], r['height']) for r in rows})
        self.assertEqual([r['frame_resource'] for r in rows], list(range(9, 15)))
        self.assertEqual([r['platform_oi'] for r in rows], [703, 124, 2265, 2712, 2923, 2923])
        self.assertEqual([r['root_hfii'] for r in rows], [6136, 4189, 6796, 5731, 6372, 884])
        self.assertEqual(len({r['event_digest'] for r in rows}), 6)
        self.assertTrue(all(r['guide_hfii'] is not None for r in rows))


if __name__ == '__main__': unittest.main()
