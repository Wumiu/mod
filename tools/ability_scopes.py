"""Audit reusable native ability scopes without executing them.

Original subevents preserve OR entries and selection ownership. A source subtree
is not automatically a private player VM: extension, dynamic-global and unrelated
actor accesses must remain explicit blockers before replay is enabled.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.fusion_chunks import GameFile,references,global_write
from tools.native_profile import DAT_SHA256
from tools.runtime_map import digest


def dispatch(kind,opcode,section):
    if kind<32:return 'runtime_builtin'
    specific=opcode<=-81 if section=='conditions' else opcode>=80
    return 'extension'if specific else'common_object'


def descendants(graph,root,group_count):
    children={}
    for scope in graph['scopes']:
        children.setdefault(scope['parent_group'],set()).update(row['group']for row in scope['children'])
    seen=set();active=set()
    def visit(n):
        if type(n)is not int or not 0<=n<group_count:raise ValueError('event scope points outside the verified program')
        if n in active:raise ValueError('cyclic native child-event graph')
        if n in seen:return
        active.add(n)
        for child in children.get(n,[]):visit(child)
        active.remove(n);seen.add(n)
    visit(root);return sorted(seen)


def audit(frame,objects,graph,root,private_actors):
    groups=frame['events']['groups'];members=descendants(graph,root,len(groups))
    object_reads=set();global_reads=set();created={};writes=[];external=[];dynamic=[]
    for n in members:
        for label in ('conditions','actions'):
            for e in groups[n][label]:
                oi,glob=references(e);object_reads|=oi;global_reads|=glob
                if e['type']>=32:external.append({'group':n,'type':e['type'],'oi':e['oi'],'opcode':e['opcode'],'kind':label,
                    'dispatch':dispatch(e['type'],e['opcode'],label)})
                for p in e['parameters']:
                    if 'created_object'in p:
                        item=p['created_object'];created.setdefault(item['oi'],set()).add(item['hfii'])
                    for t in p.get('expression',{}).get('tokens',[]):
                        if t['type']==-1 and t['opcode']in (2,49):dynamic.append({'group':n,'opcode':t['opcode']})
                if label=='actions':
                    w=global_write(e)
                    if w is not None:writes.append({'group':n,'kind':'global',**w})
                    elif e['type']>=0:writes.append({'group':n,'kind':'object','oi':e['oi'],'opcode':e['opcode']})
    unresolved=sorted(object_reads-set(private_actors)-set(created))
    return {'frame_resource':frame['index'],'root_group':root,'member_groups':members,
            'native_constructors':[{'oi':oi,'name':objects[oi]['name'],'hfiis':sorted(hfiis)}for oi,hfiis in sorted(created.items())],
            'global_references':sorted(global_reads),'writes':writes,'extension_accesses':external,
            'module_dispatches':[e for e in external if e['dispatch']=='extension'],
            'dynamic_global_accesses':dynamic,'unresolved_actors':[{'oi':oi,'name':objects.get(oi,{}).get('name','qualifier')}for oi in unresolved],
            'replay_enabled':False,'blockers':['Private actor/selection ownership and common flags on the original movement object require verified bindings.',
                'Native ability constructor coverage is not complete weapon, combo, resource or projectile ownership integration.']}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--graph',type=Path,required=True)
    p.add_argument('--root',type=int,required=True);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    if args.output.exists():p.error('retained evidence already exists')
    evidence=json.loads(args.graph.read_text(encoding='utf-8'))
    if evidence.get('dat_sha256')!=DAT_SHA256:raise ValueError('wrong or unrecorded graph DAT')
    graph=evidence['graph']
    import hashlib
    with GameFile(ROOT/'Blood root.dat')as game:
        if hashlib.sha256(game.data).hexdigest()!=DAT_SHA256:raise ValueError('unsupported DAT')
        frame=next(game.frames([graph['frame_resource']]))
        if graph.get('event_digest')!=digest(frame['events']['groups']):raise ValueError('native scope graph belongs to another event program')
        result=audit(frame,game.objects,graph,args.root,{122,937,629,893,8,490,748})
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x',encoding='utf-8')as stream:json.dump(result,stream,ensure_ascii=True,indent=2)
    print(json.dumps({'output':str(args.output),'groups':len(result['member_groups']),
                      'constructors':len(result['native_constructors']),'unresolved':result['unresolved_actors']}))


if __name__=='__main__':main()
