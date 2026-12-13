"""Per-family source evidence for shared-combat promotion.

The census supplies family membership; the pinned DAT supplies each family's
actual combat/lifecycle chain. A capability becomes true only when its whole
source chain is present and unambiguous in this build — never from a name, a
label, a global switch, or a placement's proximity.

This module compiles that evidence offline. It never runs the game, never
injects, and refuses (raises) instead of guessing when a chain is ambiguous.

The runtime contract mirrored here, per capability:
  binding   spawn-loop parent with one unambiguous created type (enemy_provenance)
  damage    HP on AV7 of a qualifier-3 member, drained by the audited
            (type 2, oi 0x8003, opcode 33, index 7) actions of the resource
  death     a defeated guard (oi, opcode -42, AV index 7, comparison "<")
            on the family's HP carrier
  absorption  a group whose conditions carry that defeated guard and whose
            actions carry a system global ADD with a literal amount, an AV SET
            on the HP carrier (the corpse timer), and a write into the save
            switch bank
  attacks   constructor groups whose created object's parent is a family member
  corpse    the absorption timer index above; the live flag-bit-16 corpse state
            stays a runtime observation, never a static claim
"""
import json
from pathlib import Path

from tools.fusion_chunks import GameFile, global_write
from tools.spawn_catalog import catalog_frame
from tools.native_profile import DAT_SHA256
from tools.character_profile import literal

REPORT = Path(__file__).resolve().parent / 'data/enemy_families.json'


def _defeated(group, oi):
    return any(condition['oi'] == oi and condition['opcode'] == -42
               and condition['parameters'][0].get('index') == 7
               and condition['parameters'][1]['expression']['comparison'] == 2
               for condition in group['conditions'])


def _defeated_index(groups):
    """One pass: carrier oi -> the group numbers carrying its defeated guard.

    Mirrors ``_defeated`` exactly so callers can narrow absorption_chain to the
    few candidate groups instead of rescanning every group per carrier.
    """
    index = {}
    for number, group in enumerate(groups):
        for condition in group['conditions']:
            if condition['opcode'] != -42 or len(condition['parameters']) < 2:
                continue
            if condition['parameters'][0].get('index') == 7 \
                    and condition['parameters'][1]['expression']['comparison'] == 2:
                index.setdefault(condition['oi'], set()).add(number)
    return index


def _global_adds(group):
    rows = []
    for action in group['actions']:
        if action['type'] != -1 or action['opcode'] != 32:
            continue
        write = global_write(action)
        if write is None or write.get('operation') != 'add':
            continue
        rows.append((write['index'], action))
    return rows


def _av_index(action):
    """AV SET actions carry the alterable-value index as a literal expression."""
    try:
        index = literal(action['parameters'][0])
    except Exception:
        return None
    return index if type(index) is int else None


def _av_sets(group, oi):
    rows = []
    for action in group['actions']:
        if action['type'] != 2 or action['oi'] != oi or action['opcode'] != 31:
            continue
        index = _av_index(action)
        if index is None:
            continue
        rows.append((index, action))
    return rows


def _switch_writes(group, switch_oi):
    rows = []
    for action in group['actions']:
        if action['type'] != 2 or action['oi'] != switch_oi or action['opcode'] != 31:
            continue
        index = _av_index(action)
        if index is None:
            continue
        rows.append((index, action))
    return rows


