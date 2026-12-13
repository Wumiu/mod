import copy
import unittest

from tools.runtime_map import digest, opcode_changes


class ProgramMapTests(unittest.TestCase):
    def fixture(self):
        return [{'size': 60, 'flags': 0, 'conditions': [{'size': 20, 'type': 2,
                'opcode': -41, 'oi': 122, 'oi_list': 0, 'offset': 100,
                'parameters': [{'code': 22, 'raw_hex': '00000000'}]}],
                 'actions': [{'size': 24, 'type': 2, 'opcode': 31, 'oi': 727,
                'oi_list': 0, 'offset': 120, 'parameters': []}]}]

    def test_runtime_offsets_flags_and_oilist_do_not_create_a_different_shape(self):
        original = self.fixture()
        runtime = copy.deepcopy(original)
        runtime[0]['flags'] = 0x1440
        runtime[0]['conditions'][0].update(offset=2000, oi_list=45)
        self.assertEqual(digest(original), digest(runtime))
        self.assertEqual(opcode_changes(original, runtime), [])

    def test_dispatch_rewrite_is_reported_not_silently_called_exact(self):
        original = self.fixture()
        runtime = copy.deepcopy(original)
        runtime[0]['conditions'][0]['opcode'] = -52
        self.assertEqual(digest(original), digest(runtime))
        changes = opcode_changes(original, runtime)
        self.assertEqual(len(changes), 1)
        self.assertEqual((changes[0]['source_opcode'], changes[0]['runtime_opcode']), (-41, -52))

    def test_object_and_parameter_shape_changes_cannot_match(self):
        original = self.fixture()
        for field, value in (('oi', 123), ('size', 22), ('type', 3)):
            runtime = copy.deepcopy(original)
            runtime[0]['conditions'][0][field] = value
            self.assertNotEqual(digest(original), digest(runtime))
            with self.assertRaises(ValueError):
                opcode_changes(original, runtime)
        runtime = copy.deepcopy(original)
        runtime[0]['conditions'][0]['parameters'][0]['code'] = 23
        self.assertNotEqual(digest(original), digest(runtime))


if __name__ == '__main__':
    unittest.main()
