"""Source-backed, single-weapon host-constructor experiment; no live writes."""
from tools.ability_scopes import descendants
from tools.event_scopes import read_scopes
from tools.weapon_event_profile import compile_profile as constructor_profile
from tools.fusion_chunks import references,global_write

ROLE_ACTORS={8,17,18,122,490,629,678,727,748,893,937,1307}

def compile_profile(process,cfg,frame,objects,pool):
    groups=frame['events']['groups'];graph=read_scopes(process,cfg['runheader'],frame,cfg['program'])
    constructor=constructor_profile(frame,objects,graph,703)
    parents={}
    for scope in graph['scopes']:
        for child in scope['children']:parents.setdefault(child['group'],set()).add(scope['parent_group'])
    def roots(n):
        result=set();todo=[n];seen=set()
        while todo:
            x=todo.pop()
            if x in seen:continue
            seen.add(x)
            if x in parents:todo.extend(parents[x])
            else:result.add(x)
        return result
    formula=[n for n,g in enumerate(groups)if any(a['type']==2 and a['oi']==629 and a['opcode']==31 and a['parameters'][0].get('index')==7 for a in g['actions'])]
    if len(formula)!=4:raise ValueError('outgoing native formula boundary changed')
    damage_roots=set().union(*(roots(n)for n in formula));damage_members=set().union(*(set(descendants(graph,n,len(groups)))for n in damage_roots))
    actor_members={n for n,g in enumerate(groups)if any(1631 in references(e)[0]for key in ('conditions','actions')for e in g[key])}
    if actor_members&damage_members:raise ValueError('ambiguous attack ownership group')
    fields={oi:set()for oi in ROLE_ACTORS};global_reads={6,34};used={122,937,490,629}
    for n in actor_members|damage_members|{i for i,g in enumerate(groups)if g['runtime_offset']in constructor['members']}:
        for key in ('conditions','actions'):
            for e in groups[n][key]:
                refs,gl=references(e);used|=refs&ROLE_ACTORS;global_reads|=gl
                if e['oi']in fields and e['opcode']in(31,32,33,-27,-42)and e['parameters']and'index'in e['parameters'][0]:fields[e['oi']].add(e['parameters'][0]['index'])
                for par in e['parameters']:
                    for token in par.get('expression',{}).get('tokens',[]):
                        if token.get('oi')in fields and'alterable_index'in token:fields[token['oi']].add(token['alterable_index'])
    if len(global_reads)>32:raise ValueError('single-weapon global scope exceeds audited gate')
    records={}
    for oi in sorted(used):
        rows=[r for r in pool['objects']if r['oi']==oi]
        if len(rows)!=1:raise ValueError('ambiguous original attack role '+str(oi))
        records[str(oi)]=rows[0]
    platform=[r for r in pool['objects']if r['oi']==703]
    if len(platform)!=1:raise ValueError('ambiguous movement common-flag owner')
    global_writes=[]
    for n in damage_members|actor_members:
        for a in groups[n]['actions']:
            w=global_write(a)
            if not w:continue
            if a['opcode']not in(5,32):raise ValueError('unprofiled outgoing role global write')
            if w['index']is not None:tree=['number',w['index']]
            else:
                tokens=a['parameters'][0].get('expression',{}).get('tokens',[])
                if len(tokens)!=3 or(tokens[1]['type'],tokens[1]['opcode'])!=(0,2):raise ValueError('outgoing role global index shape changed')
                terms=[]
                for t in (tokens[0],tokens[2]):
                    if(t['type'],t['opcode'])==(-1,0):terms.append(['number',t['integer']])
                    elif(t['type'],t['opcode'],t.get('oi'),t.get('alterable_index'))==(2,16,0x8006,7):terms.append(['value',0x8006,7])
                    else:raise ValueError('outgoing role global target is not source-bound')
                tree=['sub',['add',*terms],['number',1]]
            global_writes.append({'offset':a['runtime_offset'],'entry':0x425f0 if a['opcode']==5 else 0x424e0,'index':tree})
    birth_actions=[a['runtime_offset']for g in groups for a in g['actions']if a['type']==-5 and any(p.get('created_object',{}).get('oi')==1631 for p in a['parameters'])]
    replay_roots=[]
    for n,g in enumerate(groups):
        if not any(a['runtime_offset']in birth_actions for a in g['actions']):continue
        ancestry=set();todo=list(parents.get(n,[]))
        while todo:
            x=todo.pop()
            if x in ancestry:continue
            ancestry.add(x);todo.extend(parents.get(x,[]))
        is349=any(any(c['type']==-1 and c['opcode']==-28 and c['parameters'][0].get('index')==34 and[t.get('integer')for t in c['parameters'][1].get('expression',{}).get('tokens',[])]==[349]for c in groups[x]['conditions'])for x in ancestry)
        if is349:
            if len(g['conditions'])!=1 or g['conditions'][0]['oi']!=703 or g['conditions'][0]['opcode']not in(-24,-25):raise ValueError('349 birth leaf condition changed')
            replay_roots.append(g['runtime_offset'])
    if len(replay_roots)!=2:raise ValueError('349 birth leaf count changed')
    child_groups=[g['runtime_offset']for g in groups if any(a['type']==-5 and any(p.get('created_object',{}).get('oi')==1629 for p in a['parameters'])for a in g['actions'])]
    return {'weapon':349,'constructor':constructor,'actors':records,'fields':{str(oi):sorted(fields[oi])for oi in used},
        'globals':sorted(global_reads),'platform':platform[0],'actor_groups':[groups[n]['runtime_offset']for n in sorted(actor_members)],
        'damage_groups':[groups[n]['runtime_offset']for n in sorted(damage_members)],'damage_roots':sorted(damage_roots),
        'birth_actions':birth_actions,'child_groups':child_groups,'global_writes':global_writes,'replay_roots':sorted(replay_roots)}
