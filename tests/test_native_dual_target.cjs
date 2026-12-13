const{test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
test('dual targeting uses real peer body/proxy coordinates and private liveness, leaving original Lives1 untouched',()=>{
 const mem=new Map([[1000+0x58,4000],[1000+0x18,2000],[2000+0x258,3000],[3000,~311],[3004,~0]]),made=[],positions=[],starts=[];
 class P{constructor(n){this.n=n;}add(n){return new P(this.n+n);}toUInt32(){return this.n;}readPointer(){return new P(mem.get(this.n)||0);}readS32(){return mem.get(this.n)||0;}writeS32(n){mem.set(this.n,n);}}
 const ctx={CONFIG:{role:'host',body:{hfii:41,layer:6},proxy_template:{oi:748,hfii:100,layer:6}},Memory:{alloc:()=>new P(5000)},
  NativeEnemyTargeting:{create:()=>({start:(...args)=>starts.push(args),setBossTarget:(...args)=>bossTargets.push(args),stop(){},summary:()=>({})})}};
 const bossTargets=[];
 vm.createContext(ctx);vm.runInContext(fs.readFileSync('tools/native_dual_target.js','utf8'),ctx);
 const api=ctx.NativeDualTarget.create({game:{},rh:new P(1000),frame:{},program:{},config:{groups:[{offset:1,selectors:[7]}]},inTable:()=>true,
  spawnTemplate:(t,x,y)=>{const r={p:new P(6000+made.length*100),num:made.length,oi:t.oi};made.push({t,x,y,r});return r;},position:(p,x,y)=>positions.push([p.n,x,y]),hide(){},owned:[]});
 api.step({body_x:105,body_y:200,proxy_x:110,proxy_y:180},{},295);
 api.setBossTarget(2,2307,2309,2310);
 assert.deepEqual(bossTargets,[[2,2307,2309,2310]]);
 assert.deepEqual(made.map(r=>[r.x,r.y]),[[105,200],[110,180]]);
 assert.equal(starts[0][3].n,5000);assert.equal(mem.get(5000),~311);assert.equal(mem.get(5004),~295);
 assert.equal(mem.get(3004),~0);
 api.step({body_x:107,body_y:201,proxy_x:112,proxy_y:181},{},0);
 assert.deepEqual(positions,[[6000,107,201],[6100,112,181]]);assert.equal(mem.get(5004),~0);assert.equal(mem.get(3004),~0);
});
test('a swapped lives pointer is not copied into the targeting stand-in',()=>{
 const mem=new Map([[1000+0x58,4000],[1000+0x18,2000],[2000+0x258,5000],[3000,~311],[3004,~0],[5000,~1]]);
 class P{constructor(n){this.n=n;}add(n){return new P(this.n+n);}toUInt32(){return this.n;}readPointer(){return new P(mem.get(this.n)||0);}readS32(){return mem.get(this.n)||0;}writeS32(n){mem.set(this.n,n);}}
 const ctx={CONFIG:{role:'host',body:{hfii:41,layer:6},proxy_template:{oi:748,hfii:100,layer:6}},Memory:{alloc:()=>new P(5000)},
  NativeEnemyTargeting:{create:()=>({start(){},stop(){},summary:()=>({})})}};
 vm.createContext(ctx);vm.runInContext(fs.readFileSync('tools/native_dual_target.js','utf8'),ctx);
 const pinned=new P(3000);
 const api=ctx.NativeDualTarget.create({game:{},rh:new P(1000),frame:{},program:{},config:{groups:[{offset:1,selectors:[7]}]},inTable:()=>true,
  spawnTemplate:(t,x,y)=>({p:new P(6000),num:1,oi:t.oi}),position(){},hide(){},owned:[],originalLives:()=>pinned});
 api.step({body_x:1,body_y:2,proxy_x:3,proxy_y:4},{},40);
 assert.equal(mem.get(5000),~311);assert.equal(mem.get(5004),~40);assert.equal(mem.get(3000),~311);
 const swapped=ctx.NativeDualTarget.create({game:{},rh:new P(1000),frame:{},program:{},config:{groups:[{offset:1,selectors:[7]}]},inTable:()=>true,
  spawnTemplate:(t,x,y)=>({p:new P(6100),num:2,oi:t.oi}),position(){},hide(){},owned:[],originalLives:()=>new P(5000)});
 assert.throws(()=>swapped.step({body_x:1,body_y:2,proxy_x:3,proxy_y:4},{},40),/player lives pointer left the original object/);
});
