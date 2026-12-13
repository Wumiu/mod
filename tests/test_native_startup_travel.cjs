/* Execute the real startup-travel script (and the real event core that builds
 * its GOLEVEL capsule) against synthetic memory. Proves the capsule bytes, the
 * single gotoFrame call, expression-stack save/restore, the engine ack check,
 * the one-shot guard and the pending-transition guard. */
const{test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');

const RH=0x10000,FRAME=0x20000,EXPR=0x7000,TICK=0x27a50,GOTO=0x3c560,CTX=0x9e5dc,ACTION=0x60000;

function fixture(config,engine){
 engine=engine||{};
 const cells=new Map(),nativeCalls=[],sent=[],hooks={};
 class P{
  constructor(n){this.n=n;}
  add(offset){return new P(this.n+offset);}
  equals(other){return other instanceof P&&this.n===other.n;}
  toString(){return '0x'+this.n.toString(16);}
  readPointer(){return new P(load(this.n));}
  readS16(){return load(this.n)|0;}
  readS32(){return load(this.n)|0;}
  readU32(){return load(this.n)>>>0;}
  writePointer(value){cells.set(this.n,value.n);}
  writeS32(value){cells.set(this.n,value);}
  writeByteArray(bytes){cells.set(this.n,new Uint8Array(bytes));}
 }
 function load(address){return cells.has(address)?cells.get(address):0;}
 function store(address,value){cells.set(address,value);}
 function NativeFunction(address){
  return function(action){
   nativeCalls.push({address:address.n,action:action.n});
   // The engine acknowledges the pending jump and pushes onto the expression
   // stack while consuming the action — exactly what the save/restore undoes.
   if(engine.refuseAck)return;
   store(RH+0x30,3);store(RH+0x38,0x8000|config.resource);
   store(RH+0x530,0x9999);store(RH+0x52c,42);
  };
 }
 const ctx={ptr:n=>new P(n),send:message=>sent.push(message),rpc:{},
  Process:{getModuleByName:()=>({base:{add:rva=>new P(rva)}})},
  Memory:{alloc:size=>new P(ACTION)},
  NativeFunction,
  Interceptor:{attach:(address,captured)=>{hooks[address.n]=captured;}},
 };
 vm.createContext(ctx);
 vm.runInContext('const CONFIG='+JSON.stringify(config)+';\n'
   +fs.readFileSync('tools/native_event_core.js','utf8')+'\n'
   +fs.readFileSync('tools/native_startup_travel.js','utf8'),ctx);
 function idleTick(){
  store(RH+0x530,EXPR);store(RH+0x52c,5);store(RH+0x30,0);store(RH+0x38,0);
  store(CTX,RH);store(RH+0x1c,FRAME);
  const tickThis={};
  hooks[TICK].onEnter.call(tickThis);hooks[TICK].onLeave.call(tickThis);
  return tickThis;
 }
 return{ctx,load,store,idleTick,nativeCalls,sent,hooks};
}

test('startup travel fires the real GOLEVEL capsule once and restores the expression stack',()=>{
 const f=fixture({role:'host',resource:10,runheader:RH,frame:FRAME,from_resource:9});
 assert.ok(f.hooks[TICK]);
 assert.equal(Object.keys(f.hooks).length,1);
 const tickThis=f.idleTick();
 assert.equal(tickThis.ours,true);
 assert.equal(f.nativeCalls.length,1);
 assert.equal(f.nativeCalls[0].address,GOTO);
 assert.equal(f.nativeCalls[0].action,ACTION);
 assert.deepEqual(Array.from(f.load(ACTION)),Array.from(f.ctx.NativeEventCore.frameAction(10)));
 // gotoFrame clobbered 0x530/0x52c; the script must have restored both.
 assert.equal(f.load(RH+0x530),EXPR);
 assert.equal(f.load(RH+0x52c),5);
 assert.equal(f.load(RH+0x30),3);
 assert.equal(f.load(RH+0x38),0x8000|10);
 assert.deepEqual(f.sent.map(m=>JSON.parse(JSON.stringify(m))),
  [{kind:'startup_navigation_applied',role:'host',resource:10,from_resource:9}]);
 assert.equal(f.ctx.rpc.exports.status().applied,true);
 // A later idle tick never travels twice.
 f.idleTick();
 assert.equal(f.nativeCalls.length,1);
 assert.equal(f.sent.length,1);
});

test('a pending user-driven transition is never doubled with our own',()=>{
 const f=fixture({role:'client',resource:12,runheader:RH,frame:FRAME,from_resource:9});
 f.store(RH+0x530,EXPR);f.store(RH+0x52c,5);f.store(RH+0x30,3);f.store(RH+0x38,0x8000|11);
 f.store(CTX,RH);f.store(RH+0x1c,FRAME);
 const tick=f.hooks[TICK],tickThis={};
 tick.onEnter.call(tickThis);
 assert.equal(tickThis.ours,true);
 tick.onLeave.call(tickThis);
 assert.equal(f.nativeCalls.length,0);
 assert.deepEqual(f.sent,[]);
 assert.equal(f.ctx.rpc.exports.status().applied,false);
 // Once the user's own transition clears, our jump still applies.
 f.store(RH+0x30,0);f.store(RH+0x38,0);
 tick.onEnter.call(tickThis);tick.onLeave.call(tickThis);
 assert.equal(f.nativeCalls.length,1);
 assert.equal(f.load(RH+0x38),0x8000|12);
});

test('an unacknowledged jump reports failure instead of retrying',()=>{
 const f=fixture({role:'host',resource:13,runheader:RH,frame:FRAME,from_resource:9},{refuseAck:true});
 const tickThis=f.idleTick();
 assert.equal(tickThis.ours,true);
 assert.equal(f.nativeCalls.length,1);
 assert.equal(f.sent.length,1);
 assert.equal(f.sent[0].kind,'startup_navigation_failed');
 assert.match(f.sent[0].error,/not acknowledged/);
 assert.equal(f.ctx.rpc.exports.status().applied,true);
 // One-shot even after failure: no second attempt, no throw, stack restored.
 f.idleTick();
 assert.equal(f.nativeCalls.length,1);
 assert.equal(f.sent.length,1);
 assert.equal(f.load(RH+0x530),EXPR);
 assert.equal(f.load(RH+0x52c),5);
});

test('a context that is no longer the bound frame never travels',()=>{
 const f=fixture({role:'host',resource:14,runheader:RH,frame:FRAME,from_resource:9});
 f.store(RH+0x530,EXPR);f.store(RH+0x52c,5);f.store(RH+0x30,0);
 f.store(CTX,RH+0x40000);f.store(RH+0x1c,FRAME);
 const tick=f.hooks[TICK],tickThis={};
 tick.onEnter.call(tickThis);
 assert.equal(tickThis.ours,false);
 tick.onLeave.call(tickThis);
 assert.equal(f.nativeCalls.length,0);
 assert.deepEqual(f.sent,[]);
 assert.equal(f.ctx.rpc.exports.status().applied,false);
});
