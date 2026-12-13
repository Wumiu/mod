const {test}=require('node:test'),assert=require('node:assert/strict');
const {Durability}=require('../tools/enemy_durability_core.js');
test('two players give equivalent doubled HP while preserving native boss health percentages',()=>{
  const d=new Durability();d.population(2);let hp=68,hits=0;
  while(hp>0){hp=d.normalize(hp,hp-42);hits++;}
  assert.equal(hits,4);
  assert.equal(d.normalize(100,0),50); // 100 damage out of 200 effective max.
  assert.equal(d.effective(50),100);
});
test('odd damage accumulates as valid fractional native HP instead of rounding hits away',()=>{
  const d=new Durability();d.population(2);let hp=1;
  hp=d.normalize(hp,hp-1);assert.equal(hp,0.5);
  hp=d.normalize(hp,hp-1);assert.equal(hp,0);
});
test('joining preserves current fraction and disconnect/reconnect cannot shrink or repeatedly expand health',()=>{
  const d=new Durability();assert.equal(d.normalize(26,16),16);d.population(2);
  assert.equal(d.normalize(26,16),21);d.population(1);d.population(2);
  assert.equal(d.factor,2);assert.equal(d.normalize(21,11),16);
});
test('initialization, healing, scripted death and already dead bodies are outside the damage conversion',()=>{
  const d=new Durability();d.population(2);
  assert.equal(d.normalize(10,20),20);assert.equal(d.normalize(0,0),0);
  assert.equal(new Durability(1).population(2),1);
  assert.throws(()=>d.normalize(10,NaN));assert.throws(()=>d.population(3));
  // The native adapter only calls normalize for three approved SubtractAV
  // actions; generic SetAV initialization/phase reset never enters this path.
});
