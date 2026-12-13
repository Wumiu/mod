'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const adapter=require('../tools/native_encounter_adapter.js');
function spec(group){return {source_group:group,offset:group*100,size:80,action_offset:group*100+16,flags:0,conditions:[]};}
function application(group,children=[]){return {source_group:group,groups:[spec(group),...children.map(spec)],actor_ois:[748]};}
function profile(){return {encounter_id:'blood-knight',resource:10,native_adapted:true,owned_ois:[812],gate_ois:[909,1276],
  transitions:[
    {kind:'start',source_group:13107,writes:[{index:499,value:1,action_offset:1}]},
    {kind:'boss_defeated',source_group:13123,writes:[{index:499,value:2,action_offset:2}]},
    {kind:'players_defeated',source_group:13605,writes:[{index:499,value:2,action_offset:3}]},
    {kind:'dialogue_completed',source_group:13138,writes:[{index:499,value:4,action_offset:4},{index:500,value:1,action_offset:5}]}],
  native_plan:{entry:{body_oi:748,min_x_exclusive:2176,max_x_exclusive:2560},start_gate_groups:[13121,13122],combat_ois:[812],lethal_ois:[812],attack_groups:[],
    applications:[application(13107,[13108]),application(13123),application(13605),application(13138),application(13121),application(13122)]}};}
function fixture(options={}){
  const values={499:0,500:0},events=[],retired=[],calls=[];let position={x:2000,y:20},hostEpoch=7,clientEpoch=11;
  const native=adapter.create({profiles:[profile()],role:options.role||'client',sessionId:'session',resource:10,
    hostEpoch:()=>hostEpoch,clientEpoch:()=>clientEpoch,current:()=>true,bodyPosition:()=>position,entryAllowed:()=>!options.wrongRoom,
    readGlobal:index=>values[index],writeGlobal:(index,value)=>{values[index]=value;},emit:event=>events.push(event),
    applyNative(applications,created){
      calls.push({groups:applications.map(a=>a.source_group),created});
      if(options.fail)throw new Error('injected interruption');
      for(const a of applications)if([13107,13123,13605,13138].includes(a.source_group)){
        const t=profile().transitions.find(t=>t.source_group===a.source_group);for(const w of t.writes)values[w.index]=w.value;
      }
      if(options.badReadback&&applications.some(a=>a.source_group===13123)){values[499]=1;return [];}
      return applications.filter(a=>a.source_group===13107).map(a=>({source_group:a.source_group,action_offset:16,oi:812,slot:4,creation_id:9}));
    },retireCreated:row=>retired.push(row),onCreated:rows=>{
      if(options.failCreated)throw new Error('injected entity registration interruption');
      events.push({kind:'created_registered',rows:rows.map(row=>({...row}))});
    }});
  function command(transition,extra={}){const groups={start:13107,boss_defeated:13123,players_defeated:13605,dialogue_completed:13138};
    return {session_id:'session',resource:10,host_epoch:hostEpoch,client_epoch:clientEpoch,generation:1,command_id:transition,
      encounter_id:'blood-knight',transition,...extra};}
  return {native,values,events,retired,calls,command,setPosition:value=>{position=value;},setClientEpoch:value=>{clientEpoch=value;}};
}
test('real position entry changes emit bounded native observations',()=>{
  const f=fixture();f.native.poll();assert.equal(f.events.at(-1).inside,false);
  f.setPosition({x:2200,y:20});f.native.poll();f.native.poll();
  assert.equal(f.events.filter(e=>e.kind==='native_encounter_entry').length,2);
  assert.equal(f.events.at(-1).inside,true);
  f.setPosition({x:2600,y:20});f.native.poll();assert.equal(f.events.at(-1).inside,false);
});