def absorption_chain(groups, hp_oi, switch_oi, defeated=None):
    """Find this family's corpse-consumption groups and their exact writes.

    A family's absorption is a GROUP PAIR in the source: the grant group carries
    the system global ADD, the corpse timer AV set and the switch-bank write; a
    companion group carries the same defeated guard plus a create action and a
    switch-bank write but no global grant (it is the native corpse-removal half,
    and it must be masked on the replica exactly like the grant).

    Returns a list of {source_group, offset, action_offset, reward_index,
    reward_amount, timer_index, switch_index, role}. role is 'grant' or
    'companion'. Raises when two grant candidates disagree, so a family is never
    promoted on an ambiguous chain.

    ``defeated`` optionally supplies a precomputed oi -> group-number index; the
    defeated guard is still re-checked on each candidate, so the result is
    identical to the full scan, only far cheaper across many carriers.
    """
    chains = []
    if defeated is None:
        candidates = enumerate(groups)
    else:
        candidates = ((number, groups[number]) for number in sorted(set(defeated.get(hp_oi, ()))))
    for number, group in candidates:
        if not _defeated(group, hp_oi):
            continue
        adds = _global_adds(group)
        timers = _av_sets(group, hp_oi)
        switches = _switch_writes(group, switch_oi)
        creates = [a for a in group['actions'] if a['type'] == -5]
        if adds:
            if not timers or not switches:
                continue
            if len(adds) != 1:
                raise ValueError('family %d absorption has %d global grants' % (hp_oi, len(adds)))
            index, action = adds[0]
            amount = literal(action['parameters'][1])
            if type(amount) is not int:
                raise ValueError('family %d absorption amount is not literal' % hp_oi)
            timer_indices = sorted({i for i, _ in timers})
            switch_indices = sorted({i for i, _ in switches})
            if len(timer_indices) != 1:
                raise ValueError('family %d absorption timer index is ambiguous' % hp_oi)
            if len(switch_indices) != 1:
                raise ValueError('family %d absorption switch index is ambiguous' % hp_oi)
            chains.append({'role': 'grant', 'source_group': number, 'offset': group['runtime_offset'],
                           'action_offset': action['runtime_offset'],
                           'reward_index': index, 'reward_amount': amount,
                           'timer_index': timer_indices[0], 'switch_index': switch_indices[0]})
        elif creates and switches:
            chains.append({'role': 'companion', 'source_group': number, 'offset': group['runtime_offset'],
                           'action_offset': creates[0]['runtime_offset']})
    grants = [chain for chain in chains if chain['role'] == 'grant']
    if len(grants) > 1:
        raise ValueError('family %d has %d absorption grant groups' % (hp_oi, len(grants)))
    return chains


