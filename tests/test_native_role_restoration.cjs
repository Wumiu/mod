const{test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const source=fs.readFileSync('tools/native_role_restoration.js','utf8');
function fixture(options={}){
 const mem=new Map(),events=[];let writes=0;
 class P{constructor(n){this.n=n;}add(n){return new P(this.n+n);}readPointer(){return new P(mem.get(this.n)||0);}readU32(){return mem.get(this.n)||0;}readS32(){return mem.get(this.n)||0;}readS16(){return mem.get(this.n)||0;}readDouble(){return mem.get(this.n)||0;}writeU32(n){mem.set(this.n,n);writes++;}writeS32(n){mem.set(this.n,n);writes++;}writeDouble(n){mem.set(this.n,n);writes++;}writeByteArray(){/* numeric tag/payload writes follow */}}
 const p=n=>new P(n),app=1000,rh=5000,lives=7000,actor=10000,values=10256,array=12000,bar=20000,body=30000,visual=31000;
 mem.set(app+0x264,1550);mem.set(app+0x268,40000);mem.set(rh+0x18,app);mem.set(app+0x258,lives);mem.set(lives,~311);
 mem.set(actor+4,0x300);mem.set(actor+0x80,0x100);mem.set(values+4,128);mem.set(values,array);mem.set(values+0x68,0);mem.set(array+8,0);
 mem.set(bar+0x2ac,311);mem.set(bar+0x2d0,311);mem.set(body+0x4c,1);mem.set(body+0x54,2);mem.set(visual+0x4c,1);mem.set(visual+0x54,2);
 if(options.visualOffset){mem.set(visual+0x4c,1+options.visualOffset.x);mem.set(visual+0x54,2+options.visualOffset.y);}
 const plan={restore_id:'restore:test',character_revision:3,required_rebuild:['attributes','max_hp'],operations:[
  {key:'attributes:0',field:'attributes',kind:'global',index:63,value:2},{key:'level',field:'level',kind:'global',index:62,value:2},
  {key:'hp',field:'hp',kind:'vitals',value:250},{key:'max_hp',field:'max_hp',kind:'vitals',value:options.maximum||323},
  {key:'pose',field:'pose',kind:'native_pose',value:{map_id:options.map||'map:9',x:100,y:200}}]};
 const cfg={role:'client',epoch:1,width:1000,height:1000,global_owner:app,player_health_bar:{addr:bar},body:{addr:body},visual:{addr:visual},
  role_restore:{map_id:'map:9',plan,profile:{actors:[8],actor_writes:{8:[options.actorWriteIndex||0]},global_writes:[62],source_groups:[100],global_reads:[]},actors:[{addr:actor,oi:8}]}};
 const ctx={CONFIG:cfg,ptr:p,send:e=>events.push(e),CharacterCore:{recalculate(profile,state){state.values[8][0]=state.globals[63]*10;state.globals[62]=2;state.maximum_hp=323;},validate(){}},console};
 vm.createContext(ctx);vm.runInContext(source,ctx);
 const api=ctx.NativeRoleRestoration.create({rh:p(rh),frame:p(6000),current:()=>true,valid:()=>true,valueCell(){throw new Error('unused');},numericCell:cell=>cell.readU32()===0?cell.add(8).readS32():cell.add(8).readDouble(),position:(q,x,y)=>{if(!options.noPose){q.add(0x4c).writeS32(x);q.add(0x54).writeS32(y);}}});
 return{api,events,mem,p,app,actor,array,bar,lives,body,visual,get writes(){return writes;}};
}
test('original role restore rebuilds, applies and reads back every planned field',()=>{
 const f=fixture();assert.equal(f.api.restore(),true);assert.equal(f.mem.get(f.array+8),20);assert.equal(f.mem.get(40000+62*16+8),2);
 assert.equal(f.mem.get(f.bar+0x2ac),323);assert.equal(f.mem.get(f.lives),~250);assert.equal(f.mem.get(f.visual+0x4c),100);
 const done=f.events.find(e=>e.kind==='native_role_restored');assert.equal(done.native_epoch,1);assert.deepEqual({...done.readback.pose},{map_id:'map:9',x:100,y:200});
 assert.throws(()=>f.api.restore(),/already applied/);
});
test('wrong map or inconsistent rebuilt maximum fails before any gameplay write',()=>{
 for(const f of [fixture({map:'map:10'}),fixture({maximum:322})]){const before=f.writes;assert.equal(f.api.restore(),false);assert.equal(f.writes,before);assert.equal(f.mem.get(f.lives),~311);assert.equal(f.events.at(-1).kind,'native_role_restore_failed');}
});

test('saved visual coordinates retain the original body and sprite anchor offset',()=>{
 const f=fixture({visualOffset:{x:10,y:-39}});
 assert.equal(f.api.restore(),true,JSON.stringify(f.events));
 assert.equal(f.mem.get(f.body+0x4c),90);assert.equal(f.mem.get(f.body+0x54),239);
 assert.equal(f.mem.get(f.visual+0x4c),100);assert.equal(f.mem.get(f.visual+0x54),200);
 assert.deepEqual({...f.events.find(e=>e.kind==='native_role_restored').readback.pose},{map_id:'map:9',x:100,y:200});
});
test('an actor write beyond native AV storage fails before any gameplay write',()=>{
 const f=fixture({actorWriteIndex:128}),before=f.writes;assert.equal(f.api.restore(),false);assert.equal(f.writes,before);
 assert.equal(f.mem.get(f.array+8),0);assert.match(f.events.at(-1).error,/exceeds native AV storage: 8:128/);
});
test('a readback failure rolls back globals, actor values, Lives, maximum and pose',()=>{
 const f=fixture({noPose:true});assert.equal(f.api.restore(),false);assert.equal(f.mem.get(f.array+8),0);assert.equal(f.mem.get(40000+62*16+8)||0,0);
 assert.equal(f.mem.get(f.bar+0x2ac),311);assert.equal(f.mem.get(f.lives),~311);assert.equal(f.mem.get(f.visual+0x4c),1);assert.equal(f.mem.get(f.body+0x54),2);
 assert.match(f.events.at(-1).error,/readback differs/);
});
