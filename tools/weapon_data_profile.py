"""Bounded manifest for the 335-group weapon data closure.

The original weapon data root 1513 is not the attack constructor; it is the
local character's weapon-data tree. A runtime that wants the full closure must
pass 335 exact member offsets to NativeEventDomain and use the expanded limits.
This module validates that closure against the pinned extraction and emits a
portable manifest. It does not execute the tree.
"""

from hashlib import sha256
import json
from pathlib import Path

SCHEMA = 'bloodroot.weapon_data_scope.v1'
WEAPON_DATA_ROOT = 1513
WEAPON_GROUP_COUNT = 335


def load_scope(path):
    data = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if not isinstance(data, dict) or set(data) != {'groups'}:
        raise ValueError('weapon data scope must contain only groups')
    groups = data['groups']
    if not isinstance(groups, dict) or len(groups) != WEAPON_GROUP_COUNT:
        raise ValueError('weapon data group count changed')
    rows = []
    for key, row in groups.items():
        if not isinstance(key, str) or not key.isdigit():
            raise ValueError('weapon data group index is not decimal')
        number = int(key)
        if not isinstance(row, dict) or 'runtime_offset' not in row or 'size' not in row:
            raise ValueError('invalid weapon data group row')
        offset = row['runtime_offset']
        if type(offset) is not int or offset < 0 or type(row['size']) is not int or row['size'] < 1:
            raise ValueError('invalid weapon data group offset/size')
        rows.append({'group': number, 'runtime_offset': offset, 'size': row['size'],
                     'flags': row.get('flags', 0)})
    rows.sort(key=lambda row: row['runtime_offset'])
    if len({row['runtime_offset'] for row in rows}) != len(rows):
        raise ValueError('duplicate weapon data runtime offset')
    if WEAPON_DATA_ROOT not in {row['group'] for row in rows}:
        raise ValueError('weapon data root group is missing')
    return rows


def compile_manifest(scope_path, boundary_path, dat_path):
    from tools.target_profile import Q3_OIS
    from tools.weapon_profile import EXPANDED_LIMITS, compile_plan

    rows = load_scope(scope_path)
    plan = compile_plan(boundary_path, dat_path, groups=len(rows), actors=16)
    if not plan['expanded'] or plan['limits'] != EXPANDED_LIMITS:
        raise ValueError('weapon closure does not require the expanded domain')
    digest = sha256(json.dumps(rows, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()
    return {'schema': SCHEMA, 'root_group': WEAPON_DATA_ROOT, 'group_count': len(rows),
            'runtime_offsets': [row['runtime_offset'] for row in rows],
            'groups': rows, 'digest': digest,
            'domain': {'members': len(rows), 'actors': 16, 'depth': max(144, len(rows)),
                       'limits': plan['limits']},
            'constructors': plan['constructors'], 'anchors': plan['anchors'],
            'q3_count': len(Q3_OIS)}


def validate_manifest(manifest):
    if not isinstance(manifest, dict) or set(manifest) != {
            'schema', 'root_group', 'group_count', 'runtime_offsets', 'groups', 'digest',
            'domain', 'constructors', 'anchors', 'q3_count'}:
        raise ValueError('invalid weapon manifest')
    if manifest['schema'] != SCHEMA or manifest['root_group'] != WEAPON_DATA_ROOT:
        raise ValueError('weapon manifest belongs to another root')
    if manifest['group_count'] != WEAPON_GROUP_COUNT or len(manifest['groups']) != WEAPON_GROUP_COUNT:
        raise ValueError('weapon manifest group count changed')
    offsets = manifest['runtime_offsets']
    if offsets != sorted(set(offsets)) or len(offsets) != WEAPON_GROUP_COUNT:
        raise ValueError('weapon manifest offsets are not unique and ordered')
    digest = sha256(json.dumps(manifest['groups'], sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()
    if manifest['digest'] != digest:
        raise ValueError('weapon manifest digest failed')
    if manifest['domain']['members'] != WEAPON_GROUP_COUNT or manifest['domain']['actors'] != 16:
        raise ValueError('weapon manifest domain differs')
    if len(manifest['anchors']) != 5 or len(manifest['constructors']) != 9:
        raise ValueError('weapon manifest anchors/constructors changed')
    return manifest
