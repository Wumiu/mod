"""Compile the original, numeric-only character calculations to a bounded tree.

This is extracted from the pinned game's event program and native child graph.
It is not a guessed RPG stat formula or another invocation of world events.
Unknown conditions, writes, strings, extensions and arithmetic are refused.
"""
import math
import struct
from tools.fusion_chunks import global_write
from tools.runtime_map import digest

STATS = [('vitality','活力',63,986),('spirit','精力',64,987),('technique','战技',66,667),
         ('endurance','耐力',67,668),('blood','咲血',68,669),('root','根',65,666)]
ACTORS = {8,20,26,490,603,604,605,606,608,612,629,646,647,650,666,667,668,669,672,677,
          678,680,681,686,687,718,741,893,961,983,985,986,987,1597,1633,1787}


def expression(parameter, actors=None):
    allowed_actors=ACTORS if actors is None else actors
    tokens=parameter.get('expression',{}).get('tokens')
    if not tokens: raise ValueError('missing character expression')
    cursor=0
    def pair(t): return (t['type'],t['opcode'])
    def expect(value):
        nonlocal cursor
        if cursor>=len(tokens) or pair(tokens[cursor])!=value: raise ValueError('invalid character expression delimiter')
        cursor+=1
    def term():
        nonlocal cursor
        if cursor>=len(tokens): raise ValueError('truncated character expression')
        t=tokens[cursor];cursor+=1;k=pair(t)
        if k==(-1,0): return ['number',t['integer']]
        if k==(-1,23):
            raw=bytes.fromhex(t['raw_hex'])
            if len(raw)!=12: raise ValueError('unknown character float layout')
            n=struct.unpack_from('<d',raw)[0]
            if math.isnan(n): raise ValueError('NaN character literal')
            if math.isinf(n):return ['infinity',1 if n>0 else -1]
            return ['number',n]
        if k==(-1,3): return ['string',t['string']]
        if k==(-1,24): return ['global',t['global_index']]
        if k in ((2,16),(7,16)):
            if t['oi'] not in allowed_actors: raise ValueError('character expression reads an unclassified actor')
            return ['value',t['oi'],t['alterable_index']]
        if k==(-1,-1):
            value=parse();expect((-1,-2));return value
        if k in ((-1,2),(-1,46),(-1,28),(-1,30),(-1,31),(-1,40),(-1,41)):
            first=parse();args=[first]
            while cursor<len(tokens) and pair(tokens[cursor])==(-1,-3):
                cursor+=1;args.append(parse())
            expect((-1,-2))
            op={2:'global_number',46:'loop_index',28:'trunc',30:'ceil',31:'floor',40:'min',41:'max'}[k[1]]
            if len(args)!=(2 if op in ('min','max') else 1): raise ValueError('wrong character expression arity')
            return [op,*args]
        raise ValueError('unsupported character expression '+str(k))
    precedence={(0,2):(1,'add'),(0,4):(1,'sub'),(0,6):(2,'mul')}
    def parse(minimum=0):
        nonlocal cursor
        left=term()
        while cursor<len(tokens) and pair(tokens[cursor]) in precedence:
            rank,op=precedence[pair(tokens[cursor])]
            if rank<minimum: break
            cursor+=1;left=[op,left,parse(rank+1)]
        return left
    result=parse()
    if cursor!=len(tokens): raise ValueError('unparsed character expression tokens')
    return result


def literal(parameter):
    tokens=parameter.get('expression',{}).get('tokens',[])
    if len(tokens)!=1:return None
    if 'integer'in tokens[0]:return tokens[0]['integer']
    return tokens[0].get('string')


def matches_expression(parameter, expected):
    try:return expression(parameter)==expected
    except ValueError:return False


