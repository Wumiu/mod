"""Source-backed bounded trial: preserve players and select one stationary NPC."""
from tools.fusion_chunks import GameFile,frame_source,global_write
from tools.spawn_catalog import catalog_frame
from tools.native_profile import DAT_SHA256
from tools.role_effect_profile import compile_profile as player_effect_profile
from tools.save_guard_profile import compile_save_guard_frame
from tools.wave_spawner_profile import compile_wave_spawners

# 899 -> 900 belongs to the enemy's projectile simulation, not the player's
# presentation. Mirroring 900 over another native shot doubles the barrage.
# The original player hit effect is 903, captured by its 937-parent birth below.
EFFECT_TYPES={777,778,833,834,945,1199,1408,1631,1629}
# Equipped weapon sprites. They are permanent singletons parented to 937, not
# created attack effects, so the effect closure never carries them.
WEAPON_IMAGE_OIS=(493,1229)
BOSS_BAR_OIS=(1018,1334,1684,1813,2066,2189,2279,2556,2933,3167,3301,3304,3379)


def absorption_families(groups, hp_ois, switch_oi):
    """Source-audited absorption chains for these HP carriers.

    One row per family: the grant group's exact writes (reward global and its
    literal amount, the corpse timer AV index, the switch-bank index) plus every
    group of that family's native absorption pair that must be masked on a
    replica. The companion half carries the same defeated guard, a create action
    and a switch-bank write but no global grant; it is the native corpse-removal
    half and is masked exactly like the grant.

    A family whose chain is ambiguous is refused and reported, never promoted:
    promotion is evidence-derived per resource, never granted by a flag.
    """
    from tools.family_evidence_profile import absorption_chain,_defeated_index
    rows, refusals = [], []
    defeated = _defeated_index(groups)
    for oi in sorted(set(hp_ois)):
        try:
            chains = absorption_chain(groups, oi, switch_oi, defeated=defeated)
        except ValueError as error:
            refusals.append({'enemy_oi': oi, 'reason': str(error)})
            continue
        grant = next((chain for chain in chains if chain['role'] == 'grant'), None)
        if grant is None:
            continue
        rows.append({'enemy_oi': oi, 'source_group': grant['source_group'],
                     'offset': grant['offset'], 'action_offset': grant['action_offset'],
                     'reward_index': grant['reward_index'], 'reward_amount': grant['reward_amount'],
                     'timer_index': grant['timer_index'], 'switch_index': grant['switch_index'],
                     'groups': [{'source_group': chain['source_group'], 'offset': chain['offset']}
                                for chain in chains]})
    return rows, refusals


def boss_placements(frame):
    """Bind Boss bodies the map places directly, with no entry event to replay.

    Most maps author their Boss straight into the frame instead of creating it
    from an entry event. Those bodies still carry the map's own defeat guard and
    victory reward, so they are bound from their compiled placement and then
    enter shared combat on exactly the same path as a spawn-loop family.
    """
    from tools.encounter_profile import boss_bodies
    identities = {row['boss_oi'] for row in boss_bodies(frame)}
    rows, seen = [], set()
    for instance in frame['instances']:
        oi = instance['oi']
        # Layer 0 holds the object template, not a placed Boss. Real Boss bodies
        # sit on a gameplay layer, and several maps place them at negative frame
        # coordinates, so the layer is the only reliable placement signal here.
        if oi not in identities or instance['layer'] <= 0:
            continue
        key = (oi, instance['x'], instance['y'], instance['layer'])
        if key in seen:
            continue
        seen.add(key)
        identity = 'boss:%d:%d:%d:%d' % (oi, instance['x'], instance['y'], instance['layer'])
        rows.append({'id': identity, 'oi': oi, 'enemy_oi': oi, 'hfii': instance['handle'],
                    'x': instance['x'], 'y': instance['y'], 'layer': instance['layer'],
                    'source_root_oi': oi, 'source_placement_id': identity,
                    'family_id': 'boss', 'requires_source_parent': False})
    if len({row['id'] for row in rows}) != len(rows):
        raise ValueError('duplicate boss placement identity')
    return rows


