"""Client-side guard for world-unique reward groups.

When the host owns the switch bank, the client must not run its own chest/item
grant groups. This module selects the 13–14 audited world_unique groups per
resource and resolves their runtime offsets/flags from the pinned DAT. The
native adapter masks exactly those groups on the client and restores them on
cleanup. It does not mask shared doors, consumables or story groups.
"""

import json
from pathlib import Path

from tools.fusion_chunks import GameFile,frame_source
from tools.progress_profile import save_columns

SCHEMA = 'bloodroot.world_fact_guard.v1'
MIN_GROUPS = 13
MAX_GROUPS = 14
CHEST_SCHEMA = 'bloodroot.chest_switches.v1'
DEFAULT_REPORT = Path(__file__).resolve().parent / 'data/reward_inventory.json'


def load_groups(report_path=DEFAULT_REPORT, resource=None):
    if resource is None and isinstance(report_path, int):
        report_path, resource = DEFAULT_REPORT, report_path
    data = json.loads(Path(report_path).read_text(encoding='utf-8-sig'))
    rows = data.get('per_resource')
    if not isinstance(rows, dict) or str(resource) not in rows:
        raise ValueError('reward inventory has no such resource')
    classification = rows[str(resource)].get('by_classification') or {}
    groups = (classification.get('world_unique') or {}).get('groups')
    if not isinstance(groups, list) or not MIN_GROUPS <= len(groups) <= MAX_GROUPS:
        raise ValueError('world_unique group count changed')
    if len(set(groups)) != len(groups) or any(type(group) is not int or group < 0 for group in groups):
        raise ValueError('world_unique group list is invalid')
    return sorted(groups)


def compile_guard(dat_path, report_path, resource, game=None):
    groups = load_groups(report_path, resource)
    with frame_source(dat_path, resource, game) as frame:
        source = frame['events']['groups']
    guards = []
    for group in groups:
        if group >= len(source): raise ValueError('world_unique group is outside the resource')
        row = source[group]
        guards.append({'source_group': group, 'offset': row['runtime_offset'], 'flags': row['flags']})
    if len({row['offset'] for row in guards}) != len(guards):
        raise ValueError('world_unique runtime offsets are not unique')
    return {'schema': SCHEMA, 'resource': resource, 'group_count': len(guards), 'groups': guards}


def validate_guard(guard):
    if not isinstance(guard, dict) or set(guard) != {'schema', 'resource', 'group_count', 'groups'}:
        raise ValueError('invalid world-fact guard')
    if guard['schema'] != SCHEMA or guard['resource'] not in range(9, 15):
        raise ValueError('world-fact guard belongs to another resource')
    rows = guard['groups']
    if not isinstance(rows, list) or not MIN_GROUPS <= len(rows) <= MAX_GROUPS or guard['group_count'] != len(rows):
        raise ValueError('world-fact guard group count differs')
    previous = -1
    for row in rows:
        if not isinstance(row, dict) or set(row) != {'source_group', 'offset', 'flags'}:
            raise ValueError('invalid world-fact guard row')
        if type(row['source_group']) is not int or row['source_group'] <= previous:
            raise ValueError('world-fact guard is not ordered')
        if type(row['offset']) is not int or row['offset'] < 0 or type(row['flags']) is not int or row['flags'] < 0:
            raise ValueError('invalid world-fact guard offset/flags')
        previous = row['source_group']
    return guard


def _literal_switch_index(param):
    """A code-53 switch cell addressed by a single literal integer, else None.

    Dynamic cells (index read from an actor AV) return None; their indexes are
    still captured because a world-unique gate reads them back as literals.
    """
    tokens = param.get('expression', {}).get('tokens', [])
    if len(tokens) == 1 and tokens[0].get('type') == -1 and tokens[0].get('opcode') == 0 and 'integer' in tokens[0]:
        return tokens[0]['integer']
    return None


def compile_chest_switches(dat_path, report_path, resource, game=None):
    """Audit the per-player chest switches the host mirror must not overwrite.

    Chests are per-player, so the client keeps its own container open-state. The
    excluded set is every literal event-switch cell read or written by this
    resource's audited world_unique chest groups: the literal opened-state writes
    plus the literal gate reads (which name the dynamically-indexed map chests).
    Story/door/lever switches are not world_unique and stay mirrored.
    """
    groups = load_groups(report_path, resource)
    with frame_source(dat_path, resource, game) as frame:
        source = frame['events']['groups']
        switch_oi = save_columns(source)['switches']
        indexes = set()
        dynamic_groups = []
        for number in groups:
            group = source[number]
            has_dynamic = False
            for action in group['actions']:
                if action['type'] == 2 and action['oi'] == switch_oi and action['opcode'] == 31:
                    index = _literal_switch_index(action['parameters'][0])
                    if index is not None:
                        indexes.add(index)
                    else:
                        # Map chests index the switch by system-flag AV0 at runtime.
                        # The host captures the real index when this group creates
                        # its drop item (object-create hook), not via the system
                        # global-set entry, which never sees object AV writes.
                        has_dynamic = True
            if has_dynamic:
                dynamic_groups.append(group['runtime_offset'])
            for condition in group['conditions']:
                if condition['type'] == 2 and condition['oi'] == switch_oi and condition['opcode'] == -27:
                    index = _literal_switch_index(condition['parameters'][0])
                    if index is not None:
                        indexes.add(index)
    ordered = sorted(indexes)
    if not ordered or any(index < 0 or index > 1104 for index in ordered):
        raise ValueError('chest switch indexes outside the event switch bank')
    dynamic_groups = sorted(set(dynamic_groups))
    if len(dynamic_groups) > 16:
        raise ValueError('dynamic chest group list exceeds bound')
    return {'schema': CHEST_SCHEMA, 'resource': resource, 'switch_oi': switch_oi,
            'indexes': ordered, 'dynamic_groups': dynamic_groups}


def validate_chest_switches(profile):
    if not isinstance(profile, dict) or set(profile) != {'schema', 'resource', 'switch_oi', 'indexes', 'dynamic_groups'}:
        raise ValueError('invalid chest switch profile')
    if profile['schema'] != CHEST_SCHEMA or profile['resource'] not in range(9, 15):
        raise ValueError('chest switch profile belongs to another resource')
    if profile['switch_oi'] not in (1806, 2186, 2542, 3148, 3378):
        raise ValueError('chest switch bank belongs to another resource')
    indexes = profile['indexes']
    if (not isinstance(indexes, list) or not indexes
            or any(type(index) is not int or index < 0 or index > 1104 for index in indexes)
            or indexes != sorted(set(indexes))):
        raise ValueError('chest switch indexes are not a bounded ordered set')
    actions = profile['dynamic_groups']
    if (not isinstance(actions, list) or len(actions) > 16
            or any(type(offset) is not int or offset < 0 for offset in actions)
            or actions != sorted(set(actions))):
        raise ValueError('dynamic chest groups are not a bounded ordered set')
    return profile
