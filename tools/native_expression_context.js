/* Run verified read-only native formulas against an explicit actor selection.
 * A private OIL copy avoids relying on nested Interceptor callbacks. Only the
 * game thread uses this short transaction; all RunHeader fields are restored.
 */
(function(root) {
  'use strict';
  root.NativeExpressionContext={create({game,rh,frame,actors,inTable,program,setNumber,number,getGlobals=()=>null}) {
    const evaluate=new NativeFunction(game.base.add(0x21ca0),'pointer',['pointer'],{abi:'fastcall',traps:'none'});
    const lookup=new NativeFunction(game.base.add(0x379b0),'pointer',['pointer'],{abi:'fastcall',traps:'none'});
    const count=rh.add(0x54).readU32();
    if(!count||count>32767)throw new Error('native expression context OIL bound exceeded');
    const virtualOils=Memory.alloc(count*0x92);
    function buffer(raw){
      const bytes=Uint8Array.from(raw.match(/../g),value=>parseInt(value,16));
      const p=Memory.alloc(bytes.length);p.writeByteArray(bytes);return p;
    }
    const programs=program.map(step=>{
      const bytes=Uint8Array.from(step.raw_hex.match(/../g),value=>parseInt(value,16));
      const p=Memory.alloc(bytes.length);p.writeByteArray(bytes);
      return {index:step.index,p,tokens:step.object_tokens,defaultIfEmpty:step.default_if_empty,
        probe:step.source_string_raw_hex?{p:buffer(step.source_string_raw_hex),tokens:step.source_string_tokens}:null};
    });
    let thread=null,active=false;
    return {
      memory:{virtualOils,programs},
      bindThread(){thread=Process.getCurrentThreadId();},
      evaluate(source){
        if(active||thread!==Process.getCurrentThreadId()||!inTable(source)||
            !game.base.add(0x9e5dc).readPointer().equals(rh)||!rh.add(0x1c).readPointer().equals(frame))
          throw new Error('invalid native expression transaction');
        const originalOils=rh.add(0x58).readPointer(),oldExpression=rh.add(0x530).readPointer();
        const oldDepth=rh.add(0x52c).readS32(),oldActionMode=rh.add(0x11a).readU8();
        virtualOils.writeByteArray(originalOils.readByteArray(count*0x92));
        const selected=new Map();
        let verifiedSourceTokens=0,verifiedActorTokens=0;
        const expressions=programs.flatMap(step=>step.probe?[step,step.probe]:[step]);
        for(const step of expressions)for(const token of step.tokens){
          const record=token.oi===0x801f?source:actors.get(token.oi);
          if(!record||!inTable(record)||record.queued)throw new Error('formula references an unavailable actor');
          const oil=record.p.add(0x1c).readPointer(),offset=oil.sub(originalOils).toUInt32();
          if(offset%0x92||offset/0x92>=count||oil.readU16()!==record.oi)throw new Error('formula OIL identity mismatch');
          const index=offset/0x92,prior=selected.get(index);
          if(prior&&prior.num!==record.num)throw new Error('conflicting formula object selections');
          selected.set(index,record);
          const target=virtualOils.add(index*0x92);
          target.add(2).writeS16(record.num);target.add(6).writeS16(record.num);
          target.add(0x10).writeU32(1);target.add(0x28).writeS32(rh.add(0x11c).readS32());target.add(0x2c).writeU32(1);
          step.p.add(token.offset+6).writeU16(record.oi);
          step.p.add(token.offset+8).writeS16(index);
        }
        active=true;
        const globalBackups=[];
        let phase='bind';
        try{
          const globals=getGlobals();
          if(globals){
            if(globals.values.size>32)throw new Error('formula character global scope exceeds bound');
            for(const [index,value]of globals.values){
              if(!Number.isInteger(index)||index<0||index>=globals.count||![0,2].includes(value.readU32()))
                throw new Error('invalid private formula global');
              const target=globals.array.add(index*16);
              if(![0,2].includes(target.readU32()))throw new Error('formula refuses owned/string globals');
              globalBackups.push({target,bytes:target.readByteArray(16)});
            }
            for(let i=0;i<globalBackups.length;i++)globalBackups[i].target.writeByteArray([...globals.values.values()][i].readByteArray(16));
          }
          rh.add(0x58).writePointer(virtualOils);rh.add(0x11a).writeU8(0);
          for(const step of expressions)for(const token of step.tokens){
            const record=token.oi===0x801f?source:actors.get(token.oi);
            rh.add(0x530).writePointer(step.p.add(token.offset));
            if(!lookup(rh).equals(record.p))throw new Error('native formula object lookup did not match its binding');
            if(token.oi===0x801f)verifiedSourceTokens++;else verifiedActorTokens++;
          }
          if(!verifiedSourceTokens)throw new Error('formula never references the incoming attack');
          for(const step of programs){
            if(step.probe){
              phase='source-string-probe';
              rh.add(0x530).writePointer(step.probe.p.add(2));
              const stringResult=evaluate(rh);
              if(stringResult.readU32()!==1)throw new Error('native penetration probe did not return a string');
              phase='source-string-read';
              const text=stringResult.add(8).readPointer().readUtf16String();
              if(text===''){setNumber(actors.get(629).p,step.index,step.defaultIfEmpty);continue;}
              if(text.length>128)throw new Error('native penetration field exceeds the prototype bound');
            }
            phase='numeric-expression-'+step.index;
            rh.add(0x530).writePointer(step.p.add(2));
            const result=evaluate(rh),tag=result.readU32();
            const value=tag===0?result.add(8).readS32():tag===2?result.add(8).readDouble():NaN;
            if(!Number.isFinite(value))throw new Error('native formula returned non-numeric data');
            if(step.probe&&value<1)throw new Error('unsupported non-positive native penetration field');
            setNumber(actors.get(629).p,step.index,value);
          }
          return {damage:Math.max(0,Math.trunc(number(actors.get(629).p,23))),
            verifiedSourceTokens,verifiedActorTokens};
        }catch(error){
          throw new Error('native formula '+phase+' source '+source.oi+'/'+source.num+'/'+source.creation_id+': '+String(error));
        }finally{
          for(const backup of globalBackups)backup.target.writeByteArray(backup.bytes);
          rh.add(0x58).writePointer(originalOils);rh.add(0x11a).writeU8(oldActionMode);
          rh.add(0x530).writePointer(oldExpression);rh.add(0x52c).writeS32(oldDepth);active=false;
        }
      }
    };
  }};
})(globalThis);
