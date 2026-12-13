const {test}=require('node:test'),assert=require('node:assert/strict'),a=require('../tools/host_attack_trial_core.js');
const cfg={width:2000,height:1000,attack_config:{globals:[6,34],actors:{122:{}},fields:{122:[0]},replay_roots:[123]}};
function cast(){return {sequence:1,weapon:349,constructor_group:123,platform_crouch:false,globals:{6:-11,34:349},actors:[{oi:122,x:400,y:600,direction:16,flags:0,values:[{index:0,value:17}]}]};}
test('original constructor intents admit only source-backed numeric fields',()=>{
 assert.equal(a.validate(cast(),cfg).weapon,349);
 for(const change of [c=>c.address='0x1000',c=>c.weapon=106,c=>c.globals[34]=106,c=>c.actors[0].oi=629,c=>c.actors[0].values[0].index=7,c=>c.actors[0].values[0].value=NaN,c=>c.actors.push(c.actors[0])]){const c=cast();change(c);assert.throws(()=>a.validate(c,cfg));}
});
test('host commits a native constructor once and rejects missing sequences',()=>{
 const q=new a.Inbox(),c=cast();assert.equal(q.next([c]).sequence,1);q.commit(c);assert.equal(q.next([c]),null);assert.throws(()=>q.commit(c));assert.throws(()=>q.commit({...c,sequence:3}));q.commit({...c,sequence:2});assert.equal(q.ack,2);
});
