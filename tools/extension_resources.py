"""Read immutable PE32 extension string resources and named exports offline.

No DLL is loaded or executed. Resource IDs are evidence, not automatically
assumed to equal Fusion action/condition/expression opcodes.
"""
import argparse
import hashlib
import json
from pathlib import Path
import struct

if __package__:
    from .native_profile import mapped_pe32
else:
    from native_profile import mapped_pe32


def inspect_extension(path):
    path = Path(path); raw = path.read_bytes()
    if raw[:2] != b'MZ': raise ValueError('not a PE extension')
    pe, = struct.unpack_from('<I', raw, 0x3c)
    preferred, = struct.unpack_from('<I', raw, pe + 24 + 28)
    image = mapped_pe32(raw, preferred)
    export_rva, export_size = struct.unpack_from('<II', raw, pe + 24 + 96)
    resource_rva, resource_size = struct.unpack_from('<II', raw, pe + 24 + 112)

    def span(at, count):
        if at < 0 or count < 0 or at + count > len(image): raise ValueError('PE resource/export exceeds mapped image')
        return image[at:at + count]

    def string(at):
        data = span(at, min(1024, len(image)-at)); end=data.find(0)
        if end < 0: raise ValueError('unterminated PE export name')
        return bytes(data[:end]).decode('ascii')

    exports = []
    if export_size:
        data = span(export_rva,40)
        first, count, names, functions_at, names_at, ordinals_at = struct.unpack_from('<6I',data,16)
        if names > count or count > 65536: raise ValueError('invalid PE export bound')
        functions=struct.unpack('<'+'I'*count,span(functions_at,4*count))
        name_ptrs=struct.unpack('<'+'I'*names,span(names_at,4*names))
        ordinals=struct.unpack('<'+'H'*names,span(ordinals_at,2*names))
        for name_at, index in zip(name_ptrs,ordinals):
            if index >= count: raise ValueError('invalid PE named ordinal')
            exports.append({'name':string(name_at),'ordinal':first+index,'rva':functions[index]})
    resources=[]; seen=set()
    def walk(offset, ancestry=()):
        if len(ancestry)>3 or offset in seen: raise ValueError('cyclic or overly deep PE resources')
        seen.add(offset)
        if not 0<=offset<=resource_size-16: raise ValueError('resource directory exceeds section')
        named,ids=struct.unpack_from('<HH',span(resource_rva+offset+12,4))
        if named+ids>65536 or offset+16+8*(named+ids)>resource_size: raise ValueError('invalid resource entry bound')
        for n in range(named+ids):
            key,value=struct.unpack('<II',span(resource_rva+offset+16+8*n,8))
            if key&0x80000000:
                at=resource_rva+(key&0x7fffffff);length,=struct.unpack('<H',span(at,2))
                key=bytes(span(at+2,2*length)).decode('utf-16le')
            if value&0x80000000: walk(value&0x7fffffff,ancestry+(key,))
            else:
                if value+16>resource_size: raise ValueError('resource data entry exceeds section')
                at,size=struct.unpack_from('<II',span(resource_rva+value,16))
                data=span(at,size);entry={'path':list(ancestry+(key,)),'rva':at,'bytes':size}
                if ancestry and ancestry[0]==6:
                    cursor=0;strings=[]
                    for i in range(16):
                        if cursor+2>len(data): raise ValueError('truncated PE string block')
                        length,=struct.unpack_from('<H',data,cursor);cursor+=2
                        if cursor+2*length>len(data): raise ValueError('truncated PE Unicode string')
                        if length: strings.append({'id':(ancestry[1]-1)*16+i,'text':bytes(data[cursor:cursor+2*length]).decode('utf-16le')})
                        cursor+=2*length
                    entry['strings']=strings
                resources.append(entry)
        seen.remove(offset)
    if resource_size: walk(0)
    return {'schema':'bloodroot.extension_resources.v1','path':str(path),'sha256':hashlib.sha256(raw).hexdigest(),
            'exports':exports,'resources':resources,'module_executed':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('module',type=Path);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists():parser.error('evidence already exists')
    report=inspect_extension(args.module);args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x',encoding='utf-8') as stream:json.dump(report,stream,ensure_ascii=True,indent=2)
    print(json.dumps({'output':str(args.output),'exports':len(report['exports']),
        'strings':sum(len(r.get('strings',[])) for r in report['resources'])}))


if __name__=='__main__':main()
