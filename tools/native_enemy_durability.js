/* Called inside the existing SubtractAV hook, before the event interpreter can
 * evaluate death/phase conditions. It never edits compiled actions or max HP.
 */
(function(root){
  'use strict';
  root.NativeEnemyDurability={create({rh,program,actionOffsets,number,setNumber,inTable,multiplier=2}){
    const policy=new EnemyDurabilityCore.Durability(multiplier);
    const approved=new Set(actionOffsets.map(n=>program.add(n).toString()));
    const bank=rh.add(0x58).readPointer(),types=[];
    for(let i=0;i<rh.add(0x54).readU32();i++){
      const oil=bank.add(i*0x92);
      if(Array.from({length:8},(_,j)=>oil.add(0x4a+2*j).readS16()).includes(3))types.push(oil);
    }
    let captured=0,skipped=0;const samples=[];
    return {population(players){return policy.population(players);},begin(action){
      if(policy.factor===1||!approved.has(action.toString()))return null;
      if(!rh.add(0x58).readPointer().equals(bank))throw new Error('combat durability requires the original object bank');
      const table=rh.add(0x1278).readPointer(),capacity=rh.add(0x40).readU32(),targets=[];
      for(const oil of types){
        let slot=oil.add(6).readS16(),visited=0;
        while(slot>=0){
          if(slot>=capacity||++visited>capacity)throw new Error('invalid enemy health chain');
          const p=table.add(slot*8).readPointer();
          if(p.isNull()||p.readS16()!==slot||!p.add(0x1c).readPointer().equals(oil)||!p.add(8).readPointer().equals(rh))
            throw new Error('enemy health identity changed');
          slot=p.add(0x16).readS16();if(p.add(0x7c).readU16()&1)continue;
          const r={p,num:p.readS16(),oi:p.add(0x12).readU16(),creation_id:p.add(0x1a).readU16()};
          let hp;try{hp=number(p,7);}catch(error){skipped++;continue;}
          if(Number.isFinite(hp)&&hp>0)targets.push({r,before:hp});
        }
      }
      captured++;return targets;
    },finish(targets){
      if(!targets)return;
      for(const t of targets)if(inTable(t.r)&&!(t.r.p.add(0x7c).readU16()&1)){
        const rawAfter=number(t.r.p,7),after=policy.normalize(t.before,rawAfter);
        if(after!==rawAfter){
          setNumber(t.r.p,7,after);
          if(number(t.r.p,7)!==after)throw new Error('enemy durability readback mismatch');
          const row={slot:t.r.num,generation:t.r.creation_id,oi:t.r.oi,before:t.before,
            native_after:rawAfter,normalized_after:after,combat_damage:t.before-rawAfter,
            effective_before:policy.effective(t.before),effective_after:policy.effective(after)};
          samples.push(row);if(samples.length>32)samples.shift();send({kind:'coop_enemy_durability',...row});
        }
      }
    },summary(){return {...policy.summary(),approved_actions:approved.size,captures:captured,skipped_nonnumeric:skipped,samples};}};
  }};
})(globalThis);
