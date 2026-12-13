import base64
import copy
import hashlib
import json
from pathlib import Path
import unittest
import zlib
from tools.native_profile import DAT_SHA256
from tools.progress_wire import KEYS, MAX_RAW, pack, unpack, validate
from tools.progress_profile import save_columns
from tools.fusion_chunks import GameFile


def fixture():
    return {'schema': 1, 'dat': DAT_SHA256, 'resource': 9, 'tick': 60,
            'arrays': [{'key': k, 'count': 8, 'entries': [[0, 0, -3], [4, 2, 1.25]]} for k in sorted(KEYS)]}


class ProgressWireTests(unittest.TestCase):
    def test_numeric_snapshot_survives_compression_without_addresses_or_strings(self):
        value = fixture(); wire = pack(value)
        self.assertEqual(unpack(wire, 9), value)
        self.assertNotIn('entries', wire)
        with self.assertRaises(ValueError): unpack(wire, 10)

    def test_rejects_owned_types_duplicate_or_unbounded_values(self):
        for change in [lambda p: p['arrays'][0]['entries'].append([4, 0, 3]),
                       lambda p: p['arrays'][0]['entries'].__setitem__(0, [0, 1, 3]),
                       lambda p: p['arrays'][0]['entries'].__setitem__(0, [0, 0, 2**31]),
                       lambda p: p['arrays'][0]['entries'].__setitem__(0, [0, 2, float('nan')]),
                       lambda p: p['arrays'][0].__setitem__('count', 0),
                       lambda p: p['arrays'].__setitem__(0, copy.deepcopy(p['arrays'][1])),
                       lambda p: p.__setitem__('pointer', 123),
                       lambda p: p.__setitem__('resource', True)]:
            value = fixture(); change(value)
            with self.assertRaises(ValueError): validate(value)

    def test_decompression_bombs_trailing_members_and_checksum_are_rejected(self):
        wire = pack(fixture())
        for payload in [zlib.compress(b' ' * (MAX_RAW + 1)),
                        base64.b64decode(wire['data']) + zlib.compress(b'{}'), b'invalid']:
            with self.assertRaises(ValueError): unpack({**wire, 'data': base64.b64encode(payload).decode()})
        with self.assertRaises(ValueError): unpack({**wire, 'sha256': '0'*64})

    def test_duplicate_json_keys_are_not_hidden_by_decompression(self):
        raw=b'{"schema":1,"schema":1}'
        wire={'schema':1,'codec':'zlib-base64','sha256':hashlib.sha256(raw).hexdigest(),
              'data':base64.b64encode(zlib.compress(raw)).decode()}
        with self.assertRaises(ValueError): unpack(wire)

    @unittest.skipUnless((Path(__file__).resolve().parents[1]/'Blood root.dat').exists(), 'immutable local DAT absent')
    def test_native_serialization_sources_are_proven_in_all_six_regions(self):
        with GameFile(Path(__file__).resolve().parents[1]/'Blood root.dat') as game:
            for frame in game.frames(range(9, 15)):
                columns=save_columns(frame['events']['groups'])
                self.assertEqual(columns['warps'],1452)
                self.assertEqual(columns['markers'],1986)
                self.assertEqual(columns['status'],1597)
                self.assertIsNone(columns['globals'])
                self.assertIn(columns['switches'],(1806,2186,2542,3148,3378))


if __name__ == '__main__': unittest.main()
