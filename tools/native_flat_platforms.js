/* Snapshot native thin floor markers once per host step. No visibility filter.
 * Unknown/rotated shapes continue through the existing scoped native query.
 */
(function(root){
  'use strict';
  root.NativeFlatPlatforms={create({rh,scope,maxLayer}){
    let platforms=[],captures=0,body=null,checks=0,hits=0;
    const oils=rh.add(0x58).readPointer();
    return {capture(player){
      const table=rh.add(0x1278).readPointer(),capacity=rh.add(0x40).readU32(),seen=new Set(),next=[];
      body={hotspot_x:player.add(0x58).readS32(),hotspot_y:player.add(0x5c).readS32(),
        width:player.add(0x60).readS32(),height:player.add(0x64).readS32()};
      for(const type of scope.rows){
        const oil=oils.add(type.index*0x92);if(oil.readU16()!==type.oi)throw new Error('platform type bank changed');
        let slot=oil.add(6).readS16(),visited=0;
        while(slot>=0){
          if(slot>=capacity||++visited>capacity||seen.has(slot))throw new Error('invalid platform same-type chain');seen.add(slot);
          const p=table.add(slot*8).readPointer();
          if(p.isNull()||p.readS16()!==slot||p.add(0x12).readU16()!==type.oi||!p.add(8).readPointer().equals(rh))
            throw new Error('platform identity changed');
          slot=p.add(0x16).readS16();
          if((p.add(0x7c).readU16()&1)||p.add(0x84).readU32()!==maxLayer)continue;
          if(p.add(0x18).readS16()!==2||p.add(4).readU32()<0x130)continue;
          const model={x:p.add(0x4c).readS32(),y:p.add(0x54).readS32(),
            hotspot_x:p.add(0x58).readS32(),hotspot_y:p.add(0x5c).readS32(),
            width:p.add(0x60).readS32(),height:p.add(0x64).readS32(),
            angle:p.add(0xe8).readFloat(),scale_x:p.add(0xe0).readFloat(),scale_y:p.add(0xe4).readFloat()};
          if(PlatformCore.flat(model))next.push(model);
        }
      }
      platforms=next;captures++;
    },blocked(x,y,motion){checks++;const hit=PlatformCore.crosses(body,x,y,motion,platforms);if(hit)hits++;return hit;},
    summary(){return {captures,checks,hits,flat_platforms:platforms.length};}};
  }};
})(globalThis);
