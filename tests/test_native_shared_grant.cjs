const {test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const SharedGrantCore=require('../tools/shared_grant_core.js');
const ENTRY=0x425F0, INDEX=1400, MAP_INDEX=1819;
const MAP_INDICES=[1799,1804,1805,1819,1820,1821,1822,1823];
function fixture({role='client',balance=10,epoch=1,resource=9,offset=1234,operation='add',source_group=7,
 mapBalance=0,mapIndices=MAP_INDICES,pickupActions=true}={}){
 const array=5000, cell=array+INDEX*16, ownerBase=100;
 const mem=new Map([[ownerBase+0x264,2000],[ownerBase+0x268,array],[cell,0],[cell+8,balance]]), events=[];
 mem.set(array+MAP_INDEX*16,0);mem.set(array+MAP_INDEX*16+8,mapBalance);
 let hook=null,active=true,reads=0,writeFails=false;
 class P{constructor(n){this.n=n;}add(n){return new P(this.n+n);}sub(p){return new P(this.n-p.n);}toUInt32(){return this.n>>>0;}
  equals(p){return this.n===p.n;}isNull(){return this.n===0;}readPointer(){return new P(mem.get(this.n)||0);}
  readU16(){return mem.get(this.n)||0;}readS16(){return mem.get(this.n)||0;}readU32(){reads++;return mem.get(this.n)||0;}readS32(){return mem.get(this.n)||0;}
  writeU32(n){if(writeFails)throw new Error('unavailable');mem.set(this.n,n);}writeS32(n){mem.set(this.n,n);}}
 const ctx={CONFIG:{global_owner:ownerBase},game:{base:new P(10000)},program:new P(9000),current:()=>active,
  Interceptor:{attach:(p,cb)=>{hook=cb;return{detach(){}};}},ptr:n=>new P(n),send:e=>events.push(e),SharedGrantCore};
 vm.createContext(ctx);vm.runInContext(fs.readFileSync('tools/native_shared_grant.js','utf8'),ctx);
 const profile={schema:'bloodroot.shared_grant.v1',resource,switch_oi:1806,denied:[61,499,500,501],allow:[INDEX],entries:[ENTRY],map_indices:mapIndices,
  actions:pickupActions?[{offset,opcode:5,operation,index:INDEX,entry:ENTRY,source_group}]:[]};
 const api=ctx.NativeSharedGrant.create({game:ctx.game,program:ctx.program,current:ctx.current,profile,role,trial:'T',resource,epoch:()=>epoch});
 const command=(id,delta,o={})=>({session_id:'T',command_id:id,client_epoch:o.client_epoch??epoch,resource:o.resource??resource,
  index:o.index??INDEX,operation:o.operation??operation,before:o.before??0,after:o.after??(o.before??0)+delta,delta});
 const mapCommand=(overrides={})=>({...command('grant:map:'+MAP_INDEX,1,{index:MAP_INDEX,operation:'set'}),source_group:null,...overrides});
 return {api,events,mem,cell,command,mapCommand,summary:()=>api.summary(),balance:()=>mem.get(cell+8),
  mapBalance:(index=MAP_INDEX)=>mem.get(array+index*16+8)||0,
  setMap(value,type=0,index=MAP_INDEX){mem.set(array+index*16,type);mem.set(array+index*16+8,value);},
  setOwner(available){mem.set(ownerBase+0x268,available?array:0);},
  setCount(count){mem.set(ownerBase+0x264,count);},
  setCurrent(value){active=value;},setWriteFails(value){writeFails=value;},reads:()=>reads,
  hostPickup(delta,at=offset){const inv={hit:null};hook.onEnter.call(inv,[new P(9000+at)]);if(inv.hit)mem.set(cell+8,mem.get(cell+8)+delta);hook.onLeave.call(inv);}};
}
test('host grant carries its source group so the ledger can identify the chest',()=>{
 const f=fixture({role:'host',balance:10,source_group:13});
 f.hostPickup(5);
 const g=f.events.find(e=>e.kind==='trial_shared_grant');
 assert.equal(g.source_group,13);assert.equal(g.index,INDEX);assert.equal(g.operation,'add');assert.equal(g.delta,5);
});
test('host hook ignores a foreign action offset',()=>{
 const f=fixture({role:'host'});f.hostPickup(5,9999);
 assert.equal(f.events.filter(e=>e.kind==='trial_shared_grant').length,0);
});
test('client applies an add delta once and dedups retransmission',()=>{
 const f=fixture({role:'client',balance:10}),c=f.command('grant:9:1:1',5);
 assert.equal(f.api.accept(c),true);f.api.step();f.api.accept(c);f.api.step();
 assert.equal(f.balance(),15);
 assert.equal(f.events.filter(e=>e.kind==='trial_shared_grant_applied').length,1);
});
test('a command for another client epoch is rejected before any write',()=>{
 const f=fixture({role:'client',balance:10,epoch:1});
 assert.equal(f.api.accept(f.command('grant:9:1:1',5,{client_epoch:2})),false);
 f.api.step();assert.equal(f.balance(),10);
});
test('a denied currency index is rejected even with valid arithmetic',()=>{
 const f=fixture({role:'client',balance:10});
 assert.equal(f.api.accept(f.command('grant:9:1:1',5,{index:61})),false);
 f.api.step();assert.equal(f.balance(),10);
});
test('a set latch never lowers the client cell',()=>{
 const f=fixture({role:'client',balance:10,operation:'set'});
 f.api.accept(f.command('grant:9:1:1',20,{operation:'set',before:0,after:20}));f.api.step();
 assert.equal(f.balance(),20);
 f.api.accept(f.command('grant:9:1:2',15,{operation:'set',before:0,after:15}));f.api.step();
 assert.equal(f.balance(),20);
});

test('host first step backfills old map rights without any pickup hooks',()=>{
 const f=fixture({role:'host',mapBalance:7,pickupActions:false});
 assert.equal(f.summary().hooked,0);assert.equal(f.events.length,0);
 f.api.step();
 assert.equal(f.events.length,1);
 assert.deepEqual(JSON.parse(JSON.stringify(f.events[0])),{
  kind:'trial_shared_grant',role:'host',session_id:'T',resource:9,epoch:1,
  command_id:'grant:map:1819',index:1819,operation:'set',before:0,after:1,delta:1,source_group:null
 });
 assert.equal(f.mapBalance(),7);assert.equal(f.summary().maps_sent,1);
});

test('host detects later ownership once and never grants absent maps',()=>{
 const f=fixture({role:'host',pickupActions:false});
 f.api.step();assert.equal(f.events.length,0);
 f.setMap(1);
 for(let i=0;i<30;i++)f.api.step();
 assert.equal(f.events.length,1);
 f.setMap(0);for(let i=0;i<30;i++)f.api.step();
 f.setMap(4);for(let i=0;i<60;i++)f.api.step();
 assert.equal(f.events.length,1);
 assert.equal(f.events[0].index,MAP_INDEX);
});

test('host map ids remain identical across resources and epochs',()=>{
 const a=fixture({role:'host',mapBalance:1,resource:9,epoch:1});
 const b=fixture({role:'host',mapBalance:2,resource:12,epoch:9});
 a.api.step();b.api.step();
 assert.equal(a.events[0].command_id,b.events[0].command_id);
 assert.equal(b.events[0].epoch,9);assert.equal(b.events[0].resource,12);
});

test('host observes only profile maps, with bounded throttled reads',()=>{
 const f=fixture({role:'host',pickupActions:false});
 f.setMap(1,0,1800);f.setMap(1,0,501);f.setMap(1,0,61);
 f.api.step();const reads=f.reads();
 for(let i=0;i<29;i++)f.api.step();
 assert.equal(f.reads(),reads);assert.equal(f.events.length,0);
 f.api.step();assert.ok(f.reads()>reads);
 for(const index of MAP_INDICES)f.setMap(1,0,index);
 for(let i=0;i<30;i++)f.api.step();
 assert.equal(f.events.length,MAP_INDICES.length);
 const done=f.reads();for(let i=0;i<60;i++)f.api.step();
 assert.equal(f.reads(),done);
});

test('host skips unavailable, noninteger, zero and negative map cells and retries',()=>{
 const f=fixture({role:'host',mapBalance:1});
 f.setOwner(false);f.api.step();assert.equal(f.events.length,0);
 f.setOwner(true);f.setMap(1,2);
 for(let i=0;i<30;i++)f.api.step();assert.equal(f.events.length,0);
 f.setMap(-1);for(let i=0;i<30;i++)f.api.step();assert.equal(f.events.length,0);
 f.setMap(0);for(let i=0;i<30;i++)f.api.step();assert.equal(f.events.length,0);
 f.setMap(1);for(let i=0;i<30;i++)f.api.step();assert.equal(f.events.length,1);
});

test('client writes a map right only in step and dedups pending/applied commands',()=>{
 const f=fixture(),c=f.mapCommand({resource:12});
 assert.equal(f.api.accept(c),true);assert.equal(f.api.accept(c),true);
 assert.equal(f.mapBalance(),0);assert.equal(f.summary().pending,1);assert.equal(f.events.length,0);
 f.api.step();assert.equal(f.mapBalance(),1);
 assert.equal(f.api.accept(c),true);f.api.step();
 assert.equal(f.mapBalance(),1);assert.equal(f.events.length,1);
 assert.equal(f.events[0].kind,'trial_shared_grant_applied');assert.equal(f.events[0].reason,'write');
});

test('client map rights use max(current,1), including existing rights and negative integers',()=>{
 for(const value of [-1,0,1,7,2147483647]){
  const f=fixture({mapBalance:value}),c=f.mapCommand();
  f.api.accept(c);f.api.step();f.api.accept(c);f.api.step();
  assert.equal(f.mapBalance(),Math.max(value,1));assert.equal(f.events.length,1);
  assert.equal(f.events[0].wrote,value<1);
 }
});

test('client unavailable map cells stay pending without ack until safe to apply',()=>{
 for(const unavailable of ['owner','type','count','write']){
  const f=fixture();f.api.accept(f.mapCommand());
  if(unavailable==='owner')f.setOwner(false);
  if(unavailable==='type')f.setMap(5,2);
  if(unavailable==='count')f.setCount(MAP_INDEX);
  if(unavailable==='write')f.setWriteFails(true);
  for(let i=0;i<3;i++)f.api.step();
  assert.equal(f.events.length,0,unavailable);assert.equal(f.summary().pending,1);
  assert.equal(f.summary().applied,0);
  f.setOwner(true);f.setCount(2000);f.setMap(0);f.setWriteFails(false);f.api.step();
  assert.equal(f.events.length,1);assert.equal(f.mapBalance(),1);assert.equal(f.summary().pending,0);
 }
});

test('invalid map commands cannot target other cells or use quantity operations',()=>{
 const f=fixture();
 for(const patch of [
  {index:1400},{index:1800},{index:501},{index:61},{index:8191},{index:'1819'},
  {command_id:'grant:map:1800',index:1800},{command_id:'grant:map:01819'},
  {command_id:'grant:map:1819:1'},{command_id:'grant:9:1:1'},
  {operation:'add'},{operation:'subtract'},{before:1,after:2},{after:2,delta:2},
  {delta:0},{source_group:7},{source_group:undefined},{session_id:'other'},{client_epoch:2}
 ])assert.equal(f.api.accept(f.mapCommand(patch)),false,JSON.stringify(patch));
 f.api.step();assert.equal(f.mapBalance(),0);assert.equal(f.balance(),10);assert.equal(f.events.length,0);
 const c=f.mapCommand();f.api.accept(c);f.api.step();
 assert.equal(f.api.accept({...c,operation:'add'}),false);
 assert.equal(f.api.accept({...c,index:1400}),false);
 assert.equal(f.api.accept({...c,client_epoch:2}),false);
});

test('map steps honor the current game context and stop without writes or sends',()=>{
 for(const role of ['host','client']){
  const f=fixture({role,mapBalance:role==='host'?1:0});
  if(role==='client')f.api.accept(f.mapCommand());
  f.setCurrent(false);f.api.step();assert.equal(f.reads(),0);assert.equal(f.events.length,0);
  f.setCurrent(true);f.api.step();assert.equal(f.events.length,1);
  f.api.stop();const reads=f.reads();f.api.step();assert.equal(f.reads(),reads);
  assert.equal(f.api.accept(f.mapCommand()),false);
 }
});

test('ordinary noninteger pickup skips still ack while a map is pending',()=>{
 const f=fixture();f.mem.set(f.cell,2);f.setMap(1,2);
 f.api.accept(f.command('grant:9:1:1',5));f.api.accept(f.mapCommand());f.api.step();
 assert.equal(f.balance(),10);assert.equal(f.events.length,1);assert.equal(f.events[0].reason,'skip');
 assert.equal(f.summary().pending,1);assert.equal(f.summary().applied,1);
});

test('native map profile refuses malformed or overlapping indices',()=>{
 for(const mapIndices of [null,[],[1819,1819],[1820,1819],[1819.5],[8192],[-1],[61],[501],[1400],['1819']]){
  assert.throws(()=>fixture({mapIndices}),/map indices/);
 }
});