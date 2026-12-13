"""Host-owned world-fact bank values for chests, doors, keys and story gates.

The native switch bank is the game's per-resource one-time latch store. This
module keeps a host-side revisioned copy for reconnect/late-join snapshots and
for a future native writer. It transmits only integer values; it never reads or
writes a game process and never touches the original save.
"""

from copy import deepcopy
from hashlib import sha256
import json
from threading import RLock

from .maps import identifier

SCHEMA = 'bloodroot.world_facts.v1'
MAX_INDEX = 1104
MAX_VALUE = 0x7fffffff


def _canonical(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(',', ':'))


def validate_values(values):
    if not isinstance(values, list) or len(values) != MAX_INDEX + 1:
        raise ValueError('world-fact bank must contain 0..1104 values')
    for value in values:
        if type(value) is not int or not 0 <= value <= MAX_VALUE:
            raise ValueError('invalid world-fact value')
    return values


class WorldFacts:
    def __init__(self, world_id):
        self.world_id = identifier(world_id, 'world_id')
        self._maps = {}
        self._lock = RLock()

    def begin(self, map_id, epoch):
        identifier(map_id, 'map_id')
        if type(epoch) is not int or epoch < 0:
            raise ValueError('invalid world-fact epoch')
        with self._lock:
            row = self._maps.get(map_id)
            if row is None or epoch != row['epoch']:
                row = {'epoch': epoch, 'revision': 0, 'tick': -1,
                       'values': [0] * (MAX_INDEX + 1)}
                self._maps[map_id] = row
            return deepcopy(row['values'])

    def publish(self, map_id, epoch, tick, values):
        validate_values(values)
        if type(tick) is not int or tick < 0:
            raise ValueError('invalid world-fact tick')
        with self._lock:
            row = self._maps.get(map_id)
            if row is None or row['epoch'] != epoch:
                raise ValueError('obsolete world-fact epoch')
            if tick < row['tick']:
                raise ValueError('world-fact tick went backwards')
            changed = values != row['values']
            if not changed:
                return {'revision': row['revision'], 'changed': False, 'tick': tick}
            if tick == row['tick']:
                raise ValueError('conflicting world facts at the same tick')
            row['tick'] = tick; row['revision'] += 1; row['values'] = list(values)
            return {'revision': row['revision'], 'changed': True, 'tick': tick}

    def diff(self, map_id, values):
        validate_values(values)
        with self._lock:
            row = self._maps.get(map_id)
            if row is None: raise ValueError('unknown world-fact map')
            return [[index, value] for index, value in enumerate(values) if row['values'][index] != value]

    def view(self, map_id):
        with self._lock:
            row = self._maps.get(map_id)
            if row is None: raise ValueError('unknown world-fact map')
            return {'map_id': map_id, 'epoch': row['epoch'], 'revision': row['revision'],
                    'tick': row['tick'], 'values': list(row['values'])}

    def snapshot(self, map_id):
        view = self.view(map_id)
        payload = {'schema': SCHEMA, 'world_id': self.world_id, **view}
        payload['sha256'] = sha256(_canonical(payload).encode('utf-8')).hexdigest()
        return payload

    def checkpoint(self):
        with self._lock:
            payload = {'schema': SCHEMA, 'world_id': self.world_id,
                       'maps': {map_id: {'epoch': row['epoch'], 'revision': row['revision'],
                                         'tick': row['tick'], 'values': list(row['values'])}
                                for map_id, row in sorted(self._maps.items())}}
            payload['sha256'] = sha256(_canonical(payload).encode('utf-8')).hexdigest()
            return deepcopy(payload)

    @classmethod
    def restore(cls, snapshot):
        data = json.loads(json.dumps(snapshot))
        if not isinstance(data, dict) or set(data) != {'schema', 'world_id', 'maps', 'sha256'}:
            raise ValueError('invalid world-fact checkpoint')
        if data['schema'] != SCHEMA:
            raise ValueError('unsupported world-fact checkpoint schema')
        unsigned = {key: data[key] for key in data if key != 'sha256'}
        if data['sha256'] != sha256(_canonical(unsigned).encode('utf-8')).hexdigest():
            raise ValueError('world-fact checkpoint checksum failed')
        result = cls(data['world_id'])
        if not isinstance(data['maps'], dict):
            raise ValueError('invalid world-fact map table')
        for map_id, row in data['maps'].items():
            identifier(map_id, 'map_id')
            if not isinstance(row, dict) or set(row) != {'epoch', 'revision', 'tick', 'values'}:
                raise ValueError('invalid world-fact map row')
            if type(row['epoch']) is not int or row['epoch'] < 0 or type(row['revision']) is not int or row['revision'] < 0:
                raise ValueError('invalid world-fact version')
            if type(row['tick']) is not int or row['tick'] < -1:
                raise ValueError('invalid world-fact tick')
            validate_values(row['values'])
            result._maps[map_id] = {'epoch': row['epoch'], 'revision': row['revision'],
                                    'tick': row['tick'], 'values': list(row['values'])}
        return result
