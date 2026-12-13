"""Recover build-295 child-event scopes from verified native index lists.

System action 43 stores the current action. The interpreter uses its relocated
parameter (+18) as an offset into RH+7c and executes (group,condition) pairs.
System condition -42 is the false end marker; -43 restores a parent selection.
This reader never executes, duplicates or classifies these groups as private.
"""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.fusion_chunks import GameFile
from tools.gameplay_frames import match_live_frame
from tools.global_values import read_exact
from tools.native_profile import DAT_SHA256,verify_native_profile
from tools.runtime_map import digest


def decode_scope(read, table, offset, groups, limit=65536, boundaries=None):
    if type(offset) is not int or offset<0 or offset>16*1024*1024 or offset%4:
        raise ValueError('invalid native child-list offset')
    if boundaries is None:boundaries={g['runtime_offset']:{e['runtime_offset']for e in g['conditions']}for g in groups}
    rows=[]
    for i in range(limit):
        group,condition=struct.unpack('<ii',read(table+offset+i*8,8))
        if group==-1:
            if condition!=-1:raise ValueError('invalid native child-list terminator')
            return rows
        if group not in boundaries:raise ValueError('child list points outside the verified event program')
        if condition not in boundaries[group]:
            raise ValueError('child list does not point to a verified condition boundary')
        rows.append({'group_offset':group,'condition_offset':condition})
    raise ValueError('native child scope exceeds its iteration bound')


def read_scopes(process,runheader,frame,program):
    table,=struct.unpack('<I',read_exact(process,runheader+0x7c,4))
    normal,=struct.unpack('<I',read_exact(process,runheader+0x84,4))
    groups=frame['events']['groups'];numbers={g['runtime_offset']:i for i,g in enumerate(groups)}
    boundaries={g['runtime_offset']:{e['runtime_offset']for e in g['conditions']}for g in groups}
    scopes=[];cache={}
    for number,group in enumerate(groups):
        for action in group['actions']:
            if action['type']!=-1 or action['opcode']!=43:continue
            offset,=struct.unpack('<I',read_exact(process,program+action['runtime_offset']+18,4))
            if offset not in cache:cache[offset]=decode_scope(lambda p,n:read_exact(process,p,n),table,offset,groups,boundaries=boundaries)
            children=[{**row,'group':numbers[row['group_offset']]} for row in cache[offset]]
            scopes.append({'parent_group':number,'action_offset':action['runtime_offset'],'index_offset':offset,
                'selection_objects':[o for p in action['parameters'] for o in p.get('selection_objects',[])],
                'children':children})
    normal_roots=decode_scope(lambda p,n:read_exact(process,p,n),normal,0,groups,boundaries=boundaries) if normal else []
    normal_roots=[{**row,'group':numbers[row['group_offset']]}for row in normal_roots]
    if (struct.unpack('<I',read_exact(process,runheader+0x7c,4))[0]!=table
        or struct.unpack('<I',read_exact(process,runheader+0x84,4))[0]!=normal
        or struct.unpack('<I',read_exact(process,runheader+0x88,4))[0]!=program):
        raise ValueError('native program ownership changed during scope recovery')
    return {'frame_resource':frame['index'],'event_digest':digest(groups),'scopes':scopes,'unique_child_lists':len(cache),
            'normal_roots':normal_roots,'normal_root_entries':len(normal_roots),
            'covered_child_groups':len({r['group']for s in scopes for r in s['children']}),
            'private_ownership_inferred':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--pid',type=int)
    parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    if args.output.exists():parser.error('evidence already exists')
    from tools.capture_evidence import find_pid,process_metadata
    from tools.windows_process import WindowsProcess
    from tools.local_player_probe import discover_player_context
    with WindowsProcess(args.pid or find_pid('Blood root.exe')) as process,GameFile(ROOT/'Blood root.dat') as game:
        metadata=process_metadata(process);profile=verify_native_profile(process,metadata)
        if hashlib.sha256(game.data).hexdigest()!=DAT_SHA256:raise ValueError('unsupported DAT')
        rh=discover_player_context(process);frame,_,program=match_live_frame(process,rh,game)
        result={'schema':'bloodroot.native_child_scopes.v1','dat_sha256':DAT_SHA256,'profile':profile,
                'graph':read_scopes(process,rh,frame,program),'game_instrumented':False}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x',encoding='utf-8') as stream:json.dump(result,stream,ensure_ascii=True,separators=(',',':'))
    print(json.dumps({'output':str(args.output),**{k:v for k,v in result['graph'].items()if k not in ('scopes','normal_roots')}}))


if __name__=='__main__':main()
