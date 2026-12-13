const{test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const source=fs.readFileSync('tools/native_role_trial.js','utf8');

test('unvisited enemy interest runs while the combat snapshot barrier is still closed',()=>{
 const start=source.indexOf('function syncWorldInterest(){'),end=source.indexOf('\nfunction snapshot(){',start);
 let active=false;const calls=[],proxy={p:'interest'},ghost={p:'ghost'};
 const ctx={CONFIG:{role:'client',frame_resource:9,body:{hfii:41,layer:6}},peerAuthorized:true,
  peer:{epoch:1,sequence:0,resource:9,pose:{x:500,y:300},target_pose:{body_x:490,body_y:339}},
  lastPeerApplied:-1,lastPeerEpochApplied:1,combatOpen:false,combatGeneration:0,remoteEffects:new Map(),remoteWeapons:new Map(),remoteBars:new Map(),
  barOriginals:new Map(),dualTarget:null,barsHidden:false,interestBody:null,ghost:null,guide:null,
  worldInterest:{active:()=>active,start(){active=true;calls.push('start');},step(){calls.push('step');},pause(){active=false;calls.push('pause');}},
  spawnTemplate:()=>proxy,spawn:()=>ghost,hide:()=>{},show:()=>{},inTable:()=>true,
  position:(p,x,y)=>calls.push([p,x,y]),applyPose:()=>{},updateGuide:()=>{},send:()=>{},applied:0,retire:()=>{}};
 vm.createContext(ctx);vm.runInContext(source.slice(start,end),ctx);ctx.syncPeer();
 assert.equal(ctx.combatOpen,false);assert.equal(active,true);assert(calls.includes('start'));
 assert.deepEqual(calls[0],['interest',490,339]);
 ctx.peer={...ctx.peer,sequence:1,resource:10};ctx.syncPeer();assert.equal(active,false);
 ctx.peer={...ctx.peer,sequence:2,resource:9};ctx.syncPeer();assert.equal(active,true);
 assert.equal(calls.filter(c=>c==='start').length,2);
});

test('peer epochs permit sequence restart but reject delayed old-lifetime packets',()=>{
 const start=source.indexOf('rpc.exports={accept(data){'),end=source.indexOf('},control(command){',start);
 const ctx={rpc:{exports:{}},RoleTrialCore:{validate:()=>true},CONFIG:{role:'host'},closing:false,complete:false,peerAuthorized:true,
  peer:null,peerSequence:-1,peerEpoch:0,received:0,combatOpen:false,combatGeneration:0};
 vm.createContext(ctx);vm.runInContext(source.slice(start,end)+'}};',ctx);
 const accept=ctx.rpc.exports.accept;
 assert.equal(accept({epoch:1,sequence:50}),true);
 assert.equal(accept({epoch:1,sequence:49}),false);
 assert.equal(accept({epoch:2,sequence:0}),true);
 assert.equal(accept({epoch:1,sequence:999}),false);
 assert.equal(ctx.received,2);
 ctx.peerAuthorized=false;assert.equal(accept({epoch:2,sequence:999}),false,'presence(false) blocks delayed old packets');
});

test('first same-resource packet creates the peer immediately and clears old-frame presentation',()=>{
 const start=source.indexOf('function syncPeer(){'),end=source.indexOf('\nfunction snapshot(){',start);
 const events=[],retired=[],ghost={p:'ghost'};
 const ctx={CONFIG:{enemy_attack_replay:false,role:'host',frame_resource:10},
  peer:{epoch:2,sequence:0,resource:10,combat_generation:0,pose:{x:30,y:40},effects:[],attacks:[],hits:[],receipts:[]},
  lastPeerApplied:50,lastPeerEpochApplied:1,combatOpen:true,combatGeneration:0,remoteEffects:new Map([[1,{p:'old-effect'}]]),remoteWeapons:new Map(),remoteBars:new Map([[2,{p:'old-bar'}]]),
  barOriginals:new Map(),barsHidden:false,retire:r=>retired.push(r),inTable:()=>true,show:()=>{},ghost:null,
  spawn:()=>ghost,applyPose:()=>{},send:p=>events.push(p),guide:null,updateGuide:()=>{},worldInterest:null,
  dualTarget:null,switchFacts:null,counterPresentation:null,targets:null,hostAttack:null,applied:0,pendingHits:[],attackOutbox:[],
  closeOperations:()=>({hits:0,attacks:0})};
 vm.createContext(ctx);vm.runInContext(source.slice(start,end),ctx);ctx.syncPeer();
 assert.equal(ctx.ghost,ghost);assert.equal(ctx.applied,1);assert.equal(ctx.lastPeerEpochApplied,2);assert.equal(ctx.combatOpen,false);
 assert.equal(ctx.remoteEffects.size,0);assert.equal(ctx.remoteBars.size,0);
 assert.deepEqual(retired.map(r=>r.p),['old-effect','old-bar']);
 assert.equal(events.filter(e=>e.kind==='trial_peer_present').length,1);
 const present=events.find(e=>e.kind==='trial_peer_present');assert.equal(present.peer_epoch,2);assert.equal(present.peer_sequence,0);
 ctx.peer={epoch:3,sequence:0,resource:11,combat_generation:0,pose:{x:1,y:2},effects:[],attacks:[],hits:[],receipts:[]};ctx.syncPeer();
 assert.equal(ctx.ghost,null);assert.equal(ctx.applied,2);
});

test('late joiner becomes visible before any delayed world snapshot or combat barrier',()=>{
 const start=source.indexOf('function syncPeer(){'),end=source.indexOf('\nfunction snapshot(){',start);
 const events=[],ghost={p:'new-peer'};
 const ctx={CONFIG:{enemy_attack_replay:false,role:'client',frame_resource:10},
  peer:{epoch:4,sequence:0,resource:10,combat_generation:0,pose:{x:30,y:40},effects:[],attacks:[],hits:[],receipts:[]},
  lastPeerApplied:50,lastPeerEpochApplied:3,combatOpen:false,combatGeneration:0,remoteEffects:new Map(),remoteWeapons:new Map(),remoteBars:new Map(),
  barOriginals:new Map(),barsHidden:false,retire:()=>{throw new Error('old presentation must already be gone');},inTable:()=>true,
  show:()=>{},ghost:null,spawn:()=>ghost,applyPose:()=>{},send:p=>events.push(p),guide:null,updateGuide:()=>{},
  worldInterest:null,dualTarget:null,switchFacts:null,counterPresentation:null,targets:null,hostAttack:null,applied:0,
  pendingHits:[],attackOutbox:[]};
 vm.createContext(ctx);vm.runInContext(source.slice(start,end),ctx);
 const started=Date.now();ctx.syncPeer();const elapsed=Date.now()-started;
 assert.equal(ctx.ghost,ghost);assert.equal(ctx.combatOpen,false);assert.equal(ctx.applied,1);
 assert.equal(events.filter(e=>e.kind==='peer_proxy_applied').length,1);
 assert.ok(elapsed<1000,'visibility must not wait for a world snapshot');
});

test('lifetime changes reconcile operations without acknowledgement rollback',()=>{
 const start=source.indexOf('function syncPeer(){'),end=source.indexOf('\nfunction snapshot(){',start);
 function fixture(role){
  const ctx={CONFIG:{enemy_attack_replay:true,role,frame_resource:10},
   peer:{epoch:2,sequence:0,resource:11,combat_generation:1,receipts:[],attacks:[],hits:[]},
   lastPeerApplied:50,lastPeerEpochApplied:1,remoteEffects:new Map(),remoteWeapons:new Map(),remoteBars:new Map(),barOriginals:new Map(),barsHidden:false,
   retire:()=>{},inTable:()=>true,show:()=>{},ghost:null,guide:null,worldInterest:null,applied:0,pendingHits:[],reconciledHits:[],reconciledAttacks:[],send:()=>{},
   attackOutbox:[{sequence:5},{sequence:6}],attackSequence:6,lastAttackApplied:4,combatOpen:true,combatGeneration:1,
   closeOperations(reason){const closed={hits:0,attacks:ctx.attackOutbox.length};ctx.reconciledAttacks.push(...ctx.attackOutbox.map(a=>({...a,outcome:'cancelled',reason})));ctx.attackOutbox.length=0;return closed;}};
  vm.createContext(ctx);vm.runInContext(source.slice(start,end),ctx);return ctx;
 }
 const host=fixture('host');host.syncPeer();assert.equal(host.attackSequence,6);assert.equal(host.attackOutbox.length,0);assert.equal(host.reconciledAttacks.length,2);assert.equal(host.combatOpen,false);
 const client=fixture('client');client.syncPeer();assert.equal(client.lastAttackApplied,4);assert.equal(client.combatOpen,false);
});
