"""Long-lived map/entity ledger. No native calls and no implicit respawn."""
from copy import deepcopy
import hashlib
import json
import math


def _hp(value, name='HP', minimum=0):
    if type(value) not in (int, float) or not math.isfinite(value) or not minimum <= value <= 10000000:
        raise ValueError('invalid ' + name)
    return value


def entity_id(world_id, map_id, population_epoch, spawn_source, spawn_generation=0):
    for value, name in ((world_id, 'world_id'), (map_id, 'map_id'),
                        (spawn_source, 'spawn_source')):
        if not isinstance(value, str) or not value:
            raise ValueError('invalid ' + name)
    if type(population_epoch) is not int or population_epoch < 1:
        raise ValueError('invalid population epoch')
    if type(spawn_generation) is not int or spawn_generation < 0:
        raise ValueError('invalid spawn generation')
    return '%s/%s/%d/%s/%d' % (world_id, map_id, population_epoch, spawn_source, spawn_generation)


def placement_source(placement_key):
    if not isinstance(placement_key, str) or not placement_key:
        raise ValueError('placement key required')
    return 'static:' + placement_key


def dynamic_source(parent_id, event_point, ordinal):
    if not parent_id or type(ordinal) is not int or ordinal < 0:
        raise ValueError('invalid dynamic source')
    return 'dynamic:%s:%s:%d' % (parent_id, event_point, ordinal)


class WorldLedger:
    def __init__(self, world_id, map_id):
        if not world_id or not map_id:
            raise ValueError('world/map required')
        self.world_id = world_id
        self.map_id = map_id
        self.population_epoch = 1
        self.revision = 1
        self.entities = {}
        self._checksum = None

    def entity(self, spawn_source, spawn_generation=0):
        return entity_id(self.world_id, self.map_id, self.population_epoch,
                         spawn_source, spawn_generation)

    def register(self, spawn_source, maximum, current=None, x=0, y=0, spawn_generation=0):
        key = self.entity(spawn_source, spawn_generation)
        if key in self.entities:
            raise ValueError('entity already registered')
        _hp(maximum, 'maximum HP', 1)
        current = maximum if current is None else current
        _hp(current)
        if current > maximum:
            raise ValueError('HP exceeds maximum')
        self.entities[key] = {'maximum': maximum, 'hp': current, 'x': int(x), 'y': int(y),
                              'phase': 0, 'dead': current == 0, 'corpse': False,
                              'absorbed': False, 'removed': False}
        self.revision += 1
        return key

    def _live(self, key):
        row = self.entities.get(key)
        if row is None or row['removed']:
            raise ValueError('unknown/removed entity')
        return row

    def raise_maximum(self, key, maximum):
        row = self._live(key); _hp(maximum, 'maximum HP', 1)
        if maximum < row['hp'] or maximum < row['maximum']:
            raise ValueError('maximum HP cannot decrease below current state')
        if maximum != row['maximum']:
            row['maximum'] = maximum; self.revision += 1
        return dict(row)

    def observe(self, key, x, y, hp):
        row = self._live(key); _hp(hp, 'observed HP')
        if hp > row['maximum']:
            raise ValueError('invalid observed HP')
        if row['dead'] and hp > 0:
            raise ValueError('ordinary observation cannot revive a dead entity')
        x, y = int(x), int(y)
        if (row['x'], row['y'], row['hp']) != (x, y, hp):
            row['x'], row['y'], row['hp'] = x, y, hp; self.revision += 1
        return dict(row)

    def damage(self, key, original_damage):
        if type(original_damage) not in (int, float) or not math.isfinite(original_damage) or original_damage < 0:
            raise ValueError('invalid damage')
        row = self._live(key)
        # Match RoleTrialCore.normalize exactly: one fractional halving at the
        # native settlement point. This helper must never be applied to its HP.
        effective = original_damage / 2
        row['hp'] = max(0, row['hp'] - effective)
        # Factor is deliberately 1 here; runtime settlement already halves damage.
        if row['hp'] == 0: row['dead'] = True
        self.revision += 1
        return {'entity_id': key, 'factor': 1, 'effective_damage': effective, 'hp': row['hp']}

    def phase(self, key, phase, hp=None):
        row = self._live(key)
        if type(phase) is not int or phase < 0: raise ValueError('invalid phase')
        old = dict(row); row['phase'] = phase
        if hp is not None:
            _hp(hp, 'phase HP', 1)
            if hp > row['maximum']: raise ValueError('phase HP exceeds maximum')
            row['hp'] = hp; row['dead'] = False
        if row != old: self.revision += 1
        return dict(row)

    def death(self, key):
        row = self._live(key)
        if not row['dead'] or row['hp'] != 0:
            row['hp'] = 0; row['dead'] = True; self.revision += 1
        return dict(row)

    def corpse(self, key):
        row = self._live(key)
        if not row['dead']: raise ValueError('corpse requires death')
        if not row['corpse']: row['corpse'] = True; self.revision += 1
        return dict(row)

    def absorb(self, key):
        row = self._live(key)
        if not row['corpse']: raise ValueError('absorption requires one corpse')
        if not row['absorbed']: row['absorbed'] = True; self.revision += 1
        return dict(row)

    def remove(self, key):
        row = self._live(key); row['removed'] = True; self.revision += 1; return dict(row)

    def respawn(self, key, maximum, current, x=0, y=0):
        """Accept a legitimate Host-native regular enemy respawn (room/map re-entry)."""
        row = self._live(key)
        _hp(maximum, 'maximum HP', 1)
        _hp(current, 'observed HP', 1)
        if current > maximum:
            maximum = current
        row['maximum'] = maximum
        row['hp'] = current
        row['x'] = int(x)
        row['y'] = int(y)
        row['phase'] = 0
        row['dead'] = False
        row['corpse'] = False
        row['absorbed'] = False
        self.revision += 1
        return dict(row)

    def refresh(self):
        """Explicit rest/refresh only; travel must not call this."""
        self.population_epoch += 1
        self.entities.clear(); self.revision += 1
        return self.population_epoch

    def checkpoint(self):
        payload = {'world_id': self.world_id, 'map_id': self.map_id,
                   'population_epoch': self.population_epoch, 'revision': self.revision,
                   'entities': self.entities}
        body = json.dumps(payload, sort_keys=True, separators=(',', ':'))
        self._checksum = hashlib.sha256(body.encode()).hexdigest()
        return {'schema': 'bloodroot.world_ledger.v1', 'checksum': self._checksum, **deepcopy(payload)}

    @classmethod
    def restore(cls, checkpoint):
        if checkpoint.get('schema') != 'bloodroot.world_ledger.v1':
            raise ValueError('unsupported ledger checkpoint')
        ledger = cls(checkpoint['world_id'], checkpoint['map_id'])
        ledger.population_epoch = checkpoint['population_epoch']
        ledger.revision = checkpoint['revision']
        ledger.entities = deepcopy(checkpoint['entities'])
        payload = {key: checkpoint[key] for key in
                   ('world_id', 'map_id', 'population_epoch', 'revision', 'entities')}
        body = json.dumps(payload, sort_keys=True, separators=(',', ':'))
        if hashlib.sha256(body.encode()).hexdigest() != checkpoint['checksum']:
            raise ValueError('ledger checksum mismatch')
        ledger._checksum = checkpoint['checksum']
        return ledger

    def summary(self):
        return {'world_id': self.world_id, 'map_id': self.map_id,
                'population_epoch': self.population_epoch, 'revision': self.revision,
                'entities': len(self.entities)}
