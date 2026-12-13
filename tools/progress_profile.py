"""Prove the native save-grid's numeric columns from original event expressions.

These are serialization sources, not a claim that every saved global is shared
between independently equipped players. No input, native calls or writes.
"""
import struct
from tools.global_values import read_exact, owner_chain

COLUMN_KEYS = {1: 'switches', 2: 'globals', 3: 'warps', 4: 'markers', 5: 'status'}


def save_columns(groups):
    columns = {}; grids = set()
    for group in groups:
        for action in group['actions']:
            if (action['type'], action['opcode']) != (61, 88):
                continue
            params = action['parameters']
            if len(params) != 3:
                continue
            col = params[1].get('expression', {}).get('tokens', [])
            if len(col) != 1 or 'integer' not in col[0]:
                continue
            rhs = params[2].get('expression', {}).get('tokens', [])
            if len(rhs) < 4 or (rhs[0]['type'], rhs[0]['opcode']) != (-1, 4):
                continue  # Native Str$(numeric source), never AltString ownership.
            source = rhs[1]; column = col[0]['integer']
            if column not in COLUMN_KEYS: continue
            if (source['type'], source['opcode']) == (-1, 2):
                if column != 2: continue
                oi = None
            elif source['type'] == 2 and source['opcode'] == 30 and 0 <= source.get('oi', 0x8000) < 0x8000:
                if column == 2: continue
                oi = source['oi']
            else:
                continue
            # Dynamic index must be the original save-loop index, not another
            # expression that happens to reference the same object.
            tail = rhs[2:]
            if not any(t['type'] == -1 and t['opcode'] == 46 for t in tail):
                continue
            if not any(t.get('string') in ('リストセーブ', 'リストマーカーセーブ') for t in tail):
                continue
            key = COLUMN_KEYS[column]
            if key in columns and columns[key] != oi:
                raise ValueError('conflicting native save serialization columns')
            columns[key] = oi; grids.add(action['oi'])
    if (set(columns) != set(COLUMN_KEYS.values()) or len(grids) != 1
            or columns['globals'] is not None or columns['warps'] != 1452
            or columns['markers'] != 1986 or columns['status'] != 1597
            or columns['switches'] not in (1806,2186,2542,3148,3378)):
        raise ValueError('original five-column save serialization does not match the pinned profile')
    return columns


def configuration(process, runheader, members, groups):
    columns = save_columns(groups)
    records = []
    for key, oi in columns.items():
        if oi is None: continue
        matches = [o for o in members if o['oi'] == oi]
        if len(matches) != 1:
            raise ValueError('ambiguous native save-data object: ' + str(oi))
        records.append({'key': key, 'record': matches[0]})
    app, = struct.unpack('<I', read_exact(process, runheader + 0x18, 4))
    owner = owner_chain(process, app)[-1]
    if not 1 <= owner['count'] <= 8192:
        raise ValueError('native numeric globals exceed progress bound')
    return {'columns': columns, 'objects': records, 'global_owner': owner['app'],
            'global_count': owner['count']}
