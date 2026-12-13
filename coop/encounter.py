"""Host-owned encounter admission and source-bound outcome transactions.

This is deliberately separate from hit-point combat. A native adapter must prove
entry and source-group execution; merely displaying a Boss bar or observing a
shared global value cannot select between the two battle outcomes.
"""
from copy import deepcopy
import hashlib
import json
from threading import RLock

from tools.encounter_profile import transition_phases, validate_profile

SCHEMA = 'bloodroot.encounter_checkpoint.v1'
PLAYERS = ('host', 'client')
MAX_TRANSACTIONS = 4096


def _identifier(value, name):
    if not isinstance(value, str) or not value or len(value) > 512 or '\0' in value:
        raise ValueError('invalid ' + name)
    return value


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False)


class EncounterAuthority:
    def __init__(self, world_id, profile):
        self.world_id = _identifier(world_id, 'world_id')
        self.profile = deepcopy(validate_profile(profile))
        self.encounter_id = self.profile['encounter_id']
        self.resource = self.profile['resource']
        self._transitions = {row['source_group']: row for row in self.profile['transitions']}
        self._state = {'phase': 'dormant', 'revision': 0, 'inside': [],
                       'start_request': None, 'outcome': None,
                       'outcome_group': None, 'completion_group': None}
        self._commands = {}
        self._events = {}
        self._lock = RLock()

    def _remember(self, table, identity, request, operation):
        _identifier(identity, 'transaction identity')
        canonical = _canonical(request)
        if identity in table:
            if table[identity]['request'] != canonical:
                raise ValueError('encounter transaction identity was reused')
            return deepcopy(table[identity]['result'])
        if len(table) >= MAX_TRANSACTIONS:
            raise ValueError('encounter transaction journal is full')
        result = operation()
        table[identity] = {'request': canonical, 'result': deepcopy(result)}
        return result

    def _touch(self):
        self._state['revision'] += 1

    def _result(self, **extra):
        return {**deepcopy(self._state), **extra}

    def reset_admission(self):
        """A new connection must observe both original players again.

        Entry/ready state describes native actors from the previous session;
        world outcomes and the transaction journals remain authoritative.
        """
        with self._lock:
            before=deepcopy(self._state)
            self._state['inside']=[]
            if self._state['phase']in('dormant','awaiting_entry','ready'):
                self._state['phase']='dormant';self._state['start_request']=None
            if self._state!=before:self._touch()
            return self.summary()

    def observe_entry(self, player, inside, observation_id):
        if player not in PLAYERS or type(inside) is not bool:
            raise ValueError('invalid encounter entry observation')
        request = {'player': player, 'inside': inside}
        with self._lock:
            def apply():
                rows = set(self._state['inside'])
                changed = inside != (player in rows)
                if inside:
                    rows.add(player)
                else:
                    rows.discard(player)
                if changed:
                    self._state['inside'] = sorted(rows)
                    if self._state['phase'] == 'ready' and len(rows) != 2:
                        self._state['phase'] = 'awaiting_entry'
                    elif self._state['phase'] == 'awaiting_entry' and self._state['start_request'] and len(rows) == 2:
                        self._state['phase'] = 'ready'
                    self._touch()
                return self._result(accepted=True, changed=changed)
            return self._remember(self._commands, observation_id, request, apply)

    def request_start(self, player, command_id):
        if player not in PLAYERS:
            raise ValueError('invalid encounter player')
        with self._lock:
            def apply():
                if self._state['phase'] not in ('dormant', 'awaiting_entry', 'ready'):
                    return self._result(accepted=False, reason='encounter_already_started')
                if self._state['start_request'] is not None:
                    return self._result(accepted=False, reason='start_already_requested')
                self._state['start_request'] = player
                waiting = [name for name in PLAYERS if name not in self._state['inside']]
                self._state['phase'] = 'ready' if not waiting else 'awaiting_entry'
                self._touch()
                start = next(row for row in self.profile['transitions'] if row['kind'] == 'start')
                return self._result(accepted=True, ready=not waiting, waiting_for=waiting,
                                    source_group=start['source_group'])
            return self._remember(self._commands, command_id, {'player': player}, apply)

    def observe_native(self, event, *, adopt_existing=False, rematch=False):
        """Commit one actual host source-group observation exactly once.

        adopt_existing is only for late binding to an already-running native
        encounter. Ordinary start events require the two-player admission gate.
        rematch allows restarting combat after an earlier rematch or outcome.
        """
        if not isinstance(event, dict) or set(event) != {'event_id', 'source_group', 'map_incarnation'}:
            raise ValueError('invalid native encounter event')
        _identifier(event['event_id'], 'native event_id')
        if type(event['source_group']) is not int or type(event['map_incarnation']) is not int or event['map_incarnation'] < 1:
            raise ValueError('invalid native encounter source')
        transition = self._transitions.get(event['source_group'])
        if transition is None:
            raise ValueError('native event does not belong to this encounter')
        kind = transition['kind']
        with self._lock:
            def apply():
                phase = self._state['phase']
                source, target = transition_phases(transition)
                if kind == 'start':
                    if rematch:
                        self._state['outcome'] = None
                        self._state['outcome_group'] = None
                        self._state['completion_group'] = None
                    elif adopt_existing:
                        if phase not in ('dormant', 'awaiting_entry', 'ready'):
                            raise ValueError('existing encounter cannot be adopted over a newer outcome')
                    elif phase != 'ready' or len(self._state['inside']) != 2:
                        raise ValueError('encounter admission barrier is not satisfied')
                    self._state['phase'] = target
                    self._state['outcome'] = None
                else:
                    if phase != source:
                        raise ValueError('native encounter source phase differs: ' + phase)
                    self._state['phase'] = target
                    if kind in ('boss_defeated', 'players_defeated'):
                        self._state['outcome'] = kind
                        self._state['outcome_group'] = event['source_group']
                    else:
                        self._state['completion_group'] = event['source_group']
                self._touch()
                return self._result(accepted=True, native_adapted=self.profile['native_adapted'],
                                    gate_policy='release_owned_instances_only')
            return self._remember(self._events, event['event_id'], event, apply)

    def summary(self):
        with self._lock:
            return {'encounter_id': self.encounter_id, 'resource': self.resource,
                    'native_adapted': self.profile['native_adapted'], **deepcopy(self._state)}

    def checkpoint(self):
        with self._lock:
            payload = {'schema': SCHEMA, 'world_id': self.world_id, 'profile': self.profile,
                       'state': self._state, 'commands': self._commands, 'events': self._events}
            body = deepcopy(payload)
            payload['sha256'] = hashlib.sha256(_canonical(body).encode('utf-8')).hexdigest()
            return deepcopy(payload)

    @classmethod
    def restore(cls, checkpoint):
        if not isinstance(checkpoint, dict) or set(checkpoint) != {
                'schema', 'world_id', 'profile', 'state', 'commands', 'events', 'sha256'}:
            raise ValueError('invalid encounter checkpoint')
        unsigned = {key: checkpoint[key] for key in checkpoint if key != 'sha256'}
        if checkpoint['sha256'] != hashlib.sha256(_canonical(unsigned).encode('utf-8')).hexdigest():
            raise ValueError('encounter checkpoint checksum differs')
        result = cls(checkpoint['world_id'], checkpoint['profile'])
        state = checkpoint['state']
        fields = {'phase', 'revision', 'inside', 'start_request', 'outcome',
                  'outcome_group', 'completion_group'}
        if not isinstance(state, dict) or set(state) != fields:
            raise ValueError('invalid encounter state')
        if state['phase'] not in ('dormant', 'awaiting_entry', 'ready', 'combat', 'aftermath', 'completed'):
            raise ValueError('invalid encounter phase')
        if type(state['revision']) is not int or state['revision'] < 0:
            raise ValueError('invalid encounter revision')
        if not isinstance(state['inside'], list) or len(set(state['inside'])) != len(state['inside']) or any(
                player not in PLAYERS for player in state['inside']):
            raise ValueError('invalid encounter admission state')
        if state['start_request'] not in (*PLAYERS, None) or state['outcome'] not in ('boss_defeated', 'players_defeated', None):
            raise ValueError('invalid encounter outcome state')
        if (state['phase'] in ('aftermath', 'completed')) != (state['outcome'] is not None):
            raise ValueError('encounter outcome and phase differ')
        for name in ('commands', 'events'):
            table = checkpoint[name]
            if not isinstance(table, dict) or len(table) > MAX_TRANSACTIONS:
                raise ValueError('invalid encounter journal')
            for identity, row in table.items():
                _identifier(identity, 'journal identity')
                if not isinstance(row, dict) or set(row) != {'request', 'result'} or not isinstance(row['request'], str):
                    raise ValueError('invalid encounter journal row')
        result._state = deepcopy(state)
        result._commands = deepcopy(checkpoint['commands'])
        result._events = deepcopy(checkpoint['events'])
        return result
