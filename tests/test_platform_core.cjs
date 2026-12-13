const {test}=require('node:test'),assert=require('node:assert/strict');
const {crosses,flat}=require('../tools/platform_core.js'),{step,initial}=require('../tools/local_player_core.js');
const body={width:20,height:60,hotspot_x:0,hotspot_y:60};
// Captured at the actual hidden passage when P2 became trapped.
const floor={x:1488,y:1248,hotspot_x:48,hotspot_y:0,width:96,height:3,angle:0,scale_x:1,scale_y:1};
test('hidden passage marker catches feet even when the native sprite query misses',()=>{
  const down={axis:'y',direction:1,previousY:1248};
  assert.equal(crosses(body,1514,1249,down,[floor]),true);
  assert.equal(crosses(body,1536,1249,down,[floor]),false);
  assert.equal(crosses(body,1430,1249,down,[floor]),true);
  let s=initial(1514,1248);
  for(let i=0;i<12000;i++)s=step(s,{axis:0,jump:false},(x,y,m)=>crosses(body,x,y,m,[floor]));
  assert.equal(s.y,1248);assert.equal(s.grounded,true);assert.equal(s.vy,0);
});
test('single-direction floors permit rising, horizontal travel and movement underneath',()=>{
  assert.equal(crosses(body,1514,1247,{axis:'y',direction:-1,previousY:1249},[floor]),false);
  assert.equal(crosses(body,1514,1248,{axis:'x',direction:1,previousY:1248},[floor]),false);
  assert.equal(crosses(body,1514,1267,{axis:'y',direction:1,previousY:1266},[floor]),false);
  assert.equal(crosses(body,1514,1250,{axis:'y',direction:1,previousY:1240},[floor]),true);
});
test('rotated, scaled and thick shapes remain delegated to native collision',()=>{
  for(const change of [{angle:1},{scale_x:2},{height:32},{height:0}])assert.equal(flat({...floor,...change}),false);
});
