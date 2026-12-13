const{test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const code=fs.readFileSync('tools/native_role_trial.js','utf8');
const begin=code.indexOf('function replayAttacks(list){'),end=code.indexOf('\nfunction fixed(',begin);
assert(begin>=0&&end>begin);
function fixture(fail=false){
 class P{constructor(n){this.n=n;}add(n){return new P(this.n+n);}readU16(){return 332;}readU32(){return 0;}readS32(){return 944;}readPointer(){return this;}isNull(){return !this.n;}}
 const body={p:new P(200),num:2,oi:781},graphic={p:new P(300),num:3,oi:782},registrar={p:new P(400),num:4,oi:738};
 const projectile={p:new P(600),num:6,oi:899,creation_id:10},calls=[],positions=[],owned=[],events=[];
 const domain={run(bindings){calls.push(bindings);if(fail){const e=new Error('failed after native create');e.created=[projectile];throw e;}return[projectile];},summary:()=>({restored:true})};
 const ctx={CONFIG:{body:{addr:0},visual:{addr:0},npc_attack_groups:[{offset:100,created:{oi:899,hfii:251}}]},
  allAttackGroups:[{offset:100,created:{oi:899,hfii:251}}],lastAttackApplied:0,attackReplayGaveUp:false,attacksReplayed:0,cancelled:false,attackActors:new Map([['enemy',body]]),rh:new P(1000),
  recordFor:()=>({p:new P(100),oi:781}),enemyGraphic:()=>graphic,inTable:()=>true,eventRegistrar:()=>registrar,
  attackDomain:()=>domain,ptr:n=>new P(n),owned,ownedSlots:()=>new Set(),ownNativeAttack:r=>owned.push(r),position:(p,x,y)=>positions.push([p.n,x,y]),send:e=>events.push(e),
  attackReceipts:[],emitReceipt:(list,a,outcome,reason)=>{const receipt={sequence:a.sequence,outcome,reason};list.push(receipt);events.push({kind:'attack_receipt',...receipt});return receipt;}};
 vm.createContext(ctx);vm.runInContext(code.slice(begin,end),ctx);
 return{ctx,calls,positions,owned,events,attack:{sequence:1,target:'enemy',oi:899,hfii:251,group:100,x:956,y:673,layer:6}};
}
test('actual enemy replay binds ForEach, requires a created projectile, keeps host birth position and ignores retransmissions',()=>{
 const f=fixture();f.ctx.replayAttacks([f.attack]);f.ctx.replayAttacks([f.attack]);
 assert.equal(f.calls.length,1);assert.equal(f.calls[0].get(738)[0].oi,738);
 assert.equal(f.ctx.lastAttackApplied,1);assert.equal(f.ctx.attacksReplayed,1);
 assert.deepEqual(f.positions,[[600,956,673]]);assert.equal(f.owned.length,1);assert.equal(f.ctx.cancelled,false);
});
test('a withdrawn Boss attack consumes its sequence once, even if the client still sees the caster',()=>{
 const f=fixture(),withdrawn={sequence:1,target:'dynamic:boss:succubus:native:13150:3227566:0',cancelled:true};
 const packet=[withdrawn,{...f.attack,sequence:2}];
 f.ctx.replayAttacks(packet);f.ctx.replayAttacks(packet);
 assert.equal(f.ctx.cancelled,false);assert.equal(f.ctx.lastAttackApplied,2);assert.equal(f.calls.length,1);
 assert.deepEqual(f.ctx.attackReceipts.map(r=>r.outcome),['cancelled','committed']);
 const played=fixture();played.ctx.replayAttacks([played.attack]);
 played.ctx.replayAttacks([{sequence:1,target:played.attack.target,cancelled:true}]);
 assert.equal(played.calls.length,1);assert.deepEqual(played.ctx.attackReceipts.map(r=>r.outcome),['committed']);
});
test('native partial creation is retained for cleanup, without ack or a false successful replay',()=>{
 const f=fixture(true);f.ctx.replayAttacks([f.attack]);
 assert.equal(f.ctx.lastAttackApplied,0);assert.equal(f.ctx.attacksReplayed,0);assert.equal(f.owned.length,1);
 assert.equal(f.ctx.cancelled,true);assert(f.events.some(e=>e.kind==='probe_error'));
});
test('transient missing local 782 graphic skips one attack without terminating the session',()=>{
 const f=fixture(false);f.ctx.enemyGraphic=()=>null;
 f.ctx.replayAttacks([f.attack]);
 assert.equal(f.ctx.cancelled,false);
 assert.equal(f.ctx.lastAttackApplied,1);
 assert.equal(f.ctx.attacksReplayed,0);
 assert.equal(f.ctx.attackReceipts.length,1);
 assert.equal(f.ctx.attackReceipts[0].outcome,'cancelled');
 assert(f.events.some(e=>e.kind==='trial_enemy_attack_skipped'&&e.reason==='enemy graphic unavailable'));
});
