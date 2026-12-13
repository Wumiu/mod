const {test}=require('node:test'),assert=require('node:assert/strict');
const {clearance,choose}=require('../tools/interest_core.js');

test('maximum-clearance camera choice is the exact union of both native viewport predicates',()=>{
  const a={x:0,y:0,width:640,height:352},b={x:1700,y:900,width:640,height:352};
  let seed=19;const next=()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed;};
  for(let i=0;i<5000;i++){
    const object={x:(next()%4000)-700,y:(next()%2400)-600,width:next()%900,height:next()%500};
    const margin=(next()%1600)-800,chosen=choose(object,a,b);
    const union=clearance(object,a)>margin||clearance(object,b)>margin;
    assert.equal(clearance(object,chosen)>margin,union);
    assert.equal(!(clearance(object,chosen)>margin),!union);
  }
});

test('ties retain the original camera and a far teammate viewport wins only when it improves the predicate',()=>{
  const a={x:0,y:0,width:640,height:352},b={...a,x:1000};
  assert.equal(choose({x:10,y:10,width:20,height:20},a,b),a);
  assert.equal(choose({x:1100,y:100,width:20,height:20},a,b),b);
  assert.equal(choose({x:800,y:100,width:40,height:20},a,{...a}),a);
});
