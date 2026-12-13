"""Static weapon-constructor and five-anchor requirements.

The current route keeps each player's original weapon tree, so the host only
needs to construct P2's attack instances. The constructor boundary report is
40 groups and nine creation families; the weapon data root 1513 is 335 groups.
Five runtime anchors (703/777/778/833/834) must be private P2 instances; this
module extracts their edit-time templates from the pinned DAT and reports the
domain capacity needed for a family.

No game process is read. This is a planning input for the native adapter.
"""

import json
from pathlib import Path

ANCHORS = (
    {'oi': 703, 'name': 'Platform Movement object', 'role': 'movement'},
    {'oi': 777, 'name': 'ｂ武器エフェクト', 'role': 'weapon_effect'},
    {'oi': 778, 'name': 'ｂ武器判定', 'role': 'weapon_hitbox'},
    {'oi': 833, 'name': 'しゃがみ武エフェクト', 'role': 'crouch_effect'},
    {'oi': 834, 'name': 'ｂ武器判定 2', 'role': 'weapon_hitbox_2'},
)
CONSTRUCTOR_ROOT = 3963
WEAPON_DATA_ROOT = 1513
DEFAULT_LIMITS = {'members': 128, 'actors': 128, 'depth': 144}
EXPANDED_LIMITS = {'members': 512, 'actors': 64, 'depth': 512}


def load_boundary(path):
    data = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if data.get('frame_resource') != 9 or data.get('root_group') != CONSTRUCTOR_ROOT:
        raise ValueError('weapon constructor boundary belongs to another build/resource')
    if len(data.get('member_groups') or []) != 40:
        raise ValueError('weapon constructor member count changed')
    if len(data.get('native_constructors') or []) != 9:
        raise ValueError('weapon constructor family count changed')
    unresolved = {row['oi']: row['name'] for row in data.get('unresolved_actors') or []}
    if set(unresolved) != {anchor['oi'] for anchor in ANCHORS}:
        raise ValueError('unresolved anchor set changed')
    for anchor in ANCHORS:
        if unresolved[anchor['oi']] != anchor['name']:
            raise ValueError('anchor identity changed: %d' % anchor['oi'])
    return data


def anchor_templates(dat_path, resource=9):
    """Return the first edit-time placement of each private anchor."""
    from tools.fusion_chunks import GameFile
    found = {}
    with GameFile(Path(dat_path)) as game:
        frame = next(game.frames([resource], include_instances=True))
        for item in frame['instances']:
            anchor = next((row for row in ANCHORS if row['oi'] == item['oi']), None)
            if anchor is None or anchor['oi'] in found:
                continue
            found[anchor['oi']] = {'oi': anchor['oi'], 'name': anchor['name'], 'role': anchor['role'],
                                   'handle': item['handle'], 'layer': item['layer'],
                                   'x': item.get('x'), 'y': item.get('y')}
    missing = [anchor['oi'] for anchor in ANCHORS if anchor['oi'] not in found]
    if missing:
        raise ValueError('anchor template missing from resource: ' + ','.join(map(str, missing)))
    return [found[anchor['oi']] for anchor in ANCHORS]


def compile_plan(boundary_path, dat_path, groups=335, actors=16):
    boundary = load_boundary(boundary_path)
    if type(groups) is not int or not 1 <= groups <= 1024:
        raise ValueError('invalid group requirement')
    if type(actors) is not int or not 1 <= actors <= 256:
        raise ValueError('invalid actor requirement')
    required = {'members': groups, 'actors': actors, 'depth': max(144, groups)}
    if groups <= DEFAULT_LIMITS['members'] and actors <= DEFAULT_LIMITS['actors']:
        limits = dict(DEFAULT_LIMITS)
    else:
        limits = dict(EXPANDED_LIMITS)
    if groups > limits['members'] or actors > limits['actors'] or required['depth'] > limits['depth']:
        raise ValueError('weapon family does not fit even the expanded event domain')
    templates = anchor_templates(dat_path, boundary['frame_resource'])
    return {'schema': 'bloodroot.weapon_plan.v1', 'constructor_root': CONSTRUCTOR_ROOT,
            'weapon_data_root': WEAPON_DATA_ROOT, 'family_groups': groups,
            'actors': actors, 'required': required, 'limits': limits,
            'expanded': limits != DEFAULT_LIMITS,
            'constructors': boundary['native_constructors'],
            'anchors': templates,
            'global_reads': boundary['global_references'],
            'blockers': boundary['blockers']}
