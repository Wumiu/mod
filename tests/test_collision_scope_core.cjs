const {test}=require('node:test');
const assert=require('node:assert/strict');
const {typeList}=require('../tools/collision_scope_core.js');
test('collision selector matches the native OI/index pair and signed terminator layout',()=>{
  // First pair observed at the original body's OIL collision-list pointer.
  const bytes=typeList([{oi:1245,index:425},{oi:1248,index:428}]);
  assert.equal(Buffer.from(bytes).toString('hex'),'dd04a901e004ac01ffffffff');
  const v=new DataView(bytes.buffer);assert.equal(v.getInt16(10,true),-1);
});
test('an empty scope is an explicit terminated list, never the all-sprites null mode',()=>{
  assert.equal(Buffer.from(typeList([])).toString('hex'),'ffffffff');
});
test('bad OIL identities and duplicate indexes cannot reach native enumeration',()=>{
  for(const rows of [[{oi:1,index:-1}],[{oi:1,index:32768}],[{oi:32768,index:1}],
      [{oi:1,index:2},{oi:3,index:2}],new Array(4097)])assert.throws(()=>typeList(rows));
});
