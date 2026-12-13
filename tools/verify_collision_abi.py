"""Exercise the collision ABI in an owned, hidden x86 helper, never a game.

Only the subprocess created here is instrumented and stopped. The synthetic
target records registers/stack slots; it does not call or load game code.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--compile-source', type=Path, action='append', default=[])
    parser.add_argument('--compile-gate', action='store_true', help='also compile actor routing CModule in our helper')
    parser.add_argument('--compile-targeting', action='store_true', help='compile and exercise nearest-player C targeting using owned fake game memory')
    parser.add_argument('--compile-interest', action='store_true', help='exercise the native viewport callback against owned fake memory')
    parser.add_argument('--verify-progress', action='store_true', help='exercise numeric mirror capture/apply/restore in owned fake native memory')
    parser.add_argument('--verify-role-globals',action='store_true',help='exercise role global getter routing using synthetic native callbacks')
    args = parser.parse_args()
    if args.output.exists(): parser.error('refuse to overwrite retained evidence')
    if args.compile_interest and not args.compile_targeting:parser.error('--compile-interest requires --compile-targeting fixture')
    if os.name != 'nt': parser.error('requires Windows x64 with an x86 system helper')
    exe = Path(os.environ['SystemRoot']) / 'SysWOW64/cmd.exe'
    abi = (ROOT / 'tools/native_collision_abi.js').read_text(encoding='utf-8')
    source = abi + r'''
if(Process.arch!=='ia32'||Process.pointerSize!==4)throw new Error('helper must be x86');
// mov eax,[esp+10]; record ECX/EDX, XMM2/3 and five stack arguments; ret EAX=37.
const bytes=[0x8b,0x44,0x24,0x10,0x89,0x08,0x89,0x50,0x04,
  0xf3,0x0f,0x11,0x50,0x08,0xf3,0x0f,0x11,0x58,0x0c,
  0x8b,0x54,0x24,0x04,0x89,0x50,0x10,0x8b,0x54,0x24,0x08,0x89,0x50,0x14,
  0x8b,0x54,0x24,0x0c,0x89,0x50,0x18,0x8b,0x54,0x24,0x14,0x89,0x50,0x1c,
  0xb8,0x25,0x00,0x00,0x00,0xc3];
const target=Memory.alloc(Process.pageSize);Memory.protect(target,Process.pageSize,'rwx');target.writeByteArray(bytes);
const query=NativeCollisionAbi.entry(target),proof=query.verify(),out=Memory.alloc(32);
const values=[[-90,0.5,1],[93.5,2.25,0.75],[0,1,1],[359.75,1.5,2]];
let calls=0;
for(let i=0;i<20000;i++){
  const [angle,sx,sy]=values[i%values.length],a=NativeCollisionAbi.floatBits(angle),x=NativeCollisionAbi.floatBits(sx),y=NativeCollisionAbi.floatBits(sy);
  const result=query(ptr(0x12345000),201,y,-123,456,out,ptr(0x23456000),a,x);
  const expected=[0x12345000,201,a,x,y,(-123)>>>0,456,0x23456000];
  if(result!==37)throw new Error('native return value changed');
  for(let k=0;k<expected.length;k++)if(out.add(k*4).readU32()!==expected[k])throw new Error('argument mismatch '+k+' at '+i);
  calls++;
}
send({kind:'verified',arch:Process.arch,calls,angle:proof.angle.matches,scale_x:proof.scaleX.matches,
  all_registers_and_stack_slots:true,game_calls:0});
'''
    if args.verify_progress:
        source += '\n{\n' + (ROOT/'tools/progress_core.js').read_text(encoding='utf-8') + '\n'
        source += (ROOT/'tools/native_progress.js').read_text(encoding='utf-8') + r'''
const CONFIG={dat_sha256:'synthetic-build',frame_resource:9};
const pRh=Memory.alloc(0x1300),pFrame=Memory.alloc(16),pApp=Memory.alloc(0x300),pCurrent=Memory.alloc(4),pTable=Memory.alloc(32);
for(const [p,n]of [[pRh,0x1300],[pApp,0x300],[pTable,32]])p.writeByteArray(new Uint8Array(n));
pCurrent.writePointer(pRh);pRh.add(0x1c).writePointer(pFrame);pRh.add(0x18).writePointer(pApp);
pRh.add(0x1278).writePointer(pTable);pRh.add(0x40).writeU32(4);
const allocations=[];
function array(count){const a=Memory.alloc(count*16);a.writeByteArray(new Uint8Array(count*16));
  a.add(8).writeS32(10);allocations.push(a);return a;}
pApp.add(0x264).writeU32(4);pApp.add(0x268).writePointer(array(4));
const pRecords=['warps','status','switches','markers'].map((key,i)=>{
  const p=Memory.alloc(0x200);allocations.push(p);p.writeByteArray(new Uint8Array(0x200));p.writeU16(i);p.add(4).writeU32(0x200);
  p.add(8).writePointer(pRh);p.add(0x12).writeU16(100+i);p.add(0x1a).writeU16(20+i);p.add(0x80).writeU32(0x100);
  p.add(0x100).writePointer(array(4));p.add(0x104).writeU32(4);pTable.add(i*8).writePointer(p);
  return {key,record:{addr:p.toUInt32(),num:i,oi:100+i,creation_id:20+i}};
});
const pResize=new NativeCallback((v,n)=>{if(n<1||n>8192)return 0;v.writePointer(array(n));v.add(4).writeU32(n);return 1;},
  'uint8',['pointer','int'],'fastcall');
const pGame={base:{add(offset){if(offset===0xe9a0)return pResize;if(offset===0x9e5dc)return pCurrent;
  throw new Error('unproven progress fixture offset');}}};
const pAdapter=NativeProgress.create({game:pGame,rh:pRh,frame:pFrame,config:{objects:pRecords,global_owner:pApp.toUInt32()}});
const pOriginal=pAdapter.capture(0),pModel=JSON.parse(JSON.stringify(pOriginal));pModel.tick=60;
for(const a of pModel.arrays)a.entries=[[0,0,99],[2,2,1.25]];
const pSwitch=pModel.arrays.find(a=>a.key==='switches');pSwitch.count=7;pSwitch.entries.push([6,2,2.5]);
const pMirror=new ProgressCore.Mirror(pAdapter,CONFIG.dat_sha256,9);pMirror.accept(pModel);pMirror.step();
if(JSON.stringify(pAdapter.capture(60))!==JSON.stringify(pModel))throw new Error('native progress apply differs');
pMirror.cleanup();if(JSON.stringify(pAdapter.capture(0))!==JSON.stringify(pOriginal))throw new Error('native progress restore differs');
const pBefore=pAdapter.summary().writes,pWrong=JSON.parse(JSON.stringify(pModel));pWrong.arrays[0].count=5;
try{pAdapter.apply(pWrong);throw new Error('mismatched globals accepted');}catch(e){if(String(e).includes('accepted'))throw e;}
if(pAdapter.summary().writes!==pBefore)throw new Error('progress wrote before validation');
send({kind:'native_progress_verified',numeric_arrays:5,values_restored:true,resize_grow_and_shrink:true,
  global_count_mismatch_rejected:true,game_calls:0,summary:pAdapter.summary()});
}
'''
    if args.verify_role_globals:
        source+='\n{\nconst ROLE_GLOBALS_GATE_SOURCE='+json.dumps((ROOT/'tools/role_globals_gate.c').read_text(encoding='utf-8'))+';\n'
        source+=(ROOT/'tools/native_role_globals.js').read_text(encoding='utf-8')+r'''
const originalValue=Memory.alloc(16),privateValue=Memory.alloc(16),app=Memory.alloc(4);
originalValue.writeByteArray(new Uint8Array(16));privateValue.writeByteArray(new Uint8Array(16));
originalValue.add(8).writeS32(110);privateValue.add(8).writeS32(349);let owned=true;
const expectedThread=Process.getCurrentThreadId();
const lookup=new NativeCallback((oi,thread)=>owned&&oi===122&&thread===expectedThread?ptr(0x1234):NULL,'pointer',['uint','uint'],'mscdecl');
const originalGetter=Memory.alloc(64);Memory.protect(originalGetter,64,'rwx');const addr=originalValue.toUInt32();
originalGetter.writeByteArray([0xb8,...Array.from({length:4},(_,i)=>(addr>>>(8*i))&255),0xc3]);
const role=NativeRoleGlobals.create({entry:originalGetter,lookup,application:app,values:new Map([[34,privateValue]])});
Interceptor.flush();const getter=new NativeFunction(originalGetter,'pointer',['pointer','int'],{abi:'fastcall'});let globalCases=0;
function expect(value,application=app,index=34){if(!getter(application,index).equals(value))throw new Error('role global routing failed '+globalCases);globalCases++;}
expect(privateValue);expect(originalValue,app,6);expect(originalValue,ptr(0x1111));
owned=false;expect(originalValue);owned=true;expect(privateValue);role.disable();expect(originalValue);
role.stop();expect(originalValue);
if(role.summary().routes!==2||originalValue.add(8).readS32()!==110)throw new Error('role global getter changed host values');
send({kind:'role_globals_verified',cases:globalCases,host_value_unchanged:true,private_value:349,game_calls:0});
}
'''
    if args.compile_gate:
        source += '\nconst gateState=Memory.alloc(148);const gate = new CModule(' + json.dumps((ROOT / 'tools/actor_scope_gate.c').read_text(encoding='utf-8')) + ',{gate:gateState},{toolchain:"internal"});\n'
        source += "const gateSize=new NativeFunction(gate.gate_size,'uint',[],{abi:'mscdecl'})();if(gateSize!==148)throw new Error('actor gate layout changed');send({kind:'actor_gate_compiled',size:gateSize,exports:Object.keys(gate)});gate.dispose();\n"
        source+='\n{\nconst ACTOR_SCOPE_GATE_SOURCE='+json.dumps((ROOT/'tools/actor_scope_gate.c').read_text(encoding='utf-8'))+';\n'
        source+=(ROOT/'tools/actor_scope_gate.js').read_text(encoding='utf-8')+'\n'+(ROOT/'tools/actor_family_fixture.js').read_text(encoding='utf-8')+'\n}\n'
    if args.compile_targeting:
        source += '\nconst targetState=Memory.alloc(144);targetState.writeByteArray(new Uint8Array(144));const targets=new CModule(' + json.dumps((ROOT / 'tools/enemy_target_gate.c').read_text(encoding='utf-8')) + ',{targeting:targetState},{toolchain:"internal"});\n'
        source += r'''
const sizeOfTargets=new NativeFunction(targets.targeting_size,'uint',[],{abi:'mscdecl'})();
if(sizeOfTargets!==144)throw new Error('target gate size differs');
const choose=new NativeFunction(targets.choose_target,'pointer',['uint','uint','uint'],{abi:'mscdecl'});
const fakeRh=Memory.alloc(0x1300),fakeFrame=Memory.alloc(16),fakeTable=Memory.alloc(16*8),fakeBank=Memory.alloc(0x92*4);
const fakeCurrent=Memory.alloc(4),fakeProgram=Memory.alloc(128),fakeLives=Memory.alloc(16),fakeGroups=Memory.alloc(24),fakeIndices=Memory.alloc(8);
const fakeBossGroups=Memory.alloc(24),fakeBossIndices=Memory.alloc(12);
const fakeExtraGroups=Memory.alloc(12),fakeExtraIndices=Memory.alloc(4);
for(const [p,n] of [[fakeRh,0x1300],[fakeTable,16*8],[fakeBank,0x92*4]])p.writeByteArray(new Uint8Array(n));
fakeRh.add(0x1278).writePointer(fakeTable);fakeRh.add(0x1c).writePointer(fakeFrame);fakeRh.add(0x58).writePointer(fakeBank);
fakeRh.add(0x40).writeU32(16);fakeRh.add(0x54).writeU32(4);fakeRh.add(0xe0).writePointer(fakeProgram.add(16));fakeRh.add(0x11c).writeU32(42);
fakeCurrent.writePointer(fakeRh);fakeLives.writeS32(~311);fakeLives.add(4).writeS32(~311);
const fakeActors=Array.from({length:8},(_,i)=>{
  const p=Memory.alloc(0x200);p.writeByteArray(new Uint8Array(0x200));p.writeU16(i);p.add(8).writePointer(fakeRh);
  p.add(0x12).writeU16(i===2?937:i===3?781:i===4?748:i===5?2383:i===6?2384:i===7?2386:122);p.add(0x1a).writeU16(10+i);p.add(0x54).writeS32(100);
  fakeTable.add(8*i).writePointer(p);return p;
});
fakeActors[1].add(0x4c).writeS32(250);fakeActors[3].add(0x4c).writeS32(200);fakeActors[3].add(0x1c).writePointer(fakeBank);
fakeActors[5].add(0x4c).writeS32(230);fakeActors[5].add(0x1c).writePointer(fakeBank.add(0x92));
fakeActors[6].add(0x4c).writeS32(230);fakeActors[6].add(0x1c).writePointer(fakeBank.add(0x92*2));
fakeActors[7].add(0x4c).writeS32(230);fakeActors[7].add(0x1c).writePointer(fakeBank.add(0x92*3));
// OIL 0: regular Q3 mob (781)
fakeBank.writeU16(781);fakeBank.add(2).writeU16(3);fakeBank.add(6).writeS16(3);fakeBank.add(0x10).writeU32(1);fakeBank.add(0x28).writeU32(42);fakeBank.add(0x2c).writeU32(1);fakeBank.add(0x4a).writeU16(3);
// OIL 1: Boss main (2383), no Q3
fakeBank.add(0x92).writeU16(2383);fakeBank.add(0x92+2).writeU16(5);fakeBank.add(0x92+6).writeS16(5);fakeBank.add(0x92+0x10).writeU32(1);fakeBank.add(0x92+0x28).writeU32(42);fakeBank.add(0x92+0x2c).writeU32(1);
// OIL 2: Boss visual (2384), no Q3
fakeBank.add(0x92*2).writeU16(2384);fakeBank.add(0x92*2+2).writeU16(6);fakeBank.add(0x92*2+6).writeS16(6);fakeBank.add(0x92*2+0x10).writeU32(1);fakeBank.add(0x92*2+0x28).writeU32(42);fakeBank.add(0x92*2+0x2c).writeU32(1);
// OIL 3: Boss HP carrier (2386), WITH Q3
fakeBank.add(0x92*3).writeU16(2386);fakeBank.add(0x92*3+2).writeU16(7);fakeBank.add(0x92*3+6).writeS16(7);fakeBank.add(0x92*3+0x10).writeU32(1);fakeBank.add(0x92*3+0x28).writeU32(42);fakeBank.add(0x92*3+0x2c).writeU32(1);fakeBank.add(0x92*3+0x4a).writeU16(3);
fakeActors.forEach(p=>p.add(0x16).writeS16(-1));
// Q3 groups: offset 16 -> OIL 0 (mob), offset 24 -> OIL 3 (Boss HP carrier)
fakeIndices.writeU32(0);fakeIndices.add(4).writeU32(3);
fakeGroups.writeU32(16);fakeGroups.add(4).writeU32(1);fakeGroups.add(8).writePointer(fakeIndices);
fakeGroups.add(12).writeU32(24);fakeGroups.add(16).writeU32(1);fakeGroups.add(20).writePointer(fakeIndices.add(4));
// Boss groups: offset 48 -> [OIL 1, OIL 2] (multi-selector main+visual), offset 64 -> [OIL 2] (multi-instance projectile test)
fakeBossIndices.writeU32(1);fakeBossIndices.add(4).writeU32(2);fakeBossIndices.add(8).writeU32(2);
fakeBossGroups.writeU32(48);fakeBossGroups.add(4).writeU32(2);fakeBossGroups.add(8).writePointer(fakeBossIndices);
fakeBossGroups.add(12).writeU32(64);fakeBossGroups.add(16).writeU32(1);fakeBossGroups.add(20).writePointer(fakeBossIndices.add(8));
// Extra non-Q3 regular group: offset 80 -> [OIL 1] (no Q3, must still follow nearest living player even during Boss lock!)
fakeExtraIndices.writeU32(1);
fakeExtraGroups.writeU32(80);fakeExtraGroups.add(4).writeU32(1);fakeExtraGroups.add(8).writePointer(fakeExtraIndices);
const targetWords=[1,fakeRh,fakeFrame,fakeCurrent,fakeProgram,fakeBank,2,fakeGroups,
  fakeActors[0],0,10,fakeActors[1],1,11,fakeActors[2],2,12,fakeLives,123,0,0,0,0,fakeActors[4],4,14,2,fakeBossGroups,
  0,0,0,0,0,0,1,fakeExtraGroups];
targetWords.forEach((v,i)=>targetState.add(4*i).writeU32(typeof v==='number'?v:v.toUInt32()));
let targetCases=0;
function expectTarget(wanted,oi=122,opcode=11,thread=123){
  if(!choose(oi,opcode,thread).equals(wanted))throw new Error('native nearest-player case failed '+targetCases);targetCases++;
}
expectTarget(fakeActors[1]);expectTarget(fakeActors[2],937,1);expectTarget(fakeActors[4],748,11);
expectTarget(fakeActors[1],122,25);expectTarget(fakeActors[1],122,26); // opcodes 25/26 dash X/Y bounds
expectTarget(NULL,122,16);expectTarget(NULL,122,11,999);
fakeActors[1].add(0x4c).writeS32(1000);expectTarget(NULL);
fakeLives.writeS32(~0);expectTarget(fakeActors[1]);fakeLives.add(4).writeS32(~0);expectTarget(NULL);
fakeLives.writeS32(~311);fakeLives.add(4).writeS32(~311);fakeActors[1].add(0x4c).writeS32(250);
fakeActors[1].add(0x1a).writeU16(99);expectTarget(NULL);fakeActors[1].add(0x1a).writeU16(11);
fakeBank.add(0x2c).writeU32(2);expectTarget(NULL);fakeBank.add(0x2c).writeU32(1);
fakeRh.add(0xe0).writePointer(fakeProgram.add(32));expectTarget(NULL);
// Boss group routing with multi-selector [main, visual] (offset 48, no Q3, no false ambiguity!):
fakeRh.add(0xe0).writePointer(fakeProgram.add(48));
expectTarget(fakeActors[1]);expectTarget(fakeActors[2],937,1);expectTarget(fakeActors[4],748,11);expectTarget(fakeActors[1],122,25);
fakeActors[1].add(0x4c).writeS32(1000);expectTarget(NULL);
fakeLives.writeS32(~0);expectTarget(fakeActors[1]); // 主机先死: Boss routes to living P2 even when far
fakeLives.writeS32(~311);fakeActors[1].add(0x4c).writeS32(250);
// Sticky Boss aggro lock: boss_target_mode=1 locks P1 even when P2 is closer; mode=2 locks P2 even when P1 is closer!
targetState.add(29*4).writeU32(2383);targetState.add(30*4).writeU32(2384);targetState.add(31*4).writeU32(2386);
targetState.add(28*4).writeU32(1); // locked onto P1 (host)
expectTarget(NULL); // P2 is closer (250 vs 0), yet Boss stays locked on P1!
fakeLives.writeS32(~0);expectTarget(fakeActors[1]); // hard safety: Host died -> instant switch to living P2!
fakeLives.writeS32(~311);
targetState.add(28*4).writeU32(2); // locked onto P2 (client)
fakeActors[1].add(0x4c).writeS32(1000);expectTarget(fakeActors[1]); // P1 is closer, yet Boss stays locked on P2!
fakeLives.add(4).writeS32(~0);expectTarget(NULL); // hard safety: Client died -> instant fallback to P1!
fakeLives.add(4).writeS32(~311);
// Q3 Boss HP-carrier group (offset 24, OI 2386) follows Boss lock (mode=2 -> P2 even at x=1000):
fakeRh.add(0xe0).writePointer(fakeProgram.add(24));
expectTarget(fakeActors[1]);
// Regular Q3 mob (offset 16, OI 781) stays on nearest living player (P1 at 0 vs P2 at 1000 -> NULL):
fakeRh.add(0xe0).writePointer(fakeProgram.add(16));
expectTarget(NULL);
// Non-Q3 regular enemy/marker (offset 80, OIL 1) stays on nearest living player even when P2 is closer vs farther:
targetState.add(28*4).writeU32(0);targetState.add(29*4).writeU32(0);targetState.add(30*4).writeU32(0);targetState.add(31*4).writeU32(0);
fakeRh.add(0xe0).writePointer(fakeProgram.add(80));
fakeActors[1].add(0x4c).writeS32(250);expectTarget(fakeActors[1]); // P2 closer -> routes to P2
fakeActors[1].add(0x4c).writeS32(1000);expectTarget(NULL); // P1 closer -> stays on P1
fakeBank.add(0x92+0x2c).writeU32(2);expectTarget(NULL); // sel_count!=1 rejected on extra_groups
fakeBank.add(0x92+0x2c).writeU32(1);
targetState.add(29*4).writeU32(2383);targetState.add(30*4).writeU32(2384);targetState.add(31*4).writeU32(2386);
targetState.add(28*4).writeU32(2);
// Multi-instance Boss projectile group (offset 64, sel_count=3) routes cleanly to P2 while mode=2:
fakeBank.add(0x92*2+0x2c).writeU32(3);
fakeRh.add(0xe0).writePointer(fakeProgram.add(64));
expectTarget(fakeActors[1]);
fakeBank.add(0x92*2+0x2c).writeU32(1);
// Boss On-loop / Compare-two-general-values pre-selection fallback (oil+0x28 != rh+0x11c before Boss OI cond):
fakeBank.add(0x28).writeU32(0);fakeBank.add(0x92+0x28).writeU32(0);fakeBank.add(0x92*2+0x28).writeU32(0);fakeBank.add(0x92*3+0x28).writeU32(0);
fakeRh.add(0xe0).writePointer(fakeProgram.add(48));
expectTarget(fakeActors[1]);expectTarget(fakeActors[4],748,11); // Boss main/visual group routes to locked P2 even unselected
fakeRh.add(0xe0).writePointer(fakeProgram.add(24));
expectTarget(fakeActors[1]);expectTarget(fakeActors[4],748,11); // Q3 Boss HP-carrier group (e.g. Reaper 2310) routes to locked P2 even unselected
fakeRh.add(0xe0).writePointer(fakeProgram.add(16));
expectTarget(NULL); // Regular Q3 mob (781) stays strictly selection-gated even while Boss lock is active
targetState.add(28*4).writeU32(0);
fakeRh.add(0xe0).writePointer(fakeProgram.add(48));
expectTarget(NULL); // When boss_target_mode=0, unselected Boss group does NOT trigger fallback
fakeBank.add(0x28).writeU32(42);fakeBank.add(0x92+0x28).writeU32(42);fakeBank.add(0x92*2+0x28).writeU32(42);fakeBank.add(0x92*3+0x28).writeU32(42);
// Clear Boss lock back to 0 and verify normal mob nearest routing:
targetState.add(28*4).writeU32(0);targetState.add(29*4).writeU32(0);targetState.add(30*4).writeU32(0);targetState.add(31*4).writeU32(0);
fakeActors[1].add(0x4c).writeS32(250);
fakeRh.add(0xe0).writePointer(fakeProgram.add(16));
expectTarget(fakeActors[1]);send({kind:'enemy_targeting_verified',size:sizeOfTargets,cases:targetCases,game_calls:0});targets.dispose();
'''
    if args.compile_interest:
        source += '\nconst interestState=Memory.alloc(68);interestState.writeByteArray(new Uint8Array(68));const interestModule=new CModule(' + json.dumps((ROOT / 'tools/interest_gate.c').read_text(encoding='utf-8')) + ',{interest:interestState},{toolchain:"internal"});\n'
        source += r'''
const interestSize=new NativeFunction(interestModule.interest_size,'uint',[],{abi:'mscdecl'})();
if(interestSize!==68)throw new Error('interest gate layout changed');
fakeRh.add(0xa8).writeS32(2000);fakeRh.add(0xac).writeS32(1200);fakeRh.add(0x19c).writeS32(640);fakeRh.add(0x1a0).writeS32(352);
fakeRh.add(0xb0).writeS32(0);fakeRh.add(0xb4).writeS32(0);fakeActors[1].add(0x4c).writeS32(800);
fakeActors[3].add(0x4c).writeS32(800);fakeActors[3].add(0x60).writeS32(20);fakeActors[3].add(0x64).writeS32(20);
fakeIndices.writeU32(16);
const interestWords=[1,fakeRh,fakeFrame,fakeCurrent,fakeProgram,1,fakeIndices,fakeActors[1],1,11,0,0,0,Process.getCurrentThreadId(),0,0,0];
interestWords.forEach((v,i)=>interestState.add(4*i).writeU32(typeof v==='number'?v:v.toUInt32()));
const choice=new NativeFunction(interestModule.interest_choice,'uint',['uint','pointer'],{abi:'mscdecl'}),chosenOrigin=Memory.alloc(8);
if(choice(fakeActors[3].toUInt32(),chosenOrigin)!==1||chosenOrigin.readS32()!==480||fakeRh.add(0xb0).readS32()!==0)
  throw new Error('secondary viewport choice differs from the verified geometry');
// Real peer camera override: peer body at x=800, real camera clamped at x=640, y=100
interestState.add(15*4).writeS32(640);interestState.add(16*4).writeS32(100);interestState.add(14*4).writeU32(1);
if(choice(fakeActors[3].toUInt32(),chosenOrigin)!==1||chosenOrigin.readS32()!==640||chosenOrigin.add(4).readS32()!==100)
  throw new Error('real peer camera viewport choice differs');
interestState.add(14*4).writeU32(0);
const callback=Memory.alloc(64),cameraAddress=fakeRh.add(0xb0).toUInt32();Memory.protect(callback,64,'rwx');
callback.writeByteArray([0xa1,...Array.from({length:4},(_,i)=>(cameraAddress>>>(8*i))&255),0xc3]);
const callbackHook=Interceptor.attach(callback,{onEnter:interestModule.interest_enter,onLeave:interestModule.interest_leave});
Interceptor.flush();const invoke=new NativeFunction(callback,'int',['pointer','pointer'],{abi:'mscdecl'});
let viewportCalls=0;
for(let i=0;i<1000;i++){
  if(invoke(fakeProgram.add(16),fakeActors[3])!==480||fakeRh.add(0xb0).readS32()!==0||interestState.add(48).readU32()!==0)
    throw new Error('native viewport transaction did not restore the real camera');
  viewportCalls++;
}
if(invoke(fakeProgram.add(32),fakeActors[3])!==0)throw new Error('unapproved callback changed the camera');
callbackHook.detach();send({kind:'world_interest_verified',size:interestSize,calls:viewportCalls,camera_restored:true,game_calls:0});interestModule.dispose();
'''
    import frida
    events = []
    helper = subprocess.Popen([str(exe), '/d', '/q', '/c', 'pause'], stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    session = script = None
    try:
        session = frida.get_local_device().attach(helper.pid)
        compilations = []
        for path in args.compile_source:
            candidate = path.read_text(encoding='utf-8')
            bytecode = session.compile_script(candidate)
            compilations.append({'source': str(path), 'bytecode_bytes': len(bytecode),
                                 'sha256': hashlib.sha256(candidate.encode()).hexdigest(), 'executed': False})
        script = session.create_script(source)
        script.on('message', lambda message, data: events.append(message))
        script.load()
        verified = [e['payload'] for e in events if e.get('payload', {}).get('kind') == 'verified']
        errors = [e for e in events if e.get('type') == 'error']
        report = {'schema': 'bloodroot.isolated_collision_abi.v1',
            'created_at': datetime.now(timezone.utc).isoformat(), 'helper_image': str(exe),
            'source_sha256': hashlib.sha256(source.encode()).hexdigest(), 'events': events,
            'compilations': compilations,
            'passed': bool(verified) and not errors and (not args.compile_gate or all(any(e.get('payload',{}).get('kind')==kind for e in events)for kind in ['actor_gate_compiled','actor_families_verified']))
                and (not args.compile_targeting or any(e.get('payload',{}).get('kind')=='enemy_targeting_verified' for e in events))
                and (not args.compile_interest or any(e.get('payload',{}).get('kind')=='world_interest_verified' for e in events))
                and (not args.verify_progress or any(e.get('payload',{}).get('kind')=='native_progress_verified' for e in events))
                and (not args.verify_role_globals or any(e.get('payload',{}).get('kind')=='role_globals_verified' for e in events)),
            'interest_passed':not args.compile_interest or any(e.get('payload',{}).get('kind')=='world_interest_verified' for e in events),
            'game_attached': False}
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open('x', encoding='utf-8') as stream: json.dump(report, stream, indent=2)
        print(json.dumps({'output': str(args.output), 'passed': report['passed'], 'verification': verified}))
        if not report['passed'] or not report['interest_passed']: raise RuntimeError('isolated ABI verification failed; inspect evidence')
    finally:
        if script: script.unload()
        if session: session.detach()
        # Only our own hidden system helper, never a user/game process.
        if helper.poll() is None:
            helper.stdin.write(b'\n'); helper.stdin.flush()
            try: helper.wait(timeout=5)
            except subprocess.TimeoutExpired: helper.terminate(); helper.wait(timeout=5)
        helper.stdin.close()


if __name__ == '__main__': main()
