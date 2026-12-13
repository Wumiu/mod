"""Compose host world, encounter and durable reward state.

The native boundary is explicit: verified room/spawn IDs enter here, and health
or reset plans leave here. This module never calls the game. An engine adapter
must acknowledge its actual writes before publishing a new population.
"""
from dataclasses import asdict, dataclass
from copy import deepcopy
import math
from threading import RLock

from .health import EncounterHealth
from .maps import MapCoordinator, ResetPlan, identifier, json_copy


@dataclass(frozen=True)
class NativeHealthPlan:
    map_id: str
    population_epoch: int
    write: object


class CoopAuthority:
    def __init__(self, store, reconnect_grace=15):
        if not isinstance(reconnect_grace, (int, float)) or not math.isfinite(reconnect_grace) or not 0 <= reconnect_grace <= 300:
            raise ValueError('invalid reconnect grace')
        self.store = store; self.grace = reconnect_grace; self._lock = RLock()
        self._revision, saved = store.load_checkpoint('authority')
        self._presence = {}; self._health = {}; self._resets = {}
        self.maps = MapCoordinator(store.world_id)
        if saved is not None:
            if not isinstance(saved, dict) or set(saved) != {'schema', 'maps', 'health', 'resets'} or saved['schema'] != 'bloodroot.authority.v1':
                raise ValueError('invalid authority checkpoint')
            self.maps, released = MapCoordinator.restore(saved['maps'], expected_world_id=store.world_id)
            for item in saved['health']:
                key = (identifier(item['map_id'], 'map_id'), item['epoch'])
                if type(key[1]) is not int or key[1] < 0 or key in self._health: raise ValueError('invalid encounter population key')
                self._health[key] = EncounterHealth.restore(item['state'])
            for item in saved['resets']:
                self._queue_resets((ResetPlan(**item),))
            self._queue_resets(released)

    def _clock(self, now):
        if type(now) not in (int, float) or not math.isfinite(now) or now < 0: raise ValueError('invalid authority clock')

    def _queue_resets(self, plans):
        for plan in plans:
            identifier(plan.map_id, 'map_id')
            if type(plan.population_epoch) is not int or plan.population_epoch < 1: raise ValueError('invalid reset epoch')
            if self.maps.view(plan.map_id).population_epoch != plan.population_epoch:
                raise ValueError('reset plan belongs to an obsolete population')
            self._resets[(plan.map_id, plan.population_epoch)] = plan

    def connect(self, player, map_id, now):
        if player not in ('p1', 'p2'): raise ValueError('unsupported player identity')
        self._clock(now); identifier(map_id, 'verified map_id')
        with self._lock:
            staged_maps = self.maps.fork()
            staged_health = deepcopy(self._health)
            result = staged_maps.enter(player, map_id)
            population = len(self._presence) + int(player not in self._presence)
            plans = []
            for (area, epoch), health in staged_health.items():
                if staged_maps.view(area).population_epoch != epoch: continue
                for write in health.population(population):
                    plans.append(NativeHealthPlan(area, epoch, write))
            # No visible map/presence changes if a health plan fails validation.
            self.maps = staged_maps; self._health = staged_health
            self._presence[player] = {'map_id': map_id, 'expires': None}
            self._queue_resets(result.reset_plans)
            return result, tuple(plans)

    def disconnect(self, player, now):
        self._clock(now)
        with self._lock:
            if player in self._presence:
                # Duplicate disconnect notices cannot extend grace indefinitely.
                row = self._presence[player]
                if row['expires'] is None: row['expires'] = now + self.grace

    def expire(self, now):
        self._clock(now)
        with self._lock:
            plans = []
            for player, row in list(self._presence.items()):
                if row['expires'] is not None and now >= row['expires']:
                    plans.extend(self.maps.leave(player)); del self._presence[player]
            self._queue_resets(plans)
            return tuple(plans)

    def register_enemy(self, map_id, epoch, entity_id, phase_id, verified_maximum, current):
        with self._lock:
            self._require_epoch(map_id, epoch)
            if (map_id, epoch) in self._resets: raise ValueError('native reset must be acknowledged before enemy registration')
            key = map_id, epoch
            if key not in self._health:
                self._health[key] = EncounterHealth(); self._health[key].population(max(1, len(self._presence)))
            write = self._health[key].register(entity_id, phase_id, verified_maximum, current)
            return NativeHealthPlan(map_id, epoch, write) if write else None

    def _require_epoch(self, map_id, epoch):
        if type(epoch) is not int or epoch != self.maps.view(map_id).population_epoch:
            raise ValueError('obsolete native population epoch')

    def acknowledge_health(self, plan, current, maximum):
        with self._lock:
            self._require_epoch(plan.map_id, plan.population_epoch)
            return self._health[(plan.map_id, plan.population_epoch)].acknowledge(plan.write, current, maximum)

    def observe_health(self, map_id, epoch, entity_id, phase_id, current):
        with self._lock:
            self._require_epoch(map_id, epoch)
            self._health[(map_id, epoch)].observe(entity_id, phase_id, current)

    def publish_map(self, map_id, epoch, revision, snapshot):
        with self._lock:
            if (map_id, epoch) in self._resets: raise ValueError('native reset has not been applied')
            return self.maps.publish(map_id, epoch, revision, snapshot)

    def begin_rest(self, player, command_id):
        with self._lock:
            # Do not advance an epoch halfway through a native HP transaction.
            for health in self._health.values(): health.checkpoint()
            plans = self.maps.begin_rest(player, command_id); self._queue_resets(plans)
            return plans

    def end_rest(self, player):
        with self._lock: return self.maps.end_rest(player)

    def acknowledge_reset(self, map_id, epoch):
        with self._lock:
            self._require_epoch(map_id, epoch)
            plan = self._resets.pop((map_id, epoch), None)
            if plan is None: return False
            for key in list(self._health):
                if key[0] == map_id and key[1] < epoch: del self._health[key]
            return True

    def record_reward(self, map_id, chest_id, reward_id, kind, command_id, owner=None):
        identifier(map_id, 'verified map_id')
        if kind == 'unique_item' and owner not in ('p1', 'p2'): raise ValueError('unsupported reward owner')
        with self._lock:
            result = self.store.record_reward(chest_id, reward_id, kind, command_id, owner)
            self.maps.record_chest_open(map_id, chest_id)
            if kind == 'shared_unlock': self.maps.record_shared_unlock(reward_id)
            return result

    def pending_resets(self):
        with self._lock: return tuple(plan for _, plan in sorted(self._resets.items()))

    def view(self, map_id):
        with self._lock:
            view = self.maps.view(map_id)
            return {'map_id': map_id, 'epoch': view.population_epoch, 'revision': view.revision,
                    'occupants': list(view.occupants), 'needs_population': view.needs_population,
                    'native_reset_pending': (map_id, view.population_epoch) in self._resets,
                    'snapshot': view.snapshot, 'permanent_progress': self.store.progress(),
                    'enemy_health': self._health[(map_id, view.population_epoch)].entities()
                        if (map_id, view.population_epoch) in self._health else [],
                    'health_units': 'combat_hp; normalized native adapters must convert by factor'}

    def save(self):
        with self._lock:
            payload = {'schema': 'bloodroot.authority.v1', 'maps': self.maps.checkpoint(),
                'health': [{'map_id': area, 'epoch': epoch, 'state': health.checkpoint()}
                           for (area, epoch), health in sorted(self._health.items())],
                'resets': [asdict(r) for _, r in sorted(self._resets.items())]}
            self._revision = self.store.save_checkpoint('authority', self._revision, payload)
            return self._revision
