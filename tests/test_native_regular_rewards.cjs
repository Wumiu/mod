/* Run the actual role mask and HP mirror against a small event-table fixture.
 * The simulated events below model the R9 G9194/G9195 guards, including the
 * vanilla AV16 clear. They do not replace a two-window reward playtest. */
const {test}=require('node:test');
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('tools/native_role_trial.js','utf8');
function section(start,end){
 const a=source.indexOf(start),b=source.indexOf(end,a);
 assert.ok(a>=0&&b>a);
 return source.slice(a,b);
}
const adapter=section('function maskDeathSideEffects(){','let maskJournalKey=')+
 section('function setHP(r,hp){','function readBars(){');

function fixture(role,{mode='shared',first=9194,absorption=true,allowDeath=true,money=100}={}){
 const group=(source_group,offset)=>({source_group,offset});
 const death_config={reward_groups:[group(first,10),group(first+1,20)],
  absorption_groups:[group(101,30),group(102,40)],absorption_grant_groups:[102]};
 const flags=new Map([[14,0],[24,0],[34,1],[44,2],[54,0x4000]]);
 const events=[],masked=[],wallet={money,drops:0};
 const ctx={CONFIG:{role,sync_mode:mode,death_config},allowDeath,absorption,masked,
  deathMasked:false,rewardBaseline:null,send:e=>events.push(e),
  globals:()=>i=>{assert.equal(i,61);return wallet.money;},
  program:{add(offset){
   assert.ok(flags.has(offset));
   return {readU16:()=>flags.get(offset),writeU16:v=>flags.set(offset,v)};
  }},
  inTable:()=>true,lethalFor:()=>true,numericCell:()=>{},
  valueCell:(p,index)=>({writeU32(){},add:()=>({writeS32:v=>{p[index]=v;}})})};
 vm.runInNewContext(adapter,ctx);
 ctx.maskDeathSideEffects();
 function mirror(enemy,hp){
  ctx.setHP({p:enemy},hp);
  if(enemy[7]>0||enemy[16]<1)return;
  if(!(flags.get(14)&0x4000))wallet.drops++;
  if(!(flags.get(24)&0x4000)){wallet.money+=enemy[16];enemy[16]=0;}
 }
 return {ctx,flags,events,masked,wallet,mirror};
}

test('both local wallets and drop groups survive the death guard on all six maps',()=>{
 for(const role of ['host','client'])for(const mode of ['guest','shared'])
  for(const first of [9194,9124,9327,9130,9137,9142]){
   const f=fixture(role,{mode,first});
   f.ctx.maskDeathSideEffects();
   assert.equal(f.events.length,1);
   assert.deepEqual(Array.from(f.events[0].blocked_groups),[101]);
   assert.deepEqual(f.masked.map(m=>m.source),[101]);
   assert.equal(f.flags.get(14),0);
   assert.equal(f.flags.get(24),0);
   assert.equal(f.flags.get(54),0x4000,'an existing Boss event mask is untouched');
  }
});

test('two R9 deaths pay the client locally; repeated HP mirrors retain the native AV16 clear',()=>{
 for(const role of ['host','client']){
  const f=fixture(role);
  for(const expected of [116,132]){
   const enemy={7:68,16:16};
   f.mirror(enemy,17);
   assert.equal(f.wallet.money,expected-16);
   f.mirror(enemy,0);
   assert.equal(f.wallet.money,expected);
   assert.equal(enemy[16],0);
   f.mirror(enemy,0);
   assert.equal(f.wallet.money,expected);
  }
  assert.equal(f.wallet.drops,2);
  f.wallet.money-=90;
  f.mirror({7:68,16:16},0);
  assert.deepEqual(f.wallet,{money:58,drops:3},'a fresh spawn earns once after local spending');
 }
});

test('absorption and nonlethal gates are independent from ordinary rewards',()=>{
 const gated=fixture('client',{absorption:false});
 assert.deepEqual(gated.masked.map(m=>m.source),[101,102]);
 assert.equal(gated.flags.get(34),0x4001);
 assert.equal(gated.flags.get(44),0x4002);
 const off=fixture('client',{allowDeath:false});
 assert.equal(off.masked.length,0);
 assert.equal(off.events.length,0);
});
