"""Host-owned encounter HP scaling with explicit native compare/write plans.

Native adapters must supply a verified maximum and initialized phase identity.
This policy never guesses maximum HP from a damaged current value or OC defaults.
Joining scales the current percentage; disconnecting does not shrink an encounter.
Values here are authority/combat HP units. A normalized-HP native adapter must
convert using its multiplier; writing these scaled values AND halving damage
would incorrectly apply the multiplier twice.
"""
from dataclasses import dataclass
from .maps import identifier, json_copy


def hp_integer(value, name, minimum=0):
    if type(value) is not int or not minimum <= value <= 1_000_000_000:
        raise ValueError('invalid ' + name)
    return value


@dataclass(frozen=True)
class HealthWrite:
    token: int
    entity_id: str
    phase_id: str
    expected_current: int
    expected_maximum: int
    current: int
    maximum: int


class EncounterHealth:
    def __init__(self):
        self._entities = {}
        self._peak_players = 1
        self._next_token = 1

    def _plan(self, row, players):
        factor = max(row['factor'], players)
        if factor == row['factor']: return None
        if row['pending'] is not None: raise ValueError('native HP application still pending')
        # Round upwards to preserve a positive living enemy at very low HP.
        current = (row['current'] * factor + row['factor'] - 1) // row['factor']
        maximum = hp_integer(row['base_maximum'] * factor, 'scaled maximum', 1)
        plan = HealthWrite(self._next_token, row['entity_id'], row['phase_id'], row['current'],
                           row['maximum'], current, maximum)
        self._next_token += 1
        row['pending'] = {'plan': plan, 'factor': factor}
        return plan

    def register(self, entity_id, phase_id, maximum, current):
        identifier(entity_id, 'entity_id'); identifier(phase_id, 'phase_id')
        hp_integer(maximum, 'verified maximum', 1); hp_integer(current, 'current HP')
        if current > maximum: raise ValueError('current HP exceeds verified phase maximum')
        key = (entity_id, phase_id)
        if key in self._entities:
            row = self._entities[key]
            if row['base_maximum'] != maximum: raise ValueError('phase maximum changed without a new phase')
            return row['pending']['plan'] if row['pending'] else None
        row = {'entity_id': entity_id, 'phase_id': phase_id, 'base_maximum': maximum,
               'current': current, 'maximum': maximum, 'factor': 1, 'dead': current == 0, 'pending': None}
        # Validate and plan before publishing the registration.
        plan = self._plan(row, self._peak_players)
        self._entities[key] = row
        return plan

    def population(self, players):
        if type(players) is not int or players not in (1, 2): raise ValueError('expected one or two players')
        target = max(players, self._peak_players)
        # A promotion is atomic across all known entities; no partial plans.
        for row in self._entities.values():
            if target > row['factor'] and row['pending'] is not None:
                # Existing plans already target the same two-player factor.
                if row['pending']['factor'] != target: raise ValueError('conflicting native HP plan')
            hp_integer(row['base_maximum'] * target, 'scaled maximum', 1)
        self._peak_players = target
        plans = []
        for row in self._entities.values():
            if row['pending']:
                plans.append(row['pending']['plan'])
            else:
                plan = self._plan(row, target)
                if plan: plans.append(plan)
        return tuple(plans)

    def acknowledge(self, plan, current, maximum):
        row = self._entities[(plan.entity_id, plan.phase_id)]
        pending = row['pending']
        if pending is None:
            # Replayed network/application acknowledgement is harmless only for
            # the exact state; a stale completion cannot undo later damage.
            return False
        if pending['plan'] != plan: raise ValueError('stale or conflicting native HP plan')
        hp_integer(current, 'native current'); hp_integer(maximum, 'native maximum', 1)
        if current != plan.current or maximum != plan.maximum:
            raise ValueError('native HP readback did not match scaling plan')
        row.update(current=current, maximum=maximum, factor=pending['factor'], pending=None,
                   dead=current == 0)
        return True

    def observe(self, entity_id, phase_id, current):
        row = self._entities[(entity_id, phase_id)]
        if row['pending'] is not None: raise ValueError('acknowledge native scaling before observing damage')
        # Native games commonly represent a killing hit as negative HP.
        if type(current) is not int or current < -1_000_000_000: raise ValueError('invalid native HP')
        current = max(0, current)
        if current > row['maximum']: raise ValueError('native HP exceeds verified scaled maximum')
        if row['dead'] and current > 0: raise ValueError('dead encounter cannot revive through an HP observation')
        row['current'] = current; row['dead'] = current == 0

    def view(self, entity_id, phase_id):
        row = self._entities[(entity_id, phase_id)]
        return {key: value for key, value in row.items() if key != 'pending'} | {
            'pending': row['pending'] is not None}

    def checkpoint(self):
        if any(row['pending'] for row in self._entities.values()):
            raise ValueError('cannot persist an unacknowledged native HP transaction')
        return json_copy({'schema': 'bloodroot.encounter_health.v1', 'peak_players': self._peak_players,
                          'next_token': self._next_token, 'entities': list(self._entities.values())})

    def entities(self):
        return [self.view(entity, phase) for entity, phase in sorted(self._entities)]

    @classmethod
    def restore(cls, snapshot):
        data = json_copy(snapshot)
        if not isinstance(data, dict) or set(data) != {'schema', 'peak_players', 'next_token', 'entities'} or data['schema'] != 'bloodroot.encounter_health.v1':
            raise ValueError('invalid encounter checkpoint')
        if type(data['peak_players']) is not int or data['peak_players'] not in (1, 2): raise ValueError('invalid encounter population')
        if type(data['next_token']) is not int or data['next_token'] < 1: raise ValueError('invalid HP token')
        if not isinstance(data['entities'], list) or len(data['entities']) > 32768: raise ValueError('invalid entity set')
        result = cls(); result._peak_players = data['peak_players']; result._next_token = data['next_token']
        fields = {'entity_id', 'phase_id', 'base_maximum', 'current', 'maximum', 'factor', 'dead', 'pending'}
        for row in data['entities']:
            if not isinstance(row, dict) or set(row) != fields or row['pending'] is not None: raise ValueError('invalid entity record')
            identifier(row['entity_id'], 'entity_id'); identifier(row['phase_id'], 'phase_id')
            hp_integer(row['base_maximum'], 'base maximum', 1); hp_integer(row['current'], 'current')
            hp_integer(row['maximum'], 'maximum', 1)
            if type(row['factor']) is not int or not 1 <= row['factor'] <= result._peak_players or row['maximum'] != row['base_maximum'] * row['factor'] or row['current'] > row['maximum']:
                raise ValueError('inconsistent scaled HP record')
            if type(row['dead']) is not bool or row['dead'] != (row['current'] == 0): raise ValueError('inconsistent death state')
            key = row['entity_id'], row['phase_id']
            if key in result._entities: raise ValueError('duplicate entity phase')
            result._entities[key] = row
        return result
