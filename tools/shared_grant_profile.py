"""Host pickup grants that the client must receive while world facts are on.

A unique chest opens once: the client masks that group and mirrors the switch,
so its own pickup never runs. This profile is the numeric add/set list from the
switch-latching event tree. Absorption, story, currency and chance/keyboard
gates stay out. Subtracts stay out. The boss skill is not in this list: that
object is created only while story global 499 is still 3, so the client keeps
its own dialogue instead of copying the host's advance.

Permanent map rights are a separate audited OC-default allowlist. They are
backfilled from owned globals by step(), never by widening the pickup hooks.
"""
import struct
from pathlib import Path

from tools.character_profile import expression, literal
from tools.fusion_chunks import GameFile, chunks, decode, global_write, inflate
from tools.progress_profile import save_columns

SCHEMA = 'bloodroot.shared_grant.v1'
# Story, currency, the debug gate, and the absorption reward indexes.
# 355 is a character skill cell and is not an absorption writer.
DENIED = frozenset({
    15, 45, 46, 47, 61, 91, 499, 500, 501,
    351, 353, 354, 356, 357, 358, 362, 363, 364, 365, 366, 367, 368,
})
# Dynamic indexes are resolved on the host by watching only these cells.
ALLOW = frozenset(set(range(1399, 1549)) | {2, 50, 51, 96, 489})
ENTRIES = {
    3: 0x42350, 5: 0x425F0,
    27: 0x421D0, 28: 0x42260, 29: 0x42240, 30: 0x42300,
    31: 0x42430, 32: 0x424E0, 33: 0x42480, 34: 0x42560,
}
MAX_ACTIONS = 4096
# Audited numbered map chests: OC.AV1 is the one-based item/global key.
# OI2244 (189地図) is NOT a permanent map: AV1=1401 is ordinary inventory.
MAP_ITEM_KEYS = {1968: 1800, 1971: 1805, 1972: 1806,
                 2641: 1820, 2642: 1821, 2643: 1822, 2644: 1823, 2645: 1824}
MAP_INDICES = tuple(sorted(key - 1 for key in MAP_ITEM_KEYS.values()))


def _map_display_indices(groups):
    """Verify the M display's code-52 reads, generation keys and loop bounds.

    Resource 9 groups 25601..25608 / 25721..25722 (same logic on all maps):
    AV0=G19-10, AV3=LoopIndex(地図生成), read 1800+AV0*10+AV3.
    Code-52 compare and dynamic pickup writes both address expression-1;
    pinned EXE 0x441b60 / shared resolver 0x442150, also documented in
    inventory_loop_profile.py. The display domain is NOT the grant allowlist.
    """
    generator = 1967
    target = ['add', ['add', ['number', 1800],
                      ['mul', ['value', generator, 0], ['number', 10]]],
              ['value', generator, 3]]
    assignments = {0: ['sub', ['global', 19], ['number', 10]],
                   3: ['loop_index', ['string', '地図生成']]}
    assigned, visibility, loops = set(), set(), {}
    for group in groups:
        for action in group['actions']:
            ps = action['parameters']
            if action['type'] == 2 and action['oi'] == generator and action['opcode'] in (31, 32, 33):
                index = ps[0].get('index')
                if index in assignments:
                    if action['opcode'] != 31 or expression(ps[1], {generator}) != assignments[index]:
                        raise ValueError('map display key assignment changed')
                    assigned.add(index)
            if action['type'] == -1 and action['opcode'] == 14 and literal(ps[0]) == '地図生成':
                guards = [c for c in group['conditions'] if c['type'] == -1 and c['opcode'] == -28
                          and c['parameters'][0].get('index') == 19]
                if len(guards) != 1 or guards[0]['parameters'][1]['expression']['comparison'] != 0:
                    raise ValueError('map generation has no exact resource guard')
                key, count = literal(guards[0]['parameters'][1]), literal(ps[1])
                if type(key) is not int or type(count) is not int or key in loops:
                    raise ValueError('map generation bounds are ambiguous')
                loops[key] = count
        for condition in group['conditions']:
            ps = condition['parameters']
            if condition['type'] != -1 or condition['opcode'] != -8 or ps[0]['code'] != 52:
                continue
            tokens = ps[0].get('expression', {}).get('tokens', [])
            if not any(t.get('oi') == generator for t in tokens):
                continue
            if expression(ps[0], {generator}) != target:
                raise ValueError('map display global expression changed')
            comparison, value = ps[1]['expression']['comparison'], literal(ps[1])
            show = 27 if (comparison, value) == (4, 1) else 26 if (comparison, value) == (0, 0) else None
            if show is None or not any(a['type'] == 2 and a['oi'] == generator and a['opcode'] == show
                                       for a in group['actions']):
                raise ValueError('map display ownership condition changed')
            visibility.add(show)
    if assigned != {0, 3} or visibility != {26, 27} or loops != {10: 7, 11: 2, 12: 5, 13: 5, 14: 8, 15: 5}:
        raise ValueError('map display proof is incomplete')
    return {1799 + (key - 10) * 10 + slot for key, count in loops.items() for slot in range(count)}


