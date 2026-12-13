"""Execute a rebound interpreter capsule in our own hidden system helper.

No game process is attached or started. All event handlers and runtime memory
are synthetic; only the pinned list-iteration instructions are copied.
"""
import argparse
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.event_capsule import extract, extract_fast_loop, extract_counter, extract_string,extract_subtract_global_literal


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--domain',action='store_true',help='also exercise private event/OIL/global/creation transactions')
    parser.add_argument('--loops',action='store_true',help='exercise copied native fast-loop control and private loop storage')
    parser.add_argument('--counters',action='store_true',help='exercise the native numeric Counter setters in owned memory')
    parser.add_argument('--strings',action='store_true',help='exercise the native owned UTF-16 buffer setter')
    parser.add_argument('--purification',action='store_true',help='exercise private purification wrapper with synthetic handlers');args=parser.parse_args()
    if args.purification and not args.domain:parser.error('--purification requires --domain')
    if args.output.exists():parser.error('retained evidence already exists')
    capsule=extract(ROOT/'Blood root.exe')
    source=(ROOT/'tools/native_event_capsule.js').read_text(encoding='utf-8')+'\nconst CAPSULE='+json.dumps(capsule)+';\n'+r'''
const rh=Memory.alloc(0x1300),program=Memory.alloc(4096),current=Memory.alloc(4),table=Memory.alloc(64);
rh.writeByteArray(new Uint8Array(0x1300));program.writeByteArray(new Uint8Array(4096));table.writeByteArray(new Uint8Array(64));
current.writePointer(rh);rh.add(0x88).writePointer(program);rh.add(0x127c).writeU32(0x1234);
let checks=0,orSaves=0,orRestores=0,actions=[];
const condition=new NativeCallback(e=>{checks++;return e.add(16).readS32();},'int',['pointer'],'mscdecl');
const action=new NativeCallback(e=>{actions.push(e.add(14).readS32());},'void',['pointer'],'fastcall');
const save=new NativeCallback(()=>{orSaves++;},'void',[],'mscdecl');
const restore=new NativeCallback(()=>{orRestores++;},'void',[],'mscdecl');
// type=-1 is addressed one word before the centered dispatch base.
const dispatch=table.add(16);for(let i=-4;i<8;i++)dispatch.add(i*4).writePointer(condition);
const interpreter=NativeEventCapsule.create(CAPSULE,{current,conditions:dispatch,actions:action,or_save:save,or_restore:restore});
function group(offset,flags,branches,id){
  const g=program.add(offset);g.add(4).writeU16(flags);g.add(3).writeU8(1);
  let cursor=16;const starts=[];
  for(let b=0;b<branches.length;b++){
    starts.push(offset+cursor);
    for(const value of branches[b]){
      const e=g.add(cursor);e.writeU16(20);e.add(2).writeS16(0);e.add(4).writeS16(-1);e.add(16).writeS32(value);cursor+=20;
    }
    if(b+1<branches.length){const separator=g.add(cursor);separator.writeU16(16);separator.add(2).writeS16(-1);
      separator.add(4).writeS16((flags&0x1000)?-25:-24);cursor+=16;}
  }
  const a=g.add(cursor);a.writeU16(18);a.add(2).writeS16(0);a.add(4).writeS16(1);a.add(14).writeS32(id);
  return starts;
}
function execute(rows){
  const list=Memory.alloc((rows.length+1)*8);rows.forEach(([g,c],i)=>{list.add(i*8).writeS32(g);list.add(i*8+4).writeS32(c);});
  list.add(rows.length*8).writeS32(-1);list.add(rows.length*8+4).writeS32(-1);
  actions=[];checks=0;orSaves=0;orRestores=0;interpreter.run(list);
  if(!rh.add(0xe0).readPointer().isNull())throw new Error('native interpreter did not clear current group');
  return {actions:[...actions],checks,orSaves,orRestores};
}
function same(actual,expected){if(JSON.stringify(actual)!==JSON.stringify(expected))throw new Error('interpreter fixture differs: '+JSON.stringify({actual,expected}));}
let cases=0;
for(let iteration=0;iteration<200;iteration++){
  let first=group(0,0,[[1,1]],10),second=group(256,0,[[0,1]],20);
  same(execute([[0,first[0]],[256,second[0]]]),{actions:[10],checks:3,orSaves:0,orRestores:0});cases++;
  first=group(0,0x4000,[[1]],10);second=group(256,0,[[1]],20);
  same(execute([[0,first[0]],[256,second[0]]]),{actions:[20],checks:1,orSaves:0,orRestores:0});cases++;
  first=group(0,0x400,[[0],[1]],30);
  same(execute(first.map(c=>[0,c])),{actions:[30],checks:2,orSaves:2,orRestores:1});cases++;
  first=group(0,0x400,[[0],[0]],30);
  same(execute(first.map(c=>[0,c])),{actions:[],checks:2,orSaves:2,orRestores:0});cases++;
  first=group(0,0x1400,[[0,1],[1]],40);
  same(execute(first.map(c=>[0,c])),{actions:[40],checks:2,orSaves:1,orRestores:1});cases++;
  first=group(0,0x4000|0x400,[[1],[1]],50);second=group(256,0,[[1]],60);
  same(execute([...first.map(c=>[0,c]),[256,second[0]]]),{actions:[60],checks:1,orSaves:0,orRestores:0});cases++;
}
send({kind:'interpreter_capsule_verified',cases,copied_control_instructions:true,synthetic_handlers_only:true,
  game_process_attached:false,game_launched:false,external_native_game_calls:0});
'''
    if args.domain:
        source+='\n'+(ROOT/'tools/native_event_domain.js').read_text(encoding='utf-8')+'\n'+(ROOT/'tools/event_domain_fixture.js').read_text(encoding='utf-8')
        role_source=(ROOT/'tools/native_role_trial.js').read_text(encoding='utf-8')
        declaration=next(line for line in role_source.splitlines()
                         if line.startswith('const invokeEvent='))
        fixture=(ROOT/'tools/encounter_hook_fixture.js').read_text(encoding='utf-8')
        transaction='\n'.join(role_source[role_source.index('function '+name+'('):role_source.index('\n'+end,role_source.index('function '+name+'('))]
                              for name,end in [('captureEncounterCreation','function trackEncounterAttack'),('applyEncounterNative','/* The enemy')])
        source+='\n'+(ROOT/'tools/encounter_attack_core.js').read_text(encoding='utf-8')+'\n{\n'+fixture.replace('ENCOUNTER_INVOKE_DECLARATION\n',declaration+'\n').replace(
            'ENCOUNTER_DOMAIN_INVOKE_DECLARATION\n',declaration.replace('const invokeEvent=','const creationInvoke=')+'\n').replace(
            'ENCOUNTER_TRANSACTION_IMPLEMENTATION\n',transaction+'\n')+'\n}\n'
    if args.loops:
        source+='\nconst LOOP_CAPSULE='+json.dumps(extract_fast_loop(ROOT/'Blood root.exe'))+';\n'
        source+=(ROOT/'tools/native_loop_domain.js').read_text(encoding='utf-8')+'\n'+(ROOT/'tools/loop_domain_fixture.js').read_text(encoding='utf-8')
    if args.counters:
        source+='\n{\nconst CONFIG={width:19200,height:5120};\nconst COUNTER_CAPSULES='+json.dumps(extract_counter(ROOT/'Blood root.exe'))+';\n'
        for name in ['counter_visual_core.js','native_counter_presentation.js','counter_presentation_fixture.js']:
            source+='\n'+(ROOT/'tools'/name).read_text(encoding='utf-8')
        source+='\n}\n'
    if args.strings:
        source+='\n{\nconst CONFIG={width:19200,height:5120};\nconst STRING_CAPSULE='+json.dumps(extract_string(ROOT/'Blood root.exe'))+';\n'
        for name in ['string_visual_core.js','native_string_presentation.js','string_presentation_fixture.js']:
            source+='\n'+(ROOT/'tools'/name).read_text(encoding='utf-8')
        source+='\n}\n'
    if args.purification:
        source+='\nconst SUBTRACT_GLOBAL_CAPSULE='+json.dumps(extract_subtract_global_literal(ROOT/'Blood root.exe'))+';\n'
        for name in ['purification_core.js','native_purification.js','purification_native_fixture.js']:
            source+='\n'+(ROOT/'tools'/name).read_text(encoding='utf-8')
    import frida
    exe=Path(os.environ['SystemRoot'])/'SysWOW64/cmd.exe';events=[];session=script=None
    helper=subprocess.Popen([str(exe),'/d','/q','/c','pause'],stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        session=frida.get_local_device().attach(helper.pid);script=session.create_script(source)
        script.on('message',lambda message,data:events.append(message));script.load()
        kinds={e.get('payload',{}).get('kind')for e in events}
        passed='interpreter_capsule_verified'in kinds and not any(e.get('type')=='error'for e in events)and(not args.domain or'event_domain_verified'in kinds)
        passed=passed and(not args.domain or'encounter_creation_hooks_verified'in kinds)
        passed=passed and(not args.loops or'loop_domain_verified'in kinds)
        passed=passed and(not args.counters or'counter_presentation_verified'in kinds)
        passed=passed and(not args.strings or'string_presentation_verified'in kinds)
        passed=passed and(not args.purification or'purification_domain_verified'in kinds)
        result={'schema':'bloodroot.interpreter_capsule_proof.v1','created_at':datetime.now(timezone.utc).isoformat(),
            'capsule':{k:v for k,v in capsule.items()if k!='bytes'},'source_sha256':hashlib.sha256(source.encode()).hexdigest(),
            'events':events,'passed':passed,'game_process_attached':False,'game_launched':False,
            'limitations':['Copied iterator instructions use synthetic handlers; this is not live ability acceptance.']}
        args.output.parent.mkdir(parents=True,exist_ok=True)
        with args.output.open('x',encoding='utf-8')as out:json.dump(result,out,indent=2)
        print(json.dumps({'output':str(args.output),'passed':passed,'events':events}))
        if not passed:raise RuntimeError('isolated event interpreter failed')
    finally:
        if script:script.unload()
        if session:session.detach()
        if helper.poll()is None:
            helper.stdin.write(b'\n');helper.stdin.flush()
            try:helper.wait(timeout=5)
            except subprocess.TimeoutExpired:helper.terminate();helper.wait(timeout=5)
        helper.stdin.close()


if __name__=='__main__':main()
