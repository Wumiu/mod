/* Hidden owned x86 helper only; verify the production interpreter call options.
 * ENCOUNTER_INVOKE_DECLARATION is inserted by verify_event_interpreter.py. */
const constructor=Memory.alloc(Process.pageSize),caller=Memory.alloc(Process.pageSize);
Memory.protect(constructor,Process.pageSize,'rwx');Memory.protect(caller,Process.pageSize,'rwx');
constructor.writeByteArray([0xb8,37,0,0,0,0xc3]);
caller.writeByteArray([0xb8,...Array.from({length:4},(_,i)=>(constructor.toUInt32()>>>(8*i))&255),0xff,0xd0,0xc3]);
let interpreterAddress=caller;
const game={base:{add(offset){if(offset!==0x35eb0)throw new Error('helper requested unknown native address');return interpreterAddress;}}};
const native={abi:'fastcall',traps:'none'};
let hookCalls=0;const hook=Interceptor.attach(constructor,{onEnter(){hookCalls++;}});Interceptor.flush();
// Production declaration, extracted without modifying its NativeFunction options.
ENCOUNTER_INVOKE_DECLARATION
for(let i=0;i<20;i++)invokeEvent(ptr(0));
if(hookCalls!==20)throw new Error('production encounter interpreter suppresses nested creation hooks: '+hookCalls);
const disabled=new NativeFunction(caller,'void',['pointer'],{abi:'fastcall',traps:'none'});
disabled(ptr(0));if(hookCalls!==20)throw new Error('hook negative control differs');
hook.detach();
// Now execute the actual production capture and transaction around the copied
// event iterator, synthetic constructor, and real OIL adoption in this helper.
interpreterAddress=domainInterpreter.memory;
// Rebind the same production declaration to the synthetic iterator address.
ENCOUNTER_DOMAIN_INVOKE_DECLARATION
const creationSpec={offset:0,source_group:13107,action_offset:52},application={source_group:13107,groups:[creationSpec]};
const CONFIG={encounter_creation_groups:[{...creationSpec,created:[{oi:1631,hfii:0}]}]};
let encounterCapture=null,encounterReplayCapture=null;
const owned=new Map(),retired=[];
function record(p){return{p,num:p.readS16(),oi:p.add(0x12).readU16(),creation_id:p.add(0x1a).readU16(),queued:false};}
const inTable=domainInTable;
function ownNativeAttack(r){owned.set(r.num+':'+r.creation_id,r);}
function retireEncounterCreated(r){
 if(!inTable(r))throw new Error('fixture attempted to retire a different generation');
 const oil=r.p.add(0x1c).readPointer(),previous=r.p.add(0x14).readS16(),next=r.p.add(0x16).readS16();
 if(previous>=0)objectTable.add(previous*8).readPointer().add(0x16).writeS16(next);
 else oil.add(6).writeS16(next);
 if(next>=0)objectTable.add(next*8).readPointer().add(0x14).writeS16(previous);
 oil.add(0x10).writeS32(oil.add(0x10).readS32()-1);objectTable.add(r.num*8).writePointer(ptr(0));
 retired.push(r);owned.delete(r.num+':'+r.creation_id);
}
let productionDomain=null;
function encounterDomain(){
 if(!productionDomain){
  productionDomain=NativeEventDomain.create({rh,frame:domainFrame,program,programLength:4096,
   groups:[{offset:0},{offset:256}],members:[0],rootOffset:0,isCurrent:()=>current.readPointer().equals(rh),inTable,
   invoke:creationInvoke});
  productionDomain.bindThread();
 }
 return{run(bindings){return productionDomain.run(bindings,globalBinding);}};
}
let constructorParents=[privateActor];
function encounterBindings(){return new Map([[122,constructorParents],[1631,[]]]);}
ENCOUNTER_TRANSACTION_IMPLEMENTATION
let nestedBirthHooks=0;
const creationHook=Interceptor.attach(domainAction,{onLeave(){
 nestedBirthHooks++;
 const p=objectTable.add((domainNext-1)*8).readPointer();captureEncounterCreation(p);
}});Interceptor.flush();
domainSeen=roleGlobal.add(8).readS32()-349;
const tick=Memory.alloc(Process.pageSize);Memory.protect(tick,Process.pageSize,'rwx');tick.writeByteArray([0xb8,1,0,0,0,0xc3]);
let created=null,tickError=null;
const tickHook=Interceptor.attach(tick,{onEnter(){try{created=applyEncounterNative([application],[]);}catch(error){tickError=error;}}});
Interceptor.flush();const callTick=new NativeFunction(tick,'void',[],{abi:'mscdecl',traps:'default'});
callTick();if(tickError)throw tickError;
if(nestedBirthHooks!==0)throw new Error('fixture did not reproduce the game-frame callback reentrancy boundary');
if(created.length!==1||created[0].source_group!==13107||created[0].oi!==1631||created[0].action_offset!==52)
 throw new Error('production encounter transaction lost source provenance');
if(!productionDomain.summary().restored||encounterCapture!==null||owned.size!==1)
 throw new Error('production encounter transaction left native state open');
// Corrupt only the synthetic expected template to test failure/rollback under
// the same callback nesting, with no hook supplying the missing information.
CONFIG.encounter_creation_groups[0].created[0].hfii=123;
tickError=null;callTick();
if(!tickError||!String(tickError).includes('undeclared template'))throw new Error('undeclared native template accepted');
if(retired.length!==1||inTable(retired[0])||owned.size!==1||!productionDomain.summary().restored)
 throw new Error('uncaptured native creation survived production rollback');
// Reproduce the real gate failure: two relative actions with three bound
// markers create six objects while running inside the game's frame callback.
const thirdParent=domainActor(14,122,99,oilBank);
constructorParents=[privateActor,hostActor,thirdParent];domainCreationMultiplicity=6;
CONFIG.encounter_creation_groups[0].created=[{oi:1631,hfii:0,parent_oi:122},{oi:1631,hfii:0,parent_oi:122}];
tickError=null;callTick();if(tickError)throw tickError;
if(created.length!==6||owned.size!==7||nestedBirthHooks!==0||!productionDomain.summary().restored)
 throw new Error('two-actions/three-parents constructor did not adopt six native objects');
creationHook.detach();tickHook.detach();
send({kind:'encounter_creation_hooks_verified',calls:hookCalls,negative_control:true,
 production_transaction:true,inside_frame_callback:true,nested_birth_hooks:nestedBirthHooks,
 native_adoption:true,failed_creation_retired:true,relative_actions:2,bound_parents:3,relative_creations:6,game_calls:0});
