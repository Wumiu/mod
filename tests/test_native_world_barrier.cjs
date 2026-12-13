const{test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const source=fs.readFileSync('tools/native_role_trial.js','utf8');
function fixture(){
 const start=source.indexOf('worldSnapshot(command){'),end=source.indexOf('},cancel(){',start),events=[];
 const ctx={CONFIG:{role:'host',trial:'session',epoch:2,frame_resource:9},peerEpoch:3,populationEpoch:0,snapshotGeneration:0,
  snapshotBatches:new Map(),SNAPSHOT_CHUNK_SIZE:32,MAX_SNAPSHOT_ENTITIES:4096,
  pendingSnapshot:null,snapshotApplied:null,combatOpen:false,combatGeneration:0,peerKnown:true,peerVisible:true,peer:{},
  targets:null,targetsPending:null,authority:null,hitSequence:4,attackSequence:5,lastAttackApplied:5,hitReceipts:[],attackReceipts:[],
  closeOperations:()=>({hits:0,attacks:0}),RoleTrialCore:{validateReceipt:()=>true},send:e=>events.push(e)};
 vm.createContext(ctx);const holder=vm.runInContext('({'+source.slice(start,end+1)+'})',ctx);
 return{ctx,holder,events};
}
function command(generation=1){return{session_id:'session',host_epoch:2,client_epoch:3,resource:9,generation,population_epoch:1,
 world_revision:4,checksum:'sum',entities:[],attacks:[],receipts:[],chunk_index:0,chunk_count:1,total_entities:0};}
test('snapshot commands bind session, map, both lifetimes, population and attempt generation',()=>{
 const{ctx,holder}=fixture(),first=command();assert.equal(holder.worldSnapshot(first),true);
 assert.equal(ctx.pendingSnapshot.generation,1);
 for(const bad of [{...first,generation:0},{...first,session_id:'old'},{...first,host_epoch:1},{...first,client_epoch:2},
  {...first,resource:10},{...first,population_epoch:0}])assert.throws(()=>holder.worldSnapshot(bad),/invalid\/stale/);
 assert.throws(()=>holder.worldSnapshot({...first}),/invalid\/stale world snapshot command/);
 assert.equal(ctx.pendingSnapshot.checksum,'sum');
});
test('partial pages never become an applicable snapshot',()=>{
 const{ctx,holder,events}=fixture(),entities=Array.from({length:65},(_,id)=>({id:'e'+id,hp:10}));
 for(let index=0;index<3;index++){
  const page={...command(5),entities:entities.slice(index*32,(index+1)*32),chunk_index:index,chunk_count:3,total_entities:65};
  assert.equal(holder.worldSnapshot(page),true);
  if(index<2)assert.equal(ctx.pendingSnapshot,null);
 }
 assert.equal(ctx.pendingSnapshot.entities.length,65);
 assert.equal(events.filter(e=>e.complete).length,1);
});
test('closing a pending barrier invalidates its snapshot before a later game tick',()=>{
 const{ctx,holder}=fixture();holder.worldSnapshot(command(2));
 holder.combat({open:false,session_id:'session',host_epoch:2,client_epoch:3,resource:9,generation:2,world_revision:4});
 assert.equal(ctx.pendingSnapshot,null);assert.equal(ctx.snapshotApplied,null);assert.equal(ctx.combatOpen,false);
 holder.worldSnapshot(command(3));ctx.snapshotApplied={...ctx.pendingSnapshot};
 assert.equal(holder.combat({open:true,session_id:'session',host_epoch:2,client_epoch:3,resource:9,generation:3,world_revision:4}),true);
 assert.equal(ctx.combatGeneration,3);assert.equal(ctx.combatOpen,true);
 assert.throws(()=>holder.worldSnapshot(command(4)),/open combat/);
});
