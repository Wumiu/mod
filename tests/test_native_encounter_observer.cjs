'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const observer=require('../tools/native_encounter_observer.js');
function profile(){
  return {encounter_id:'blood-knight',resource:10,native_adapted:false,transitions:[
    {kind:'start',source_group:13107,runtime_offset:100,writes:[{index:499,value:1,action_offset:110}]},
    {kind:'boss_defeated',source_group:13123,runtime_offset:200,writes:[{index:499,value:2,action_offset:210}]},
    {kind:'players_defeated',source_group:13605,runtime_offset:300,writes:[{index:499,value:2,action_offset:310}]},
    {kind:'dialogue_completed',source_group:13138,runtime_offset:400,writes:[
      {index:499,value:4,action_offset:410},{index:500,value:1,action_offset:420}]}
  ]};
}
test('native encounter emits only after the final source write and complete readback',()=>{
  const rows=observer.compile([profile()]),values={499:4,500:0};
  assert.equal(observer.observe(rows,410,index=>values[index]),null);
  values[500]=1;
  assert.deepEqual(observer.observe(rows,420,index=>values[index]),{
    encounter_id:'blood-knight',resource:10,source_group:13138,kind:'dialogue_completed',writes:{499:4,500:1}});
  values[499]=2;
  assert.equal(observer.observe(rows,210,index=>values[index]).kind,'boss_defeated');
  assert.equal(observer.observe(rows,310,index=>values[index]).kind,'players_defeated');
  const compiled=observer.compile([profile()]);
  assert.notEqual(compiled.find(row=>row.kind==='players_defeated').group_offset,
    compiled.find(row=>row.kind==='boss_defeated').group_offset);
});
test('native encounter rejects false, ambiguous and incomplete observations',()=>{
  const rows=observer.compile([profile()]);
  assert.equal(observer.observe(rows,999,()=>0),null);
  assert.throws(()=>observer.observe(rows,420,()=>0),/readback differs/);
  const duplicate=profile();duplicate.transitions[1].writes[0].action_offset=110;
  assert.throws(()=>observer.compile([duplicate]),/duplicate native encounter write binding/);
});
