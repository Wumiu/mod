const {test}=require('node:test'),assert=require('node:assert/strict');
const P=require('../tools/combat_protocol_core.js');
const A=require('../tools/combat_authority_core.js');

const CFG={session:'abc123',frame_resource:9,width:19200,height:5120,
           max_entities:256,max_hits:32,epoch:4};
const character=()=>({weapon:106,category:12,hp:254,mp:100,
                      attributes:[2,1,1,1,1,1],equipment:new Array(14).fill(101)});
const pose=()=>({x:1161,y:800,animation:0,direction:16,frame:3,
                 scale_x:1,scale_y:1,angle:0});
const enemy=(over)=>Object.assign({id:'placement:1808',oi:781,x:944,y:767,
                                   hp:68,state:'alive',revision:3},over||{});
const snapshot=(over)=>Object.assign({schema:P.SCHEMA,session:CFG.session,role:'client',
  resource:9,sequence:12,ack:11,pose:pose(),character:character(),
  enemies:[enemy()],hits:[P.hitIntent('placement:1808',1,1,26,349)]},over||{});
const authority=(over)=>Object.assign({schema:P.SCHEMA,session:CFG.session,epoch:4,revision:9,
  entities:[{id:'placement:1808',hp:55,state:'alive',revision:4}],
  consumed:[{id:'placement:1804',player:0}],grants:['skill:351|0']},over||{});

test('a well-formed snapshot and authority message both validate',()=>{
  assert.equal(P.validateSnapshot(snapshot(),CFG,'client').enemies.length,1);
  assert.equal(P.validateAuthority(authority(),CFG).entities[0].hp,55);
  assert.equal(P.validateSnapshot(snapshot({role:'host'}),CFG,'host').role,'host');
});

test('the key sets are exact: one extra or missing field is rejected',()=>{
  const extra=snapshot();extra.surprise=1;
  assert.throws(()=>P.validateSnapshot(extra,CFG,'client'),/key set differs/);
  const missing=snapshot();delete missing.ack;
  assert.throws(()=>P.validateSnapshot(missing,CFG,'client'),/key set differs/);
  const aExtra=authority();aExtra.extra=true;
  assert.throws(()=>P.validateAuthority(aExtra,CFG),/key set differs/);
  const eExtra=authority();eExtra.entities=[Object.assign({note:'x'},eExtra.entities[0])];
  assert.throws(()=>P.validateAuthority(eExtra,CFG),/key set differs/);
});

test('session, schema, resource, role and epoch mismatches are refused',()=>{
  assert.throws(()=>P.validateSnapshot(snapshot({session:'other'}),CFG,'client'),/another session/);
  assert.throws(()=>P.validateSnapshot(snapshot({schema:'x'}),CFG,'client'),/schema differs/);
  assert.throws(()=>P.validateSnapshot(snapshot({resource:10}),CFG,'client'),/resource differs/);
  assert.throws(()=>P.validateSnapshot(snapshot(),CFG,'host'),/role differs/);
  assert.throws(()=>P.validateAuthority(authority({session:'other'}),CFG),/another session/);
  assert.throws(()=>P.validateAuthority(authority({epoch:5}),CFG),/epoch differs/);
});

test('a process address or HFII template can never be an entity identity',()=>{
  for(const id of ['0x1c9686b0','placement:0x1c9686b0','hfii:332','332','',
                   'spawn:781','placement:','0X1C9686B0']){
    assert.throws(()=>P.validateSnapshot(snapshot({enemies:[enemy({id})]}),CFG,'client'),
                  /identity|process address/,`id ${id} should be rejected`);
    assert.throws(()=>P.checkIdentity(id,'x'));
  }
  assert.equal(P.checkIdentity('placement:1808','x'),'placement:1808');
  assert.equal(P.checkIdentity('spawn:781:12016','x'),'spawn:781:12016');
  assert.throws(()=>P.checkKey('reward:0x7ffd0000','k'),/process address/);
  assert.equal(P.checkKey('chest:r9:handle:5676','k'),'chest:r9:handle:5676');
});

test('a pointer leaked anywhere in the payload is caught, including nested fields',()=>{
  const leak=snapshot();leak.character.debug='sprite 0x1c9686b0';
  assert.throws(()=>P.validateSnapshot(leak,CFG,'client'),/possible process address/);
  const deep=authority();deep.entities[0].note={inner:['0xdeadbeef']};
  assert.throws(()=>P.validateAuthority(deep,CFG),/possible process address/);
  // The scan runs before the shape checks, so a field that is not even part of
  // the schema cannot be used to smuggle an address out either.
  const alien=snapshot();alien.trace={frames:[{rSpr:'0x1c9686b0'}]};
  assert.throws(()=>P.validateSnapshot(alien,CFG,'client'),/possible process address/);
  assert.throws(()=>P.assertNoPointers({a:{b:'0x12345678'}},'root'),/possible process address/);
  assert.doesNotThrow(()=>P.assertNoPointers({a:{b:'placement:1808'}},'root'));
});

