"""Authority rules for joining maps, checkpoint resets and persistent progress.

This module does not launch, read or write the game. A future native adapter must
apply ResetPlan on the game thread and publish snapshots with the matching epoch.
Entering an existing map never itself resets its population. Native snapshots
must retain dead/absorbable models until the engine actually removes them.
"""
from copy import deepcopy
from dataclasses import dataclass, field
import json
from threading import RLock


def identifier(value, name):
    if not isinstance(value, str) or not value or len(value) > 512 or '\0' in value:
        raise ValueError(f'{name} must be a bounded stable identifier')
    return value


def json_copy(value):
    # Checkpoint/snapshot data are portable state, not Python objects or pointers.
    return json.loads(json.dumps(value, ensure_ascii=True, allow_nan=False))


@dataclass(frozen=True)
class ResetPlan:
    map_id: str
    population_epoch: int
    cause: str


@dataclass(frozen=True)
class MapView:
    map_id: str
    population_epoch: int
    revision: int
    occupants: tuple
    resting_players: tuple
    reset_deferred: bool
    needs_population: bool
    snapshot: object
    opened_chests: frozenset
    defeated_bosses: frozenset


@dataclass(frozen=True)
class EnterResult:
    view: MapView
    mode: str  # initialize, restore, reuse, or already_present
    reset_plans: tuple = ()


@dataclass
class _Map:
    epoch: int = 0
    revision: int = 0
    populated: bool = False
    snapshot: object = None
    pending_reset: str = None
    opened_chests: set = field(default_factory=set)
    defeated_bosses: set = field(default_factory=set)