def _map_indices(game, groups):
    """Derive only audited permanent rights from the application OC defaults."""
    audited = {**MAP_ITEM_KEYS, 2244: 1401}
    candidates = {oi for oi, obj in game.objects.items()
                  if obj['type'] == 2 and obj['name'][:1].isdigit() and '地図' in obj['name']}
    if candidates != set(audited):
        raise ValueError('map item audit differs from the DAT')
    by_kind = {item.kind: item for item in game.items}
    offsets = decode(game.data, by_kind[0x2257], game.table, game.build)
    blob = decode(game.data, by_kind[0x2256], game.table, game.build)
    indices = []
    for oi, key in audited.items():
        if len(offsets) % 4 or (oi + 1) * 4 > len(offsets):
            raise ValueError('map item OC offset is missing')
        start, = struct.unpack_from('<I', offsets, oi * 4)
        end = struct.unpack_from('<I', offsets, (oi + 1) * 4)[0] if (oi + 2) * 4 <= len(offsets) else len(blob)
        if not 0 <= start < start + 8 <= end <= len(blob):
            raise ValueError('map item OC bounds are invalid')
        size, compressed = struct.unpack_from('<II', blob, start)
        if compressed != end - start - 8:
            raise ValueError('map item OC compressed length differs')
        oc = inflate(blob[start + 8:end], size)
        if len(oc) < 0x40 or struct.unpack_from('<I', oc)[0] != len(oc):
            raise ValueError('map item OC header is invalid')
        offset, = struct.unpack_from('<H', oc, 0x26)
        if not 0x28 <= offset <= len(oc) - 2:
            raise ValueError('map item initial values are missing')
        count, = struct.unpack_from('<H', oc, offset)
        if not 3 <= count <= 1024 or offset + 2 + count * 4 > len(oc):
            raise ValueError('map item initial values exceed the OC')
        values = struct.unpack_from('<%di' % count, oc, offset + 2)
        qualifiers = struct.unpack_from('<8h', oc, 20)
        if values[1] != key or values[2] != 16 or not {26, 83}.issubset(qualifiers):
            raise ValueError('map item initial key or pickup qualifiers changed')
        if oi in MAP_ITEM_KEYS:
            indices.append(values[1] - 1)
    indices.sort()
    if tuple(indices) != MAP_INDICES or not set(indices).issubset(_map_display_indices(groups)):
        raise ValueError('map item keys are not proven M display rights')
    return indices


def _event_program(game, resource):
    index = 0
    for item in game.items:
        if item.kind != 0x3333:
            continue
        if index == resource:
            children = {child.kind: child for child in chunks(game.data, item.payload, item.end)}
            if 0x333D not in children:
                raise ValueError('shared grant resource has no event program')
            return decode(game.data, children[0x333D], game.table, game.build)
        index += 1
    raise ValueError('shared grant resource is missing')


