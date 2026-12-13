'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('tools/native_role_trial.js','utf8');
function fn(name,next){const start=source.indexOf('function '+name+'('),end=source.indexOf('\n'+next,start);assert(start>=0&&end>start);return source.slice(start,end);}
const holdSource=fn('holdIntroIfAlreadyInside','function releaseIntroHold');
const releaseSource=fn('releaseIntroHold','function maskLiveGroup');

function makeCtx(ref){
 const mem=new Map(),introHolds=[],masked=[];
 const ptrAt=addr=>({addr,readU16:()=>mem.get(addr)||0,writeU16:v=>mem.set(addr,v),equals(o){return !!o&&o.addr===addr;}});
 const ctx={
  CONFIG:{encounters:[{encounter_id:'boss',
   native_plan:{entry:{min_x_exclusive:100,max_x_exclusive:200},
    applications:[{source_group:5,groups:[{offset:1000}]}],resume_groups:[{offset:2000}]},
   transitions:[{kind:'start',source_group:5}]}]},
  program:{add:n=>ptrAt(n)},masked,introHolds,playerX:()=>ref.x};
 vm.createContext(ctx);vm.runInContext(holdSource,ctx);vm.runInContext(releaseSource,ctx);
 return {ctx,mem,introHolds,masked};
}

test('init outside leaves the intro unmasked; the post-restore re-hold masks it (restart race)',()=>{
 const ref={x:50},{ctx,mem,introHolds}=makeCtx(ref);
 ctx.holdIntroIfAlreadyInside();
 assert.equal(introHolds.length,0);assert.equal(mem.get(1004)||0,0);
 ref.x=150;
 ctx.holdIntroIfAlreadyInside();
 assert.equal(introHolds.length,2);assert.equal(mem.get(1004),0x4000);assert.equal(mem.get(2004),0x4000);
});

test('re-holding while inside is idempotent and release restores the original group word',()=>{
 const ref={x:150},{ctx,mem,introHolds}=makeCtx(ref);
 mem.set(1004,0x0001);
 ctx.holdIntroIfAlreadyInside();ctx.holdIntroIfAlreadyInside();
 assert.equal(introHolds.length,2);assert.equal(mem.get(1004),0x4001);
 ref.x=50;ctx.releaseIntroHold();
 assert.equal(introHolds.length,0);assert.equal(mem.get(1004),0x0001);assert.equal(mem.get(2004),0);
});

test('release keeps the hold while the restored player remains inside the entry range',()=>{
 const ref={x:150},{ctx,mem,introHolds}=makeCtx(ref);
 ctx.holdIntroIfAlreadyInside();ctx.releaseIntroHold();
 assert.equal(introHolds.length,2);assert.equal(mem.get(1004),0x4000);
});

test('the first-tick restore re-holds the intro for the host before started is set',()=>{
 const restore=source.indexOf('roleRestoration.restore()');
 const rehold=source.indexOf("if(encounterAdapter&&roleRestoration&&CONFIG.role==='host')holdIntroIfAlreadyInside();");
 const started=source.indexOf('started=true;if(guide');
 assert.ok(restore>=0&&rehold>restore&&started>rehold,'post-restore hold must sit between restore and started');
});