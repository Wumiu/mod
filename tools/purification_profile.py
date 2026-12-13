"""Prove the original purification constructor and absorption reward actions."""
from tools.ability_scopes import descendants
from tools.character_profile import expression,literal
from tools.fusion_chunks import global_write,references
from tools.runtime_map import digest


def compile_profile(frame,graph):
    groups=frame['events']['groups']
    if graph['frame_resource']!=frame['index']or graph['event_digest']!=digest(groups):raise ValueError('purification graph belongs to a different event program')
    roots=[n for n,g in enumerate(groups)if any(p.get('created_object',{}).get('oi')==1408 for a in g['actions']for p in a['parameters'])]
    if len(roots)!=1:raise ValueError('original purification constructor is ambiguous')
    root=roots[0];members=descendants(graph,root,len(groups));g=groups[root]
    if len(members)!=2 or len(g['conditions'])!=2 or len(g['actions'])!=6:
        raise ValueError('purification event shape changed')
    charge,magic=g['conditions']
    if (charge['type'],charge['oi'],charge['opcode'],charge['parameters'][0].get('index'))!=(2,607,-42,16) or charge['parameters'][1]['expression']['comparison']!=4:
        raise ValueError('unverified purification charge')
    if (magic['type'],magic['opcode'],magic['parameters'][0].get('index'))!=(-1,-32,3)or magic['parameters'][1]['expression']['comparison']!=4:
        raise ValueError('unverified purification magic requirement')
    threshold=literal(charge['parameters'][1]);cost=literal(magic['parameters'][1])
    if type(threshold)is not int or not 1<=threshold<=600 or type(cost)is not int or not 1<=cost<=100000:
        raise ValueError('invalid source purification resource bound')
    create,animation,spend,reset,sound,children=g['actions']
    birth=create['parameters'][0]
    if (create['type'],create['opcode'],birth.get('position',{}).get('parent_oi'),birth.get('created_object',{}).get('oi'))!=(-5,0,937,1408):
        raise ValueError('unverified purification birth')
    if (animation['oi'],animation['opcode'],animation['parameters'][0].get('short'))!=(937,17,101)or (global_write(spend)or{}).get('index')!=3 or global_write(spend)['operation']!='subtract' or literal(spend['parameters'][1])!=cost:
        raise ValueError('unverified purification cost or animation')
    if (reset['oi'],reset['opcode'],reset['parameters'][0].get('index'))!=(607,31,16)or type(literal(reset['parameters'][1]))is not int:
        raise ValueError('unverified purification charge reset')
    if (sound['oi'],sound['opcode'],literal(sound['parameters'][0]))!=(42,35,21)or(children['type'],children['opcode'])!=(-1,43):
        raise ValueError('unverified purification effects')
    child=groups[members[1]]
    if [(e['type'],e['opcode'])for e in child['conditions']]!=[(-1,-43),(2,-25)]or child['conditions'][1]['oi']!=607 or literal(child['conditions'][1]['parameters'][0])!=0:
        raise ValueError('unverified purification child condition')
    if len(child['actions'])!=1 or (child['actions'][0]['oi'],child['actions'][0]['opcode'],child['actions'][0]['parameters'][0].get('short'))!=(937,17,63):
        raise ValueError('unverified purification child effect')
    routed=[]
    for n,event in enumerate(groups):
        # Native selection must begin with this family before another role
        # actor/global resolver can be redirected. Constructor-only references
        # and the world's absorption events are deliberately excluded.
        if event['conditions']and event['conditions'][0]['oi']==1408 and event['conditions'][0]['type']==2:
            other=set().union(*(references(e)[0]for k in ('conditions','actions')for e in event[k]))-{1408}
            if other:
                if not other<={607,629,678}:raise ValueError('purification later reads an unbound role actor')
                routed.append(event['runtime_offset'])
    grants=[]
    for n,event in enumerate(groups):
        if not any(c['oi']==32860 and c['opcode']==-4 for c in event['conditions']):continue
        for a in event['actions']:
            write=global_write(a)
            if not write or write['operation']!='add' or write['index']==61:continue
            amount=literal(a['parameters'][1]);index=write['index']
            if a['opcode']!=32 or type(index)is not int or not 350<=index<400 or type(amount)is not int or not 1<=amount<=1000:
                raise ValueError('unverified absorption grant')
            if not any(c['type']==2 and c['oi']<32768 and c['opcode']==-42 and c['parameters'][0].get('index')==7 and literal(c['parameters'][1])==0 for c in event['conditions']):
                raise ValueError('absorption grant is not gated by a defeated monster')
            grants.append({'offset':a['runtime_offset'],'index':index,'amount':amount,'source_group':n})
    if not grants or not routed:raise ValueError('missing purification ownership or absorption sources')
    regeneration={3:[],4:[]}
    for n,event in enumerate(groups):
        if len(event['conditions'])!=1 or len(event['actions'])!=1:continue
        c=event['conditions'][0];a=event['actions'][0];p=c['parameters']
        if(c['type'],c['oi'],c['opcode'])!=(2,678,-27)or len(p)!=2 or p[0].get('index')!=15:continue
        if expression(p[1])!=['value',678,16]or p[1]['expression']['comparison']not in regeneration:continue
        if(global_write(a)or{}).get('index')!=3 or global_write(a)['operation']!='set':continue
        regeneration[p[1]['expression']['comparison']].append((n,expression(a['parameters'][1])))
    if any(len(rows)!=2 or rows[0][1]!=rows[1][1]for rows in regeneration.values()):
        raise ValueError('ordinary magic regeneration source is ambiguous')
    return {'root':g['runtime_offset'],'source_root':root,'members':[groups[n]['runtime_offset']for n in members],
        'groups':[{'offset':x['runtime_offset'],'flags':x['flags']}for x in groups],
        'program_length':sum(x['size']for x in groups),'threshold':threshold,'cost':cost,'reset':literal(reset['parameters'][1]),
        'private_actors':[42,607,937],'created':birth['created_object'],'actor_groups':routed,'grants':grants,
        'magic_regeneration':{'full':regeneration[4][0][1],'below':regeneration[3][0][1],
            'source_groups':[n for rows in regeneration.values()for n,_ in rows]}}