def _depth(raw, group):
    offset = group['offset']
    if offset < 0 or offset + 14 > len(raw):
        raise ValueError('shared grant group header is outside the event program')
    depth = struct.unpack_from('<h', raw, offset + 12)[0]
    if not 0 <= depth <= 64:
        raise ValueError('shared grant group depth is outside the editor tree')
    return depth


def _blocked(group):
    for condition in group['conditions']:
        if condition['type'] in (-6, -7):
            return True
        if condition['type'] == -1 and condition['opcode'] == -26:
            return True
        if _mentions_global(condition, 91):
            return True
    return False


def _mentions_global(event, index):
    write = global_write(event)
    if write is not None and write['index'] == index:
        return True
    for param in event['parameters']:
        if param.get('index') == index:
            return True
        tokens = param.get('expression', {}).get('tokens', [])
        for token in tokens:
            if token.get('global_index') == index:
                return True
        # Compare-global stores a one-based index as its first integer token.
        if event['type'] == -1 and event['opcode'] == -8:
            integers = [token['integer'] for token in tokens if 'integer' in token]
            if integers and integers[0] == index + 1:
                return True
    return False


def _latches(group, switch_oi):
    return any(action['type'] >= 0 and action['oi'] == switch_oi and action['opcode'] == 31
               for action in group['actions'])


def _actions(group):
    rows = []
    for action in group['actions']:
        write = global_write(action)
        if write is None or write['operation'] not in ('add', 'set'):
            continue
        if write['opcode'] not in ENTRIES:
            continue
        index = write['index']
        if index is not None and index in DENIED:
            continue
        if index is None and write['index_mode'] != 'direct' and write['index_mode'] != 'one_based_expression':
            continue
        rows.append({'offset': action['runtime_offset'], 'opcode': write['opcode'],
                     'operation': write['operation'], 'index': index, 'entry': ENTRIES[write['opcode']]})
    return rows


def compile_grants(dat_path, resource, game=None):
    """Compile one resource from the pinned DAT. Cached by the static profile store."""
    if type(resource) is not int or not 9 <= resource <= 14:
        raise ValueError('shared grant resource is outside gameplay')
    if game is None:
        with GameFile(Path(dat_path)) as raw:
            return _compile(raw, resource)
    # Borrow the cached parsed frame for structure; open the container only for
    # the raw object-common banks and event program this compiler audits.
    frame = next(game.frames([resource], copy=False))
    with game.raw_game() as raw:
        return _compile(raw, resource, frame=frame)


def _compile(game, resource, frame=None):
    if frame is None:
        frame = next(game.frames([resource]))
    if frame['index'] != resource:
        raise ValueError('shared grant frame does not match the resource')
    groups = frame['events']['groups']
    switch_oi = save_columns(groups)['switches']
    raw = _event_program(game, resource)
    actions = []
    stack = []
    for number, group in enumerate(groups):
        depth = _depth(raw, group)
        while stack and stack[-1][0] >= depth:
            stack.pop()
        inherited = any(item[1] for item in stack)
        latched = _latches(group, switch_oi) and not _blocked(group)
        if (inherited or latched) and not _blocked(group):
            for row in _actions(group):
                row['source_group'] = number
                actions.append(row)
        stack.append((depth, inherited or latched))
    actions.sort(key=lambda row: row['offset'])
    if len(actions) > MAX_ACTIONS:
        raise ValueError('shared grant action list exceeds the runtime bound')
    offsets = [row['offset'] for row in actions]
    if len(set(offsets)) != len(offsets):
        raise ValueError('shared grant action offsets are not unique')
    entries = sorted({row['entry'] for row in actions})
    return {'schema': SCHEMA, 'resource': resource, 'switch_oi': switch_oi,
            'denied': sorted(DENIED), 'allow': sorted(ALLOW), 'entries': entries,
            'actions': actions, 'map_indices': _map_indices(game, groups)}


