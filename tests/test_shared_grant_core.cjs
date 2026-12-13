const {test}=require('node:test');
const assert=require('node:assert/strict');
const {nextValue,MAX}=require('../tools/shared_grant_core.js');

test('an add applies its delta once and a set does not lower the cell',()=>{
  assert.deepEqual(nextValue(0,{operation:'add',delta:1}),{write:true,value:1});
  assert.deepEqual(nextValue(4,{operation:'add',delta:10}),{write:true,value:14});
  assert.deepEqual(nextValue(0,{operation:'set',after:1}),{write:true,value:1});
  assert.deepEqual(nextValue(1,{operation:'set',after:1}),{write:false,reason:'held'});
  assert.deepEqual(nextValue(5,{operation:'set',after:1}),{write:false,reason:'held'});
});

test('a bad grant or an overflow is skipped',()=>{
  assert.equal(nextValue(1,{operation:'add',delta:0}).write,false);
  assert.equal(nextValue(1,{operation:'add',delta:-3}).write,false);
  assert.equal(nextValue(-1,{operation:'add',delta:1}).reason,'skip');
  assert.equal(nextValue(MAX,{operation:'add',delta:1}).reason,'overflow');
  assert.equal(nextValue(1,{operation:'set',after:-1}).reason,'skip');
  assert.equal(nextValue(1,null).reason,'skip');
});
