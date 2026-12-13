const{test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const source=fs.readFileSync('tools/native_role_trial.js','utf8');
test('actual native cleanup preserves an observed legitimate death but cannot hide an unexplained HP mismatch',()=>{
 for(const seen of [true,false]){
  const events=[],r={id:'enemy',p:{hp:0},live:true};
  const ctx={complete:false,owned:[],inTable:r=>r.live,healthBackups:new Map([['a',{r,hp:68}]]),number:(p)=>p.hp,allowDeath:true,lethalFor:()=>true,
   deathObserved:new Set(seen?['enemy']:[]),corpseObserved:new Set(),masked:[],conditionBackups:[],phaseBackups:new Map(),CONFIG:{role:'client',epoch:1},
   cleanReason:'cancelled',received:0,applied:0,localHits:0,hostCommits:0,combatGeneration:0,combatOpen:false,hitSequence:0,attackSequence:0,lastAttackApplied:0,dualTarget:null,worldInterest:null,switchFacts:null,counterPresentation:null,encounterObserver:null,encounterAdapter:null,
   targets:null,authority:null,attacksReplayed:0,skillEffects:{summary:()=>({})},enemyProvenance:null,absorption:null,hostAttack:null,send:e=>events.push(e),
   nativeMetrics:{snapshot_table_scans:0,snapshot_slots_scanned:0,effect_template_lookups:0},
   combatHP(r){return ctx.number(r.p,7);},remoteBars:new Map(),barOriginals:new Map(),barUpdates:0,guide:null,
   operationJournal:{summary:()=>({counts:{awaiting_reconciliation:0}})},reconciledHits:[],reconciledAttacks:[],RoleTrialCore:{keyOf:row=>row}};
  vm.createContext(ctx);vm.runInContext(source.slice(source.indexOf('function finish(){'),source.indexOf('\nconst birthHook=')),ctx);ctx.finish();
  assert.equal(events[0].restored_health,seen);assert.equal(events[0].health_outcomes[0].disposition,seen?'preserved_dead':'mismatch');
 }
});
test('reused native slots are excluded only while their owned generation is still live',()=>{
 const ctx={owned:[{num:7,live:false},{num:8,live:true}],inTable:r=>r.live};vm.createContext(ctx);
 const start=source.indexOf('function ownedSlots(){'),end=source.indexOf('\n',start);
 vm.runInContext(source.slice(start,end),ctx);assert.deepEqual([...ctx.ownedSlots()],[8]);
});
