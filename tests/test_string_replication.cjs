const {test}=require('node:test'),assert=require('node:assert/strict');
const {Buffer}=require('../tools/replica_core.js');
const config={width:19200,height:5120,dat_sha256:'pinned',body:{layer:6},world_templates:[{oi:989,hfii:300,type:3}]};
const style={layer:6,z:4,effect:0,effect_param:0};
const text={id:7,oi:989,hfii:300,kind:'string',x:100,y:200,width:256,height:32,box_width:256,box_height:32,
  text:'紫焰栗 · 二号🙂',color:0xfedcba,...style};
const pose={x:100,y:200,animation:0,direction:16,frame:3,scale_x:1,scale_y:1,angle:0,...style};
function packet(revision=0,tick=6,entities=[text]){return {revision,data:{dat:'pinned',frame_resource:9,tick,
  visuals:{p1:pose,p2:pose},p2_vitals:{hp:311,max_hp:311,dead:false},world:{schema:1,entities}}};}
test('native world strings carry Unicode, dimensions and color without font/buffer pointers',()=>{
  const b=new Buffer(config);b.accept(packet(),1000);const p=packet(1,12,[{...text,text:'shared world',x:160}]);b.accept(p,1100);
  const model=b.render(1150).world[0];assert.equal(model.x,130);assert.equal(model.text,'shared world');assert.equal(model.color,0xfedcba);
  assert.equal('font'in model,false);assert.equal('text_pointer'in model,false);
});
test('String renderer mismatches and malformed UTF-16 buffer payloads reject atomically',()=>{
  for(const changes of [{text:'a\0b'},{text:'x'.repeat(1025)},{text:123},{color:-1},{width:8193},{kind:'counter'},
      {kind:'active',...pose}]){
    const b=new Buffer(config);assert.throws(()=>b.accept(packet(0,6,[{...text,...changes}]),1000));assert.equal(b.revision,-1);
  }
});
test('short world text retires with its host lifetime and a live identity cannot change renderer',()=>{
  const b=new Buffer(config),p=packet(0,6,[]);p.data.world.transients=[{...text,born:1,died:3}];b.accept(p,1000);
  assert.equal(b.render(1025).world[0].text,text.text);assert.equal(b.render(1060).world.length,0);
  const b2=new Buffer({...config,world_templates:undefined});b2.accept(packet(),1000);
  assert.throws(()=>b2.accept(packet(1,12,[{...text,kind:undefined,...pose}]),1100));assert.equal(b2.revision,0);
});
