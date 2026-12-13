const {test}=require('node:test'),assert=require('node:assert/strict');
const {Buffer}=require('../tools/replica_core.js');
const {validate,atCamera}=require('../tools/counter_visual_core.js');
test('R10 and R9 health bars stay at the same screen coordinates on different floors',()=>{
 for(const [id,x,y,cx,cy] of [[2189,3744,560,3712,224],[2189,3687,460,3655,124],[1813,1440,2320,1408,1984]]){
  const model=Object.freeze({...counter,id,x,y,layer:10});
  const host={cam_x:cx,cam_y:cy};
  for(const local of [{cam_x:0,cam_y:0},{cam_x:3688,cam_y:85},{cam_x:3770,cam_y:381}]){
   const hud=atCamera(model,host,local,19200,5120);
   assert.deepEqual([hud.x-local.cam_x,hud.y-local.cam_y],[32,336]);
   assert.equal(validate(hud,19200,5120).value,model.value);
   assert.deepEqual([model.x,model.y],[x,y]);
  }
  assert.equal(atCamera(model,null,host,19200,5120),model);
  assert.equal(atCamera(model,host,{cam_x:NaN,cam_y:64},19200,5120),model);
 }
});
const config={width:19200,height:5120,dat_sha256:'pinned',body:{layer:6},world_templates:[{oi:1531,hfii:300,type:7}]};
const style={layer:6,z:4,effect:0,effect_param:0};
const counter={id:7,oi:1531,hfii:300,kind:'counter',x:100,y:200,width:140,height:5,box_width:140,box_height:5,
  value:37.5,minimum:0,maximum:1400,minimum_double:0,maximum_double:1400,color1:0xabcdef,color2:0x123456,...style};
const pose={x:100,y:200,animation:0,direction:16,frame:3,scale_x:1,scale_y:1,angle:0,...style};
function packet(revision=0,tick=6,entities=[counter]){return {revision,data:{dat:'pinned',frame_resource:9,tick,
  visuals:{p1:pose,p2:pose},p2_vitals:{hp:311,max_hp:311,dead:false},world:{schema:1,entities}}};}

test('world Counters retain fractional values and native dimensions while positions interpolate',()=>{
  const b=new Buffer(config);b.accept(packet(),1000);b.accept(packet(1,12,[{...counter,x:160,value:42}]),1100);
  const model=b.render(1150).world[0];assert.equal(model.x,130);assert.equal(model.value,42);
  assert.equal(model.kind,'counter');assert.equal(model.box_height,5);assert.equal(model.maximum,1400);
  b.accept(packet(2,18,[]),1200);assert.equal(b.render(1200).world.length,0);
});
test('short Counter effects share the bounded native birth/death timeline',()=>{
  const b=new Buffer(config),p=packet(0,6,[]);p.data.world.transients=[{...counter,born:1,died:3}];b.accept(p,1000);
  assert.equal(b.render(1025).world[0].value,37.5);assert.equal(b.render(1060).world.length,0);
});
test('native animation data cannot disguise a mismatched Counter renderer',()=>{
  for(const change of [{kind:'text'},{kind:'active',...pose},{oi:991},{kind:undefined,...pose}]){
    const b=new Buffer(config);assert.throws(()=>b.accept(packet(0,6,[{...counter,...change}]),1000));
    assert.equal(b.frames.length,0);assert.equal(b.revision,-1);
  }
});
test('untrusted ranges, dimensions and nonfinite values reject before native writes',()=>{
  for(const change of [{value:NaN},{value:Infinity},{value:1401},{minimum:1500},{maximum_double:-1},
      {maximum:2147483648},{width:8193},{box_height:-1},{value:0x12345678,maximum_double:NaN}]){
    const b=new Buffer(config);assert.throws(()=>b.accept(packet(0,6,[{...counter,...change}]),1000));assert.equal(b.revision,-1);
  }
  assert.equal(validate(counter,19200,5120).value,37.5);
});
