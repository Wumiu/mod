const{test}=require('node:test'),assert=require('node:assert/strict');
const{Registry}=require('../tools/enemy_provenance_core.js');
function fixture(){
 const p={schema:'bloodroot.enemy_provenance.v1',families:[{family_id:'parasite',hp_ois:[1613]}],
  placements:[{id:'placement:one',oi:1280,hfii:100}],
  roots:[{group:10,group_offset:1000,action_offset:1016,oi:785,hfii:20,parent_oi:1280,family_id:'parasite'}],
  births:[{group:11,group_offset:1100,action_offset:1116,oi:1613,hfii:21,parent_oi:785,families:['parasite']}]};
 const expired=new Set();return {p,r:new Registry(p,x=>!expired.has(x.num+':'+x.creation_id)),marker:{num:1,creation_id:10,oi:1280,hfii:100},
  body:{num:2,creation_id:11,oi:785,hfii:20},hurt:{num:3,creation_id:12,oi:1613,hfii:21},expire:r=>expired.add(r.num+':'+r.creation_id)};
}
test('separate native controller and HP carrier keep one proven placement without merging their identities',()=>{
 const{p,r,marker,body,hurt}=fixture();const first=r.born(body,p.roots[0],marker),hp=r.born(hurt,p.births[0],body);
 assert.equal(first.hp_carrier,false);assert.equal(hp.hp_carrier,true);assert.equal(hp.placement_id,first.placement_id);
 assert.notEqual(hp.entity_id,first.entity_id);assert.equal(hp.parent_key,'2:11');
 assert.equal(r.born(hurt,p.births[0],body),hp,'repeated observation cannot mint another source identity');
 const second=fixture();second.body.num=100;second.hurt.num=200;
 second.r.born(second.body,second.p.roots[0],second.marker);
 assert.equal(second.r.born(second.hurt,second.p.births[0],second.body).entity_id,hp.entity_id,'portable identities cannot depend on local slots');
});
test('unknown placement, parent generation and lookalike templates cannot adopt an enemy',()=>{
 const{p,r,marker,body,hurt,expire}=fixture();
 assert.equal(r.born(body,p.roots[0],{...marker,hfii:999}),null);
 assert.equal(r.born(hurt,p.births[0],body),null);
 r.born(body,p.roots[0],marker);assert.equal(r.born(hurt,p.births[0],{...body,creation_id:99}),null);
 assert.equal(r.born({...hurt,hfii:999},p.births[0],body),null);
 expire(body);r.prune();assert.equal(r.get(body),null);assert.equal(r.born(hurt,p.births[0],body),null);
});
test('two births at one source keep separate ordinals and the exact approved source candidates',()=>{
 const{p,r,marker,body}=fixture();const a=r.born(body,p.roots[0],marker),b=r.born({...body,num:5,creation_id:20},p.roots[0],marker);
 assert.notEqual(a.entity_id,b.entity_id);assert.equal(r.candidates(999,785,20).length,0);
 assert.equal(r.candidates(1000,785,20).length,1);assert.equal(r.summary().tracked,2);
});

test('expired projectile parents release descendant counters without reusing placement birth identities',()=>{
 const{p,r,marker,body,hurt,expire}=fixture();
 const root=r.born(body,p.roots[0],marker);r.born(hurt,p.births[0],body);
 assert.equal(r.ordinals.size,2);expire(body);expire(hurt);r.prune();
 assert.equal(r.ordinals.size,1);assert.equal(r.ordinalParents.size,0);
 const next=r.born({...body,num:10,creation_id:20},p.roots[0],marker);
 assert.notEqual(next.entity_id,root.entity_id);assert.equal(r.ordinals.size,1);
});