def validate_grants(profile):
    if not isinstance(profile, dict):
        raise ValueError('invalid shared grant profile')
    expected = {'schema', 'resource', 'switch_oi', 'denied', 'allow', 'entries', 'actions', 'map_indices'}
    if set(profile) != expected or profile['schema'] != SCHEMA:
        raise ValueError('invalid shared grant profile')
    if profile['resource'] not in range(9, 15) or profile['switch_oi'] not in (1806, 2186, 2542, 3148, 3378):
        raise ValueError('shared grant profile belongs to another resource')
    if profile['denied'] != sorted(DENIED) or profile['allow'] != sorted(ALLOW):
        raise ValueError('shared grant allow/deny list changed')
    maps = profile['map_indices']
    if (not isinstance(maps, list) or any(type(index) is not int for index in maps)
            or maps != list(MAP_INDICES)):
        raise ValueError('shared grant permanent map indices changed')
    actions = profile['actions']
    if not isinstance(actions, list) or len(actions) > MAX_ACTIONS:
        raise ValueError('shared grant action list exceeds the runtime bound')
    previous = -1
    seen = set()
    for row in actions:
        if not isinstance(row, dict) or set(row) != {'offset', 'opcode', 'operation', 'index', 'entry', 'source_group'}:
            raise ValueError('invalid shared grant action')
        if type(row['offset']) is not int or row['offset'] <= previous or row['offset'] in seen:
            raise ValueError('shared grant actions are not ordered')
        if row['operation'] not in ('add', 'set') or row['opcode'] not in ENTRIES or row['entry'] != ENTRIES[row['opcode']]:
            raise ValueError('shared grant action entry differs')
        if row['index'] is not None and (type(row['index']) is not int or row['index'] in DENIED or row['index'] < 0):
            raise ValueError('shared grant action index is denied')
        if type(row['source_group']) is not int or row['source_group'] < 0:
            raise ValueError('shared grant source group is invalid')
        seen.add(row['offset'])
        previous = row['offset']
    if profile['entries'] != sorted({row['entry'] for row in actions}):
        raise ValueError('shared grant entries differ from the actions')
    return profile


def host_grant(payload, session):
    """Return a coordinator command, or None when the message must be ignored.

    A bad grant is dropped. It must not become a session-ending probe error.
    The host epoch is not required to still be current: the pickup may be
    drained while that map is already being left, and the numbers are global.
    """
    if not isinstance(payload, dict) or not isinstance(session, str) or not session:
        return None
    if payload.get('session_id') != session or type(payload.get('epoch')) is not int or payload['epoch'] < 1:
        return None
    resource = payload.get('resource')
    if resource not in range(9, 15):
        return None
    command_id = payload.get('command_id')
    operation = payload.get('operation')
    index = payload.get('index')
    before, after, delta = payload.get('before'), payload.get('after'), payload.get('delta')
    if not isinstance(command_id, str) or not command_id.startswith('grant:') or len(command_id) > 160:
        return None
    if operation not in ('add', 'set') or type(index) is not int or index < 0 or index > 8191 or index in DENIED:
        return None
    if type(before) is not int or type(after) is not int or type(delta) is not int:
        return None
    if not 0 <= before <= 2147483647 or not 0 <= after <= 2147483647 or not 1 <= delta <= 2147483647:
        return None
    if after != before + delta:
        return None
    if command_id.startswith('grant:map:') or index in MAP_INDICES:
        if (index not in MAP_INDICES or command_id != 'grant:map:%d' % index
                or operation != 'set' or (before, after, delta) != (0, 1, 1)
                or payload.get('source_group', False) is not None):
            return None
    source_group = payload.get('source_group')
    if type(source_group) is not int or source_group < 0:
        source_group = None
    return {'session_id': session, 'resource': resource, 'command_id': command_id,
            'index': index, 'operation': operation, 'before': before, 'after': after, 'delta': delta,
            'source_group': source_group}
