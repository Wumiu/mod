const {test}=require('node:test');
const assert=require('node:assert/strict');
const {DEFAULT_LIMITS,normalizeLimits}=require('../tools/native_event_domain.js');

test('event domain defaults keep the previously audited 128/128/144 bounds',()=>{
  assert.deepEqual(DEFAULT_LIMITS,{members:128,actors:128,depth:144});
  assert.deepEqual(normalizeLimits(),DEFAULT_LIMITS);
  assert.deepEqual(normalizeLimits({}),DEFAULT_LIMITS);
});

test('expanded domain accepts the 335-group weapon closure and its anchors',()=>{
  const limits=normalizeLimits({members:512,actors:64,depth:512});
  assert.deepEqual(limits,{members:512,actors:64,depth:512});
  assert.deepEqual(normalizeLimits({members:1024,actors:256,depth:1024}),
                   {members:1024,actors:256,depth:1024});
});

test('expanded domain cannot be widened silently or beyond its audited ceiling',()=>{
  for(const value of [{members:0},{members:1025},{members:1.5},{actors:0},{actors:257},
                      {depth:15},{depth:1025},{depth:NaN},{members:'512'}]){
    assert.throws(()=>normalizeLimits(value));
  }
});

test('a partial override keeps the other defaults',()=>{
  assert.deepEqual(normalizeLimits({members:512}),{members:512,actors:128,depth:144});
});
