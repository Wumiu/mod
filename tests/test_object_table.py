import struct
import unittest

from tools.object_table import enumerate_table
from tests.test_global_values import Memory


class ObjectTableTests(unittest.TestCase):
    def fixture(self):
        memory = Memory()
        rh = bytearray(0x127C)
        struct.pack_into('<II', rh, 0x18, 0x20000, 0x30000)
        struct.pack_into('<II', rh, 0x3C, 1, 2)
        struct.pack_into('<I', rh, 0x1278, 0x40000)
        memory.blocks[0x10000] = rh
        memory.blocks[0x40000] = struct.pack('<4I', 0, 0, 0x50000, 0x401000)
        obj = bytearray(0x88)
        struct.pack_into('<h', obj, 0, 1)
        struct.pack_into('<II', obj, 4, 0x300, 0x10000)
        struct.pack_into('<h', obj, 0x12, 122)
        struct.pack_into('<H', obj, 0x1A, 2)
        struct.pack_into('<I', obj, 0x44, 0x60000)
        memory.blocks[0x50000] = obj
        return memory

    def test_real_slot_and_generation_are_retained(self):
        result = enumerate_table(self.fixture(), 0x10000)
        self.assertEqual(len(result['objects']), 1)
        self.assertEqual(result['objects'][0]['creation_id'], 2)
        self.assertEqual(result['objects'][0]['table_slot'], 1)
        self.assertTrue(result['table_stable'])
        self.assertFalse(result['atomic_snapshot'])

    def test_wrong_slot_cross_context_or_destroyed_header_is_rejected(self):
        for offset, fmt, value in ((0, '<h', 0), (8, '<I', 0x70000), (0x7C, '<H', 1)):
            memory = self.fixture()
            struct.pack_into(fmt, memory.blocks[0x50000], offset, value)
            result = enumerate_table(memory, 0x10000)
            self.assertEqual(result['objects'], [])
            self.assertEqual(len(result['rejected']), 1)

    def test_excessive_capacity_is_refused_before_pool_read(self):
        memory = self.fixture()
        struct.pack_into('<I', memory.blocks[0x10000], 0x40, 1000000)
        with self.assertRaises(ValueError):
            enumerate_table(memory, 0x10000)
        self.assertFalse(any(a == 0x40000 for a, n in memory.reads))

    def test_table_mutation_is_reported(self):
        memory = self.fixture()
        original = memory.read
        calls = 0
        def read(address, count):
            nonlocal calls
            if address == 0x40000:
                calls += 1
                if calls == 2:
                    return bytes(count)
            return original(address, count)
        memory.read = read
        self.assertFalse(enumerate_table(memory, 0x10000)['table_stable'])


if __name__ == '__main__':
    unittest.main()
