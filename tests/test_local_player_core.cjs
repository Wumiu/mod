const {test} = require('node:test');
const assert = require('node:assert/strict');
const {initial, step, InputMailbox} = require('../tools/local_player_core.js');
const neutral = {axis: 0, jump: false};
const floor = (x, y) => y > 100;

test('the second input moves only the passed player state', () => {
  const p1 = initial(10, 100), p2 = initial(90, 100);
  const copy = {...p1};
  let result = p2;
  for (let i = 0; i < 60; i++) result = step(result, {axis: 1, jump: false}, floor);
  assert.deepEqual(p1, copy); assert.equal(p2.x, 90);
  assert.ok(result.x > 290); assert.equal(result.y, 100);
});
test('pixel sweeps stop a fast body at a thin wall', () => {
  let s = initial(0, 100);
  for (let i = 0; i < 100; i++) {
    s = step(s, {axis: 1, jump: false}, (x, y) => x >= 30 || y > 100);
    assert.ok(s.x < 30);
  }
  assert.equal(s.x, 29);
});

test('a confirmed resting contact does not accumulate fractional falling',()=>{
  let s={...initial(10,100),remainderY:0.9};
  for(let tick=0;tick<600;tick++){
    let queries=0;
    // Native overlap queries can consume/change cached evidence during a tick.
    // The first support result already establishes that this body is resting.
    s=step(s,neutral,()=>++queries===1);
    assert.equal(s.y,100);assert.equal(s.vy,0);assert.equal(s.remainderY,0);
  }
});

test('walking off a ledge releases resting contact and falls onto the lower floor',()=>{
  let s=initial(0,100),fell=false;
  for(let tick=0;tick<120;tick++){
    s=step(s,{axis:1,jump:false},(x,y)=>y>140||(x<20&&y>100));
    if(s.x>=20&&s.y>100)fell=true;
  }
  assert.equal(fell,true);assert.equal(s.y,140);assert.equal(s.grounded,true);
});

test('grounded movement follows an ascending and descending ramp without jumping',()=>{
  const height=x=>100-Math.max(0,Math.min(20,x));
  const ramp=(x,y)=>y>height(x);
  let s=initial(0,100);
  for(let i=0;i<20;i++){s=step(s,{axis:1,jump:false},ramp);assert.equal(s.y,height(s.x));}
  assert.equal(s.y,80);
  for(let i=0;i<40;i++){s=step(s,{axis:-1,jump:false},ramp);assert.equal(s.y,height(s.x));}
  assert.equal(s.y,100);assert.equal(s.grounded,true);
});

test('step adjustment cannot climb a high wall or lift through a low ceiling',()=>{
  for(const blocked of [(x,y)=>y>(x>=10?92:100),
      (x,y)=>y>(x>=10?96:100)||y-60<40]){
    let s=initial(0,100);
    for(let i=0;i<30;i++)s=step(s,{axis:1,jump:false},blocked);
    assert.ok(s.x<10);assert.equal(s.y,100);
  }
});
test('jump rises, lands, and holding jump does not automatically jump again', () => {
  let s = initial(0, 100), min = 100;
  for (let i = 0; i < 150; i++) {
    s = step(s, {axis: 0, jump: true}, floor); min = Math.min(min, s.y);
  }
  assert.ok(min < 30); assert.equal(s.y, 100); assert.equal(s.grounded, true);
  s = step(s, neutral, floor);
  s = step(s, {axis: 0, jump: true}, floor);
  assert.ok(s.y < 100);
});
test('jump is refused in mid-air', () => {
  let s = initial(0, 0);
  s = step(s, {axis: 0, jump: true}, floor);
  assert.ok(s.vy > 0);
});
test('one-way platforms are traversed upwards and stop a falling body', () => {
  const platform = (x, y, motion) => y > 100 ||
    (motion.axis === 'y' && motion.direction > 0 && motion.previousY <= 50 && y > 50);
  let s = initial(0, 100), min = 100;
  for (let i = 0; i < 100; i++) {
    s = step(s, {axis: 0, jump: i < 10}, platform); min = Math.min(min, s.y);
  }
  assert.ok(min < 50); assert.equal(s.y, 50); assert.equal(s.grounded, true);
});
test('opposite directions brake and reverse independently of frame rate accumulation', () => {
  let s = initial(0, 100);
  for (let i = 0; i < 30; i++) s = step(s, {axis: 1, jump: false}, floor);
  const rightmost = s.x;
  for (let i = 0; i < 60; i++) s = step(s, {axis: -1, jump: false}, floor);
  assert.ok(s.x < rightmost); assert.equal(s.vx, -4);
  for (let i = 0; i < 20; i++) s = step(s, neutral, floor);
  assert.equal(s.vx, 0);
});
test('duplicate and old input sequences are ignored and missing input becomes neutral', () => {
  const box = new InputMailbox(250);
  assert.deepEqual(box.read(0), neutral);
  assert.equal(box.accept({sequence: 2, axis: 1, jump: true}, 100), true);
  assert.equal(box.accept({sequence: 2, axis: -1, jump: false}, 120), false);
  assert.equal(box.accept({sequence: 1, axis: -1, jump: false}, 130), false);
  assert.deepEqual(box.read(350), {axis: 1, jump: true});
  assert.deepEqual(box.read(351), neutral); assert.deepEqual(box.read(90), neutral);
});
test('malformed or unbounded input is rejected', () => {
  const box = new InputMailbox();
  for (const sequence of [-1, NaN, Infinity, 1.5, 2 ** 53])
    assert.throws(() => box.accept({sequence, axis: 0, jump: false}, 0));
  assert.throws(() => box.accept({sequence: 1, axis: 2, jump: false}, 0));
  assert.throws(() => box.accept({sequence: 1, axis: 0, jump: 1}, 0));
  assert.throws(() => step(initial(0, 0), {axis: 9, jump: false}, floor));
  assert.throws(() => step({...initial(0, 0), vx: Infinity}, neutral, floor));
});

test('flat jump clears the 96-pixel platform (97px offline apex)', () => {
  let s = initial(0, 100), min = 100;
  for (let i = 0; i < 150; i++) {
    s = step(s, {axis: 0, jump: i < 10}, (x, y) => y > 100);
    min = Math.min(min, s.y);
  }
  assert.ok(100 - min >= 96, 'apex ' + (100 - min));
  assert.equal(s.y, 100);
});
test('coyote time allows a jump shortly after walking off a ledge', () => {
  let s = initial(0, 100);
  const ledge = (x, y) => x < 20 && y > 100;
  let left = false;
  for (let i = 0; i < 40; i++) {
    s = step(s, {axis: 1, jump: false}, ledge);
    if (s.x >= 20 && !s.grounded) { left = true; break; }
  }
  assert.ok(left);
  s = step(s, {axis: 1, jump: true}, ledge);
  assert.ok(s.vy < 0, 'coyote jump should start upward');
});
test('jump buffer starts a jump when pressed just before landing', () => {
  let s = initial(0, 60), landed = null;
  for (let i = 0; i < 80; i++) {
    const nearLanding = s.y >= 95;
    s = step(s, {axis: 0, jump: nearLanding && i % 40 === 39 ? true : false},
      (x, y) => y > 100);
    if (landed === null && s.grounded) landed = s;
  }
  assert.ok(landed !== null);
});
