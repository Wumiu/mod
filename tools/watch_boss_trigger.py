"""Read-only two-process trigger evidence; sampled changes are not causal proof."""
import argparse
from contextlib import ExitStack
import json
import math
from pathlib import Path
import struct
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.windows_process import WindowsProcess
from tools.capture_evidence import process_metadata
from tools.global_values import read_exact,verify_profile,owner_chain
from tools.object_table import enumerate_table,table_context
from tools.fusion_runtime import parse_header,identity,HEADER_SIZE
from tools.fusion_chunks import GameFile
from tools.gameplay_frames import match_live_frame

def numbers(raw):
    result={}
    for i in range(len(raw)//16):
        tag=struct.unpack_from('<I',raw,i*16)[0]
        if tag not in (0,2):continue
        value=struct.unpack_from('<i' if tag==0 else '<d',raw,i*16+8)[0]
        if math.isfinite(value):result[str(i)]=value
    return result

def changed(before,after):
    return {k:{'before':before.get(k),'after':after.get(k)}
            for k in before.keys()|after.keys() if before.get(k)!=after.get(k)}

def sample(p,base,names):
    rh=struct.unpack('<I',read_exact(p,base+0x9e5dc,4))[0]
    pool=enumerate_table(p,rh)
    if not pool['context_stable']:raise ValueError('map changed during sample')
    context=pool['before'];owner=owner_chain(p,context['app'])[-1]
    if owner['count']>8192:raise ValueError('global array bound')
    global_raw=read_exact(p,owner['array'],owner['count']*16)
    objects={};banks={};skipped=[]
    for r in pool['objects']:
        key=f"{r['oi']}:{r['num']}:{r['creation_id']}"
        row={k:r[k]for k in ('oi','hfii','x','y','layer','flags')}
        name=names.get(r['oi'],'');row['name']=name
        off=r['value_offset']
        if r['object_type']==2 and HEADER_SIZE<=off<=r['size']-0x6c:
            descriptor=read_exact(p,r['addr']+off,8);ptr,count=struct.unpack('<II',descriptor)
            if 0<count<=8192 and ptr>=65536:
                bank=('スイッチ' in name or 'イベント' in name or 'ボス' in name or 'Boss' in name)
                vals=numbers(read_exact(p,ptr,min(count,2048 if bank else 16)*16))
                row['state']=vals.get('2');row['hp_candidate']=vals.get('7')
                row['alterable_flags']=struct.unpack('<I',read_exact(p,r['addr']+off+0x68,4))[0]
                if bank:banks[key]=vals
                if read_exact(p,r['addr']+off,8)!=descriptor:
                    banks.pop(key,None);skipped.append(key);continue
        final=parse_header(p.read(r['addr'],HEADER_SIZE),r['addr'],rh)
        if final is None or identity(final)!=identity(r):
            banks.pop(key,None);skipped.append(key);continue
        objects[key]=row
    end=table_context(p,rh)
    if any(end[k]!=context[k]for k in ('app','frame','table','capacity')) or owner_chain(p,context['app'])[-1]!=owner:
        raise ValueError('context changed during sample')
    return {'rh':rh,'frame':context['frame'],'program':struct.unpack('<I',read_exact(p,rh+0x88,4))[0],
            'loop_start':context['loop'],'loop_end':end['loop'],'globals':numbers(global_raw),'banks':banks,'objects':objects,'skipped':skipped}

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--host-pid',type=int,required=True);ap.add_argument('--client-pid',type=int,required=True)
    ap.add_argument('--output',type=Path,required=True);ap.add_argument('--seconds',type=int,default=900)
    args=ap.parse_args()
    if not 1<=args.seconds<=3600:ap.error('seconds must be 1..3600')
    args.output.mkdir(parents=True,exist_ok=False)
    with ExitStack()as stack:
        game=stack.enter_context(GameFile(ROOT/'Blood root.dat'))
        names={oi:o['name']for oi,o in game.objects.items()};roles={}
        for role,pid in [('host',args.host_pid),('client',args.client_pid)]:
            p=stack.enter_context(WindowsProcess(pid));meta=process_metadata(p);profile=verify_profile(p,meta)
            roles[role]=(p,profile['live_base'])
            (args.output/(role+'-process.json')).write_text(json.dumps(meta),encoding='utf-8')
        stream=stack.enter_context((args.output/'events.jsonl').open('x',encoding='utf-8'))
        previous={};contexts={};ready=set();start=time.monotonic();seq=0
        def emit(role,kind,**data):
            nonlocal seq
            seq+=1;stream.write(json.dumps({'sequence':seq,'at':round(time.monotonic()-start,3),'role':role,'kind':kind,**data},allow_nan=False)+'\n');stream.flush()
        emit(None,'started',read_only=True,atomic=False,interval_seconds=.25,warning='HP/state fields are candidates; transitions may be missed between samples')
        try:
            while time.monotonic()-start<args.seconds and not (args.output/'STOP').exists():
                for role,(p,base)in roles.items():
                    try:
                        state=sample(p,base,names);key=(state['rh'],state['frame'],state['program'])
                        if contexts.get(role)!=key:
                            # Runtime headers may alternate between subapplications.
                            # Never block sampling on a full static event-program match.
                            contexts[role]=key
                            emit(role,'context_observed',resource=None,context=key)
                        history_key=(role,key)
                        old=previous.get(history_key)
                        if old is None:emit(role,'baseline',state=state)
                        else:
                            delta={name:changed(old[name],state[name])for name in ('globals','banks','objects')}
                            # A recycled object is an observation gap, not a deletion.
                            for name in ('banks','objects'):
                                for skipped in set(old['skipped'])|set(state['skipped']):
                                    delta[name].pop(skipped,None)
                            if any(delta.values()):emit(role,'delta',context=key,loop_start=state['loop_start'],loop_end=state['loop_end'],**delta)
                        previous[history_key]=state
                        if role not in ready:ready.add(role);print(json.dumps({'kind':'ready','role':role,'output':str(args.output)}),flush=True)
                    except (ValueError,OSError)as error:emit(role,'sample_gap',error=str(error))
                time.sleep(.25)
        except KeyboardInterrupt:pass
        finally:emit(None,'stopped',read_only=True)

if __name__=='__main__':main()
