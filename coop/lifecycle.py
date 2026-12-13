"""Host-authoritative enemy lifecycle for a shared encounter.

The host is the only writer of spawn, pose, health, phase, death, corpse and
absorption state. Every mutation is revisioned and every destructive command is
idempotent, so a retransmitted packet, a late joiner or a reconnect cannot
create a second death, a second corpse or a second absorption grant.

This module never touches the game. A native adapter feeds verified reads here
and applies the returned plans on the game thread. HP scaling is applied once
per (entity, phase, epoch) at registration/phase change; callers must not also
halve native damage.
"""

from copy import deepcopy
from hashlib import sha256
import json
import math
from threading import RLock

from .maps import identifier, json_copy

SCHEMA = 'bloodroot.enemy_lifecycle.v1'
STATES = ('alive', 'dead', 'corpse', 'absorbed', 'expired')
PLAYERS = ('p1', 'p2')
MAX_ENTITIES = 4096
MAX_COMMANDS = 65536


def _int(value, name, minimum=0, maximum=32767):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError('invalid ' + name)
    return value


def _hp(value, name, minimum=0):
    if type(value) not in (int, float) or not math.isfinite(value) or not minimum <= value <= 1_000_000_000:
        raise ValueError('invalid ' + name)
    return value


def _factor(value):
    if type(value) not in (int, float) or value not in (1, 2):
        raise ValueError('encounter scaling supports one or two players')
    return value


def _canonical(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(',', ':'))


