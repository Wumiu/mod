(function(root){
  'use strict';
  const IDS=['vitality','spirit','technique','endurance','blood','root'];
  function validate(c,vitals){
    if(!c||!Number.isSafeInteger(c.revision)||c.revision<0||!Number.isInteger(c.level)||c.level<1||c.level>589||
        !Number.isFinite(c.blood)||c.blood<0||c.blood>2147483647||!Number.isFinite(c.mp)||c.mp<0||
        !Number.isInteger(c.max_mp)||c.max_mp<1||c.mp>c.max_mp||!Number.isInteger(c.maximum_hp)||c.maximum_hp<1||
        c.maximum_hp>10000000||c.maximum_hp!==vitals.max_hp||!Number.isInteger(c.next_cost)||c.next_cost<1||
        !Number.isInteger(c.weapon)||c.weapon<0||c.weapon>65535||!Array.isArray(c.attributes)||c.attributes.length!==6)
      throw new Error('invalid authoritative character summary');
    let level=-5;
    const attributes=c.attributes.map((s,i)=>{
      if(!s||s.id!==IDS[i]||typeof s.label!=='string'||s.label.length>12||s.label.includes('\0')||
          !Number.isInteger(s.value)||s.value<1||s.value>99||s.maximum!==99)throw new Error('invalid authoritative character attribute');
      level+=s.value;return {id:s.id,label:s.label,value:s.value,maximum:99};
    });
    if(level!==c.level)throw new Error('authoritative level/attributes disagree');
    let last_result=null;
    if(c.last_result){
      const r=c.last_result;
      if(typeof r.id!=='string'||r.id.length>96||typeof r.ok!=='boolean'||
          ![null,'requires_statue','attribute_limit','insufficient_blood'].includes(r.reason))throw new Error('invalid character command receipt');
      last_result={id:r.id,ok:r.ok,reason:r.reason};
    }
    return {revision:c.revision,level:c.level,blood:c.blood,mp:c.mp,max_mp:c.max_mp,maximum_hp:c.maximum_hp,
      next_cost:c.next_cost,weapon:c.weapon,attributes,last_result};
  }
  function text(c,vitals,selected){
    if(!c)return '二号角色数据尚未就绪\nO 关闭';
    const lines=[`二号 · 等级 ${c.level}`,`HP ${vitals.hp}/${c.maximum_hp}    MP ${c.mp}/${c.max_mp}`,
      `树血 ${Math.floor(c.blood)}    下次升级 ${c.next_cost}`,'↑/↓ 选择   Enter 升级   O 关闭',''];
    c.attributes.forEach((s,i)=>lines.push((i===selected?'› ':'  ')+s.label+'  '+s.value+' / '+s.maximum));
    const reason=c.last_result&&c.last_result.reason;
    if(reason)lines.push({requires_statue:'需在雕像旁站定升级',attribute_limit:'这项属性已达上限',insufficient_blood:'树血不足'}[reason]);
    else lines.push('击杀收益共享，各自升级消费');
    return lines.join('\n');
  }
  const api={validate,text,IDS};root.CharacterViewCore=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
