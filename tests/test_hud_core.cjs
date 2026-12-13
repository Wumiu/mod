const {test}=require('node:test');
const assert=require('node:assert/strict');
const {candidate,hudCandidate,hudBudget,MAX_HUD}=require('../tools/world_visual_core.js');

test('boss HP bars and HUD text on layers 7..11 enter the separate HUD channel',()=>{
  for(const item of [{oi:1018,type:7,layer:10},{oi:2279,type:7,layer:11},
                     {oi:1335,type:3,layer:11},{oi:1334,type:7,layer:10}]){
    assert.equal(candidate({...item,flags:0,oe_flags:0},6),false);
    assert.equal(hudCandidate({...item,flags:0,oe_flags:0},11),true);
  }
});

test('world-layer objects and the local player HP gauge do not enter the HUD channel',()=>{
  assert.equal(hudCandidate({oi:1018,type:7,layer:6,flags:0,oe_flags:0},11),false);
  assert.equal(hudCandidate({oi:718,type:7,layer:10,flags:0,oe_flags:0},11),false);
  assert.equal(hudCandidate({oi:1018,type:7,layer:10,flags:1,oe_flags:0},11),false);
  assert.equal(hudCandidate({oi:1018,type:7,layer:10,flags:0,oe_flags:0x800},11),false);
  assert.equal(hudCandidate({oi:1018,type:9,layer:10,flags:0,oe_flags:0},11),false);
});

test('HUD channel is disabled unless a layer ceiling is explicitly supplied',()=>{
  assert.equal(hudCandidate({oi:1018,type:7,layer:10,flags:0,oe_flags:0},0),false);
  assert.equal(hudCandidate({oi:1018,type:7,layer:10,flags:0,oe_flags:0},6),false);
  assert.equal(hudCandidate({oi:1018,type:7,layer:10,flags:0,oe_flags:0},31),true);
});

test('HUD model count is bounded before it reaches the wire',()=>{
  assert.equal(hudBudget(Array(MAX_HUD).fill({})).length,MAX_HUD);
  assert.throws(()=>hudBudget(Array(MAX_HUD+1).fill({})),/HUD presentation/);
  assert.throws(()=>hudBudget(null));
});
