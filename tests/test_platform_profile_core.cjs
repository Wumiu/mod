const {test}=require('node:test'),assert=require('node:assert/strict');
const {vertical}=require('../tools/platform_profile_core.js');
const {initial,step,DEFAULTS}=require('../tools/local_player_core.js');
const raw={max_fall:2000,gravity:40,jump_strength:1200,jump_hold:24,step_up:3,step_down:3};
test('original getter units convert hundredths into vertical control options',()=>{
  assert.deepEqual(vertical(raw),{fallSpeed:20,gravity:0.4,jumpSpeed:12,stepHeight:3,stepDownHeight:3});
  const profile=vertical({...raw,jump_strength:1450,gravity:50});assert.equal(profile.jumpSpeed,14.5);assert.equal(profile.gravity,0.5);
});
test('original live vertical settings clear a 128 pixel platform instead of guessing a 1 percent boost',()=>{
  let s=initial(0,0),min=0;
  for(let i=0;i<160;i++){s=step(s,{axis:0,jump:i<30},(x,y)=>y>0,{...DEFAULTS,...vertical(raw)});min=Math.min(min,s.y);}
  assert.ok(min < -128);assert.equal(s.y,0);assert.equal(s.grounded,true);
});
test('native settings remain bounded and do not infer use of an extension feature from its presence',()=>{
  assert.equal(vertical(raw).jumpHold,undefined);
  for(const value of [NaN,Infinity,-1,1.5,6500])assert.throws(()=>vertical({...raw,jump_strength:value}));
  assert.throws(()=>vertical({...raw,step_up:100}));assert.throws(()=>vertical({...raw,max_fall:0}));
});
