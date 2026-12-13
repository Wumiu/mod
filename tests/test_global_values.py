import struct
import unittest

from tools.global_values import observe, owner_chain, verify_profile, EXE_SHA256, GETTER_PREFIX, GETTER_RVA


class Memory:
    def __init__(self):
        self.blocks = {}
        self.reads = []

    def read(self, address, count):
        self.reads.append((address, count))
        for base, data in self.blocks.items():
            if base <= address and address + count <= base + len(data):
                return bytes(data[address - base:address - base + count])
        return None

    def app(self, address, parent=0, shared=0, count=2, array=0x50000):
        data = bytearray(0x26C)
        struct.pack_into('<I', data, 0x1A8, parent)
        struct.pack_into('<I', data, 0x24C, shared)
        struct.pack_into('<II', data, 0x264, count, array)
        self.blocks[address] = data


class GlobalsTests(unittest.TestCase):
    def fixture(self):
        memory = Memory()
        rh = bytearray(0xD4)
        struct.pack_into('<II', rh, 0x18, 0x20000, 0x60000)
        memory.blocks[0x10000] = rh
        memory.app(0x20000, 0x30000, 1, 0, 0)
        memory.app(0x30000)
        memory.blocks[0x50000] = struct.pack('<IIdIId', 0, 0, 0., 2, 0, 311.5)
        struct.pack_into('<i', memory.blocks[0x10000], 0xD0, 10)
        return memory

    def test_shared_child_resolves_owner_and_preserves_tagged_double(self):
        result = observe(self.fixture(), 0x10000, [1])
        self.assertEqual([x['app'] for x in result['owner_chain']], [0x20000, 0x30000])
        self.assertEqual(result['values'][0]['value'], 311.5)
        self.assertFalse(result['atomic_snapshot'])

    def test_unshared_child_does_not_follow_parent(self):
        memory = self.fixture()
        memory.app(0x20000, 0x30000, 0)
        self.assertEqual(len(owner_chain(memory, 0x20000)), 1)

    def test_cycles_and_unreadable_parent_fail_closed(self):
        memory = self.fixture()
        memory.app(0x30000, 0x20000, 1)
        with self.assertRaises(ValueError):
            owner_chain(memory, 0x20000)
        memory.app(0x30000, 0x80000, 1)
        with self.assertRaises(ValueError):
            owner_chain(memory, 0x20000)

    def test_out_of_range_index_never_reads_or_expands_array(self):
        memory = self.fixture()
        with self.assertRaises(ValueError):
            observe(memory, 0x10000, [2])
        self.assertFalse(any(0x50000 <= a < 0x60000 for a, n in memory.reads))

    def test_relocated_array_discards_observation(self):
        memory = self.fixture()
        original = memory.read
        def read(address, count):
            result = original(address, count)
            if address == 0x50010:
                struct.pack_into('<I', memory.blocks[0x30000], 0x268, 0x70000)
            return result
        memory.read = read
        with self.assertRaisesRegex(ValueError, 'changed'):
            observe(memory, 0x10000, [1])

    def test_build_and_live_code_are_both_checked(self):
        memory = Memory()
        metadata = {'image_sha256': EXE_SHA256,
                    'modules': [{'name': 'Blood root.exe', 'base': 0x710000}]}
        memory.blocks[0x710000 + GETTER_RVA] = GETTER_PREFIX
        self.assertEqual(verify_profile(memory, metadata)['live_base'], 0x710000)
        metadata['image_sha256'] = '0' * 64
        with self.assertRaises(ValueError):
            verify_profile(memory, metadata)
        metadata['image_sha256'] = EXE_SHA256
        memory.blocks[0x710000 + GETTER_RVA] = bytes(len(GETTER_PREFIX))
        with self.assertRaises(ValueError):
            verify_profile(memory, metadata)


if __name__ == '__main__':
    unittest.main()
