"""Locate the original multi-weapon constructor subtree from native indices.

The source and native graph are both required. No frame-9 group number or
synthetic weapon definition is used as an activation rule.
"""
from tools.ability_scopes import descendants,dispatch
from tools.fusion_chunks import references,global_write

PRIVATE_ACTORS={122,937,629,490}


def literal(param):
    tokens=param.get('expression',{}).get('tokens',[])
    return tokens[0].get('integer')if len(tokens)==1 else None


def compile_profile(frame,objects,graph,platform_oi):
    groups=frame['events']['groups']
    # Common flag-reset condition is -24, not the extension's own API.
    candidates=[i for i,g in enumerate(groups)if any(c['type']==2 and c['oi']==490 and c['opcode']==-24
        and len(c['parameters'])==1 and literal(c['parameters'][0])==7 for c in g['conditions'])]
    matches=[]
    for n in candidates:
        members=descendants(graph,n,len(groups))
        if len(members)>128:continue
        created={p['created_object']['oi']for i in members for a in groups[i]['actions']for p in a['parameters']if'created_object'in p}
        if 1631 in created and 1632 in created and 1663 in created:matches.append((n,members,created))
    if len(matches)!=1:raise ValueError('native multi-weapon constructor subtree is ambiguous')
    root,members,created=matches[0];reads=set();globals_=set();weapons=set();constructors=[]
    for n in members:
        group=groups[n]
        for label in ('conditions','actions'):
            for event in group[label]:
                oi,gl=references(event);reads|=oi;globals_|=gl
                if dispatch(event['type'],event['opcode'],label)=='extension':
                    raise ValueError('constructor subtree requires an unprofiled MFX dispatch')
                if event['type']==-1 and event['opcode']==-28 and len(event['parameters'])==2 and event['parameters'][0].get('index')==34:
                    value=literal(event['parameters'][1])
                    if value is None:raise ValueError('dynamic weapon-id comparison')
                    weapons.add(value)
                for p in event['parameters']:
                    for token in p.get('expression',{}).get('tokens',[]):
                        if token['type']==-1 and token['opcode']in(2,49):raise ValueError('constructor has unbounded dynamic globals')
                if label=='actions':
                    if global_write(event)is not None:raise ValueError('constructor mutates shared globals')
                    if event['type']==-1 and event['opcode']==43:continue
                    if event['type']==-5 and event['opcode']==0:
                        for p in event['parameters']:
                            if'created_object'in p:
                                item=p['created_object'];parent=p.get('position',{}).get('parent_oi')
                                if objects[item['oi']]['type']!=2:raise ValueError('constructor creates an extension or owned renderer')
                                constructors.append({'group':n,'oi':item['oi'],'hfii':item['hfii'],'parent':parent})
                        continue
                    if event['type']!=2 or event['opcode']not in(3,17,31,32,85,88):
                        raise ValueError('unprofiled constructor mutation')
                    if event['oi']not in PRIVATE_ACTORS|created:raise ValueError('constructor mutates an unbound actor')
    if globals_!={6,34}:raise ValueError('constructor global-read contract changed')
    unbound=reads-PRIVATE_ACTORS-created-{platform_oi}
    if unbound!={777,778,833,834}:raise ValueError('constructor anchor contract changed')
    return {'root':groups[root]['runtime_offset'],'source_root':root,
            'members':[groups[i]['runtime_offset']for i in members],
            'groups':[{'offset':g['runtime_offset'],'flags':g['flags']}for g in groups],
            'program_length':sum(g['size']for g in groups),'globals':sorted(globals_),
            'constructor_types':sorted(created),'weapon_ids':sorted(weapons),'constructors':constructors,
            'private_actors':sorted(PRIVATE_ACTORS),'readonly_actor':platform_oi,'optional_anchors':sorted(unbound),
            'stage':{'actor_oi':122,'field':0,'source_oi':490,'source_field':4},
            'flag_guard':{'oi':490,'bit':7,'reset':True}}
