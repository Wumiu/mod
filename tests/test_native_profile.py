import struct
import unittest
from tools.native_profile import mapped_pe32


def fixture():
    source = bytearray(0x400)
    source[:2] = b'MZ'
    struct.pack_into('<I', source, 0x3C, 0x80)
    source[0x80:0x84] = b'PE\0\0'
    struct.pack_into('<HH', source, 0x84, 0x14C, 1)
    struct.pack_into('<H', source, 0x94, 0xE0)
    optional = 0x98
    struct.pack_into('<H', source, optional, 0x10B)
    struct.pack_into('<I', source, optional + 28, 0x400000)
    struct.pack_into('<II', source, optional + 56, 0x2000, 0x200)
    struct.pack_into('<I', source, optional + 92, 16)
    struct.pack_into('<II', source, optional + 136, 0x1100, 12)
    section = optional + 0xE0
    struct.pack_into('<IIII', source, section + 8, 0x1000, 0x1000, 0x200, 0x200)
    struct.pack_into('<I', source, 0x220, 0x401234)
    struct.pack_into('<IIHH', source, 0x300, 0x1000, 12, 0x3020, 0)
    return source


class NativeProfileTests(unittest.TestCase):
    def test_relocated_private_copy(self):
        original = fixture()
        image = mapped_pe32(original, 0x950000)
        self.assertEqual(struct.unpack_from('<I', image, 0x1020)[0], 0x951234)
        self.assertEqual(struct.unpack_from('<I', original, 0x220)[0], 0x401234)

    def test_negative_delta(self):
        image = mapped_pe32(fixture(), 0x100000)
        self.assertEqual(struct.unpack_from('<I', image, 0x1020)[0], 0x101234)

    def test_bad_header_and_truncation(self):
        for length in (0, 2, 63, 100, 300, 0x310):
            with self.subTest(length=length), self.assertRaises(ValueError):
                mapped_pe32(fixture()[:length], 0x950000)
        source = fixture(); struct.pack_into('<H', source, 0x84, 0x8664)
        with self.assertRaises(ValueError): mapped_pe32(source, 0x950000)

    def test_bad_section_bounds(self):
        source = fixture(); struct.pack_into('<I', source, 0x98 + 0xE0 + 12, 0x1FFF)
        with self.assertRaises(ValueError): mapped_pe32(source, 0x950000)

    def test_bad_relocation_blocks(self):
        for size in (0, 7, 9, 14):
            source = fixture(); struct.pack_into('<I', source, 0x304, size)
            with self.subTest(size=size), self.assertRaises(ValueError):
                mapped_pe32(source, 0x950000)

    def test_reject_duplicate_unsupported_and_out_of_bounds_relocations(self):
        for first, second in ((0x3020, 0x3020), (0xA020, 0), (0x3FFF, 0), (0x3100, 0)):
            source = fixture(); struct.pack_into('<HH', source, 0x308, first, second)
            with self.subTest(first=first, second=second), self.assertRaises(ValueError):
                mapped_pe32(source, 0x950000)

    def test_no_relocations_only_at_preferred_base(self):
        source = fixture(); struct.pack_into('<II', source, 0x98 + 136, 0, 0)
        self.assertEqual(len(mapped_pe32(source, 0x400000)), 0x2000)
        with self.assertRaises(ValueError): mapped_pe32(source, 0x950000)


if __name__ == '__main__': unittest.main()
