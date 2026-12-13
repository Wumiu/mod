"""Generic enemy projectile attack-spec catalog (offline, source-bound).

The stationary NPC channel (781 -> 782 -> 899 -> 900) is hardcoded in the live
trial profile and is a double-settlement red line: mirroring it through a second
generic path would halve damage twice. The Blood Knight encounter (carrier 812)
is already adapted live through ``blood_knight_profile`` and ``EncounterAttackCore``.

This module generalizes the *extractor*, not the activation. ``compile_family_attacks``
reuses the proven ``_attack_specs`` whole-event closure for any explicit enemy
carrier, and ``build_catalog`` produces a per-resource menu of source-bound attack
specs for the authoritative enemy set (static qualifier-3 members from the damage
ledger) plus known encounter carriers. Every row is ``promotable: False``: the
catalog is evidence for a future, per-resource, live-verified promotion, never a
flag that turns replication on. Nothing here imports or mutates the live profile.
"""
from tools.encounter_profile import _attack_specs
from tools.fusion_chunks import GameFile
from tools.native_profile import DAT_SHA256

SCHEMA = 'bloodroot.projectile_catalog.v1'
# The hardcoded stationary barrage and its intermediate hops. These belong to the
# live double-settlement-bound channel, never to generic encounter promotion.
STATIONARY_CHANNEL_OIS = frozenset({781, 782, 899, 900})
# Encounter carriers already adapted live elsewhere; surfaced for audit only.
KNOWN_ENCOUNTER_CARRIERS = {10: (812,)}


def compile_family_attacks(frame, carrier_oi, encounter_id=None):
    """Whole source-event attack closure for one enemy carrier.

    Delegates to the same extractor the Blood Knight profile uses, so a promoted
    family inherits its global-write refusal and multi-create grouping. Raises
    ValueError if any matching group mutates a global (cannot be safely replayed).
    """
    groups = frame['events']['groups']
    eid = encounter_id if encounter_id is not None else 'oi-%d' % carrier_oi
    return _attack_specs(groups, eid, {carrier_oi})


def discover_carriers(frame, candidate_ois):
    """Candidate enemy OIs that directly parent a created object in this frame.

    One scan; returns ``{carrier_oi: sorted(created_ois)}``. A candidate that
    creates nothing is omitted, so the catalog only lists real projectile sources.
    """
    candidates = set(candidate_ois)
    parents = {}
    for group in frame['events']['groups']:
        for action in group['actions']:
            for parameter in action['parameters']:
                made = parameter.get('created_object')
                parent = parameter.get('position', {}).get('parent_oi')
                if made and parent in candidates:
                    parents.setdefault(parent, set()).add(made['oi'])
    return {oi: sorted(created) for oi, created in sorted(parents.items())}


def classify_carrier(carrier_oi, encounter_carriers):
    if carrier_oi in STATIONARY_CHANNEL_OIS:
        return 'stationary_channel'
    if carrier_oi in encounter_carriers:
        return 'encounter'
    return 'enemy_family'


def catalog_resource(frame, resource, candidate_ois, encounter_carriers=()):
    carriers = discover_carriers(frame, candidate_ois)
    rows = []
    for oi, created in carriers.items():
        row = {'carrier_oi': oi, 'classification': classify_carrier(oi, encounter_carriers),
               'created_ois': created, 'promotable': False}
        try:
            attacks = compile_family_attacks(frame, oi)
        except ValueError as error:
            row.update(status='blocked', reason=str(error), attack_groups=[], attacks=[])
        else:
            row.update(status='ok' if attacks else 'no_projectiles',
                       attack_groups=[a['source_group'] for a in attacks], attacks=attacks)
        rows.append(row)
    return {'resource': resource, 'carriers': rows}


def build_catalog(dat_path, enemy_ois_by_resource, resources=range(9, 15),
                  encounter_carriers=None):
    """Per-resource enemy projectile menu from the real DAT.

    ``enemy_ois_by_resource`` maps resource -> enemy OI list (the damage ledger's
    static qualifier-3 presence). The stationary channel OIs are added to the
    candidate set so the red-line chain is documented and explicitly flagged, not
    silently skipped. ``encounter_carriers`` defaults to the known live anchors.
    """
    encounter_carriers = KNOWN_ENCOUNTER_CARRIERS if encounter_carriers is None else encounter_carriers
    resources = list(resources)
    result = []
    with GameFile(dat_path) as game:
        for resource in resources:
            frame = next(game.frames([resource], include_instances=True))
            candidates = set(enemy_ois_by_resource.get(resource, ()))
            candidates.update(encounter_carriers.get(resource, ()))
            candidates.update(STATIONARY_CHANNEL_OIS)
            result.append(catalog_resource(frame, resource, candidates,
                                           encounter_carriers.get(resource, ())))
    return {'schema': SCHEMA, 'dat_sha256': DAT_SHA256,
            'stationary_channel_ois': sorted(STATIONARY_CHANNEL_OIS),
            'activation': 'offline_catalog_only_never_promoted',
            'resources': result}


def load_enemy_candidates(damage_entries_path):
    """Read the authoritative per-resource enemy presence from the damage ledger."""
    import json
    with open(damage_entries_path, encoding='utf-8') as handle:
        data = json.load(handle)
    return {int(resource): list(ois)
            for resource, ois in data['enemy_oi_present_per_resource'].items()}


def main():
    import argparse
    import json
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dat', type=Path, default=root / 'Blood root.dat')
    parser.add_argument('--damage-entries', type=Path,
                        default=root / '_dev' / 'qoder' / 'm2-damage' / 'damage-entries.json')
    parser.add_argument('--output', type=Path,
                        default=root / '_dev' / 'qoder' / 'm22-projectiles' / 'family-attack-catalog.json')
    args = parser.parse_args()
    candidates = load_enemy_candidates(args.damage_entries)
    catalog = build_catalog(args.dat, candidates)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(catalog, ensure_ascii=True, allow_nan=False, indent=1),
                           encoding='utf-8')
    total = sum(len(r['carriers']) for r in catalog['resources'])
    ok = sum(c['status'] == 'ok' for r in catalog['resources'] for c in r['carriers'])
    blocked = sum(c['status'] == 'blocked' for r in catalog['resources'] for c in r['carriers'])
    print(json.dumps({'output': str(args.output), 'carriers': total, 'ok': ok, 'blocked': blocked}))


if __name__ == '__main__':
    main()