class EnemyLifecycle:
    """One host-owned lifecycle table, optionally checkpointed.

    Map identity and population epoch are supplied by the native adapter; this
    module refuses an obsolete epoch instead of silently reviving a population.
    """

    def __init__(self, world_id):
        self.world_id = identifier(world_id, 'world_id')
        self._lock = RLock()
        self._maps = {}
        self._commands = {}
        self._command_order = []

    def _map(self, map_id):
        identifier(map_id, 'map_id')
        row = self._maps.get(map_id)
        if row is None:
            row = self._maps[map_id] = {'epoch': 0, 'revision': 0, 'entities': {}}
        return row

    def _require_epoch(self, map_id, epoch):
        _int(epoch, 'population epoch', 0, 1_000_000)
        row = self._map(map_id)
        if epoch != row['epoch']:
            raise ValueError('obsolete enemy population epoch')
        return row

    def epoch(self, map_id):
        return self._map(map_id)['epoch']

    def begin_epoch(self, map_id, epoch):
        """Start or restore one population epoch without touching old rows."""
        identifier(map_id, 'map_id')
        _int(epoch, 'population epoch', 0, 1_000_000)
        with self._lock:
            row = self._map(map_id)
            if epoch == row['epoch']:
                return row['epoch']
            if epoch != row['epoch'] + 1:
                raise ValueError('population epochs must advance by one')
            row['epoch'] = epoch
            row['entities'].clear()
            row['revision'] = 0
            return epoch

    def advance_epoch(self, map_id, cause):
        """Invalidate the current population and return its replacement epoch."""
        if not isinstance(cause, str) or not cause or len(cause) > 2048 or '\0' in cause:
            raise ValueError('invalid population cause')
        with self._lock:
            row = self._map(map_id)
            row['epoch'] += 1
            row['entities'].clear()
            row['revision'] = 0
            return row['epoch']

    def register(self, map_id, epoch, entity_id, oi, spawn_generation, max_hp,
                 current_hp, phase_id, x, y, layer, factor=1):
        """Register one spawn exactly once per (map, epoch, entity_id).

        Registration is the source point for durability: when the encounter has
        two players the verified maximum and current HP are multiplied here,
        together with the phase identity. Repeating the same registration is a
        no-op and returns created=False instead of scaling twice.
        """
        identifier(entity_id, 'entity_id')
        identifier(phase_id, 'phase_id')
        _int(oi, 'enemy oi', 0, 32767)
        _int(spawn_generation, 'spawn generation', 0, 2**31 - 1)
        _int(layer, 'enemy layer', 0, 31)
        for value, name in ((x, 'enemy x'), (y, 'enemy y')):
            if type(value) is not int or not -10_000_000 <= value <= 10_000_000:
                raise ValueError('invalid ' + name)
        maximum = _hp(max_hp, 'verified maximum', 1)
        current = _hp(current_hp, 'current HP')
        if current > maximum:
            raise ValueError('current HP exceeds verified maximum')
        factor = _factor(factor)
        with self._lock:
            row = self._require_epoch(map_id, epoch)
            if len(row['entities']) >= MAX_ENTITIES:
                raise ValueError('enemy lifecycle exceeds its entity bound')
            old = row['entities'].get(entity_id)
            if old is not None:
                if (old['oi'], old['spawn_generation'], old['phase_id']) != (oi, spawn_generation, phase_id):
                    raise ValueError('enemy identity changed for an existing entity')
                return {'created': False, 'entity': self._view_row(old), 'revision': row['revision']}
            maximum = maximum * factor
            current = current * factor
            entity = {
                'entity_id': entity_id, 'oi': oi, 'spawn_generation': spawn_generation,
                'phase_id': phase_id, 'base_maximum': _hp(max_hp, 'base maximum', 1),
                'maximum': maximum, 'hp': current, 'factor': factor,
                'x': x, 'y': y, 'layer': layer, 'state': 'alive' if current > 0 else 'dead',
                'revision': 0, 'death_command': None, 'absorb_command': None, 'consumed_by': None,
            }
            row['entities'][entity_id] = entity
            self._touch(row, entity)
            return {'created': True, 'entity': self._view_row(entity), 'revision': row['revision']}

    def _touch(self, row, entity):
        row['revision'] += 1
        entity['revision'] = row['revision']

    def _entity(self, map_id, epoch, entity_id):
        identifier(entity_id, 'entity_id')
        row = self._require_epoch(map_id, epoch)
        entity = row['entities'].get(entity_id)
        if entity is None:
            raise ValueError('unknown enemy entity in this population')
        return row, entity

    def _remember(self, map_id, epoch, command_id, request, result):
        identifier(command_id, 'command_id')
        key = (map_id, epoch, command_id)
        old = self._commands.get(key)
        if old is not None:
            if old['request'] != request:
                raise ValueError('command ID reused for a different enemy mutation')
            return deepcopy(old['result']), True
        if len(self._command_order) >= MAX_COMMANDS:
            oldest = self._command_order.pop(0)
            self._commands.pop(oldest, None)
        value = {'request': request, 'result': json_copy(result)}
        self._commands[key] = value
        self._command_order.append(key)
        return deepcopy(value['result']), False

    def _store_result(self, map_id, epoch, command_id, request, result):
        key = (map_id, epoch, command_id)
        if key in self._commands:
            self._commands[key]['result'] = json_copy(result)

    def damage(self, map_id, epoch, entity_id, command_id, amount):
        """Apply one host-validated damage command exactly once."""
        _hp(amount, 'damage', 1)
        if amount > 1_000_000:
            raise ValueError('damage exceeds bound')
        with self._lock:
            request = _canonical({'op': 'damage', 'entity': entity_id, 'amount': amount})
            prior, duplicate = self._remember(map_id, epoch, command_id, request, {'pending': True})
            if duplicate and not prior.get('pending'):
                return prior
            row, entity = self._entity(map_id, epoch, entity_id)
            if entity['state'] != 'alive':
                result = {'applied': False, 'reason': 'not_alive', 'entity': self._view_row(entity),
                          'revision': row['revision']}
                self._store_result(map_id, epoch, command_id, request, result)
                return result
            before = entity['hp']
            after = max(0, before - amount)
            entity['hp'] = after
            killed = after <= 0
            if killed:
                entity['state'] = 'dead'
                entity['death_command'] = command_id
            self._touch(row, entity)
            result = {'applied': True, 'killed': killed, 'before': before, 'after': after,
                      'damage': amount, 'entity': self._view_row(entity), 'revision': row['revision']}
            self._store_result(map_id, epoch, command_id, request, result)
            return result

    def scripted_kill(self, map_id, epoch, entity_id, command_id):
        """Authoritative non-damage death (script/void), exactly once."""
        with self._lock:
            request = _canonical({'op': 'scripted_kill', 'entity': entity_id})
            prior, duplicate = self._remember(map_id, epoch, command_id, request, {'pending': True})
            if duplicate and not prior.get('pending'):
                return prior
            row, entity = self._entity(map_id, epoch, entity_id)
            if entity['state'] != 'alive':
                result = {'applied': False, 'reason': 'not_alive', 'entity': self._view_row(entity)}
                self._store_result(map_id, epoch, command_id, request, result)
                return result
            entity['hp'] = 0
            entity['state'] = 'dead'
            entity['death_command'] = command_id
            self._touch(row, entity)
            result = {'applied': True, 'entity': self._view_row(entity), 'revision': row['revision']}
            self._store_result(map_id, epoch, command_id, request, result)
            return result

    def mark_corpse(self, map_id, epoch, entity_id, command_id):
        """Publish the absorbable corpse once; dead is required."""
        with self._lock:
            request = _canonical({'op': 'corpse', 'entity': entity_id})
            prior, duplicate = self._remember(map_id, epoch, command_id, request, {'pending': True})
            if duplicate and not prior.get('pending'):
                return prior
            row, entity = self._entity(map_id, epoch, entity_id)
            if entity['state'] == 'corpse':
                result = {'applied': False, 'reason': 'already_corpse', 'entity': self._view_row(entity)}
            elif entity['state'] != 'dead':
                raise ValueError('only a dead enemy can become a corpse')
            else:
                entity['state'] = 'corpse'
                self._touch(row, entity)
                result = {'applied': True, 'entity': self._view_row(entity), 'revision': row['revision']}
            self._store_result(map_id, epoch, command_id, request, result)
            return result

    def absorb(self, map_id, epoch, entity_id, command_id, player):
        """Consume one corpse exactly once for the world.

        The skill accumulator is per character and is a separate ledger; this
        method only guarantees that the corpse cannot be consumed twice.
        """
        if player not in PLAYERS:
            raise ValueError('unsupported player identity')
        with self._lock:
            request = _canonical({'op': 'absorb', 'entity': entity_id, 'player': player})
            prior, duplicate = self._remember(map_id, epoch, command_id, request, {'pending': True})
            if duplicate and not prior.get('pending'):
                return prior
            row, entity = self._entity(map_id, epoch, entity_id)
            if entity['state'] == 'absorbed':
                result = {'applied': False, 'reason': 'already_absorbed',
                          'consumed_by': entity['consumed_by'], 'entity': self._view_row(entity)}
            elif entity['state'] not in ('dead', 'corpse'):
                raise ValueError('only a defeated enemy can be absorbed')
            else:
                entity['state'] = 'absorbed'
                entity['absorb_command'] = command_id
                entity['consumed_by'] = player
                self._touch(row, entity)
                result = {'applied': True, 'consumed_by': player, 'entity': self._view_row(entity),
                          'revision': row['revision']}
            self._store_result(map_id, epoch, command_id, request, result)
            return result

    def expire(self, map_id, epoch, entity_id, command_id):
        """Retire a corpse/remnant after the native despawn, exactly once."""
        with self._lock:
            request = _canonical({'op': 'expire', 'entity': entity_id})
            prior, duplicate = self._remember(map_id, epoch, command_id, request, {'pending': True})
            if duplicate and not prior.get('pending'):
                return prior
            row, entity = self._entity(map_id, epoch, entity_id)
            if entity['state'] == 'expired':
                result = {'applied': False, 'reason': 'already_expired', 'entity': self._view_row(entity)}
            elif entity['state'] == 'alive':
                raise ValueError('a living enemy cannot expire')
            else:
                entity['state'] = 'expired'
                self._touch(row, entity)
                result = {'applied': True, 'entity': self._view_row(entity), 'revision': row['revision']}
            self._store_result(map_id, epoch, command_id, request, result)
            return result

    def observe_pose(self, map_id, epoch, entity_id, x, y, layer):
        """Update a native position observation; returns whether state changed."""
        for value, name in ((x, 'enemy x'), (y, 'enemy y')):
            if type(value) is not int or not -10_000_000 <= value <= 10_000_000:
                raise ValueError('invalid ' + name)
        _int(layer, 'enemy layer', 0, 31)
        with self._lock:
            row, entity = self._entity(map_id, epoch, entity_id)
            if (entity['x'], entity['y'], entity['layer']) == (x, y, layer):
                return False
            entity['x'], entity['y'], entity['layer'] = x, y, layer
            self._touch(row, entity)
            return True

    def set_phase(self, map_id, epoch, entity_id, phase_id, max_hp, current_hp=None, command_id=None):
        """Enter a new native phase once, preserving the damaged fraction."""
        identifier(phase_id, 'phase_id')
        _hp(max_hp, 'verified maximum', 1)
        if command_id is not None:
            identifier(command_id, 'command_id')
        with self._lock:
            row, entity = self._entity(map_id, epoch, entity_id)
            request = None
            if command_id is not None:
                request = _canonical({'op': 'phase', 'entity': entity_id, 'phase': phase_id,
                                      'maximum': max_hp, 'current': current_hp})
                prior, duplicate = self._remember(map_id, epoch, command_id, request, {'pending': True})
                if duplicate and not prior.get('pending'):
                    return prior
            if phase_id == entity['phase_id']:
                result = {'changed': False, 'entity': self._view_row(entity)}
                if command_id is not None:
                    self._store_result(map_id, epoch, command_id, request, result)
                return result
            if entity['state'] != 'alive':
                raise ValueError('a defeated enemy cannot enter another phase')
            ratio = 0.0 if entity['maximum'] <= 0 else entity['hp'] / entity['maximum']
            entity['phase_id'] = phase_id
            entity['base_maximum'] = _hp(max_hp, 'base maximum', 1)
            entity['maximum'] = _hp(max_hp, 'verified maximum', 1) * entity['factor']
            if current_hp is None:
                entity['hp'] = min(entity['maximum'], max(0, ratio * entity['maximum']))
            else:
                entity['hp'] = min(entity['maximum'], _hp(current_hp, 'current HP') * entity['factor'])
            self._touch(row, entity)
            result = {'changed': True, 'entity': self._view_row(entity), 'revision': row['revision']}
            if command_id is not None:
                self._store_result(map_id, epoch, command_id, request, result)
            return result

    def set_scale(self, map_id, epoch, entity_id, factor, command_id):
        """Raise durability once when the second player is admitted."""
        factor = _factor(factor)
        with self._lock:
            request = _canonical({'op': 'scale', 'entity': entity_id, 'factor': factor})
            prior, duplicate = self._remember(map_id, epoch, command_id, request, {'pending': True})
            if duplicate and not prior.get('pending'):
                return prior
            row, entity = self._entity(map_id, epoch, entity_id)
            if factor < entity['factor']:
                raise ValueError('encounter durability cannot decrease')
            if factor == entity['factor']:
                result = {'applied': False, 'reason': 'already_scaled', 'entity': self._view_row(entity)}
            else:
                if entity['state'] != 'alive':
                    raise ValueError('cannot scale a defeated enemy')
                entity['factor'] = factor
                entity['maximum'] = entity['base_maximum'] * factor
                entity['hp'] = min(entity['maximum'], entity['hp'] * factor)
                self._touch(row, entity)
                result = {'applied': True, 'entity': self._view_row(entity), 'revision': row['revision']}
            self._store_result(map_id, epoch, command_id, request, result)
            return result

    def _view_row(self, entity):
        return {key: entity[key] for key in (
            'entity_id', 'oi', 'spawn_generation', 'phase_id', 'base_maximum', 'maximum', 'hp',
            'factor', 'x', 'y', 'layer', 'state', 'revision', 'death_command', 'absorb_command',
            'consumed_by')}

    def view(self, map_id, epoch=None):
        with self._lock:
            row = self._map(map_id)
            if epoch is not None and epoch != row['epoch']:
                raise ValueError('obsolete enemy population epoch')
            return {'map_id': map_id, 'epoch': row['epoch'], 'revision': row['revision'],
                    'entities': [self._view_row(item) for _, item in sorted(row['entities'].items())]}

    def snapshot(self, map_id):
        """A bounded portable snapshot; no native pointers or object slots."""
        view = self.view(map_id)
        payload = {'schema': SCHEMA, 'world_id': self.world_id, **view}
        encoded = _canonical(payload).encode('utf-8')
        payload['sha256'] = sha256(encoded).hexdigest()
        return payload

    def restore(self, snapshot):
        """Restore one map snapshot, refusing corruption or foreign worlds."""
        data = json_copy(snapshot)
        if not isinstance(data, dict) or set(data) != {
                'schema', 'world_id', 'map_id', 'epoch', 'revision', 'entities', 'sha256'}:
            raise ValueError('invalid enemy lifecycle snapshot')
        if data['schema'] != SCHEMA or data['world_id'] != self.world_id:
            raise ValueError('enemy lifecycle snapshot belongs to another world')
        unsigned = {key: data[key] for key in data if key != 'sha256'}
        if data['sha256'] != sha256(_canonical(unsigned).encode('utf-8')).hexdigest():
            raise ValueError('enemy lifecycle snapshot checksum failed')
        map_id = identifier(data['map_id'], 'map_id')
        _int(data['epoch'], 'population epoch', 0, 1_000_000)
        _int(data['revision'], 'revision', 0, 2**53 - 1)
        if not isinstance(data['entities'], list) or len(data['entities']) > MAX_ENTITIES:
            raise ValueError('invalid enemy lifecycle entity list')
        with self._lock:
            row = {'epoch': data['epoch'], 'revision': data['revision'], 'entities': {}}
            for item in data['entities']:
                if not isinstance(item, dict):
                    raise ValueError('invalid enemy lifecycle row')
                fields = {'entity_id', 'oi', 'spawn_generation', 'phase_id', 'base_maximum', 'maximum',
                          'hp', 'factor', 'x', 'y', 'layer', 'state', 'revision', 'death_command',
                          'absorb_command', 'consumed_by'}
                if set(item) != fields:
                    raise ValueError('invalid enemy lifecycle row fields')
                entity = dict(item)
                identifier(entity['entity_id'], 'entity_id')
                if entity['entity_id'] in row['entities']:
                    raise ValueError('duplicate enemy lifecycle row')
                if entity['state'] not in STATES:
                    raise ValueError('invalid enemy lifecycle state')
                _int(entity['oi'], 'enemy oi')
                _int(entity['spawn_generation'], 'spawn generation', 0, 2**31 - 1)
                _int(entity['layer'], 'enemy layer', 0, 31)
                _int(entity['revision'], 'row revision', 0, 2**53 - 1)
                _factor(entity['factor'])
                _hp(entity['base_maximum'], 'base maximum', 1)
                _hp(entity['maximum'], 'maximum', 1)
                _hp(entity['hp'], 'current HP')
                if entity['maximum'] != entity['base_maximum'] * entity['factor'] or entity['hp'] > entity['maximum']:
                    raise ValueError('inconsistent enemy lifecycle health')
                if (entity['state'] == 'alive') != (entity['hp'] > 0):
                    raise ValueError('inconsistent enemy lifecycle state')
                if entity['state'] == 'absorbed' and entity['consumed_by'] not in PLAYERS:
                    raise ValueError('absorbed corpse has no consumer')
                if entity['state'] not in ('absorbed', 'expired') and entity['consumed_by'] is not None:
                    raise ValueError('unabsorbed corpse has a consumer')
                for value, name in ((entity['x'], 'enemy x'), (entity['y'], 'enemy y')):
                    if type(value) is not int or not -10_000_000 <= value <= 10_000_000:
                        raise ValueError('invalid ' + name)
                row['entities'][entity['entity_id']] = entity
            self._maps[map_id] = row
        return True

    def checkpoint(self):
        with self._lock:
            commands = [{'map_id': key[0], 'epoch': key[1], 'command_id': key[2],
                         'request': row['request'], 'result': row['result']}
                        for key, row in sorted(self._commands.items())]
            order = [[key[0], key[1], key[2]] for key in self._command_order]
            payload = {'schema': SCHEMA, 'world_id': self.world_id,
                'maps': {map_id: {'epoch': row['epoch'], 'revision': row['revision'],
                    'entities': [self._view_row(item) for _, item in sorted(row['entities'].items())]}
                    for map_id, row in sorted(self._maps.items())},
                'commands': commands, 'command_order': order}
            payload['sha256'] = sha256(_canonical(payload).encode('utf-8')).hexdigest()
            return json_copy(payload)

    @classmethod
    def restore_checkpoint(cls, snapshot):
        data = json_copy(snapshot)
        if not isinstance(data, dict) or set(data) != {'schema', 'world_id', 'maps', 'commands', 'command_order', 'sha256'}:
            raise ValueError('invalid enemy lifecycle checkpoint')
        if data['schema'] != SCHEMA:
            raise ValueError('unsupported enemy lifecycle checkpoint schema')
        unsigned = {key: data[key] for key in data if key != 'sha256'}
        if data['sha256'] != sha256(_canonical(unsigned).encode('utf-8')).hexdigest():
            raise ValueError('enemy lifecycle checkpoint checksum failed')
        result = cls(data['world_id'])
        if not isinstance(data['maps'], dict):
            raise ValueError('invalid enemy lifecycle map table')
        for map_id, row in data['maps'].items():
            identifier(map_id, 'map_id')
            if not isinstance(row, dict) or set(row) != {'epoch', 'revision', 'entities'}:
                raise ValueError('invalid enemy lifecycle map row')
            _int(row['epoch'], 'population epoch', 0, 1_000_000)
            _int(row['revision'], 'revision', 0, 2**53 - 1)
            if not isinstance(row['entities'], list) or len(row['entities']) > MAX_ENTITIES:
                raise ValueError('invalid enemy lifecycle entity list')
            restored = {'epoch': row['epoch'], 'revision': row['revision'], 'entities': {}}
            for item in row['entities']:
                if not isinstance(item, dict) or item.get('entity_id') in restored['entities']:
                    raise ValueError('invalid enemy lifecycle row')
                value = dict(item)
                identifier(value['entity_id'], 'entity_id')
                if value.get('revision', -1) > row['revision']:
                    raise ValueError('enemy lifecycle row revision exceeds map revision')
                restored['entities'][value['entity_id']] = value
            result._maps[map_id] = restored
        if not isinstance(data['commands'], list) or len(data['commands']) > MAX_COMMANDS:
            raise ValueError('invalid enemy lifecycle command list')
        if not isinstance(data['command_order'], list) or len(data['command_order']) != len(data['commands']):
            raise ValueError('invalid enemy lifecycle command order')
        for item in data['commands']:
            if not isinstance(item, dict) or set(item) != {'map_id', 'epoch', 'command_id', 'request', 'result'}:
                raise ValueError('invalid enemy lifecycle command row')
            identifier(item['map_id'], 'map_id')
            _int(item['epoch'], 'population epoch', 0, 1_000_000)
            identifier(item['command_id'], 'command_id')
            if not isinstance(item['request'], str) or not item['request'] or len(item['request']) > 4096:
                raise ValueError('invalid enemy lifecycle command request')
            if not isinstance(item['result'], dict):
                raise ValueError('invalid enemy lifecycle command result')
            key = (item['map_id'], item['epoch'], item['command_id'])
            if key in result._commands:
                raise ValueError('duplicate enemy lifecycle command')
            result._commands[key] = {'request': item['request'], 'result': item['result']}
        for key in data['command_order']:
            if not isinstance(key, list) or len(key) != 3:
                raise ValueError('invalid enemy lifecycle command order row')
            identifier(key[0], 'map_id')
            _int(key[1], 'population epoch', 0, 1_000_000)
            identifier(key[2], 'command_id')
            value = (key[0], key[1], key[2])
            if value not in result._commands or value in result._command_order:
                raise ValueError('enemy lifecycle command order does not match its table')
            result._command_order.append(value)
        if len(result._command_order) != len(result._commands):
            raise ValueError('enemy lifecycle command table is incomplete')
        return result
