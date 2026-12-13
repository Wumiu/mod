const {test}=require('node:test');const assert=require('node:assert/strict');
const {KEYS,validate,Mirror}=require('../tools/progress_core.js');
function fixture(tick=60,n=40){return {schema:1,dat:'build',resource:9,tick,
  arrays:KEYS.map(key=>({key,count:5,entries:[[0,0,n],[4,2,1.25]]}))};}
test('native mirror waits for game-thread step, deduplicates snapshots and restores original values',()=>{
  let state=fixture(0,10),writes=0;const adapter={capture(){return structuredClone(state);},apply(p){state=structuredClone(p);writes++;}};
  const mirror=new Mirror(adapter,'build',9);assert.equal(mirror.accept(fixture()),true);assert.equal(writes,0);
  assert.equal(mirror.accept(fixture(59)),false);assert.equal(mirror.step(),true);assert.equal(state.arrays[0].entries[0][2],40);
  assert.equal(mirror.accept(fixture()),false);mirror.accept(fixture(120,60));mirror.step();mirror.cleanup();
  assert.equal(state.arrays[0].entries[0][2],10);assert.equal(writes,3);assert.equal(mirror.summary().restored,true);
  mirror.cleanup();assert.equal(writes,3);
});
test('partial native apply failure still leaves a restorable original backup',()=>{
  let state=fixture(0,10),fail=true;const adapter={capture(){return structuredClone(state);},apply(p){
    state=structuredClone(p);if(fail){fail=false;throw new Error('allocation failure');}}};
  const mirror=new Mirror(adapter,'build',9);mirror.accept(fixture());assert.throws(()=>mirror.step());
  assert.equal(mirror.summary().restored,false);mirror.cleanup();assert.equal(state.arrays[0].entries[0][2],10);
});
test('all progress identity, count, type and index validation precedes writes',()=>{
  for(const mutate of [p=>p.resource=10,p=>p.arrays[0].entries.push([4,0,2]),p=>p.arrays[0].entries[0][1]=1,
      p=>p.arrays[0].count=0,p=>p.arrays[0].entries[0][2]=NaN,p=>p.addr=1,p=>p.tick=-1]){
    const p=fixture();mutate(p);assert.throws(()=>validate(p,'build',9));
  }
});
