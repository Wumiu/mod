const {test}=require('node:test'),assert=require('node:assert/strict');
const {create}=require('../tools/combat_registry_core.js');

// Family shape mirrors the real convention: body (グラ) + settings (設定) +
// hitbox (判定) + dummy (ダミー). Only the body may become a network entity.
const FAMILY={bodies:[781,1139],hitboxes:[1140,1165],dummies:[2727,2728],settings:[1478,1702]};
const PLACEMENTS=[{handle:1808,oi:781,x:944,y:767},{handle:1804,oi:781,x:1232,y:447},
                  {handle:1858,oi:1139,x:6032,y:1023}];
const reg=(opts)=>create(Object.assign({family:FAMILY,placements:PLACEMENTS},opts||{}));
const obs=(over)=>Object.assign({slot:124,oi:781,x:944,y:767,generation:8053,hp:68},over||{});

test('a statically placed enemy is identified by its placement handle',()=>{
  const r=reg();
  const row=r.observe(obs());
  assert.equal(row.id,'placement:1808');
  assert.equal(row.origin,'placement');
  assert.equal(row.handle,1808);
  assert.equal(row.hp,68);
  assert.deepEqual(r.ids(),['placement:1808']);
});

test('a dynamically spawned enemy falls back to OI plus spawn generation',()=>{
  const r=reg();
  const row=r.observe(obs({x:5000,y:3000,generation:12016}));
  assert.equal(row.id,'spawn:781:12016');
  assert.equal(row.origin,'spawn');
  assert.equal(row.handle,null);
});

test('hitboxes, dummies and unknown OIs never become network entities',()=>{
  const r=reg();
  assert.equal(r.observe(obs({oi:1140,slot:200})),null);   // hitbox
  assert.equal(r.observe(obs({oi:2727,slot:201})),null);   // dummy
  assert.equal(r.observe(obs({oi:1478,slot:202})),null);   // settings object
  assert.equal(r.observe(obs({oi:4321,slot:203})),null);   // not in the family at all
  assert.equal(r.size(),0);
  assert.equal(r.stats.skippedExcluded,2);
  assert.equal(r.stats.skippedUnknownOi,2);
  assert.equal(r.classify(1140),'excluded');
  assert.equal(r.classify(781),'body');
  assert.equal(r.classify(4321),'unknown');
});

test('an ambiguous placement match is rejected instead of guessed',()=>{
  const r=reg({placements:[{handle:10,oi:781,x:100,y:100},{handle:11,oi:781,x:140,y:100}]});
  const result=r.identify(obs({x:120,y:100}));            // exactly equidistant
  assert.equal(result.decision,'reject');
  assert.equal(result.reason,'ambiguous-placement');
  assert.throws(()=>r.observe(obs({x:120,y:100})),/identity rejected/);
  assert.equal(r.stats.ambiguous,2);   // identify() once, then observe() re-identifies
});

test('the strictly nearest placement wins when several are within tolerance',()=>{
  const r=reg({placements:[{handle:10,oi:781,x:100,y:100},{handle:11,oi:781,x:140,y:100}]});
  const result=r.identify(obs({x:132,y:100}));
  assert.equal(result.decision,'bind');
  assert.equal(result.id,'placement:11');
  assert.equal(result.note,'nearest-of-several');
});

test('tolerance bounds the placement match',()=>{
  const r=reg({tolerance:8});
  assert.equal(r.identify(obs({x:944,y:767})).id,'placement:1808');
  assert.equal(r.identify(obs({x:960,y:767})).decision,'bind');
  assert.equal(r.identify(obs({x:960,y:767})).origin,'spawn');
  assert.throws(()=>create({family:FAMILY,placements:PLACEMENTS,tolerance:-1}),/tolerance/);
});