def static_placements(frame, proven_roots, enemy_provenance, markers):
    """Bind proven chain families the map authors directly into the frame.

    Some maps place a carrier (and its sync root) straight into the frame with no
    spawn-loop entry event. Those bodies still carry the map's own defeat guard
    and absorption chain, so they are bound from their compiled placement geometry
    exactly like a spawn-loop carrier. A family is emitted only when its whole
    chain is proven here, its carrier has no spawn marker, and both the carrier
    and (for a root-carrier pair) the root have exactly one gameplay-layer
    instance. An absent or ambiguous placement is refused, never guessed. Layer 0
    holds the object template, not a placed body, and static bodies may sit at
    negative frame coordinates, so the layer is the only reliable placement signal.
    """
    families = {f['family_id']: f for f in enemy_provenance['families']}
    root_family = {}
    for fid, f in families.items():
        for oi in f['members']:
            root_family.setdefault(oi, fid)
    spawn_oi = {m['enemy_oi'] for m in markers}
    instances = {}
    for instance in frame['instances']:
        if instance['layer'] > 0:
            instances.setdefault(instance['oi'], []).append(instance)
    rows, seen = [], set()
    for root in sorted(proven_roots):
        fid = root_family.get(root)
        carriers = families[fid]['hp_ois'] if fid else [root]
        for carrier in sorted(set(carriers)):
            if carrier in spawn_oi:
                continue
            placed = instances.get(carrier, [])
            if len(placed) != 1:
                continue
            if carrier != root and len(instances.get(root, [])) != 1:
                continue
            instance = placed[0]
            identity = 'static:%d:%d:%d:%d' % (carrier, instance['x'], instance['y'], instance['layer'])
            if identity in seen:
                continue
            seen.add(identity)
            rows.append({'id': identity, 'oi': carrier, 'enemy_oi': carrier, 'hfii': instance['handle'],
                         'x': instance['x'], 'y': instance['y'], 'layer': instance['layer'],
                         'source_root_oi': root, 'source_placement_id': identity,
                         'family_id': fid or 'static', 'requires_source_parent': False})
    if len({row['id'] for row in rows}) != len(rows):
        raise ValueError('duplicate static placement identity')
    return rows


def family_capabilities(enemy_oi, proven=(781,), observed=()):
    """Evidence-derived combat admission for one HP-carrier family.

    `proven` is this resource's set of HP-carrier OIs whose whole absorption chain
    is complete and unambiguous (defeated guard + global ADD + corpse timer AV set
    + switch-bank write); these share combat and grant their absorption reward.

    `observed` is the set of carriers that carry a native defeated guard but have
    no absorption chain here. They share combat (HP doubled at host settlement)
    and may be killed, but absorption/rewards stay disconnected so no reward is
    claimed. Every other family stays observable and bindable only, never selected
    for shared combat merely because a global flag was enabled.
    """
    from coop.family_policy import CAPABILITIES, lethal_allowed, shared_allowed
    is_proven = enemy_oi in set(proven)
    is_observed = enemy_oi in set(observed)
    row = {}
    for name in CAPABILITIES:
        if name in ('binding', 'movement', 'damage') or is_proven:
            row[name] = True
        elif is_observed:
            row[name] = name not in ('absorption', 'rewards')
        else:
            row[name] = False
    return {'enemy_oi': enemy_oi, 'capabilities': row,
            'coop_enabled': shared_allowed(row, lifecycle=True),
            'lethal_enabled': lethal_allowed(row)}


def death_profile(path,resource,game=None):
    """Compile this resource's actual death rewards and every absorption family.

    Event numbers and runtime offsets differ between frames. Common death rewards
    are source-matched on every map. One absorption row is emitted per enemy HP
    carrier whose whole native chain is present and unambiguous here; an
    ambiguous family is refused and reported, never guessed.
    """
    reward_shapes=[((-5,0,0),(2,905,61),(2,905,31)),
                   ((-1,0,5),(2,629,32),(2,32771,31),(2,629,31))]
    def shape(g):return tuple((a['type'],a['oi'],a['opcode'])for a in g['actions'])
    def defeated(g,oi):
        return any(c['oi']==oi and c['opcode']==-42 and c['parameters'][0].get('index')==7 and
                   c['parameters'][1]['expression']['comparison']==2 for c in g['conditions'])
    def row(g):return {'offset':g['runtime_offset'],'source_group':groups.index(g),'flags':g['flags']}
    with frame_source(path,resource,game)as frame:
        groups=frame['events']['groups']
        from tools.progress_profile import save_columns
        switch_oi=save_columns(groups)['switches']
        rewards=[]
        for expected in reward_shapes:
            matches=[g for g in groups if shape(g)==expected and defeated(g,32771)]
            if len(matches)!=1:raise ValueError('resource death reward boundary is ambiguous')
            rewards.append(row(matches[0]))
        carriers=set()
        for g in groups:
            for c in g['conditions']:
                if c['opcode']==-42 and c['parameters'] and c['parameters'][0].get('index')==7 \
                        and len(c['parameters'])>1 and c['parameters'][1].get('expression',{}).get('comparison')==2 \
                        and 0<c['oi']<0x8000:
                    carriers.add(c['oi'])
        families,refusals=absorption_families(groups,carriers,switch_oi)
        grants=[family['source_group']for family in families]
        if len(set(grants))!=len(grants):raise ValueError('two absorption families share one grant group')
        # Resource-level masking surface in the shape native_role_trial.js consumes:
        # every group of every family's native absorption pair, plus the grant
        # groups the host must keep running in order to commit a reward.
        absorption_groups=[];seen=set()
        for family in families:
            for member in family['groups']:
                if member['source_group']in seen:raise ValueError('duplicate absorption masking group')
                seen.add(member['source_group'])
                absorption_groups.append({'source_group':member['source_group'],'offset':member['offset']})
        # Each family grants from its own native action, so the hook watches
        # every family's action offset and resolves writes per corpse.
        actions=sorted({family['action_offset']for family in families})
        rewards_by_family=[{'enemy_oi':f['enemy_oi'],'reward_index':f['reward_index'],
                            'reward_amount':f['reward_amount'],'timer_index':f['timer_index'],
                            'switch_index':f['switch_index'],'action_offset':f['action_offset']}for f in families]
        return {'resource':resource,'death_enabled':True,'absorption_enabled':bool(families),
                'switch_oi':switch_oi,'families':rewards_by_family,'family_refusals':refusals,
                'absorption_ois':sorted({family['enemy_oi']for family in families}),
                'absorption_groups':absorption_groups,'absorption_grant_groups':grants,
                'absorption_actions':actions,'reward_groups':rewards}


