const {test}=require('node:test'),assert=require('node:assert/strict');
const {layout}=require('../tools/guide_core.js');
const view={x:1000,y:1000,width:640,height:352},focus={x:1320,y:1176};
test('teammates already visible need no boundary marker',()=>{
  assert.equal(layout({x:1300,y:1150},focus,view).visible,false);
});
test('off-screen guide uses actual camera origin and stays within the inset viewport',()=>{
  for(const target of [{x:3000,y:1176},{x:0,y:1176},{x:1320,y:500},{x:3000,y:3000}]){
    const p=layout(target,focus,view);assert.equal(p.visible,true);
    assert.ok(p.x>=1032&&p.x<=1608);assert.ok(p.y>=1032&&p.y<=1320);
    assert.ok(p.distance>0);assert.ok(Number.isFinite(p.angle));
  }
  assert.equal(layout({x:3000,y:1176},focus,view).angle,0);
  assert.equal(Math.abs(layout({x:0,y:1176},focus,view).angle),180);
});
test('invalid world/view coordinates cannot reach native marker transforms',()=>{
  assert.throws(()=>layout({x:NaN,y:0},focus,view));assert.throws(()=>layout(focus,focus,{...view,width:10}));
});
