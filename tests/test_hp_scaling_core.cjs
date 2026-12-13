const {test}=require('node:test');
const assert=require('node:assert/strict');
const core=require('../tools/hp_scaling_core.js');

test('source scaling doubles the verified maximum and current value exactly once',()=>{
  const ledger=new core.Ledger(),request={entity:'enemy:1808',phase:'phase:0',baseMaximum:68,current:68,resource:9,epoch:0};
  assert.deepEqual(core.enemyPlan(request,ledger),{entity:'enemy:1808',phase:'phase:0',maximum:136,hp:136});
  assert.equal(core.enemyPlan(request,ledger),null);
  assert.deepEqual(core.enemyPlan({...request,resource:9,epoch:1},ledger),{entity:'enemy:1808',phase:'phase:0',maximum:136,hp:136});
});

test('a spawned-damaged enemy preserves its fraction when the source is scaled',()=>{
  assert.deepEqual(core.scaleHealth(100,40),{maximum:200,hp:80});
  assert.deepEqual(core.phaseHealth(100,136,34),{maximum:200,hp:50});
});

test('phase reset is claimed per phase and uses the previous damaged ratio',()=>{
  const ledger=new core.Ledger(),request={entity:'boss',phase:'phase:2',phaseMaximum:500,previousMaximum:136,previousCurrent:34,resource:9,epoch:0};
  assert.deepEqual(core.phasePlan(request,ledger),{entity:'boss',phase:'phase:2',maximum:1000,hp:250});
  assert.equal(core.phasePlan(request,ledger),null);
  assert.equal(core.phasePlan({...request,phase:'phase:3'},ledger).maximum,1000);
});

test('Boss bar opcode 84 is written once per bar and phase',()=>{
  const ledger=new core.Ledger(),request={bar:1018,phase:'phase:0',maximum:136,current:100,resource:9,epoch:0};
  assert.deepEqual(core.barPlan(request,ledger),{bar:1018,phase:'phase:0',opcode:84,maximum:136,current:100});
  assert.equal(core.barPlan(request,ledger),null);
  assert.equal(core.barPlan({...request,phase:'phase:1'},ledger).maximum,136);
  assert.equal(core.barPlan({...request,bar:1334},ledger).bar,1334);
});

test('claims are isolated by resource and epoch',()=>{
  const ledger=new core.Ledger();
  assert.equal(ledger.claim(9,0,'x','a'),true);
  assert.equal(ledger.claim(9,0,'x','a'),false);
  assert.equal(ledger.claim(9,1,'x','a'),true);
  assert.equal(ledger.claim(10,0,'x','a'),true);
  assert.deepEqual(Object.keys(ledger.snapshot()).sort(),['10:0','9:0','9:1']);
});

test('invalid health, identities and epochs are rejected before a write',()=>{
  const ledger=new core.Ledger();
  for(const bad of [{baseMaximum:0,current:0},{baseMaximum:10,current:11},{baseMaximum:NaN,current:1}]){
    assert.throws(()=>core.scaleHealth(bad.baseMaximum,bad.current));
  }
  assert.throws(()=>core.enemyPlan({entity:'e',phase:'p',baseMaximum:10,current:10,resource:21,epoch:0},ledger));
  assert.throws(()=>core.enemyPlan({entity:'e',phase:'',baseMaximum:10,current:10,resource:9,epoch:0},ledger));
  assert.throws(()=>core.barPlan({bar:1,phase:'p',maximum:0,current:0,resource:9,epoch:0},ledger));
  assert.throws(()=>core.barPlan({bar:1,phase:'p',maximum:10,current:11,resource:9,epoch:0},ledger));
});
