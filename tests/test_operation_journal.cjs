const{test}=require('node:test'),assert=require('node:assert/strict');
const{OperationJournal,operationKey,validateKey,makeReceipt,keyOf}=require('../tools/role_trial_core.js');
const cfg={trial:'session',role:'client',frame_resource:9,epoch:3};
function operation(channel='hit',sequence=1){return{...operationKey(cfg,channel,sequence,2,7),target:'enemy',damage:10};}

test('operation keys bind both native lifetimes and combat generation',()=>{
 const op=operation();
 assert.deepEqual(keyOf(op),{session_id:'session',resource:9,host_epoch:2,client_epoch:3,combat_generation:7,channel:'hit',sequence:1});
 for(const change of [{host_epoch:1},{client_epoch:4},{combat_generation:6},{session_id:'old'},{channel:'attack'}])
  assert.throws(()=>validateKey(keyOf({...op,...change}),cfg,2,7,'hit'));
});

test('receipts resolve exactly one operation and conflicting results are rejected',()=>{
 const journal=new OperationJournal('session'),op=operation();journal.register(op);
 const receipt=makeReceipt(op,'committed','host:1','HP applied');journal.resolve(receipt);
 assert.equal(journal.summary().counts.committed,1);assert(journal.summary().complete);
 assert.throws(()=>journal.resolve({...receipt,outcome:'rejected'}),/conflicting/);
 assert.throws(()=>journal.resolve({...receipt,host_epoch:99}),/unknown/);
});

test('close does not cancel uncertain hits and snapshot gives every operation a result',()=>{
 const journal=new OperationJournal('session'),hit=operation(),attack=operation('attack');journal.register(hit);journal.register(attack);
 journal.closeGeneration(7,'travel');
 assert.equal(journal.summary().counts.awaiting_reconciliation,1);assert.equal(journal.summary().counts.cancelled,1);
 journal.applySnapshot('snapshot:8','checksum',[]);
 assert(journal.summary().complete);assert.equal(journal.summary().counts.superseded_by_snapshot,1);
});
