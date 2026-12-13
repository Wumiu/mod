import struct
import unittest
from tools.event_scopes import decode_scope


class NativeChildScopeTests(unittest.TestCase):
    def groups(self):return [{'runtime_offset':0,'conditions':[{'runtime_offset':16},{'runtime_offset':40}]},
                             {'runtime_offset':100,'conditions':[{'runtime_offset':116}]}]
    def read(self,raw):
        def read(address,n):
            if address<1000 or address+n>1000+len(raw):raise ValueError('unreadable')
            return raw[address-1000:address-1000+n]
        return read
    def test_original_or_branches_keep_the_same_group_with_distinct_condition_entries(self):
        raw=struct.pack('<8i',0,16,0,40,100,116,-1,-1)
        rows=decode_scope(self.read(raw),1000,0,self.groups())
        self.assertEqual([r['group_offset'] for r in rows],[0,0,100])
        self.assertEqual([r['condition_offset'] for r in rows],[16,40,116])
    def test_out_of_program_and_mid_parameter_offsets_are_rejected(self):
        for row in [(1000,1016),(0,17),(-1,0)]:
            with self.assertRaises(ValueError):decode_scope(self.read(struct.pack('<2i',*row)),1000,0,self.groups())
    def test_missing_terminator_cannot_read_forever_or_infer_a_fallback_scope(self):
        raw=struct.pack('<4i',0,16,0,16)
        with self.assertRaises(ValueError):decode_scope(self.read(raw),1000,0,self.groups(),limit=2)
        for offset in [-1,3,20000000]:
            with self.assertRaises(ValueError):decode_scope(self.read(raw),1000,offset,self.groups())


if __name__=='__main__':unittest.main()
