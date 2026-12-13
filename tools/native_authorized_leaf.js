/* The host already ran the original guards. Only the private constructor shadow
 * is authorized here; the client's real program and all action bytes stay intact. */
(function(root){'use strict';
root.NativeAuthorizedLeaf={prepare({shadow,program,alwaysOffset,spec,programLength}){
 const always=program.add(alwaysOffset);
 if(always.readU16()!==16||always.add(2).readS16()!==-1||always.add(4).readS16()!==-1||always.add(12).readU8()!==0)
  throw new Error('original Always condition header differs');
 const header=always.readByteArray(16);
 if(!Number.isInteger(spec.size)||spec.size<16||spec.offset+spec.size>programLength||!Number.isInteger(spec.action_offset))
  throw new Error('authorized constructor group exceeds source boundary');
 let expected=spec.offset+16;
 // Validate the entire range before the first private write.
 for(const c of spec.conditions){
  if(!Number.isInteger(c.offset)||c.offset!==expected||c.size<16||c.offset+c.size>spec.action_offset||spec.action_offset>spec.offset+spec.size)
   throw new Error('authorized constructor condition exceeds source boundary');
  if(shadow.add(c.offset).readU16()!==c.size)throw new Error('constructor condition size differs');expected+=c.size;
 }
 if(expected!==spec.action_offset)throw new Error('authorized constructor actions do not follow conditions');
 for(const c of spec.conditions){const target=shadow.add(c.offset);
  target.writeByteArray(header);target.writeU16(c.size);
 }
}};
})(globalThis);