def compile_profile(frame,graph):
    groups=frame['events']['groups']
    if graph['frame_resource']!=frame['index'] or graph['event_digest']!=digest(groups):
        raise ValueError('character child graph belongs to a different event program')
    levels=[]
    for n,g in enumerate(groups):
        writes=[a for a in g['actions'] if (global_write(a) or {}).get('index')==62
                and global_write(a)['operation']=='set']
        if len(writes)==1 and any(a['type']==-1 and a['opcode']==14 for a in g['actions']):
            levels.append((n,writes[0]))
    if len(levels)!=1: raise ValueError('original level derivation is ambiguous')
    level_group,level_action=levels[0]
    # The stat-definition object has a different native OI in each resource.
    # Identify it from the original level-derivation event's seven numeric
    # definition writes, never a translated object name or a copied map-9 OI.
    definitions=[a for a in groups[level_group]['actions']if a['type']==2 and a['opcode']==31]
    definition_ois={a['oi']for a in definitions}
    if len(definitions)!=7 or len(definition_ois)!=1 or {a['parameters'][0].get('index')for a in definitions}!={0,12,13,14,15,16,17}:
        raise ValueError('original character definition actor is ambiguous')
    definition_oi=next(iter(definition_ois));actors=ACTORS|{definition_oi}
    triggers=[literal(c['parameters'][0]) for c in groups[level_group]['conditions']
              if c['type']==-1 and c['opcode']==-16]
    if len(triggers)!=1 or not isinstance(triggers[0],str): raise ValueError('missing original status-load trigger')
    entry=triggers[0]
    children={s['action_offset']:list(dict.fromkeys(c['group'] for c in s['children'])) for s in graph['scopes']}
    loop_roots={}
    for n,g in enumerate(groups):
        for c in g['conditions']:
            if c['type']==-1 and c['opcode']==-16 and len(c['parameters'])==1:
                name=literal(c['parameters'][0])
                if isinstance(name,str):loop_roots.setdefault(name,[]).append(n)
    compiled={};loops={};reads=set();writes={};global_writes=set();global_reads=set();special=set();nodes=0
    def track(tree):
        if tree[0]=='value': reads.add(tree[1])
        if tree[0]=='global': global_reads.add(tree[1])
        for part in tree[1:]:
            if isinstance(part,list):track(part)
    def expr(p):
        tree=expression(p,actors);track(tree);return tree
    def comparison(left,p):
        code=p.get('expression',{}).get('comparison')
        if code not in range(6): raise ValueError('unclassified character comparison')
        track(left);return ['compare',code,left,expr(p)]
    def condition(c):
        kind,op,oi=c['type'],c['opcode'],c['oi'];ps=c['parameters']
        if kind==-1 and op in (-1,-43):return ['true']
        if kind==-1 and op==-25:return ['or']
        if kind==-3 and op==-1:return ['start_frame']
        if kind==-1 and op==-16:return ['loop',literal(ps[0])]
        if kind==-1 and op in (-8,-28):
            left=['global',ps[0]['index']] if 'index'in ps[0] else ['global_number',expr(ps[0])]
            return comparison(left,ps[1])
        if kind in (2,7) and oi in actors:
            reads.add(oi)
            if op in (-27,-42):return comparison(['value',oi,ps[0]['index']],ps[1])
            if op in (-24,-25):return ['flag',oi,expr(ps[0]),op==-25]
        raise ValueError('unsupported character condition '+str((kind,oi,op)))
    def loop(name):
        if name in loops:return
        if name not in loop_roots:raise ValueError('missing original character loop')
        loops[name]=list(dict.fromkeys(loop_roots[name]))
        for n in loops[name]:group(n)
    def group(n):
        nonlocal nodes
        if n in compiled:return
        if len(compiled)>=512: raise ValueError('character program exceeds finite scope')
        g=groups[n]
        if g['flags']&0x401e:raise ValueError('character program has disabled/iteration state requiring native admission')
        row={'conditions':[['not',condition(c)]if c['flags2']&1 else condition(c)for c in g['conditions']],'actions':[]}
        compiled[n]=row
        for a in g['actions']:
            kind,oi,op=a['type'],a['oi'],a['opcode'];ps=a['parameters']
            w=global_write(a)
            if w:
                target=['global',w['index']] if w['index']is not None else ['global_number',expr(ps[0])]
                if w['index']is not None:global_writes.add(w['index'])
                row['actions'].append(['global_write',w['operation'],target,expr(ps[1])]);continue
            if kind==-1 and op==43:
                ns=children.get(a['runtime_offset'])
                if ns is None: raise ValueError('unresolved native character children')
                row['actions'].append(['children',ns])
                for child in ns:group(child)
                continue
            if kind==-1 and op==14:
                name=literal(ps[0]);count=expr(ps[1])
                if not isinstance(name,str):raise ValueError('dynamic character loop start')
                row['actions'].append(['loop',name,count]);loop(name);continue
            if kind in (2,7) and oi in actors:
                reads.add(oi)
                if op in (31,32,33):
                    index=ps[0]['index'];writes.setdefault(oi,set()).add(index)
                    try:rhs=expr(ps[1])
                    except ValueError as error:raise ValueError(f'character group {n} actor {oi} field {index}: {error}')from error
                    if rhs[0]=='infinity':special.add((oi,index))
                    row['actions'].append(['value_write',{31:'set',32:'add',33:'subtract'}[op],oi,index,rhs]);continue
                if op in (35,36):row['actions'].append(['flag_write',oi,expr(ps[0]),op==35]);continue
                if kind==7 and op==84 and oi==718:
                    row['actions'].append(['maximum_hp',expr(ps[0])]);continue
                if op==49 and oi==definition_oi and literal(ps[1])=='':continue  # unused description, never a numeric input
            raise ValueError('unsupported character action '+str((kind,oi,op)))
        nodes+=1
    loop(entry)
    # The read-stat loop leaves percentage accumulators (e.g. 200). The
    # ordinary frame's final arithmetic converts them to actual multipliers
    # (200 * .01 + 1 = 3). Committing the accumulators as live stats is wrong.
    finalizers=[n for n,g in enumerate(groups)if any(a['type']==2 and a['oi']==629 and a['opcode']==31 and
        a['parameters'][0].get('index')==36 and matches_expression(a['parameters'][1],
        ['add',['mul',['add',['value',629,36],['value',681,30]],['number',0.01]],['number',1]])for a in g['actions'])]
    if len(finalizers)!=1:raise ValueError('original percentage-to-multiplier finalization is ambiguous')
    group(finalizers[0])
    costs=[a for g in groups for a in g['actions'] if a['type']==7 and a['oi']==985 and a['opcode']==80
           and any(t.get('global_index')==62 for t in a['parameters'][0].get('expression',{}).get('tokens',[]))]
    if len(costs)!=1:raise ValueError('original level cost is ambiguous')
    stations=[]
    for g in groups:
        if not any(a['oi']==893 and a['opcode']==31 and len(a['parameters'])==2 and
                   a['parameters'][0].get('index')==14 and literal(a['parameters'][1])==60 for a in g['actions']):continue
        for c in g['conditions']:
            if c['type']==2 and c['opcode']==-41 and c['oi']>=0x8000 and literal(c['parameters'][0])=='セーブカウント':
                if any(other['oi']==c['oi'] and other['opcode']==-4 and
                       any(p.get('object_reference',{}).get('oi')==122 for p in other['parameters'])for other in g['conditions']):
                    stations.append(c['oi']&0x7fff)
    if len(set(stations))!=1:raise ValueError('original statue collision category is ambiguous')
    stats=[]
    for key,label,index,counter in STATS:
        expected=['add',['global',index],['value',counter,2]]
        limits=[c for g in groups for c in g['conditions'] if c['type']==-1 and c['opcode']==-3 and len(c['parameters'])==2
                and c['parameters'][1].get('expression',{}).get('comparison')==3
                and literal(c['parameters'][1])==99 and matches_expression(c['parameters'][0],expected)]
        if not limits:raise ValueError('original attribute cap is missing for '+key)
        stats.append({'id':key,'label':label,'global':index,'counter':counter,'maximum':99})
    return {'schema':1,'frame_resource':frame['index'],'event_digest':digest(groups),'entry':entry,
            'groups':{str(n):v for n,v in compiled.items()},'loops':loops,'level':expr(level_action['parameters'][1]),
            'finalizers':finalizers,
            'cost':expr(costs[0]['parameters'][0]),'stats':stats,'actors':sorted(reads|{983}),
            'actor_writes':{str(k):sorted(v)for k,v in writes.items()},'global_writes':sorted(global_writes),
            'global_reads':sorted(global_reads),'source_groups':sorted(compiled),
            'special_values':[list(v)for v in sorted(special)],
            'statue_qualifier':stations[0],
            'pending_counters':[666,667,668,669,686,687,983,986,987]}
