"""Compile native enemy birth relationships from the existing Qoder census.

The census supplies family/HP ownership; the pinned DAT supplies each actual
constructor. Labels, nearby sprites and editor templates never mint ownership.
"""
import hashlib
import json
from pathlib import Path

from tools.native_profile import DAT_SHA256
from tools.spawn_catalog import catalog_frame

REPORT = Path(__file__).resolve().parent / 'data/enemy_families.json'
PLAYER_CONTEXT = {8, 17, 18, 122, 490, 629, 727, 748, 893, 937, 1307}


def compile_profile(frame, report_path=REPORT):
    raw=Path(report_path).read_bytes();report=json.loads(raw.decode('utf-8-sig'))
    if report.get('dat_sha256')!=DAT_SHA256 or report.get('family_count')!=47:
        raise ValueError('enemy census does not match this build')
    families={};owners={}
    for row in report['families']:
        identity=row['family_id']
        if identity in families:raise ValueError('duplicate enemy census family')
        members=sorted({m['oi'] for m in row['members']} - PLAYER_CONTEXT)
        hp=sorted(row['q3_hp_holders'])
        if not set(hp)<=set(members):raise ValueError('census HP carrier is not a family member')
        families[identity]={'family_id':identity,'members':members,'hp_ois':hp}
        for oi in members:owners.setdefault(oi,set()).add(identity)
    catalog=catalog_frame(frame,DAT_SHA256)
    groups=frame['events']['groups'];placements=[];births=[];seen=set()
    children={}
    for group in groups:
        for action in group['actions']:
            for parameter in action['parameters']:
                made=parameter.get('created_object');parent=parameter.get('position',{}).get('parent_oi')
                if made and parent is not None and parent not in PLAYER_CONTEXT:
                    children.setdefault(parent,set()).add(made['oi'])
    hp_owners={oi:identity for identity,row in families.items() for oi in row['hp_ois']}
    extensions=[]
    def family_for(oi):
        candidates=owners.get(oi,set())
        if len(candidates)==1:return next(iter(candidates))
        # Some main controllers (e.g. 2201) are absent from the older family
        # attachment list. Resolve only an actual constructor path to a unique
        # nearest HP carrier, never a Japanese name or placement proximity.
        pending={oi};visited=set()
        for _ in range(8):
            next_level=set().union(*(children.get(parent,set()) for parent in pending))-visited-PLAYER_CONTEXT
            found={hp_owners[n] for n in next_level if n in hp_owners}
            if found:
                if len(found)!=1:break
                identity=next(iter(found));owners.setdefault(oi,set()).add(identity)
                if oi not in families[identity]['members']:families[identity]['members'].append(oi)
                extensions.append({'oi':oi,'family_id':identity,'proof':'unique_nearest_created_HP_carrier'})
                return identity
            visited.update(pending);pending=next_level
            if not pending:break
        raise ValueError('spawn root has ambiguous census/source ownership: '+str(oi))
    by_marker={}
    for marker in catalog['marker_placements']:
        if marker['x']<0 or marker['y']<0:continue
        row={'id':marker['placement_key'],'oi':marker['oi'],'hfii':marker['handle']}
        by_marker.setdefault(marker['oi'],[]).append(row);placements.append(row)
    roots=[]
    for site in catalog['spawn_sites']:
        created=site['created_oi'];parent=site['position']['parent_oi'];identity=family_for(created)
        root={'group':site['group'],'group_offset':site['runtime_offset'],'action_offset':site['action_runtime_offset'],
              'oi':created,'hfii':site['template_hfii'],'parent_oi':parent,'family_id':identity}
        roots.append(root)
    for number,group in enumerate(groups):
        for action in group['actions']:
            for parameter in action['parameters']:
                created=parameter.get('created_object');parent=parameter.get('position',{}).get('parent_oi')
                if not created or parent in PLAYER_CONTEXT or parent not in owners:continue
                common=owners[parent]&owners.get(created['oi'],set())
                if not common:continue
                identity=(number,action['runtime_offset'],parent,created['oi'],created['hfii'])
                if identity in seen:continue
                seen.add(identity)
                births.append({'group':number,'group_offset':group['runtime_offset'],'action_offset':action['runtime_offset'],
                    'parent_oi':parent,**created,'families':sorted(common)})
    return {'schema':'bloodroot.enemy_provenance.v1','resource':frame['index'],'dat_sha256':DAT_SHA256,
            'census_sha256':hashlib.sha256(raw).hexdigest(),'families':list(families.values()),
            'placements':placements,'roots':roots,'births':births,'source_extensions':extensions}


def hp_placements(markers, profile):
    """Resolve each spawn controller to its census-backed HP components.

    Separate main/graphics objects must never be treated as AV7 HP carriers.
    The runtime requires a real birth-parent binding for those components.
    """
    families={f['family_id']:f for f in profile['families']};result=[]
    for marker in markers:
        roots=[r for r in profile['roots']if r['parent_oi']==marker['oi'] and r['oi']==marker['enemy_oi']]
        identities={r['family_id']for r in roots}
        if len(identities)!=1:raise ValueError('source marker has ambiguous HP family')
        family=families[next(iter(identities))]
        # A census family may include several variants/bodies. Only actual
        # source constructor descendants of THIS root can own its HP; family
        # membership alone would invent extra enemies on several maps.
        reachable={marker['enemy_oi']}
        while True:
            expanded=reachable|{b['oi'] for b in profile['births']
                if family['family_id'] in b['families'] and b['parent_oi'] in reachable}
            if expanded==reachable:break
            reachable=expanded
        for oi in sorted(set(family['hp_ois'])&reachable):
            result.append({**marker,'id':marker['id']if oi==marker['enemy_oi']else marker['id']+'/hp:'+str(oi),
                'enemy_oi':oi,'source_root_oi':marker['enemy_oi'],'source_placement_id':marker['id'],
                'family_id':family['family_id'],'requires_source_parent':oi!=marker['enemy_oi']})
    if len({r['id']for r in result})!=len(result):raise ValueError('duplicate HP component identity')
    return result
