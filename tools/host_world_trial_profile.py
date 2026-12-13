"""Audit selective client suppression for the fixed-enemy world slice.

Produces candidates and uncovered writes; it does not enable a runtime patch or
claim that a condition containing an enemy automatically makes a subtree safe.
"""
from tools.ability_scopes import descendants
from tools.fusion_chunks import global_write

WORLD_TYPES={781,782,899,900}


def compile_profile(frame,graph):
    groups=frame['events']['groups'];parents={}
    for scope in graph['scopes']:
        for child in scope['children']:parents.setdefault(child['group'],set()).add(scope['parent_group'])
    candidates={};coverage={}
    for n,g in enumerate(groups):
        reasons=[]
        if any(c['oi']in WORLD_TYPES for c in g['conditions']):reasons.append('explicit_fixed_enemy_or_projectile_condition')
        if any(p.get('created_object',{}).get('oi')in WORLD_TYPES for a in g['actions']for p in a['parameters']):reasons.append('fixed_world_object_birth')
        writes=[a for a in g['actions']if a['oi']in WORLD_TYPES]
        if writes and all(a['oi']in WORLD_TYPES or(a['type']==-1 and a['opcode']in(0,43))for a in g['actions']):reasons.append('only_fixed_world_writes')
        if reasons:candidates[n]=reasons;coverage[n]=set(descendants(graph,n,len(groups)))
    covered=set().union(*coverage.values())if coverage else set()
    # Collapse nested candidates, but retain their reasons in the audit output.
    roots=[]
    for n in candidates:
        todo=list(parents.get(n,[]));seen=set();nested=False
        while todo:
            p=todo.pop()
            if p in seen:continue
            seen.add(p)
            if p in candidates:nested=True;break
            todo.extend(parents.get(p,[]))
        if not nested:roots.append(n)
    mixed=[]
    player_actors={8,17,18,122,490,607,629,678,679,727,748,893,937,1307}
    for n in roots:
        role_writes=[]
        for i in coverage[n]:
            for action in groups[i]['actions']:
                w=global_write(action)
                if action['type']==-7 or action['oi']in player_actors or(w and w.get('index')not in(351,None)):
                    role_writes.append({'group':i,'oi':action['oi'],'opcode':action['opcode'],'global_write':w})
        if role_writes:mixed.append({'group':n,'role_writes':role_writes})
    unhandled=[]
    for n,g in enumerate(groups):
        if n in covered:continue
        writes=[{'type':a['type'],'oi':a['oi'],'opcode':a['opcode'],'offset':a['runtime_offset']}for a in g['actions']if a['oi']in WORLD_TYPES]
        if writes:unhandled.append({'group':n,'offset':g['runtime_offset'],'writes':writes,'conditions':g['conditions']})
    templates={}
    for oi in WORLD_TYPES:
        rows=[i for i in frame['instances']if i['oi']==oi]
        if not rows:raise ValueError('world trial native template missing '+str(oi))
        templates[str(oi)]=[{'oi':oi,'hfii':r['handle'],'layer':r['layer']}for r in rows]
    return {'schema':'bloodroot.fixed_world_suppression_audit.v1','resource':frame['index'],
        'candidate_roots':[{'group':n,'offset':groups[n]['runtime_offset'],'flags':groups[n]['flags'],'reasons':candidates[n],'descendants':sorted(coverage[n])}for n in roots],
        'covered_groups':sorted(covered),'uncovered_writes':unhandled,'mixed_player_world_candidates':mixed,'templates':templates,
        'runtime_enabled':False,'requires_review':'Read/write dependency review and runtime observation required before suppressing these candidates.'}
