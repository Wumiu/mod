"""Source-audited data-query loops required by native encounter constructors."""
from tools.ability_scopes import descendants
from tools.fusion_chunks import references,global_write


def loop_name(event):
    tokens=event['parameters'][0].get('expression',{}).get('tokens',[])
    if len(tokens)!=1 or tokens[0].get('type')!=-1 or tokens[0].get('opcode')!=3:
        raise ValueError('encounter data loop name is not a static literal')
    return tokens[0]['string']


def compile_dependencies(frame,graph,profiles):
    if graph.get('frame_resource')!=frame['index']:
        raise ValueError('encounter dependency graph belongs to another resource')
    groups=frame['events']['groups'];roots={}
    for n,g in enumerate(groups):
        for condition in g['conditions']:
            if condition['type']==-1 and condition['opcode']==-16:
                try:name=loop_name(condition)
                except ValueError:continue  # Unrelated dynamic loop stays masked.
                roots.setdefault(name,[]).append(n)
    result=[]
    for profile in profiles:
        for application in profile['native_plan']['applications']:
            pending=[loop_name(a)for spec in application['groups']
                     for a in groups[spec['source_group']]['actions']if(a['type'],a['opcode'])==(-1,14)]
            if not pending:continue
            if pending!=['項目取得']:raise ValueError('encounter calls an unaudited native loop')
            names=set();members=set();actors=set();blocked=[]
            while pending:
                name=pending.pop(0)
                if name in names:continue
                names.add(name)
                if name=='デバッグ増幅光':
                    # Optional original debug flash: keep the world-effect
                    # event masked, but register the name for native storage.
                    blocked.append(name);continue
                if name not in ('項目取得','フィルター3')or len(roots.get(name,[]))!=1:
                    raise ValueError('encounter data dependency is not uniquely audited: '+name)
                for n in descendants(graph,roots[name][0],len(groups)):
                    members.add(n)
                    for event in groups[n]['conditions']+groups[n]['actions']:
                        ois,_=references(event);actors.update(oi for oi in ois if 0<oi<32768)
                    for action in groups[n]['actions']:
                        key=(action['type'],action['opcode'])
                        if global_write(action)is not None or any(p.get('created_object')for p in action['parameters']):
                            raise ValueError('encounter data lookup has a world mutation')
                        if key==(-1,14):pending.append(loop_name(action))
                        elif key in ((-1,6),(-1,7),(-1,15),(-1,43)):pass
                        elif key not in ((2,31),(2,49),(56,31),(56,32)):
                            raise ValueError('encounter data lookup action is not audited')
            definitions={a['oi']for n in members for a in groups[n]['actions']if a['type']==2}
            if len(definitions)!=1 or actors!={158,*definitions}:
                raise ValueError('encounter data lookup actor closure differs')
            result.append({'source_group':application['source_group'],'loop_names':sorted(names),
                'blocked_loops':sorted(blocked),'actor_ois':sorted(actors),
                'groups':[{'source_group':n,'offset':groups[n]['runtime_offset'],'flags':groups[n]['flags']}for n in sorted(members)]})
    return result
