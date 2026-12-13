const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const api=require('../tools/character_core.js'),view=require('../tools/character_view_core.js');
const folder=path.join(__dirname,'../_dev/verification/character-growth-20261028-v2');
const available=fs.existsSync(path.join(folder,'profile.json'))&&fs.existsSync(path.join(folder,'readonly-state.json'));
function fixture(){
  const profile=JSON.parse(fs.readFileSync(path.join(folder,'profile.json'),'utf8'));
  const state=JSON.parse(fs.readFileSync(path.join(folder,'readonly-state.json'),'utf8')).state;
  return {profile,original:JSON.stringify(state),state,character:api.restore(profile,{schema:api.BUILD,state,requests:[]})};
}
test('all original derived stats match the recorded read-only game without changing P1', {skip:!available},()=>{
  const f=fixture(),state=f.character.state,expected=[0,1,2,4,7,36,62].map(i=>state.globals[i]);
  const maximum=state.maximum_hp;api.recalculate(f.profile,state);
  assert.deepEqual([0,1,2,4,7,36,62].map(i=>state.globals[i]),expected);assert.equal(state.maximum_hp,maximum);
  assert.equal(JSON.stringify(f.state),f.original);assert.equal(f.character.nextCost(),104);
  const original=api.restore(f.profile,{schema:api.BUILD,state:f.state,requests:[]}).state;
  for(const oi of [8,490,629,678,893])for(const i of f.profile.actor_writes[oi]||[])
    assert.equal(state.values[oi][i],original.values[oi][i],`native field ${oi}.${i} differs`);
});
test('P2 vitality upgrade spends its own blood and updates actual derived maximum HP', {skip:!available},()=>{
  const f=fixture(),blood=f.character.state.globals[61];
  const result=f.character.upgrade({id:'vitality-1',attribute:'vitality',points:1},true);
  assert.equal(result.ok,true);assert.equal(result.spent,104);assert.equal(f.character.state.globals[61],blood-104);
  assert.equal(f.character.state.globals[63],3);assert.equal(f.character.state.globals[62],3);
  assert.equal(f.character.state.maximum_hp,323);assert.equal(f.character.nextCost(),111);assert.equal(JSON.stringify(f.state),f.original);
});
test('all six original attributes can level and the source cap cannot be exceeded', {skip:!available},()=>{
  for(const id of view.IDS){
    const f=fixture(),stat=f.profile.stats.find(s=>s.id===id),before=f.character.state.globals[stat.global];
    assert.equal(f.character.upgrade({id:'one-'+id,attribute:id,points:1},true).ok,true);
    assert.equal(f.character.state.globals[stat.global],before+1);
    f.character.state.globals[stat.global]=99;api.recalculate(f.profile,f.character.state);
    assert.deepEqual(f.character.upgrade({id:'cap-'+id,attribute:id,points:1},true),{ok:false,reason:'attribute_limit'});
  }
});
test('unaffordable batches and upgrades away from a statue commit nothing', {skip:!available},()=>{
  const f=fixture();f.character.state.globals[61]=105;
  const before=JSON.stringify(f.character.export().state);
  assert.equal(f.character.upgrade({id:'too-expensive',attribute:'vitality',points:2},true).reason,'insufficient_blood');
  assert.equal(f.character.upgrade({id:'not-at-statue',attribute:'vitality',points:1},false).reason,'requires_statue');
  assert.equal(JSON.stringify(f.character.export().state),before);
});
test('reconnect checkpoints preserve progression and reject duplicate command spending', {skip:!available},()=>{
  const f=fixture(),command={id:'persist-once',attribute:'spirit',points:1};f.character.upgrade(command,true);
  const encoded=JSON.parse(JSON.stringify(f.character.export())),resumed=api.restore(f.profile,encoded),before=resumed.export().state;
  assert.equal(resumed.upgrade(command,true).duplicate,true);assert.deepEqual(resumed.export().state,before);
  assert.equal(resumed.state.values[605][24],f.character.state.values[605][24]);
  // Source recalculation may replace the sentinel with a finite multiplier.
  // Exercise both representations, rather than expecting an upgrade to retain it.
  resumed.state.values[605][24]=Infinity;
  assert.equal(api.restore(f.profile,JSON.parse(JSON.stringify(resumed.export()))).state.values[605][24],Infinity);
  assert.equal('writes'in encoded.requests[0][1],false);
});
test('public character data validates independently and shows all six attributes', {skip:!available},()=>{
  const f=fixture(),publicState={...f.character.summary(),last_result:null},vitals={hp:311,max_hp:311};
  const parsed=view.validate(publicState,vitals),text=view.text(parsed,vitals,2);
  for(const s of parsed.attributes)assert.ok(text.includes(s.label));assert.ok(text.includes('› 战技'));
  for(const change of [{level:9999},{blood:-1},{maximum_hp:999},{mp:NaN}])assert.throws(()=>view.validate({...publicState,...change},vitals));
});
test('unknown operations, pointer fields and malformed upgrade intents reject before queuing',()=>{
  const command={type:'upgrade',id:'bounded_1',attribute:'root',points:1};assert.equal(api.validateCommand(command),command);
  for(const change of [{type:'write_memory'},{address:123},{points:0},{points:100},{attribute:'p1'},{id:'bad\0id'}])
    assert.throws(()=>api.validateCommand({...command,...change}));
});
