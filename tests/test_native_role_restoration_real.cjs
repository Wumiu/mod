const {test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs'),path=require('node:path');
const CharacterCore=require('../tools/character_core.js');
const source=fs.readFileSync(path.join(__dirname,'../tools/native_role_restoration.js'),'utf8');
const folder=path.join(__dirname,'../_dev/verification/character-growth-20261028-v2');
const available=fs.existsSync(path.join(folder,'profile.json'))&&fs.existsSync(path.join(folder,'readonly-state.json'));

for(const resource of [9,10])test('real resource-'+resource+' formula tree rebuilds and applies a native role transaction',{skip:!available},()=>{
 const profilePath=resource===9?path.join(folder,'profile.json'):path.join(__dirname,'../_dev/verification/character-map10-source-profile-20261030.json');
 const profile=JSON.parse(fs.readFileSync(profilePath,'utf8'));
 const initial=JSON.parse(fs.readFileSync(path.join(folder,'readonly-state.json'),'utf8')).state;
 if(resource===10){initial.values[2162]=[...initial.values[1633]];initial.flags[2162]=initial.flags[1633];}
 const decode=n=>n&&typeof n==='object'&&Object.keys(n).length===1?n.infinity*Infinity:n;
 for(const values of Object.values(initial.values))for(let i=0;i<values.length;i++)values[i]=decode(values[i]);
 const mem=new Map(),events=[];
 class P{
  constructor(n){this.n=n;} add(n){return new P(this.n+n);}
  readPointer(){return new P(mem.get(this.n)||0);} readU32(){return mem.get(this.n)||0;}
  readS32(){return mem.get(this.n)||0;} readS16(){return mem.get(this.n)||0;} readDouble(){return mem.get(this.n)||0;}
  writeU32(n){mem.set(this.n,n);} writeS32(n){mem.set(this.n,n);} writeDouble(n){mem.set(this.n,n);}
  writeByteArray(bytes){for(let i=0;i<bytes.length;i++)mem.set(this.n+i,0);}
 }
 const p=n=>new P(n),numeric=cell=>cell.readU32()===0?cell.add(8).readS32():cell.add(8).readDouble();
 function put(cell,n){cell.writeByteArray(new Uint8Array(16));if(Number.isInteger(n))cell.add(8).writeS32(n);else{cell.writeU32(2);cell.add(8).writeDouble(n);}}
 const app=1000,rh=5000,lives=7000,globalArray=50000,bar=20000000,body=21000000,visual=21001000;
 mem.set(app+0x264,initial.globals.length);mem.set(app+0x268,globalArray);mem.set(rh+0x18,app);mem.set(app+0x258,lives);
 mem.set(lives,~311);mem.set(bar+0x2ac,initial.maximum_hp);mem.set(bar+0x2d0,initial.maximum_hp);
 initial.globals.forEach((n,i)=>put(p(globalArray+i*16),n));
 const actors=profile.actors.map((oi,i)=>({oi,addr:1000000+i*0x10000}));
 for(const record of actors){
  const values=initial.values[record.oi],offset=0x100,array=record.addr+0x1000;
  assert.ok(Array.isArray(values),'missing recorded actor '+record.oi);
  mem.set(record.addr+4,0x300);mem.set(record.addr+0x80,offset);mem.set(record.addr+offset,array);
  mem.set(record.addr+offset+4,values.length);mem.set(record.addr+offset+0x68,initial.flags[record.oi]);
  values.forEach((n,i)=>put(p(array+i*16),n));
 }
 mem.set(body+0x4c,1);mem.set(body+0x54,2);mem.set(visual+0x4c,1);mem.set(visual+0x54,2);
 const operations=[];
 for(let i=0;i<6;i++)operations.push({key:'attributes:'+i,field:'attributes',kind:'global',index:63+i,value:i===0?initial.globals[63]+1:initial.globals[63+i]});
 operations.push({key:'level',field:'level',kind:'global',index:62,value:initial.globals[62]+1});
 for(const [field,index]of [['mp',3],['max_mp',4],['currency',61]])operations.push({key:field,field,kind:'global',index,value:initial.globals[index]});
 const equipmentIndices=[...Array.from({length:9},(_,i)=>24+i),...Array.from({length:5},(_,i)=>98+i)];
 equipmentIndices.forEach((index,i)=>operations.push({key:'equipment:'+i,field:'equipment',kind:'global',index,value:initial.globals[index]}));
 operations.push({key:'hp',field:'hp',kind:'vitals',value:250},{key:'max_hp',field:'max_hp',kind:'vitals',value:323},
  {key:'pose',field:'pose',kind:'native_pose',value:{map_id:'map:'+resource,x:100,y:200}});
 const plan={restore_id:'restore:real-character',character_revision:7,required_rebuild:['attributes','equipment','max_hp'],operations};
 const cfg={role:'host',epoch:1,width:1000,height:1000,global_owner:app,player_health_bar:{addr:bar},body:{addr:body},visual:{addr:visual},
  role_restore:{map_id:'map:'+resource,plan,profile,actors}};
 const expected=JSON.parse(JSON.stringify(initial,(key,value)=>Number.isFinite(value)||typeof value!=='number'?value:{infinity:value>0?1:-1}));
 for(const values of Object.values(expected.values))for(let i=0;i<values.length;i++)values[i]=decode(values[i]);
 expected.revision=7;for(const row of operations)if(row.kind==='global')expected.globals[row.index]=row.value;
 CharacterCore.recalculate(profile,expected);for(const row of operations)if(row.kind==='global')expected.globals[row.index]=row.value;
 CharacterCore.validate(profile,expected);assert.equal(expected.maximum_hp,323);
 const ctx={CONFIG:cfg,ptr:p,send:e=>events.push(e),CharacterCore,console};vm.createContext(ctx);vm.runInContext(source,ctx);
 const api=ctx.NativeRoleRestoration.create({rh:p(rh),frame:p(6000),current:()=>true,valid:()=>true,numericCell:numeric,
  position:(q,x,y)=>{q.add(0x4c).writeS32(x);q.add(0x54).writeS32(y);}});
 assert.equal(api.restore(),true,JSON.stringify(events));
 for(const row of operations)if(row.kind==='global')assert.equal(numeric(p(globalArray+row.index*16)),row.value,row.key);
 for(const [oiText,indices]of Object.entries(profile.actor_writes)){
  const record=actors.find(row=>row.oi===Number(oiText)),array=record.addr+0x1000;
  for(const index of indices)assert.equal(numeric(p(array+index*16)),expected.values[oiText][index],'actor '+oiText+':'+index);
  assert.equal(mem.get(record.addr+0x100+0x68),expected.flags[oiText],'flags '+oiText);
 }
 assert.equal(mem.get(bar+0x2ac),323);assert.equal(mem.get(lives),~250);assert.equal(mem.get(body+0x4c),100);assert.equal(mem.get(visual+0x54),200);
 const done=events.find(e=>e.kind==='native_role_restored');assert.ok(done);assert.equal(done.restore_id,plan.restore_id);
 assert.deepEqual([...done.completed],plan.required_rebuild);assert.equal(Object.keys(done.readback).length,operations.length);
});

test('the formal restoration source bundle parses in native loader order',()=>{
 const names=['role_trial_core.js','enemy_binding_core.js','native_detached_objects.js','native_role_effects.js',
  'guide_core.js','native_replica_guide.js','native_rest_observer.js','character_core.js','native_role_restoration.js','native_role_trial.js'];
 const bundle='const CONFIG={};\n'+names.map(name=>fs.readFileSync(path.join(__dirname,'../tools',name),'utf8')).join('\n');
 assert.doesNotThrow(()=>new vm.Script(bundle,{filename:'restoration-bundle.js'}));
 assert.ok(bundle.indexOf('root.CharacterCore=api')<bundle.indexOf('root.NativeRoleRestoration='));
 assert.ok(bundle.indexOf('root.NativeRoleRestoration=')<bundle.indexOf('roleRestoration.restore()'));
});
