"""Inspect original numeric save sources using read-only process memory.

External reads are not atomic. No save handler, native function, hook, window,
input, game launch or process mutation is used by this inspector.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import struct
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.fusion_chunks import GameFile
from tools.gameplay_frames import match_live_frame
from tools.global_values import read_exact, owner_chain, context
from tools.native_profile import DAT_SHA256, verify_native_profile
from tools.object_table import enumerate_table
from tools.progress_profile import configuration
from tools.progress_wire import validate, pack


def numeric(process, address, count):
    if not 1 <= count <= 8192: raise ValueError('numeric save array exceeds bound')
    raw=read_exact(process,address,count*16);entries=[]
    for i in range(count):
        tag,=struct.unpack_from('<I',raw,i*16)
        if tag not in (0,2):raise ValueError('refuse owned/string numeric value')
        value=struct.unpack_from('<i' if tag==0 else '<d',raw,i*16+8)[0]
        if value!=0 or tag==2:entries.append([i,tag,value])
    return entries


def observe(process,rh,frame,members):
    before=context(process,rh)
    cfg=configuration(process,rh,members,frame['events']['groups'])
    owner=owner_chain(process,before['app'])[-1]
    arrays=[{'key':'globals','count':owner['count'],'entries':numeric(process,owner['array'],owner['count'])}]
    stores=[]
    for item in cfg['objects']:
        r=item['record'];offset,=struct.unpack('<I',read_exact(process,r['addr']+0x80,4))
        if offset<0x88 or offset+8>r['size']:raise ValueError('invalid save-object value offset')
        array,count=struct.unpack('<II',read_exact(process,r['addr']+offset,8))
        stores.append((r['addr']+offset,array,count))
        arrays.append({'key':item['key'],'count':count,'entries':numeric(process,array,count)})
    after=context(process,rh)
    if before['app']!=after['app'] or before['frame']!=after['frame'] or after['loop']<before['loop']:
        raise ValueError('native context changed during save-source read')
    if owner_chain(process,before['app'])[-1]!=owner:
        raise ValueError('native globals storage changed during read')
    for address,array,count in stores:
        if read_exact(process,address,8)!=struct.pack('<II',array,count):
            raise ValueError('native object numeric storage changed during read')
    model=validate({'schema':1,'dat':DAT_SHA256,'resource':frame['index'],'tick':before['loop'],'arrays':arrays})
    return model,cfg


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--pid',type=int)
    parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    if args.output.exists():parser.error('retained evidence already exists')
    from tools.capture_evidence import find_pid,process_metadata
    from tools.windows_process import WindowsProcess
    from tools.local_player_probe import discover_player_context
    with WindowsProcess(args.pid or find_pid('Blood root.exe'))as process,GameFile(ROOT/'Blood root.dat')as game:
        profile=verify_native_profile(process,process_metadata(process))
        if hashlib.sha256(game.data).hexdigest()!=DAT_SHA256:raise ValueError('unsupported DAT')
        rh=discover_player_context(process);frame,_,_=match_live_frame(process,rh,game)
        pool=enumerate_table(process,rh)
        if not pool['context_stable']:raise ValueError('native table is unstable')
        model,cfg=observe(process,rh,frame,pool['objects'])
    wire=pack(model)
    report={'schema':'bloodroot.native_save_sources.v1','created_at':datetime.now(timezone.utc).isoformat(),
            'profile':profile,'source_bindings':cfg['columns'],'snapshot':model,'wire':wire,
            'game_instrumented':False,'memory_written':False,'save_written':False,'atomic_snapshot':False,
            'limits':['Numeric serialization sources do not establish independent inventory ownership or full ability reuse.']}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x',encoding='utf-8')as stream:json.dump(report,stream,ensure_ascii=True,separators=(',',':'))
    print(json.dumps({'output':str(args.output),'arrays':[{k:a[k]for k in ('key','count')}for a in model['arrays']],
                      'compressed_bytes':len(wire['data'])}))


if __name__=='__main__':main()
