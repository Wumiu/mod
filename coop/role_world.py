"""Runtime bridge between native host observations and persistent map ledgers.

Only the host observation feeds entity state. Travel changes presence, never a
population epoch. A verified accepted-statue action is the sole refresh input.
"""
import math

from coop.encounter import EncounterAuthority
from coop.maps import MapCoordinator
from coop.world_ledger import WorldLedger, dynamic_source, placement_source


def map_id(resource):
    if type(resource) is not int or resource < 0:
        raise ValueError('invalid gameplay resource')
    return 'resource-' + str(resource)


class HostWorldRuntime:
    def __init__(self, world_id, static_identities, encounter_profiles=None):
        self.maps = MapCoordinator(world_id)
        self.world_id = world_id
        self.static_identities = {int(resource): frozenset(ids)
                                  for resource, ids in static_identities.items()}
        self.ledgers = {}
        self.identities = {}
        self.encounters = {}
        # Native execution is session-local and deliberately not checkpointed.
        # Once managed, only the host's current resource/lifetime may mutate a
        # live world; other maps remain cached ledgers, never client simulations.
        self._execution_managed = False
        self._native_execution = None
        self._last_native_epoch = 0
        self._restored = False
        self._baseline_pending = None
        self._reconciliation = {}
        self._published_versions = {}
        for resource, profiles in (encounter_profiles or {}).items():
            resource = int(resource)
            if not isinstance(profiles, list) or len(profiles) > 64:
                raise ValueError('invalid resource encounter profile list')
            rows = [EncounterAuthority(world_id, profile) for profile in profiles]
            if len({row.encounter_id for row in rows}) != len(rows):
                raise ValueError('duplicate encounter identity')
            self.encounters[resource] = rows

    def bind_native_execution(self, resource, lifetime_epoch):
        if type(resource) is not int or resource < 0 or type(lifetime_epoch) is not int \
                or not self._last_native_epoch < lifetime_epoch:
            raise ValueError('invalid/stale host native execution scope')
        reentry=self._execution_managed or self._restored
        self._execution_managed = True
        self._last_native_epoch = lifetime_epoch
        self._native_execution = {'resource': resource, 'lifetime_epoch': lifetime_epoch}
        self._baseline_pending = dict(self._native_execution) if reentry and self.ledger(resource).entities else None
        return dict(self._native_execution)

    def complete_native_baseline(self, resource, lifetime_epoch):
        scope={'resource':resource,'lifetime_epoch':lifetime_epoch}
        if self._native_execution!=scope:
            raise ValueError('native baseline receipt belongs to another execution scope')
        pending=self._baseline_pending is not None
        self._baseline_pending=None
        self._reconciliation.pop(resource, None)
        return pending

    def reconciliation_required(self, resource):
        """Return sorted native identities awaiting authoritative resynchronization."""
        return sorted(self._reconciliation.get(resource, ()))

    def release_native_execution(self, resource, lifetime_epoch):
        expected = {'resource': resource, 'lifetime_epoch': lifetime_epoch}
        if not self._execution_managed or self._native_execution != expected:
            raise ValueError('host native execution release does not own the current scope')
        self._native_execution = None

    def native_execution(self):
        return dict(self._native_execution) if self._native_execution is not None else None

    def _require_native_execution(self, resource):
        if not self._execution_managed:
            return  # Legacy single-resource adapter; new multi-resource hosts bind explicitly.
        current = self._native_execution
        if current is None or current['resource'] != resource:
            raise ValueError('host native execution does not own this resource')

    def register_resource(self, resource, static_ids, encounter_profiles=()):
        """Admit a newly loaded source profile without resetting its world facts.

        A session may start outside a Boss map. Its encounters must be registered
        when that map is bound, rather than only at coordinator construction.
        Existing encounter state and command receipts survive every re-entry.
        """
        if type(resource) is not int or resource < 0:
            raise ValueError('invalid source resource')
        if not isinstance(static_ids, (set, frozenset, list, tuple)) or len(static_ids) > 4096 \
                or any(not isinstance(key, str) or not key for key in static_ids):
            raise ValueError('invalid source placement identities')
        if not isinstance(encounter_profiles, (list, tuple)) or len(encounter_profiles) > 64:
            raise ValueError('invalid source encounter profiles')
        prepared = [EncounterAuthority(self.world_id, profile) for profile in encounter_profiles]
        if any(row.resource != resource for row in prepared) or \
                len({row.encounter_id for row in prepared}) != len(prepared):
            raise ValueError('source encounters belong to another resource or are duplicated')
        current = {row.encounter_id: row for row in self.encounters.get(resource, [])}
        for row in prepared:
            old = current.get(row.encounter_id)
            if old is not None and old.profile != row.profile:
                raise ValueError('source encounter changed over a persistent world')
        # Publish only after validating the entire new registration.
        for row in prepared:
            current.setdefault(row.encounter_id, row)
        self.static_identities[resource] = self.static_identities.get(resource, frozenset()) | frozenset(static_ids)
        self.encounters[resource] = list(current.values())
        return {'resource': resource, 'placements': len(self.static_identities[resource]),
                'encounters': sorted(current)}

    def ledger(self, resource):
        if resource not in self.ledgers:
            self.ledgers[resource] = WorldLedger(self.world_id, map_id(resource))
            self.identities[resource] = {}
        return self.ledgers[resource]

    def _publish(self, resource):
        ledger = self.ledger(resource)
        version = (ledger.population_epoch, ledger.revision)
        if self._published_versions.get(resource) == version:
            return
        snapshot = ledger.checkpoint()
        snapshot['encounters'] = [row.summary() for row in self.encounters.get(resource, [])]
        self.maps.publish(map_id(resource), ledger.population_epoch - 1,
                            ledger.revision, snapshot)
        self._published_versions[resource] = version

    def _encounter(self, resource, encounter_id):
        for row in self.encounters.get(resource, []):
            if row.encounter_id == encounter_id:
                return row
        raise ValueError('unknown encounter in this resource')

    def encounter_summary(self, resource, encounter_id):
        return self._encounter(resource, encounter_id).summary()

    def _after_encounter(self, resource, encounter, before, result):
        if encounter.summary()['revision'] != before:
            self.ledger(resource).revision += 1
            self._publish(resource)
        return result

    def observe_encounter_entry(self, resource, encounter_id, player, inside, observation_id):
        encounter = self._encounter(resource, encounter_id)
        before = encounter.summary()['revision']
        result = encounter.observe_entry(player, inside, observation_id)
        return self._after_encounter(resource, encounter, before, result)

    def request_encounter_start(self, resource, encounter_id, player, command_id):
        encounter = self._encounter(resource, encounter_id)
        before = encounter.summary()['revision']
        result = encounter.request_start(player, command_id)
        return self._after_encounter(resource, encounter, before, result)

    def observe_encounter_native(self, resource, encounter_id, event, adopt_existing=False, rematch=False):
        self._require_native_execution(resource)
        encounter = self._encounter(resource, encounter_id)
        before = encounter.summary()['revision']
        result = encounter.observe_native(event, adopt_existing=adopt_existing, rematch=rematch)
        if encounter.summary()['revision'] != before:
            if result.get('outcome') == 'boss_defeated' and result.get('outcome_group') == event['source_group']:
                self.maps.record_boss_defeated(map_id(resource), encounter_id)
            if result['phase'] == 'completed':
                self.maps.record_shared_unlock('encounter:' + encounter_id + ':completed')
        return self._after_encounter(resource, encounter, before, result)

    def encounter_summaries(self):
        return [row.summary() for _, rows in sorted(self.encounters.items()) for row in rows]

    def reset_encounter_admission(self):
        for resource,rows in self.encounters.items():
            changed=False
            for row in rows:
                before=row.summary()['revision']
                row.reset_admission()
                changed=changed or row.summary()['revision']!=before
            if changed:
                self.ledger(resource).revision+=1
                self._publish(resource)
        return self.encounter_summaries()

    def _plans(self, plans):
        refreshed = []
        for plan in plans:
            for resource, ledger in self.ledgers.items():
                if map_id(resource) != plan.map_id:
                    continue
                epoch = ledger.refresh()
                if epoch != plan.population_epoch + 1:
                    raise ValueError('map/ledger population epoch diverged')
                self.identities[resource].clear()
                self._reconciliation.pop(resource, None)
                self._publish(resource)
                refreshed.append({'resource': resource, 'population_epoch': epoch,
                                  'world_revision': ledger.revision, 'cause': plan.cause})
        return refreshed

    def presence(self, role, resource, lifetime_epoch):
        if role not in ('host', 'client'):
            raise ValueError('invalid role')
        if type(lifetime_epoch) is not int or lifetime_epoch < 1:
            raise ValueError('invalid native lifetime')
        result = self.maps.enter(role, map_id(resource))
        self.ledger(resource)
        self._publish(resource)
        return self._plans(result.reset_plans)

    def leave(self, role):
        return self._plans(self.maps.leave(role))

    def clear_regular_entities(self, resource):
        """Clear regular-enemy ledger entries when a map becomes empty,
        so returning from another map reloads fresh mobs just like vanilla."""
        ledger = self.ledgers.get(resource)
        mapping = self.identities.get(resource)
        if ledger is None or mapping is None:
            return 0
        removed = 0
        for identity, key in list(mapping.items()):
            if identity.startswith('boss:') or identity.startswith('dynamic:'):
                continue
            if key in ledger.entities:
                ledger.entities.pop(key, None)
                mapping.pop(identity, None)
                removed += 1
        pending = self._reconciliation.get(resource)
        if pending:
            for identity in [i for i in pending if not i.startswith('boss:') and not i.startswith('dynamic:')]:
                pending.discard(identity)
            if not pending:
                self._reconciliation.pop(resource, None)
        if removed:
            ledger.revision += 1
            self._publish(resource)
        return removed

    @staticmethod
    def _source(row, static_ids):
        identity = row.get('id')
        spawn = row.get('spawn')
        if spawn is None:
            # Existing native markers are compiled placements. No dynamic spawn
            # is inferred from coordinates or a slot/creation ID.
            if identity not in static_ids:
                raise ValueError('enemy lacks a verified static placement')
            return placement_source(identity), 0
        if not isinstance(spawn, dict) or spawn.get('kind') not in ('dynamic', 'normal_boss'):
            raise ValueError('unsupported spawn provenance')
        required = {'kind', 'parent_id', 'event_point', 'ordinal', 'generation'}
        if set(spawn) != required or not isinstance(spawn['parent_id'], str) or not spawn['parent_id']:
            raise ValueError('incomplete dynamic spawn provenance')
        if not isinstance(spawn['event_point'], str) or not spawn['event_point']:
            raise ValueError('dynamic spawn event point required')
        if type(spawn['ordinal']) is not int or type(spawn['generation']) is not int:
            raise ValueError('invalid dynamic spawn generation')
        if spawn['kind'] == 'normal_boss':
            if spawn['ordinal'] < 0:
                raise ValueError('invalid dynamic source')
            source = 'boss:%s:%s:%d' % (spawn['parent_id'], spawn['event_point'], spawn['ordinal'])
        else:
            source = dynamic_source(spawn['parent_id'], spawn['event_point'], spawn['ordinal'])
        expected = 'dynamic:' + source
        if identity != expected:
            raise ValueError('dynamic native identity does not match its provenance')
        return source, spawn['generation']

    def observe(self, resource, enemies, allow_regular_respawn=False):
        """Apply one complete host observation; absent rows are never deaths.

        4096 is a malformed-packet/resource guard shared with snapshot paging,
        not an encounter selection limit. Native enrollment is separately bound
        to compiled placement identities and rejects untracked live entities.
        """
        if not isinstance(enemies, list) or len(enemies) > 4096:
            raise ValueError('invalid host enemy observation')
        self._require_native_execution(resource)
        ledger = self.ledger(resource)
        mapping = self.identities[resource]
        static_ids = self.static_identities.get(resource, frozenset())
        deferred = self.maps.reset_deferred(map_id(resource))
        seen = set()
        for row in enemies:
            if not isinstance(row, dict) or not isinstance(row.get('id'), str) or row['id'] in seen:
                raise ValueError('invalid/duplicate observed enemy')
            identity = row['id']; seen.add(identity)
            source, generation = self._source(row, static_ids)
            hp = row.get('hp')
            # Validate even when a baseline or reconciliation skips this row.
            # Keep the ledger's HP bound; only finite native overkill is clamped.
            if type(hp) not in (int, float) or hp > 10000000 or \
                    (type(hp) is float and not math.isfinite(hp)):
                raise ValueError('invalid observed HP')
            # A native killing blow drives AV7 past zero (the snapshot's own
            # state machine already calls hp<=0 dead); the ledger records the
            # overkill as death instead of rejecting the observation.
            if hp < 0:
                hp = 0
            key = mapping.get(identity)
            if key is None:
                key = ledger.register(source, max(hp, 1), hp, row.get('x', 0), row.get('y', 0), generation)
                mapping[identity] = key
            else:
                expected = ledger.entity(source, generation)
                if key != expected:
                    raise ValueError('enemy provenance changed during a population')
                # A newly loaded native map starts from original spawn values.
                # Those are not world facts until its authoritative baseline
                # has been applied and acknowledged. In particular, observing
                # the fresh native body cannot heal or revive a cached enemy.
                if self._baseline_pending is not None and self._baseline_pending['resource']==resource:
                    continue
                # A statue rest respawns the host's native map immediately, but
                # the shared population refresh waits until every occupant rests.
                # Until then the revived body belongs to the pending population;
                # ignore it rather than reviving a dead ledger entity.
                if deferred and hp > 0 and ledger.entities[key]['dead']:
                    continue
                # Regular Blood Root enemies respawn natively on room/map re-entry.
                # When Host-authoritative regular enemy sync is active, accept that
                # fresh Host spawn instead of force-killing it back to hp=0.
                if (allow_regular_respawn and row.get('spawn') is None
                        and not identity.startswith('boss:')
                        and hp > 0 and ledger.entities[key]['dead']):
                    ledger.respawn(key, max(hp, 1), hp, row.get('x', 0), row.get('y', 0))
                    pending_rec = self._reconciliation.get(resource)
                    if pending_rec:
                        pending_rec.discard(identity)
                        if not pending_rec:
                            self._reconciliation.pop(resource, None)
                elif hp > 0 and ledger.entities[key]['dead']:
                    # Native reappearance alone is not an authorized refresh. Keep
                    # every old world fact intact until the scope's baseline receipt
                    # or a real population refresh resolves this session-local drift.
                    self._reconciliation.setdefault(resource, set()).add(identity)
                    continue
                else:
                    if hp > ledger.entities[key]['maximum']:
                        ledger.raise_maximum(key, hp)
                    ledger.observe(key, row.get('x', 0), row.get('y', 0), hp)
            phase = row.get('phase', 0)
            if phase != ledger.entities[key]['phase']:
                ledger.phase(key, phase)
            state = row.get('state')
            if hp <= 0 or state in ('dead', 'corpse', 'absorbed'):
                ledger.death(key)
            if state == 'corpse' or (state is None and hp <= 0 and row.get('flags', 0) & 16):
                ledger.corpse(key)
            if state == 'absorbed' or row.get('absorbed') == 1:
                if not ledger.entities[key]['corpse']:
                    ledger.corpse(key)
                ledger.absorb(key)
        self._publish(resource)
        return ledger

    def commit_absorption(self, resource, identity):
        """An observed host native grant is authoritative even between snapshots."""
        self._require_native_execution(resource)
        ledger=self.ledger(resource)
        key=self.identities[resource].get(identity)
        if key is None:raise ValueError('native absorption has no registered corpse identity')
        ledger.death(key);ledger.corpse(key);ledger.absorb(key)
        self._publish(resource)
        return dict(ledger.entities[key])

    def rest(self, role, resource, lifetime_epoch, serial):
        if type(serial) is not int or serial < 1:
            raise ValueError('invalid accepted-statue serial')
        command = '%d:%d' % (lifetime_epoch, serial)
        plans = self.maps.begin_rest(role, command)
        return self._plans(plans)

    def join_pending_rest(self, role, resource):
        return self._plans(self.maps.join_pending_rest(role, map_id(resource)))

    def end_rest(self, role):
        self.maps.end_rest(role)

    def can_open(self, resource):
        view = self.maps.view(map_id(resource))
        return not view.reset_deferred and not view.needs_population

    def snapshot_entities(self, resource):
        ledger = self.ledger(resource)
        rows = []
        for identity, key in self.identities[resource].items():
            row = ledger.entities.get(key)
            if row is None or row['removed']:
                continue
            rows.append({'id': identity, 'hp': row['hp'], 'x': row['x'], 'y': row['y'],
                         'phase': row['phase'], 'dead': row['dead'], 'corpse': row['corpse'],
                         'absorbed': row['absorbed']})
        return rows

    def checkpoint(self):
        return {'schema': 'bloodroot.host_world_runtime.v2', 'world_id': self.world_id,
                'static_identities': {str(resource): sorted(ids)
                                      for resource, ids in self.static_identities.items()},
                'maps': self.maps.checkpoint(),
                'ledgers': [{'resource': resource, 'ledger': ledger.checkpoint(),
                             'identities': dict(self.identities[resource])}
                            for resource, ledger in sorted(self.ledgers.items())],
                'encounters': [{'resource': resource, 'encounter': row.checkpoint()}
                               for resource, rows in sorted(self.encounters.items()) for row in rows]}

    @classmethod
    def restore(cls, checkpoint):
        base = {'schema', 'world_id', 'static_identities', 'maps', 'ledgers'}
        if not isinstance(checkpoint, dict) or not base.issubset(checkpoint) or set(checkpoint) - base - {'encounters'}:
            raise ValueError('invalid host-world checkpoint')
        version = checkpoint['schema']
        if version not in ('bloodroot.host_world_runtime.v1', 'bloodroot.host_world_runtime.v2'):
            raise ValueError('unsupported host-world checkpoint')
        if (version.endswith('.v2')) != ('encounters' in checkpoint):
            raise ValueError('host-world checkpoint version and encounter state differ')
        static = {int(resource): set(ids) for resource, ids in checkpoint['static_identities'].items()}
        runtime = cls(checkpoint['world_id'], static)
        runtime._restored = True
        runtime.maps, plans = MapCoordinator.restore(checkpoint['maps'], expected_world_id=runtime.world_id)
        if not isinstance(checkpoint['ledgers'], list):
            raise ValueError('invalid host-world ledger list')
        for row in checkpoint['ledgers']:
            if not isinstance(row, dict) or set(row) != {'resource', 'ledger', 'identities'}:
                raise ValueError('invalid host-world ledger binding')
            resource = row['resource']
            if type(resource) is not int or resource in runtime.ledgers:
                raise ValueError('invalid/duplicate host-world resource')
            ledger = WorldLedger.restore(row['ledger'])
            if ledger.world_id != runtime.world_id or ledger.map_id != map_id(resource):
                raise ValueError('host-world ledger identity differs')
            identities = row['identities']
            if not isinstance(identities, dict) or any(key not in ledger.entities for key in identities.values()):
                raise ValueError('host-world entity binding differs')
            runtime.ledgers[resource] = ledger
            runtime.identities[resource] = dict(identities)
        for row in checkpoint.get('encounters', []):
            if not isinstance(row, dict) or set(row) != {'resource', 'encounter'}:
                raise ValueError('invalid host-world encounter binding')
            resource = row['resource']
            if type(resource) is not int:
                raise ValueError('invalid host-world encounter resource')
            encounter = EncounterAuthority.restore(row['encounter'])
            if encounter.world_id != runtime.world_id or encounter.resource != resource:
                raise ValueError('host-world encounter identity differs')
            rows = runtime.encounters.setdefault(resource, [])
            if any(row.encounter_id == encounter.encounter_id for row in rows):
                raise ValueError('duplicate host-world encounter')
            rows.append(encounter)
            runtime.ledger(resource)
        runtime._plans(plans)
        return runtime