test('re-observing the same slot keeps one identity and never resets state',()=>{
  const r=reg();
  r.observe(obs());
  const again=r.identify(obs({x:950,y:770}));
  assert.equal(again.decision,'known');
  assert.equal(again.id,'placement:1808');
  const row=r.observe(obs({x:950,y:770,hp:31}));
  // Position is refreshed, but HP is NOT: authoritative health belongs to
  // CombatAuthorityCore, and a re-observation must never reset it.
  assert.equal(row.x,950);assert.equal(row.y,770);
  assert.equal(row.hp,68);
  assert.equal(r.size(),1);
  assert.equal(r.stats.registered,1);
  assert.equal(r.stats.refreshed,1);
});

test('a reused object slot drops the stale identity instead of inheriting it',()=>{
  const r=reg();
  r.observe(obs({x:5000,y:3000,generation:100,slot:300}));
  assert.deepEqual(r.ids(),['spawn:781:100']);
  // The pool hands slot 300 to a different spawn of the same OI.
  const row=r.observe(obs({x:5000,y:3000,generation:101,slot:300}));
  assert.equal(row.id,'spawn:781:101');
  assert.deepEqual(r.ids(),['spawn:781:101']);
  assert.equal(r.stats.slotReused,1);
  // A reused slot that lands on a static placement rebinds to that handle.
  const placed=r.observe(obs({x:944,y:767,generation:102,slot:300}));
  assert.equal(placed.id,'placement:1808');
  assert.deepEqual(r.ids(),['placement:1808']);
});

test('a respawn at the same placement keeps its world identity',()=>{
  const r=reg();
  r.observe(obs({slot:124,x:944,y:767,generation:8053}));
  const again=r.observe(obs({slot:124,x:944,y:767,generation:9100,hp:68}));
  assert.equal(again.id,'placement:1808');
  assert.equal(again.generation,9100);
  assert.equal(r.size(),1);
  assert.equal(r.stats.slotReused,1);
});

test('a forgotten slot releases its identity so it cannot be silently reused',()=>{
  const r=reg();
  r.observe(obs());
  assert.equal(r.forget(124),'placement:1808');
  assert.equal(r.size(),0);
  assert.equal(r.forget(124),null);
  // The same placement can be bound again afterwards (a respawn), with fresh state.
  assert.equal(r.observe(obs({generation:9001,hp:68})).id,'placement:1808');
});

test('two different enemies of the same OI get two different identities',()=>{
  const r=reg();
  r.observe(obs({slot:124,x:944,y:767}));
  r.observe(obs({slot:143,x:1232,y:447,generation:2870}));
  assert.deepEqual(r.ids().sort(),['placement:1804','placement:1808']);
  assert.equal(r.size(),2);
});

test('observations are validated before anything is registered',()=>{
  const r=reg();
  for(const bad of [{slot:-1,oi:781,x:0,y:0,generation:1},{slot:1,oi:781,x:NaN,y:0,generation:1},
      {slot:1,oi:781,x:0,y:0,generation:-1},{slot:1,oi:781,x:0,y:0,generation:1.5},null])
    assert.throws(()=>r.identify(bad));
  assert.throws(()=>r.observe(obs({hp:1e9})),/hp out of range/);
  assert.throws(()=>create({family:{bodies:[]},placements:PLACEMENTS}),/at least one body/);
  const small=create({family:FAMILY,placements:PLACEMENTS,maxEntities:1});
  small.observe(obs());
  assert.throws(()=>small.observe(obs({slot:143,x:1232,y:447})),/bound exceeded/);
});

test('the registry never emits an HFII template or a process address as identity',()=>{
  const r=reg();
  r.observe(obs());r.observe(obs({slot:143,x:1232,y:447}));
  r.observe(obs({slot:150,x:5000,y:3000,generation:7}));
  for(const id of r.ids()){
    assert.match(id,/^(placement:\d+|spawn:\d+:\d+)$/);
    assert.doesNotMatch(id,/0x/i);
  }
});
