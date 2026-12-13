const {test}=require('node:test');
const assert=require('node:assert/strict');
const {livesAction,frameAction}=require('../tools/native_event_core.js');
test('native life actions reserve player 1 without changing player 0',()=>{
  const b=livesAction(1,311,'set'),v=new DataView(b.buffer);
  assert.equal(v.getUint16(0,true),34);assert.equal(v.getInt16(2,true),-7);
  assert.equal(v.getInt16(4,true),1);assert.equal(v.getUint16(6,true),1);
  assert.equal(v.getUint8(12),1);assert.equal(v.getUint16(14,true),20);
  assert.equal(v.getUint16(16,true),22);assert.equal(v.getInt16(20,true),-1);
  assert.equal(v.getUint16(24,true),10);assert.equal(v.getInt32(26,true),311);
  assert.equal(v.getUint32(30,true),0);
});
test('native subtract uses the observed player action opcode 7',()=>{
  const b=livesAction(1,17,'subtract'),v=new DataView(b.buffer);
  assert.equal(v.getInt16(4,true),7);assert.equal(v.getInt32(26,true),17);
});
test('malformed native life arguments are rejected before constructing actions',()=>{
  for(const args of [[-1,1,'set'],[4,1,'set'],[1,-1,'set'],[1,1.5,'subtract'],[1,2**31,'set'],[1,1,'unknown']])
    assert.throws(()=>livesAction(...args));
});

test('native travel uses expression frame numbers, which the pinned handler converts to resource index plus 0x8000',()=>{
  for(const resource of [9,10,11,12,13,14]){
    const v=new DataView(frameAction(resource).buffer);
    assert.equal(v.getInt16(2,true),-3);assert.equal(v.getInt16(4,true),2);
    assert.equal(v.getUint16(16,true),22);assert.equal(v.getInt32(26,true),resource+1);
  }
  for(const value of [0,8,15,true,NaN])assert.throws(()=>frameAction(value));
});
