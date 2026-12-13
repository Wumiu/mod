import struct
import unittest

from tools.player_state import decode_lives, observe_lives
from tests.test_global_values import Memory


class PlayerStateTests(unittest.TestCase):
    def fixture(self):
        memory = Memory()
        rh = bytearray(0xD4)
        struct.pack_into('<II', rh, 0x18, 0x20000, 0x30000)
        memory.blocks[0x10000] = rh
        app = bytearray(0x25C)
        struct.pack_into('<I', app, 0x258, 0x40000)
        memory.blocks[0x20000] = app
        memory.blocks[0x40000] = struct.pack('<4i', -312, -301, -1, 0)
        return memory

    def test_inverted_signed_integer_lives_and_zero(self):
        values = decode_lives(struct.pack('<4i', -312, -301, -1, 0))
        self.assertEqual([x['value'] for x in values], [311, 300, 0, -1])
        with self.assertRaises(ValueError):
            decode_lives(bytes(15))

    def test_observation_uses_native_app_array(self):
        result = observe_lives(self.fixture(), 0x10000)
        self.assertEqual(result['array'], 0x40000)
        self.assertEqual(result['native_lives'][0]['value'], 311)
        self.assertFalse(result['atomic_snapshot'])

    def test_relocated_array_is_not_returned_as_a_valid_observation(self):
        memory = self.fixture()
        original = memory.read
        def read(address, count):
            result = original(address, count)
            if address == 0x40000:
                struct.pack_into('<I', memory.blocks[0x20000], 0x258, 0x50000)
            return result
        memory.read = read
        with self.assertRaisesRegex(ValueError, 'changed'):
            observe_lives(memory, 0x10000)


if __name__ == '__main__':
    unittest.main()