def compile_profile(path,resource,all_families=True,game=None):
    with frame_source(path,resource,game,include_instances=True)as frame:
        groups=frame['events']['groups']
        catalog=catalog_frame(frame,DAT_SHA256)
        from tools.enemy_provenance_profile import compile_profile as provenance_profile,hp_placements
        enemy_provenance=provenance_profile(frame)
        births=[s for s in catalog['spawn_sites']if s['created_oi']==781]
        if len(births)!=1:raise ValueError('trial requires one source-backed stationary enemy spawn rule')
        if all_families:
            # Every marker in the literal named spawn loop, with the enemy type
            # it creates. The loop has no ambiguous parent in the pinned DAT;
            # refuse rather than guess if that ever changes.
            by_parent={}
            for site in catalog['spawn_sites']:
                if not site['template_matches_object']:
                    raise ValueError('spawn-loop creation template differs from its source object')
                parent=site['position']['parent_oi'];created=site['created_oi']
                if parent in by_parent and by_parent[parent]!=created:
                    raise ValueError('spawn marker creates more than one enemy type')
                by_parent[parent]=created
            placements=[m for m in catalog['marker_placements']if m['oi']in by_parent]
            active=[m for m in placements if m['x']>=0 and m['y']>=0]
            markers=[{'id':m['placement_key'],'oi':m['oi'],'enemy_oi':by_parent[m['oi']],
                      'hfii':m['handle'],'x':m['x'],'y':m['y'],'layer':m['layer']}for m in active]
            # Coverage is source-relative, not a resource-9 population minimum.
            # Negative-coordinate placements are inactive compiled placements;
            # account for them explicitly rather than treating small maps as broken.
            if len({m['id']for m in markers})!=len(markers):
                raise ValueError('spawn-loop placement identity is not unique')
            geometry=[(m['enemy_oi'],m['x'],m['y'],m['layer'])for m in markers]
            if len(set(geometry))!=len(geometry):
                raise ValueError('spawn-loop native binding geometry is ambiguous')
            if {m['oi']for m in markers}!={m['oi']for m in active}:
                raise ValueError('active spawn-loop source coverage is incomplete')
            spawn_coverage={'source_groups':sorted({s['group']for s in catalog['spawn_sites']}),
                'source_sites':len(catalog['spawn_sites']),'source_parent_types':len(by_parent),
                'compiled_placements':len(placements),'active_markers':len(markers),
                'inactive_placements':len(placements)-len(active),
                'covered_parent_types':len({m['oi']for m in markers})}
        else:
            parent=births[0]['position']['parent_oi']
            markers=[{'id':m['placement_key'],'oi':m['oi'],'enemy_oi':781,'hfii':m['handle'],'x':m['x'],'y':m['y'],'layer':m['layer']}
                     for m in catalog['marker_placements']if m['oi']==parent and m['x']>=0 and m['y']>=0]
        if all_families:
            source_marker_count=len(markers)
            source_markers=markers
            markers=hp_placements(source_markers,enemy_provenance)
            spawn_coverage['source_marker_count']=source_marker_count
            spawn_coverage['HP_component_count']=len(markers)
            hp_sources={m['source_placement_id']for m in markers}
            hp_families={f['family_id']for f in enemy_provenance['families']if f['hp_ois']}
            hp_roots={r['oi']for r in enemy_provenance['roots']if r['family_id']in hp_families}
            spawn_coverage['non_HP_sources']=[m['id']for m in source_markers if m['id']not in hp_sources and m['enemy_oi']not in hp_roots]
            spawn_coverage['unresolved_HP_sources']=[m['id']for m in source_markers if m['id']not in hp_sources and m['enemy_oi']in hp_roots]
        # Evidence-derived promotion: a family is proven only when its whole
        # absorption chain exists in THIS resource's events, so a family never
        # enters shared combat on a map where that chain is absent or ambiguous.
        # The grant fires on the source root's corpse and the root mirrors its
        # carrier's HP through a native sync group, so a carrier marker is proven
        # by its root's chain, never by the carrier's own (companion-only) OI.
        from tools.progress_profile import save_columns
        switch_oi=save_columns(groups)['switches']
        chain_ois={m['enemy_oi']for m in markers}|{m.get('source_root_oi',m['enemy_oi'])for m in markers}
        if all_families:
            # A static-only family never appears in a spawn marker, so its root is
            # proven from census membership rather than the marker set.
            for f in enemy_provenance['families']:chain_ois|=set(f['members'])
        families,refusals=absorption_families(groups,chain_ois,switch_oi)
        proven_roots={family['enemy_oi']for family in families}
        proven={m['enemy_oi']for m in markers if m.get('source_root_oi',m['enemy_oi'])in proven_roots}
        # A carrier with its own native defeated guard but no absorption chain may
        # still share combat and be killed; absorption/rewards stay disconnected.
        # The guard is read from this resource's events, never assumed.
        observed=set()
        if all_families:
            death_guard_ois=set()
            for g in groups:
                for c in g['conditions']:
                    if c['opcode']==-42 and c['parameters'] and c['parameters'][0].get('index')==7 \
                            and len(c['parameters'])>1 and c['parameters'][1].get('expression',{}).get('comparison')==2 \
                            and 0<c['oi']<0x8000:
                        death_guard_ois.add(c['oi'])
            observed={m['enemy_oi']for m in markers if (m['enemy_oi']in death_guard_ois or m.get('source_root_oi',m['enemy_oi'])in death_guard_ois) and m['enemy_oi']not in proven}
            spawn_coverage['observed_death_families']=len(observed)
        # Each static carrier is proven by construction (its root's whole chain is
        # present), so it enters shared combat on the same evidence path as a Boss.
        static_markers=[{**m,**family_capabilities(m['enemy_oi'],{m['enemy_oi']})}
                        for m in (static_placements(frame,proven_roots,enemy_provenance,markers)if all_families else [])]
        if all_families:spawn_coverage['static_placements']=len(static_markers)
        # Each map's own defeat guard and victory reward are the evidence that
        # its Boss may be shared; the body is then bound from its placement.
        # Bosses stay a separate channel from the spawn-loop markers so the two
        # binding paths keep their own identities and failure modes.
        bosses=[{**marker,**family_capabilities(marker['enemy_oi'],{marker['enemy_oi']})}
                for marker in boss_placements(frame)]
        markers=[{**m,**family_capabilities(m['enemy_oi'],proven,observed)} for m in markers]
        attacks=[];attack_ois=set()
        for n,g in enumerate(groups):
            if any(a['type']==-5 and a['opcode']==0 and p.get('position',{}).get('parent_oi')==782 and
                   p.get('created_object',{}).get('oi')==899 for a in g['actions']for p in a['parameters']):
                if not all(a['type']==-5 and a['opcode']==0 or a['type']==2 and a['oi']in(781,899)or
                           (a['type'],a['oi'],a['opcode'])==(41,738,85)for a in g['actions']):
                    raise ValueError('trial NPC attack shape changed')
                if any(not(c['type']==-1 and c['opcode']==-43 or c['oi']==782 and c['opcode']in(-8,-24,-25))for c in g['conditions']):
                    raise ValueError('NPC constructor authorization boundary changed')
                created=[p['created_object']for a in g['actions']for p in a['parameters']if 'created_object'in p]
                if len(created)!=1:raise ValueError('NPC attack constructor count changed')
                attacks.append({'offset':g['runtime_offset'],'size':g['size'],'action_offset':g['actions'][0]['runtime_offset'],'source_group':n,'flags':g['flags'],'created':created[0],
                    'conditions':[{'offset':c['runtime_offset'],'size':c['size']}for c in g['conditions']]})
                for a in g['actions']:
                    for p in a['parameters']:
                        made=p.get('created_object')
                        if made and p.get('position',{}).get('parent_oi')==782:attack_ois.add(made['oi'])
        if len(attacks)!=6:raise ValueError('stationary NPC attack boundary differs')
        if attack_ois!={899}:raise ValueError('stationary NPC attack object set changed')
        always=[c for g in groups for c in g['conditions']if c['type']==-1 and c['opcode']==-1 and c['size']==16 and not c['parameters']]
        if not always:raise ValueError('original Always condition is unavailable')
        never=[c for g in groups for c in g['conditions']if c['type']==-1 and c['opcode']==-42 and c['size']==16 and not c['parameters']]
        if not never:raise ValueError('original Never condition is unavailable')
        cleanup=[]
        for n,g in enumerate(groups):
            if not g['actions']:continue
            a=g['actions'][0]
            if (a['type'],a['oi'],a['opcode'])!=(41,738,87):continue
            if not any(p.get('object_reference',{}).get('oi')==899 for p in a['parameters']):continue
            if not all(x['oi']in(899,900)and x['opcode']==24 for x in g['actions'][1:]):continue
            cleanup.append({'offset':g['runtime_offset'],'size':g['size'],'action_offset':g['actions'][0]['runtime_offset'],'source_group':n,'flags':g['flags'],
                'conditions':[{'offset':c['runtime_offset'],'size':c['size']}for c in g['conditions']]})
        if not cleanup:raise ValueError('native enemy projectile unregister action unavailable')
        damage=[a['runtime_offset']for g in groups for a in g['actions']if a['type']==2 and a['oi']==0x8003 and a['opcode']==33 and a['parameters'][0].get('index')==7]
        if len(damage)!=3:raise ValueError('native common damage entry count differs')
        player_effects=player_effect_profile(frame)
        proxy_rows=[i for i in frame['instances']if i['oi']==748]
        if len(proxy_rows)!=1:raise ValueError('two-target proxy placement changed')
        proxy_template={'oi':748,'hfii':proxy_rows[0]['handle'],'layer':proxy_rows[0]['layer']}
        bar_templates=[]
        for bar_oi in BOSS_BAR_OIS:
            rows=[i for i in frame['instances']if i['oi']==bar_oi]
            if not rows:continue
            row=max(rows,key=lambda i:i['layer'])
            bar_templates.append({'oi':bar_oi,'hfii':row['handle'],'layer':row['layer']})
        templates=[{'oi':i['oi'],'hfii':i['handle'],'layer':i['layer']}for i in frame['instances']if i['oi']in EFFECT_TYPES]
        templates+=player_effects['templates']
        weapon_images={}
        for item in frame['instances']:
            if item['oi'] not in WEAPON_IMAGE_OIS or item['layer']<=0:continue
            if item['oi'] in weapon_images:raise ValueError('weapon image placement is ambiguous: %d'%item['oi'])
            weapon_images[item['oi']]={'oi':item['oi'],'hfii':item['handle'],'layer':item['layer']}
        if set(weapon_images)!=set(WEAPON_IMAGE_OIS):
            raise ValueError('weapon image template missing: '+','.join(str(oi)for oi in WEAPON_IMAGE_OIS if oi not in weapon_images))
        weapon_images=[weapon_images[oi]for oi in WEAPON_IMAGE_OIS]
        children=[g['runtime_offset']for g in groups if any(p.get('created_object',{}).get('oi')==900 and p.get('position',{}).get('parent_oi')==899 for a in g['actions']for p in a['parameters'])]
        # These original predicates gate both marker spawning and NPC initiative.
        # Coordinate targeting alone cannot wake a caster outside the host view.
        from tools.interest_profile import interest_conditions
        # Every proven/observed regular family's spawn markers, source roots, HP
        # carriers, and member graphics/hitboxes, so a second view keeps regular
        # enemies awake and triggers spawns across all 6 gameplay maps (R9..R14).
        active_family_ids={m['family_id'] for m in [*markers, *static_markers] if m.get('coop_enabled') and m.get('family_id')}
        family_member_ois={oi for f in enemy_provenance['families'] if f['family_id'] in active_family_ids for oi in f['members']}
        interest_types={781,782,899,900}|set(attack_ois)|family_member_ois
        for m in [*markers, *static_markers]:
            if m.get('coop_enabled'):
                interest_types.add(m['oi'])
                interest_types.add(m['enemy_oi'])
                interest_types.add(m.get('source_root_oi', m['enemy_oi']))
        if all_families:
            for site in catalog['spawn_sites']:
                interest_types.add(site['position']['parent_oi'])
                interest_types.add(site['created_oi'])
        interest_types|={marker['enemy_oi']for marker in bosses}
        rests=[a['runtime_offset']for g in groups
               if any(p.get('expression',{}).get('tokens',[{}])[0].get('string')=='セーブカウント'
                      for c in g['conditions']for p in c['parameters']if p.get('expression',{}).get('tokens'))
               for a in g['actions']if a['oi']==893 and a['opcode']==31
               and a['parameters'][0].get('index')==14
               and [t.get('integer')for t in a['parameters'][1].get('expression',{}).get('tokens',[])]==[60]]
        if len(rests)!=1:raise ValueError('original accepted-statue action is ambiguous')
        from tools.encounter_profile import (
            blood_knight_profile,
            constructor_manifest,
            encounter_boss_sync,
            encounter_extra_attacks,
            rematch_applications,
        )
        encounters=[blood_knight_profile(frame)] if resource==10 else []
        encounter_rematch=rematch_applications(frame,encounters)
        extra_encounter_attacks=encounter_extra_attacks(frame,encounters)
        encounter_sync=encounter_boss_sync(frame,encounters,extra_encounter_attacks)
        # Runtime admission predicates are separate from persisted encounter
        # outcomes. blood_knight_profile above verifies this native room guard.
        encounter_entry_guards=[{'encounter_id':'blood-knight','oi':716,'max_y_exclusive':384}]if encounters else []
        # 961/681 group 6380 is the every-frame parent of item init and the heal
        # chain, not a death story. Masking it kills a client on entry and
        # blocks the boss-approach recovery animation.
        # The AV12==0 trio creates persistent body/animation/collision helpers;
        # treating it as a projectile masks client initialization and deletes
        # the host's model when the first world snapshot retires old attacks.
        encounter_companions=[{**spec} for profile in encounters for spec in profile['native_plan']['attack_groups']
            if [c['oi']for c in spec['created']]==[791,792,793]]
        for spec in encounter_companions:
            source=groups[spec['source_group']]
            if not any(c['oi']==spec['parent_oi']and c['opcode']==-42 and c['parameters'][0].get('index')==12
                and c['parameters'][1]['expression'].get('comparison')==0
                and [t.get('integer')for t in c['parameters'][1]['expression']['tokens']]==[0]for c in source['conditions']):
                raise ValueError('encounter companion initialization guard differs')
            spec['initialization_av']=12
            copies=[a for g in groups for a in g['actions']if a['oi']==spec['parent_oi']and a['opcode']==31
                and len(a['parameters'])==2 and a['parameters'][0].get('index')==7
                and [(t['type'],t['opcode'],t.get('oi'),t.get('alterable_index'))for t in a['parameters'][1].get('expression',{}).get('tokens',[])]==[(2,16,793,7)]]
            if len(copies)!=1:raise ValueError('encounter shared HP carrier copy is not unique')
            spec['hp_carrier_oi']=793
            anim_sync=[g for g in groups if any(a['oi']==792 and a['opcode']==17 and
                [(t['type'],t['opcode'],t.get('oi'))for t in a['parameters'][0].get('expression',{}).get('tokens',[])]==[(2,14,791)]
                for a in g['actions'] if a['parameters'])
                and any(a['oi']==793 and a['opcode']==17 and
                [(t['type'],t['opcode'],t.get('oi'))for t in a['parameters'][0].get('expression',{}).get('tokens',[])]==[(2,14,791)]
                for a in g['actions'] if a['parameters'])]
            if len(anim_sync)!=1:raise ValueError('encounter visual companion animation sync is not unique')
            spec['visual_oi']=791
        companion_sources={s['source_group']for s in encounter_companions}
        encounter_attacks=[spec for profile in encounters for spec in profile['native_plan']['attack_groups']if spec['source_group']not in companion_sources] + extra_encounter_attacks
        attack_ois.update(spec['trigger']['oi'] for spec in encounter_attacks)
        interest_types|={oi for p in encounters for oi in p['native_plan']['combat_ois']}
        interest_types|={c['oi']for s in encounter_companions for c in s['created']}
        interest_types|={spec['parent_oi']for spec in extra_encounter_attacks if 0<spec['parent_oi']<0x8000}
        wave_spawners=compile_wave_spawners(frame)
        for spawner in wave_spawners:
            interest_types.add(spawner['enemy_oi'])
            if spawner['hp_carrier_oi'] is not None:
                interest_types.add(spawner['hp_carrier_oi'])
            interest_types.update(spawner['companion_ois'])
        from tools.normal_boss_profile import compile_boss_down_policy, compile_normal_bosses
        normal_bosses=compile_normal_bosses(frame)
        boss_down_policy=compile_boss_down_policy(frame)
        normal_boss_attacks=[spec for boss in normal_bosses for spec in boss['attack_groups']]
        attack_ois.update(spec['trigger']['oi'] for spec in normal_boss_attacks)
        for boss in normal_bosses:
            interest_types.update([boss['main_oi'], boss['visual_oi'], boss['hp_carrier_oi'], *boss['companion_ois']])
        interest_types|=set(attack_ois)
        world_interest={'conditions':interest_conditions(groups,interest_types),'awake_types':sorted(interest_types)}
        if not world_interest['conditions']:raise ValueError('native two-view interest boundary missing')
        # Compile regular enemy spawn groups (敵生成), 0x802e marker reset group,
        # and pure regular-enemy room-wipe groups (OI 716 Flag 0/2 OFF -> Destroy)
        # so Host can keep Client's room alive across door transitions and Client
        # can mirror Host's exact regular enemy spawns across all maps R9..R14.
        active_marker_ois={m['oi'] for m in markers}
        regular_spawn_groups=[]
        seen_spawn_groups=set()
        for site in catalog['spawn_sites']:
            parent_oi=site['position']['parent_oi']
            if not all_families and parent_oi not in active_marker_ois:
                continue
            gn=site['group']
            if gn in seen_spawn_groups:
                continue
            seen_spawn_groups.add(gn)
            g=groups[gn]
            if g['flags']&0x1e:
                raise ValueError('regular spawn group requires unsupported iteration/timer state: %d'%gn)
            if not g['actions']:
                raise ValueError('regular spawn group has no actions: %d'%gn)
            regular_spawn_groups.append({
                'source_group':gn,'offset':g['runtime_offset'],'size':g['size'],'flags':g['flags'],
                'action_offset':g['actions'][0]['runtime_offset'],
                'parent_oi':parent_oi,'created_oi':site['created_oi'],'hfii':site['template_hfii'],
                'conditions':[{'offset':c['runtime_offset'],'size':c['size']} for c in g['conditions']],
            })
        regular_spawn_groups.sort(key=lambda row: row['offset'])
        regular_spawn_reset_groups=[]
        for gn,g in enumerate(groups):
            if (any(c['oi']==0x802e and c['opcode']==-22 for c in g['conditions'])
                    and any(a['oi']==0x802e and a['opcode']==35 for a in g['actions'])):
                regular_spawn_reset_groups.append({
                    'source_group':gn,'offset':g['runtime_offset'],'size':g['size'],'flags':g['flags'],
                    'conditions':[{'offset':c['runtime_offset'],'size':c['size']} for c in g['conditions']],
                })
        if len(regular_spawn_reset_groups)!=1:
            raise ValueError('regular spawn marker reset group is ambiguous on resource %d'%resource)
        boss_protected_ois={812,791,792,793}
        for boss in normal_bosses:
            boss_protected_ois.update([boss['main_oi'],boss['visual_oi'],boss['hp_carrier_oi'],*boss['companion_ois']])
        regular_enemy_ois=({m['enemy_oi'] for m in markers}|{m.get('source_root_oi',m['enemy_oi']) for m in markers})
        if all_families:
            regular_enemy_ois|={site['created_oi'] for site in catalog['spawn_sites']}
        regular_enemy_ois-=boss_protected_ois
        protected_wipe_ois=boss_protected_ois|{122,937,679,629,716,748,893}
        regular_room_wipe_groups=[]
        regular_family_companions={}
        for gn,g in enumerate(groups):
            has_716=any(
                c['oi']==716 and c['opcode']==-25 and c['parameters'] and
                [t.get('integer') for t in c['parameters'][0].get('expression',{}).get('tokens',[])] in ([0],[2])
                for c in g['conditions']
            )
            if not has_716:
                continue
            destroys={a['oi'] for a in g['actions'] if a['type']==2 and a['opcode']==24}
            if not (destroys&regular_enemy_ois):
                continue
            if any(a['type'] not in (2,41) or a['oi'] in protected_wipe_ois for a in g['actions']):
                continue
            regular_room_wipe_groups.append({
                'source_group':gn,'offset':g['runtime_offset'],'size':g['size'],'flags':g['flags'],
                'destroys':sorted(destroys),
                'conditions':[{'offset':c['runtime_offset'],'size':c['size']} for c in g['conditions']],
            })
            for root_oi in sorted(destroys&regular_enemy_ois):
                comp=regular_family_companions.setdefault(str(root_oi),set())
                comp.update(destroys-{root_oi})
        regular_family_companions={k:sorted(v) for k,v in sorted(regular_family_companions.items())}
        obj_names={oi:o.get('name','') for oi,o in (game.objects.items() if game is not None else ())}
        if not obj_names:
            with GameFile(path) as raw_game:
                obj_names={oi:o.get('name','') for oi,o in raw_game.objects.items()}
        anim_action_counts={}
        for g in groups:
            for a in g['actions']:
                if a['type']==2 and a['opcode']==17:
                    anim_action_counts[a['oi']]=anim_action_counts.get(a['oi'],0)+1
        regular_visual_by_root={}
        regular_hitboxes_by_root={}
        for root_str,comp_ois in regular_family_companions.items():
            gra_cands=[o for o in comp_ois if 'グラ' in obj_names.get(o,'')]
            if gra_cands:
                regular_visual_by_root[root_str]=max(gra_cands,key=lambda o:(anim_action_counts.get(o,0),-o))
            roi=int(root_str)
            hb_cands=[]
            for o in [roi,*comp_ois]:
                nm=obj_names.get(o,'')
                if 'グラ' in nm:
                    continue
                if any(w in nm for w in ('攻撃','剣判定','武器判定','体判定','牙判定','爪判定','触手')):
                    if o not in hb_cands:
                        hb_cands.append(o)
            if hb_cands:
                regular_hitboxes_by_root[root_str]=sorted(hb_cands)[:4]
        # Detect regular enemy roots whose own events overwrite X/Y from AVs each tick
        # (e.g. Bat OI 785 G#10440: X=AV[23], Y=AV[24]), so Client pose sync keeps
        # those AVs aligned instead of fighting the native movement overwrite.
        regular_av_pos_by_root={}
        reg_root_ints={int(k) for k in regular_family_companions}
        x_avs_by_oi={};y_avs_by_oi={}
        for g in groups:
            for a in g['actions']:
                if a['type']==2 and a['oi'] in reg_root_ints and a['opcode'] in (2,3):
                    for p in a['parameters']:
                        toks=p.get('expression',{}).get('tokens',[])
                        if len(toks)==1 and toks[0].get('oi')==a['oi'] and toks[0].get('opcode')==16:
                            raw_hex=toks[0].get('raw_hex','')
                            if len(raw_hex)>=12:
                                raw=bytes.fromhex(raw_hex)
                                av_idx=int.from_bytes(raw[4:6],'little')
                                if a['opcode']==2:x_avs_by_oi.setdefault(a['oi'],set()).add(av_idx)
                                else:y_avs_by_oi.setdefault(a['oi'],set()).add(av_idx)
        for oi in sorted(reg_root_ints):
            xs=x_avs_by_oi.get(oi);ys=y_avs_by_oi.get(oi)
            if xs and ys and len(xs)==1 and len(ys)==1:
                regular_av_pos_by_root[str(oi)]=[next(iter(xs)),next(iter(ys))]
        save_guard=compile_save_guard_frame(frame)
        return {'markers':markers,'boss_markers':bosses,'static_markers':static_markers,'rest_actions':rests,'proxy_template':proxy_template,'bar_templates':bar_templates,'npc_attack_groups':attacks,'npc_attack_cleanup':cleanup[0],
                'npc_attack_child_groups':children,'attack_always_condition':always[0]['runtime_offset'],'attack_never_condition':never[0]['runtime_offset'],'attack_ois':sorted(attack_ois),'damage_actions':damage,'effect_templates':templates,'weapon_images':weapon_images,
                'encounter_attack_groups':encounter_attacks,
                'encounter_boss_sync':encounter_sync,
                'encounter_companion_groups':encounter_companions,
                'encounter_rematch_applications':encounter_rematch,
                'encounter_creation_groups':constructor_manifest(frame,encounters,encounter_rematch),
                'group_table':[[g['runtime_offset'],g['flags']] for g in groups],'program_length':sum(g['size'] for g in groups),
                'spawn_action':births[0]['action_runtime_offset'],'original_group_count':len(groups),'player_effects':player_effects,
                'world_interest':world_interest,'encounters':encounters,'encounter_entry_guards':encounter_entry_guards,'enemy_provenance':enemy_provenance,
                'wave_spawners':wave_spawners,'normal_bosses':normal_bosses,'normal_boss_attack_groups':normal_boss_attacks,'boss_down_policy':boss_down_policy,
                'regular_spawn_groups':regular_spawn_groups,'regular_spawn_reset_groups':regular_spawn_reset_groups,
                'regular_room_wipe_groups':regular_room_wipe_groups,'regular_family_companions':regular_family_companions,
                'regular_visual_by_root':regular_visual_by_root,
                'regular_hitboxes_by_root':regular_hitboxes_by_root,
                'regular_av_pos_by_root':regular_av_pos_by_root,
                'save_guard':save_guard,'spawn_coverage':spawn_coverage if all_families else None}