test('the two modules agree on the composite reward key grammar',()=>{
  assert.equal(P.GRANT_RE.source,A.GRANT_RE.source);
  assert.equal(P.GRANT_KEY_RE.source,A.GRANT_KEY_RE.source);
  // Whatever the host authority actually produces must be sendable.
  const auth=new A.Authority(new A.Encounter(3,2,false));
  auth.grant('skill:351',0);auth.grant('skill:351',1);auth.grant('chest:r9:handle:5676',1);
  const keys=auth.snapshot().grants;
  assert.equal(keys.length,3);
  for(const k of keys)assert.equal(P.checkGrant(k,'grant'),k);
  assert.equal(P.validateAuthority(authority({grants:keys}),CFG).grants.length,3);
  // The separator is banned from a bare key, so the composite stays parseable.
  assert.throws(()=>auth.grant('skill|351',0),/separator/);
  assert.throws(()=>auth.grant('reward:0x7ffd0000',0),/process address/);
  assert.equal(A.POINTER_RE.source,P.POINTER_RE.source);
  for(const bad of ['skill:351','skill:351|','skill:351|9','skill:351|0|1','',
                    'skill:351|0x1','x'.repeat(129)+'|0'])
    assert.throws(()=>P.checkGrant(bad,'grant'),`grant ${bad} should be rejected`);
  assert.throws(()=>P.validateAuthority(authority({grants:['skill:351']}),CFG),/composite reward key/);
  assert.throws(()=>P.checkKey('skill:351|0','key'),/bounded reward key/);
});

test('non-finite and out-of-bound numbers fail the message instead of poisoning state',()=>{
  assert.throws(()=>P.validateSnapshot(snapshot({enemies:[enemy({hp:NaN})]}),CFG,'client'),/not finite/);
  assert.throws(()=>P.validateSnapshot(snapshot({enemies:[enemy({hp:Infinity})]}),CFG,'client'),/not finite/);
  assert.throws(()=>P.validateSnapshot(snapshot({enemies:[enemy({hp:1e9})]}),CFG,'client'),/not finite/);
  assert.throws(()=>P.validateSnapshot(snapshot({hits:[{id:'placement:1808',sequence:1,damage:NaN,weapon:1}]}),CFG,'client'),/damage out of range/);
  assert.throws(()=>P.validateSnapshot(snapshot({pose:Object.assign(pose(),{scale_x:0})}),CFG,'client'),/scale\/angle/);
  assert.throws(()=>P.validateAuthority(authority({entities:[{id:'placement:1',hp:NaN,state:'alive',revision:1}]}),CFG),/not finite/);
});

test('duplicate identities, unknown states and unordered hits are rejected',()=>{
  assert.throws(()=>P.validateSnapshot(snapshot({enemies:[enemy(),enemy()]}),CFG,'client'),/duplicate/);
  assert.throws(()=>P.validateSnapshot(snapshot({enemies:[enemy({state:'dying'})]}),CFG,'client'),/state unknown/);
  const hits=[P.hitIntent('placement:1808',1,5,10,349),P.hitIntent('placement:1808',1,5,10,349)];
  assert.throws(()=>P.validateSnapshot(snapshot({hits}),CFG,'client'),/order differs/);
  const backwards=[P.hitIntent('placement:1808',1,5,10,349),P.hitIntent('placement:1808',1,4,10,349)];
  assert.throws(()=>P.validateSnapshot(snapshot({hits:backwards}),CFG,'client'),/order differs/);
  assert.throws(()=>P.validateAuthority(authority({entities:[{id:'placement:1',hp:1,state:'alive',revision:1},
                                                              {id:'placement:1',hp:2,state:'dead',revision:2}]}),CFG),/duplicate/);
});

test('list bounds and character shape are enforced',()=>{
  const many=Array.from({length:257},(_,i)=>enemy({id:`spawn:781:${i}`}));
  assert.throws(()=>P.validateSnapshot(snapshot({enemies:many}),CFG,'client'),/exceeds bound/);
  const hits=Array.from({length:33},(_,i)=>P.hitIntent('placement:1808',1,i+1,1,1));
  assert.throws(()=>P.validateSnapshot(snapshot({hits}),CFG,'client'),/exceeds bound/);
  assert.throws(()=>P.validateSnapshot(snapshot({character:Object.assign(character(),{attributes:[1,2,3]})}),CFG,'client'),/attributes/);
  assert.throws(()=>P.validateSnapshot(snapshot({character:Object.assign(character(),{attributes:[2,1,1,1,1,100]})}),CFG,'client'),/attributes/);
  assert.throws(()=>P.validateSnapshot(snapshot({character:Object.assign(character(),{equipment:new Array(13).fill(1)})}),CFG,'client'),/equipment/);
  assert.throws(()=>P.validateSnapshot(snapshot({character:Object.assign(character(),{mp:NaN})}),CFG,'client'),/out of range/);
  assert.throws(()=>P.validateAuthority(authority({grants:new Array(4097).fill('skill:351|0')}),CFG),/exceeds bound/);
  assert.equal(P.validateAuthority(authority({grants:new Array(4096).fill('skill:351|0')}),CFG).grants.length,4096);
  assert.throws(()=>P.validateAuthority(authority({consumed:[{id:'placement:1',player:9}]}),CFG),/player out of range/);
});

test('the hit intent factory rejects the same things the validator does',()=>{
  assert.deepEqual(P.hitIntent('placement:1808',1,7,26,349),
                   {id:'placement:1808',sequence:7,damage:26,weapon:349});
  assert.throws(()=>P.hitIntent('0x1234',1,1,1,1));
  assert.throws(()=>P.hitIntent('placement:1',9,1,1,1),/player out of range/);
  assert.throws(()=>P.hitIntent('placement:1',1,0,1,1),/sequence/);
  assert.throws(()=>P.hitIntent('placement:1',1,1,-1,1),/damage/);
  assert.throws(()=>P.hitIntent('placement:1',1,1,1,70000),/weapon/);
  assert.equal(P.DAMAGE_BOUND,100000);
});