class MapCoordinator:
    """One host owns this state; callers cannot mutate returned snapshots.

    Map IDs must come from verified resource/persistent identifiers, not process
    addresses, dimensions or camera coordinates. Network transport, authentication,
    native reset interception, item grants and save migration are not implemented.
    Call leave only for confirmed travel/departure; retain presence during a
    transient disconnect until the host's reconnect grace period actually expires.
    """
    def __init__(self, world_id):
        self.world_id = identifier(world_id, 'world_id')
        self._maps = {}
        self._presence = {}  # player -> {map_id, resting}
        self._unlock_ids = set()
        self._rest_commands = set()
        self._lock = RLock()

    def _get(self, map_id):
        identifier(map_id, 'map_id')
        return self._maps.setdefault(map_id, _Map())

    def _occupants(self, map_id):
        return {player: row for player, row in self._presence.items() if row['map_id'] == map_id}

    def _resolve_reset(self, map_id):
        state = self._get(map_id)
        if state.pending_reset is None:
            return ()
        occupants = self._occupants(map_id)
        if any(not row['resting'] for row in occupants.values()):
            return ()
        cause = state.pending_reset
        state.pending_reset = None
        # Several rests before the next population is initialized coalesce.
        # A cleared snapshot is still a population and must be reset once.
        if not state.populated:
            return ()
        state.epoch += 1
        state.revision = 0
        state.populated = False
        state.snapshot = None
        return (ResetPlan(map_id, state.epoch, cause),)

    def _view(self, map_id):
        state = self._get(map_id)
        occupants = self._occupants(map_id)
        return MapView(map_id, state.epoch, state.revision, tuple(sorted(occupants)),
            tuple(sorted(p for p, row in occupants.items() if row['resting'])),
            state.pending_reset is not None, not state.populated, deepcopy(state.snapshot),
            frozenset(state.opened_chests), frozenset(state.defeated_bosses))

    def view(self, map_id):
        with self._lock:
            return self._view(map_id)

    def reset_deferred(self, map_id):
        with self._lock:
            state = self._maps.get(map_id)
            return state is not None and state.pending_reset is not None

    def fork(self):
        """Stage an atomic host command, retaining live session presences."""
        with self._lock:
            result = MapCoordinator(self.world_id)
            result._maps = deepcopy(self._maps)
            result._presence = deepcopy(self._presence)
            result._unlock_ids = set(self._unlock_ids)
            result._rest_commands = set(self._rest_commands)
            return result

    def adopt(self, other):
        """Atomically replace this coordinator's state with a staged fork."""
        if not isinstance(other, MapCoordinator): raise ValueError('can only adopt another map coordinator')
        with self._lock:
            if other.world_id != self.world_id: raise ValueError('staged map state belongs to another world')
            self._maps = deepcopy(other._maps)
            self._presence = deepcopy(other._presence)
            self._unlock_ids = set(other._unlock_ids)
            self._rest_commands = set(other._rest_commands)
            return True

    def enter(self, player_id, map_id):
        identifier(player_id, 'player_id')
        identifier(map_id, 'map_id')
        with self._lock:
            previous = self._presence.get(player_id)
            if previous and previous['map_id'] == map_id:
                return EnterResult(self._view(map_id), 'already_present')
            plans = ()
            if previous:
                del self._presence[player_id]
                plans = self._resolve_reset(previous['map_id'])
            state = self._get(map_id)
            occupied = bool(self._occupants(map_id))
            self._presence[player_id] = {'map_id': map_id, 'resting': False}
            mode = 'initialize' if not state.populated else 'reuse' if occupied else 'restore'
            return EnterResult(self._view(map_id), mode, plans)

    def leave(self, player_id):
        identifier(player_id, 'player_id')
        with self._lock:
            previous = self._presence.pop(player_id, None)
            return self._resolve_reset(previous['map_id']) if previous else ()

    def begin_rest(self, player_id, command_id):
        """The native adapter reports a confirmed checkpoint-rest action.

        Resting can reset the caller's own map when every occupant is also resting.
        Another player's active map is deferred until it is empty or all occupants
        rest. Merely keeping one player at a statue must not block solo respawns.
        """
        identifier(player_id, 'player_id')
        identifier(command_id, 'command_id')
        with self._lock:
            row = self._presence.get(player_id)
            if row is None: raise ValueError('rest requires a player in a map')
            key = (player_id, command_id)
            if key in self._rest_commands:
                return ()
            self._rest_commands.add(key)
            if row['resting']:
                return ()
            row['resting'] = True
            cause = f'checkpoint_rest:{player_id}:{command_id}'
            for state in self._maps.values():
                if state.pending_reset is None: state.pending_reset = cause
            return tuple(plan for map_id in sorted(self._maps) for plan in self._resolve_reset(map_id))

    def join_pending_rest(self, player_id, map_id):
        """Join an existing rest without starting a second world-wide reset."""
        with self._lock:
            occupants = self._occupants(map_id)
            if player_id not in occupants or occupants[player_id]['resting'] or not any(
                    row['resting'] for row in occupants.values()) or not self.reset_deferred(map_id):
                return ()
            occupants[player_id]['resting'] = True
            return self._resolve_reset(map_id)

    def end_rest(self, player_id):
        identifier(player_id, 'player_id')
        with self._lock:
            row = self._presence.get(player_id)
            if row is None: raise ValueError('player is not in a map')
            row['resting'] = False

    def publish(self, map_id, population_epoch, revision, snapshot):
        """Accept one authoritative snapshot; stale epochs cannot revive a map."""
        if type(population_epoch) is not int or population_epoch < 0:
            raise ValueError('invalid population epoch')
        if type(revision) is not int or revision < 1:
            raise ValueError('revision must be a positive integer')
        if not isinstance(snapshot, dict):
            raise ValueError('map snapshot must be an object')
        payload = json_copy(snapshot)
        with self._lock:
            state = self._get(map_id)
            if population_epoch != state.epoch:
                raise ValueError('snapshot belongs to an obsolete population epoch')
            if revision == state.revision:
                if state.populated and payload == state.snapshot: return False
                raise ValueError('conflicting snapshots have the same revision')
            if revision < state.revision:
                raise ValueError('snapshot revision went backwards')
            state.snapshot = payload
            state.revision = revision
            state.populated = True
            return True

    def record_chest_open(self, map_id, chest_id):
        """Record a native world fact only; this does not grant inventory items."""
        identifier(chest_id, 'chest_id')
        with self._lock:
            state = self._get(map_id)
            fresh = chest_id not in state.opened_chests
            state.opened_chests.add(chest_id)
            return fresh

    def record_boss_defeated(self, map_id, boss_id):
        identifier(boss_id, 'boss_id')
        with self._lock:
            state = self._get(map_id)
            fresh = boss_id not in state.defeated_bosses
            state.defeated_bosses.add(boss_id)
            return fresh

    def record_shared_unlock(self, unlock_id):
        identifier(unlock_id, 'unlock_id')
        with self._lock:
            fresh = unlock_id not in self._unlock_ids
            self._unlock_ids.add(unlock_id)
            return fresh

    def shared_unlocks(self):
        with self._lock:
            return frozenset(self._unlock_ids)

    def checkpoint(self):
        """Portable policy state; active connections are deliberately session-local."""
        with self._lock:
            return json_copy({'schema': 'bloodroot.map_authority.v1', 'world_id': self.world_id,
                'shared_unlocks': sorted(self._unlock_ids),
                'rest_commands': [list(key) for key in sorted(self._rest_commands)],
                'maps': {map_id: {'population_epoch': row.epoch, 'revision': row.revision,
                    'populated': row.populated, 'snapshot': row.snapshot,
                    'pending_reset': row.pending_reset,
                    'opened_chests': sorted(row.opened_chests),
                    'defeated_bosses': sorted(row.defeated_bosses)}
                    for map_id, row in sorted(self._maps.items())}})

    @classmethod
    def restore(cls, checkpoint, expected_world_id=None):
        """Restore a terminated host session; return (world, reset_plans).

        Old network presences are not resurrected. Previously requested/deferred
        checkpoint resets resolve now that the previous session has ended, before
        anyone joins. Normal cached populations keep their epoch and snapshot.
        The returned plans still need the native adapter; no game effects run here.
        """
        data = json_copy(checkpoint)
        if not isinstance(data, dict) or set(data) != {
                'schema', 'world_id', 'shared_unlocks', 'rest_commands', 'maps'}:
            raise ValueError('invalid map-authority checkpoint fields')
        if data['schema'] != 'bloodroot.map_authority.v1':
            raise ValueError('unsupported map-authority checkpoint schema')
        world = cls(data['world_id'])
        if expected_world_id is not None and world.world_id != expected_world_id:
            raise ValueError('checkpoint belongs to another world')

        def ids(values, name):
            if not isinstance(values, list): raise ValueError(f'{name} must be a list')
            return {identifier(value, name) for value in values}

        world._unlock_ids = ids(data['shared_unlocks'], 'unlock_id')
        if not isinstance(data['rest_commands'], list): raise ValueError('invalid rest commands')
        for key in data['rest_commands']:
            if not isinstance(key, list) or len(key) != 2: raise ValueError('invalid rest command key')
            world._rest_commands.add((identifier(key[0], 'player_id'), identifier(key[1], 'command_id')))
        if not isinstance(data['maps'], dict): raise ValueError('maps must be an object')
        for map_id, row in data['maps'].items():
            identifier(map_id, 'map_id')
            if not isinstance(row, dict) or set(row) != {'population_epoch', 'revision', 'populated',
                    'snapshot', 'pending_reset', 'opened_chests', 'defeated_bosses'}:
                raise ValueError('invalid map checkpoint fields')
            epoch, revision, populated = row['population_epoch'], row['revision'], row['populated']
            if type(epoch) is not int or epoch < 0 or type(revision) is not int or revision < 0:
                raise ValueError('invalid saved map version')
            if type(populated) is not bool:
                raise ValueError('invalid saved population flag')
            if populated:
                if revision < 1 or not isinstance(row['snapshot'], dict):
                    raise ValueError('populated map requires a versioned snapshot')
            elif revision != 0 or row['snapshot'] is not None:
                raise ValueError('uninitialized map cannot contain a population snapshot')
            pending = row['pending_reset']
            if pending is not None and (not isinstance(pending, str) or not pending or
                                        len(pending) > 2048 or '\0' in pending):
                raise ValueError('invalid saved reset cause')
            world._maps[map_id] = _Map(epoch, revision, populated, row['snapshot'], pending,
                ids(row['opened_chests'], 'chest_id'), ids(row['defeated_bosses'], 'boss_id'))
        plans = tuple(plan for map_id in sorted(world._maps) for plan in world._resolve_reset(map_id))
        return world, plans