def compile_family_evidence(path, resource, report_path=REPORT):
    """One evidence row per census family that this resource actually spawns.

    Families with no spawn-loop presence here are absent, not failed: a family
    is judged per resource, on the chain that resource's events provide.
    """
    from tools.enemy_provenance_profile import compile_profile as provenance_profile, hp_placements

    with GameFile(path) as game:
        frame = next(game.frames([resource], include_instances=True))
        groups = frame['events']['groups']
        provenance = provenance_profile(frame, report_path)
        catalog = catalog_frame(frame, DAT_SHA256)
        from tools.progress_profile import save_columns
        switch_oi = save_columns(groups)['switches']

        by_parent = {}
        for site in catalog['spawn_sites']:
            if not site['template_matches_object']:
                raise ValueError('spawn-loop creation template differs from its source object')
            parent = site['position']['parent_oi']
            created = site['created_oi']
            if parent in by_parent and by_parent[parent] != created:
                raise ValueError('spawn marker creates more than one enemy type')
            by_parent[parent] = created
        source_markers = [{'id': m['placement_key'], 'oi': m['oi'], 'enemy_oi': by_parent[m['oi']],
                           'hfii': m['handle'], 'x': m['x'], 'y': m['y'], 'layer': m['layer']}
                          for m in catalog['marker_placements']
                          if m['oi'] in by_parent and m['x'] >= 0 and m['y'] >= 0]
        hp_markers = hp_placements(source_markers, provenance)

        family_markers = {}
        for marker in hp_markers:
            family_markers.setdefault(marker['family_id'], []).append(marker)

        damage_actions = [a['runtime_offset'] for g in groups for a in g['actions']
                          if a['type'] == 2 and a['oi'] == 0x8003 and a['opcode'] == 33
                          and a['parameters'][0].get('index') == 7]

        defeated_guards = {}
        for number, group in enumerate(groups):
            for condition in group['conditions']:
                if condition['opcode'] != -42 or len(condition['parameters']) < 2 \
                        or condition['parameters'][0].get('index') != 7 \
                        or condition['parameters'][1].get('expression', {}).get('comparison') != 2:
                    continue
                oi = condition['oi']
                if 0 < oi < 0x8000:
                    defeated_guards.setdefault(oi, []).append(number)

        # Constructor groups whose created object's parent is a family member:
        # the family's native attack/child-spawn surface.
        attack_births = {}
        for birth in provenance['births']:
            for identity in birth['families']:
                attack_births.setdefault(identity, []).append(birth)

        families = {family['family_id']: family for family in provenance['families']}
        rows = []
        for identity in sorted(family_markers):
            family = families[identity]
            markers = family_markers[identity]
            hp_ois = family['hp_ois']
            death_guards = {}
            for oi in hp_ois:
                for number in defeated_guards.get(oi, []):
                    death_guards.setdefault(oi, []).append(number)
            chains = []
            companions = []
            for oi in hp_ois:
                for chain in absorption_chain(groups, oi, switch_oi, defeated=defeated_guards):
                    chain = dict(chain)
                    chain['hp_oi'] = oi
                    if chain['role'] == 'grant':
                        chains.append(chain)
                    else:
                        companions.append({'enemy_oi': oi, 'source_group': chain['source_group'],
                                           'offset': chain['offset']})
            if chains:
                rewards = {(chain['reward_index'], chain['reward_amount'],
                            chain['timer_index'], chain['switch_index']) for chain in chains}
                if len(rewards) != 1:
                    raise ValueError('family %s absorption chains disagree' % identity)
            rows.append({'family_id': identity, 'markers': len(markers),
                         'marker_ids': [m['id'] for m in markers],
                         'members': family['members'], 'hp_ois': hp_ois,
                         'death_guards': death_guards,
                         'absorption_chains': chains,
                         'absorption_companions': companions,
                         'attack_birth_groups': sorted({b['group'] for b in attack_births.get(identity, [])}),
                         'shared_damage_actions': len(damage_actions)})
        return {'schema': 'bloodroot.family_evidence.v1', 'resource': resource,
                'dat_sha256': DAT_SHA256, 'switch_oi': switch_oi,
                'damage_actions': damage_actions, 'families': rows}


def capabilities_from_evidence(row):
    """Turn one evidence row into a family_policy capability row.

    Every 'True' here is backed by a concrete source chain in this row; anything
    absent stays False. Returns (capabilities, coop_enabled, lethal_enabled).
    """
    from coop.family_policy import CAPABILITIES, shared_allowed, lethal_allowed

    hp_ois = row['hp_ois']
    binding = row['markers'] > 0
    damage = bool(hp_ois) and row['shared_damage_actions'] > 0
    death = any(row['death_guards'].get(oi) for oi in hp_ois)
    absorption = bool(row['absorption_chains'])
    # The corpse timer is the AV index the absorption chain writes on the HP
    # carrier; without absorption there is no audited corpse consumption, so
    # corpse stays a runtime observation and is not claimed statically.
    corpse = absorption
    rewards = absorption and all(
        chain['reward_amount'] > 0 for chain in row['absorption_chains'])
    attacks = len(row['attack_birth_groups']) > 0
    phases = False
    snapshot_restore = binding and damage
    values = {'binding': binding, 'movement': binding, 'damage': damage,
              'attacks': attacks, 'death': death, 'corpse': corpse,
              'absorption': absorption, 'rewards': rewards, 'phases': phases,
              'snapshot_restore': snapshot_restore}
    row_caps = {name: bool(values[name]) for name in CAPABILITIES}
    return (row_caps, shared_allowed(row_caps, lifecycle=False),
            lethal_allowed(row_caps))
