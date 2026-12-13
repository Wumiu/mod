const {test}=require('node:test'),assert=require('node:assert/strict');
const {spawnHealth,snapshotHealth,resumeHealth}=require('../tools/player_vitals_core.js');
test('a joining player gets independent full maximum HP rather than treating host injuries as a lower maximum',()=>{
  assert.deepEqual(spawnHealth(191,311),{hp:311,max_hp:311,original_hp:191});
  assert.deepEqual(spawnHealth(311,311),{hp:311,max_hp:311,original_hp:311});
});
test('stale or invalid maximum-HP ranges cannot reach native Lives actions',()=>{
  for(const args of [[312,311],[311,0],[NaN,311],[311,Infinity],[-1,311],[true,311]])assert.throws(()=>spawnHealth(...args));
});

test('defensive decoding clamps a negative raw health value before presentation',()=>{
  const {Buffer}=require('../tools/replica_core.js');
  const raw=-47,health=snapshotHealth(raw,311);
  assert.equal(raw,-47);assert.deepEqual(health,{hp:0,max_hp:311,dead:true});
  const b=new Buffer({width:19200,height:5120,dat_sha256:'pinned'});
  const p={x:100,y:200,animation:0,direction:0,frame:0,scale_x:1,scale_y:1,angle:0};
  function packet(revision,tick,vitals){return {revision,data:{frame_resource:9,dat:'pinned',tick,visuals:{p1:p,p2:p},p2_vitals:vitals}};}
  b.accept(packet(0,6,snapshotHealth(12,311)),1000);
  b.accept(packet(1,12,health),1100);
  assert.equal(b.render(1100).vitals.hp,0);assert.equal(b.render(1100).vitals.dead,true);
  b.accept(packet(2,18,snapshotHealth(-47,311)),1200);assert.equal(b.revision,2);
});

test('invalid native HP is rejected instead of being disguised as a death or full health',()=>{
  for(const args of [[NaN,311],[312,311],[-Infinity,311],[-2147483649,311],[0,0],[true,311]])
    assert.throws(()=>snapshotHealth(...args));
});

test('clean map transitions preserve P2 injuries and death while adapting to a verified changed maximum',()=>{
  assert.equal(resumeHealth({hp:87,max_hp:311},311),87);
  assert.equal(resumeHealth({hp:0,max_hp:311},322),0);
  assert.equal(resumeHealth({hp:156,max_hp:311},322),162);
  for(const state of [{hp:-1,max_hp:311},{hp:312,max_hp:311},{hp:10,max_hp:0}])assert.throws(()=>resumeHealth(state,311));
});
