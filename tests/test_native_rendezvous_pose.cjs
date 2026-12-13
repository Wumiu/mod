const{test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('tools/native_role_trial.js','utf8');
test('Boss rendezvous keeps the original visual offset from its collision body',()=>{
 const start=source.indexOf('function applyRendezvous(command){'),end=source.indexOf('\nfunction cleanup(',start),mem=new Map();
 class P{constructor(n){this.n=n;}add(n){return new P(this.n+n);}readS32(){return mem.get(this.n)||0;}}
 const events=[],ctx={CONFIG:{frame_resource:10,role:'client',epoch:1,body:{addr:100},visual:{addr:200}},lastRendezvous:null,
  ptr:n=>new P(n),valid:()=>true,position:(p,x,y)=>{mem.set(p.n+0x4c,x);mem.set(p.n+0x54,y);},send:e=>events.push(e)};
 mem.set(100+0x4c,10);mem.set(100+0x54,50);mem.set(200+0x4c,20);mem.set(200+0x54,11);
 vm.createContext(ctx);vm.runInContext(source.slice(start,end),ctx);
 ctx.applyRendezvous({resource:10,command_id:'once',encounter_id:'blood-knight',x:2200,y:352});
 assert.equal(mem.get(100+0x4c),2200);assert.equal(mem.get(100+0x54),352);
 assert.equal(mem.get(200+0x4c),2210);assert.equal(mem.get(200+0x54),313);
 ctx.applyRendezvous({resource:10,command_id:'once',x:0,y:0});assert.equal(events.length,1);
});