test('sharing the Boss horizontal range on another floor does not admit an entry',()=>{
 const f=fixture({wrongRoom:true});f.setPosition({x:2300,y:1216});f.native.poll();
 assert.equal(f.events.at(-1).inside,false);
});
test('a rematch start resets a completed replica and recreates the Boss',()=>{
 const f=fixture();
 assert.equal(f.native.apply(f.command('start',{generation:1})).outcome,'applied');
 assert.equal(f.native.apply(f.command('boss_defeated',{generation:2})).outcome,'applied');
 assert.equal(f.native.apply(f.command('dialogue_completed',{generation:3})).outcome,'applied');
 assert.equal(f.native.summary()['blood-knight'].phase,'completed');
 const r=f.native.apply(f.command('start',{generation:4,command_id:'rematch-start'}));
 assert.equal(r.outcome,'applied');
 assert.equal(f.native.summary()['blood-knight'].phase,'combat');
 assert.ok(f.retired.length>=1);
});
test('start applies the original root, child scope and both gate constructors',()=>{
  const f=fixture(),r=f.native.apply(f.command('start'));
  assert.equal(r.outcome,'applied');assert.deepEqual(f.calls[0].groups,[13107,13121,13122]);
  assert.equal(f.values[499],1);assert.match(r.created[0].id,/blood-knight/);
});
test('host applies the same authorized start and returns a host-lifetime receipt',()=>{
  const f=fixture({role:'host'}),result=f.native.apply(f.command('start'));
  assert.equal(result.outcome,'applied');
  const receipt=f.events.find(e=>e.kind==='native_encounter_applied');
  assert.equal(receipt.role,'host');assert.equal(receipt.epoch,7);assert.equal(receipt.command_id,'start');
  assert.deepEqual(result.created[0].spawn,{kind:'dynamic',parent_id:'blood-knight',event_point:'native:13107:16',ordinal:0,generation:1});
});
test('retransmission is idempotent but command identity reuse and old epochs are rejected',()=>{
  const f=fixture(),first=f.native.apply(f.command('start')),again=f.native.apply(f.command('start'));
  assert.equal(again.duplicate,true);assert.equal(f.calls.length,1);
  assert.throws(()=>f.native.apply(f.command('start',{transition:'boss_defeated'})),/reused/);
  assert.throws(()=>f.native.apply(f.command('other',{generation:2,host_epoch:8})),/stale/);
});
test('boss death and player rescue are separate outcomes; dialogue is ordered',()=>{
  for(const transition of ['boss_defeated','players_defeated']){
    const f=fixture();f.native.apply(f.command('start'));
    assert.throws(()=>f.native.apply(f.command('dialogue_completed',{generation:2})),/phase/);
    const result=f.native.apply(f.command(transition,{generation:2}));assert.equal(result.phase,'aftermath');
    const calls=f.calls.length;
    const done=f.native.apply(f.command('dialogue_completed',{generation:3}));
    assert.equal(done.phase,'completed');assert.deepEqual(f.values,{499:2,500:0});
    assert.equal(f.calls.length,calls);
  }
});
test('interrupted application restores globals and retires only newly created instances',()=>{
  const f=fixture({badReadback:true});f.native.apply(f.command('start'));f.values[499]=1;const result=f.native.apply(f.command('boss_defeated',{generation:2}));
  assert.equal(result.outcome,'failed');assert.equal(f.values[499],1);
  assert.equal(f.events.at(-1).kind,'native_encounter_apply_failed');
});
test('late join replays the authoritative sequence on a fresh native lifetime',()=>{
  const f=fixture();f.native.apply(f.command('start'));f.native.apply(f.command('boss_defeated',{generation:2}));
  f.setClientEpoch(12);const late=fixture();late.setClientEpoch(12);
  late.native.apply(late.command('start'));late.native.apply(late.command('boss_defeated',{generation:2}));
  assert.equal(late.native.summary()['blood-knight'].phase,'aftermath');
});
test('the client suppresses live constructors and leaves the approach group running',()=>{
  const row=profile();
  row.native_plan.resume_groups=[spec(13118)];
  const suppressed=adapter.suppressedLiveGroups(row).map(group=>group.source_group);
  assert.deepEqual(suppressed,[13107,13108,13121,13122,13118]);
  assert.equal(suppressed.includes(13605),false);
  assert.equal(suppressed.includes(13123),false);
});
test('a live rescue records aftermath without replaying the settlement, then dialogue applies',()=>{
  const client=fixture({role:'client'});
  client.native.apply(client.command('start'));
  assert.throws(()=>client.native.apply(client.command('dialogue_completed',{generation:4})),/phase/);
  const noted=client.native.noteLive(client.command('players_defeated',{generation:4,command_id:'live-rescue:1'}));
  assert.equal(noted.outcome,'noted');
  assert.equal(noted.phase,'aftermath');
  assert.equal(client.calls.length,1);
  assert.equal(client.values[499],1);
  assert.equal(client.events.some(event=>event.kind==='native_live_outcome_noted'),true);
  const again=client.native.noteLive(client.command('players_defeated',{generation:4,command_id:'live-rescue:1'}));
  assert.equal(again.duplicate,true);
  assert.equal(client.calls.length,1);
  const dialogue=client.native.apply(client.command('dialogue_completed',{generation:5}));
  assert.equal(dialogue.outcome,'applied');
  assert.equal(dialogue.phase,'completed');
  assert.deepEqual(client.values,{499:1,500:0});
  assert.equal(client.calls.length,1);
  const hostDialogue=fixture({role:'host'});
  hostDialogue.native.apply(hostDialogue.command('start'));
  hostDialogue.native.noteLive(hostDialogue.command('players_defeated',{generation:2,command_id:'live-rescue:host-dialogue'}));
  const hostDone=hostDialogue.native.apply(hostDialogue.command('dialogue_completed',{generation:3}));
  assert.equal(hostDone.phase,'completed');
  assert.deepEqual(hostDialogue.values,{499:4,500:1});
  const host=fixture({role:'host'});
  const hostNote=host.native.noteLive(host.command('players_defeated',{generation:5,command_id:'live-rescue:host'}));
  assert.equal(hostNote.phase,'aftermath');
  assert.equal(host.calls.length,0);
  assert.equal(host.values[499],0);
});
test('a party wipe does not replay the heal settlement from a dormant host',()=>{
  const host=fixture({role:'host'});
  assert.throws(()=>host.native.apply(host.command('players_defeated',{generation:5,command_id:'party-wipe:10:blood-knight'})),/phase/);
  assert.equal(host.calls.length,0);
  assert.equal(host.values[499],0);
  const local=fixture({role:'host'});
  assert.throws(()=>local.native.apply(local.command('players_defeated',{generation:1,command_id:'local-rescue'})),/phase/);
  assert.equal(local.calls.length,0);
});
test('a second start at the same generation does not replay or drop the fight',()=>{
  const f=fixture();
  const first=f.native.apply(f.command('start'));
  const again=f.native.apply(f.command('start',{command_id:'native-start:10:blood-knight'}));
  assert.equal(again.duplicate,true);assert.equal(again.phase,'combat');assert.equal(f.calls.length,1);
  assert.deepEqual(again.created,first.created);
  assert.equal(f.native.summary()['blood-knight'].generation,1);
});
test('stale generation cannot restore combat permission after an outcome',()=>{
  const f=fixture();f.native.apply(f.command('start'));f.native.apply(f.command('boss_defeated',{generation:2}));
  assert.throws(()=>f.native.apply(f.command('players_defeated',{generation:1,command_id:'old'})),/stale/);
  assert.throws(()=>f.native.apply(f.command('players_defeated',{generation:3,command_id:'other-outcome'})),/phase/);
});
test('cleanup uses registered creation identities, not map-wide OI deletion',()=>{
  const f=fixture();f.native.apply(f.command('start'));f.native.stop();f.native.stop();
  assert.equal(f.retired.length,1);assert.equal(f.retired[0].slot,4);assert.equal(f.retired[0].creation_id,9);
});
test('combat registration receives source provenance only after native readback',()=>{
  const f=fixture(),result=f.native.apply(f.command('start')),registered=f.events.find(e=>e.kind==='created_registered');
  assert.equal(result.outcome,'applied');assert.equal(registered.rows[0].id,result.created[0].id);
  assert.deepEqual(registered.rows[0].spawn,{kind:'dynamic',parent_id:'blood-knight',event_point:'native:13107:16',ordinal:0,generation:1});
  const again=f.native.apply(f.command('start'));assert.equal(again.duplicate,true);
  assert.equal(f.events.filter(e=>e.kind==='created_registered').length,1);
});
test('entity registration interruption restores globals and retires the new instance',()=>{
  const f=fixture({failCreated:true}),result=f.native.apply(f.command('start'));
  assert.equal(result.outcome,'failed');assert.equal(f.values[499],0);assert.equal(f.retired.length,1);
  assert.equal(f.native.summary()['blood-knight'].phase,'dormant');
});
test('declared direct boss completion does not require rescue or dialogue phases',()=>{
  const p=profile();p.transitions=p.transitions.slice(0,2);p.transitions[1].from_phase='combat';p.transitions[1].to_phase='completed';
  p.native_plan.applications=p.native_plan.applications.filter(a=>[13107,13123,13121,13122].includes(a.source_group));
  const values={499:0},env={sessionId:'s',resource:10,role:'client',hostEpoch:()=>1,clientEpoch:()=>2,current:()=>true,
    readGlobal:i=>values[i],writeGlobal:(i,v)=>{values[i]=v;},emit:()=>{},retireCreated:()=>{},
    applyNative(rows){for(const a of rows)for(const t of p.transitions.filter(t=>t.source_group===a.source_group))for(const w of t.writes)values[w.index]=w.value;return [];}};
  const replica=new adapter.Replica(adapter.compile([p]).get('blood-knight'),env);
  function command(transition,generation){return {session_id:'s',resource:10,host_epoch:1,client_epoch:2,generation,command_id:transition,encounter_id:'blood-knight',transition};}
  assert.equal(replica.apply(command('start',1)).phase,'combat');
  assert.equal(replica.apply(command('boss_defeated',2)).phase,'completed');
});
test('graduated rematch from dormant runs exact rematch group without touching global 499 or gates',()=>{
  const rematchApps=[
    {encounter_id:'blood-knight',source_group:13144,groups:[spec(13144),spec(13145)],actor_ois:[1279,2096,2136]},
    {encounter_id:'blood-knight',source_group:13147,groups:[spec(13147),spec(13148)],actor_ois:[1279,2096,2136]}
  ];
  const values={499:4,500:1},events=[],retired=[],calls=[];
  const native=adapter.create({profiles:[profile()],rematchApplications:rematchApps,role:'client',sessionId:'s',resource:10,
    hostEpoch:()=>2,clientEpoch:()=>2,current:()=>true,bodyPosition:()=>({x:2300,y:297}),
    readGlobal:i=>values[i],writeGlobal:(i,v)=>{values[i]=v;},emit:e=>events.push(e),
    applyNative(apps){
      calls.push(apps.map(a=>a.source_group));
      return apps.map(a=>({source_group:a.source_group,action_offset:a.groups[0].action_offset,oi:812,slot:5,creation_id:3}));
    },retireCreated:row=>retired.push(row)});
  const cmd=(id,generation,extra={})=>({session_id:'s',resource:10,host_epoch:2,client_epoch:2,generation,command_id:id,
    encounter_id:'blood-knight',transition:'start',...extra});
  // First rematch from dormant on a graduated save (G499===4)
  const r1=native.apply(cmd('host:2:rematch:13144:0',1,{source_group:13144}));
  assert.equal(r1.outcome,'applied');
  assert.deepEqual(calls,[[13144]]); // Never 13107, never 13121/13122!
  assert.equal(values[499],4);
  assert.deepEqual(r1.writes,{});
  assert.match(r1.created[0].id,/^dynamic:dynamic:blood-knight:native:13144:/);
  // Consecutive rematch (13147) directly from combat phase retires old Boss cleanly
  const r2=native.apply(cmd('host:2:rematch:13147:0',2,{source_group:13147}));
  assert.equal(r2.outcome,'applied');
  assert.deepEqual(calls,[[13144],[13147]]);
  assert.equal(retired.length,1);
  assert.equal(values[499],4);
  assert.match(r2.created[0].id,/^dynamic:dynamic:blood-knight:native:13147:/);
  // Undeclared source_group or source_group on non-start transition is rejected
  assert.throws(()=>native.apply(cmd('bad-group',3,{source_group:99999})),/not declared/);
  assert.throws(()=>native.apply({session_id:'s',resource:10,host_epoch:2,client_epoch:2,generation:3,
    command_id:'bad-nonstart',encounter_id:'blood-knight',transition:'boss_defeated',source_group:13144}),/invalid\/stale/);
  // Client suppresses rematch groups too so client cannot locally birth a rematch Boss
  const suppressed=adapter.suppressedLiveGroups(profile(),rematchApps).map(g=>g.source_group);
  for(const g of [13107,13108,13121,13122,13144,13145,13147,13148])assert.ok(suppressed.includes(g));
});
test('legacy rematch command without explicit source_group restores global 499 even from dormant',()=>{
  const f=fixture();f.values[499]=4;
  const r=f.native.apply(f.command('start',{generation:1,command_id:'host:2:rematch:legacy'}));
  assert.equal(r.outcome,'applied');
  assert.equal(f.values[499],4);
  assert.equal(r.writes[499],4);
});
