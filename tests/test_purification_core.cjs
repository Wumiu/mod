const{test}=require('node:test'),assert=require('node:assert/strict');
const{Charge}=require('../tools/purification_core.js');
test('purification holds the source charge, pays only when ready, and uses its source reset',()=>{
  const c=new Charge({threshold:75,reset:15,cost:20});
  for(let i=0;i<74;i++)assert.equal(c.step(true,true,100),false);
  assert.equal(c.step(true,true,20),true);c.fired();assert.equal(c.value,15);
  for(let i=0;i<59;i++)assert.equal(c.step(true,true,80),false);
  assert.equal(c.step(true,true,80),true);
});
test('release, downed state and insufficient magic cannot produce an unpaid cast',()=>{
  const c=new Charge({threshold:75,reset:15,cost:20});
  for(let i=0;i<100;i++)assert.equal(c.step(true,true,19),false);
  assert.equal(c.value,75);assert.equal(c.step(false,true,100),false);assert.equal(c.value,0);
  for(let i=0;i<75;i++)assert.equal(c.step(true,false,100),false);
  assert.equal(c.value,0);assert.throws(()=>c.step(1,true,100));
});
