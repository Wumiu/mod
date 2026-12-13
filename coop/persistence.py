"""Offline persistence/ownership coordination for the co-op world.

Profiles and world revisions commit together through a journal. Slot switches
cannot reuse an old sidecar, and a map has at most one simulation owner.
"""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json

PROFILE_FIELDS = ('attributes', 'hp', 'mp', 'equipment', 'skills', 'inventory', 'pose', 'state')


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _profile(value):
    if not isinstance(value, dict) or set(value) != set(PROFILE_FIELDS):
        raise ValueError('profile fields differ')
    return deepcopy(value)


class PersistenceCoordinator:
    def __init__(self, world_id, build, save_slot, coop_world):
        for value, name in ((world_id, 'world_id'), (build, 'build'),
                            (save_slot, 'save_slot'), (coop_world, 'coop_world')):
            if not value: raise ValueError('invalid ' + name)
        self.world_id = world_id
        self.build = build
        self.save_slot = save_slot
        self.coop_world = coop_world
        self.profiles = {}
        self.world = {'revision': 0, 'value': {}}
        self.revision = 0
        self.receipts = {}
        self.journal = []

    def world_binding(self):
        return {'world_id': self.world_id, 'build': self.build,
                'save_slot': self.save_slot, 'coop_world': self.coop_world}

    def set_profile(self, player, value):
        if player not in ('p1', 'p2'): raise ValueError('invalid player')
        self.profiles[player] = _profile(value)

    def set_world(self, value):
        if not isinstance(value, dict): raise ValueError('world must be object')
        self.world['value'] = deepcopy(value)

    def commit(self, journal_path):
        """Two-phase journal write: prepare, then apply. Returns a receipt."""
        if set(self.profiles) != {'p1', 'p2'}:
            raise ValueError('both profiles required')
        revision = self.revision + 1
        payload = {'world': self.world_binding(), 'profiles': deepcopy(self.profiles),
                   'world_state': deepcopy(self.world['value']), 'revision': revision,
                   'receipts': deepcopy(self.receipts)}
        checksum = _hash(payload)
        record = {'schema': 'bloodroot.persistence_commit.v1', 'status': 'prepared',
                  'revision': revision, 'checksum': checksum, 'payload': payload,
                  'at': datetime.now(timezone.utc).isoformat()}
        with open(journal_path, 'w', encoding='utf-8') as stream:
            json.dump(record, stream, sort_keys=True); stream.flush()
        self.revision = revision
        self.world['revision'] = revision
        self.journal.append(record)
        record['status'] = 'committed'
        return {'revision': revision, 'checksum': checksum}

    def recover(self, journal_path):
        with open(journal_path, encoding='utf-8') as stream:
            record = json.load(stream)
        if record.get('schema') != 'bloodroot.persistence_commit.v1':
            raise ValueError('unsupported journal')
        if _hash(record['payload']) != record['checksum']:
            raise ValueError('journal checksum mismatch')
        self.revision = record['revision']
        self.world['revision'] = self.revision
        self.profiles = deepcopy(record['payload']['profiles'])
        return record['status']

    def switch_slot(self, save_slot, coop_world, sidecar_world_id=None):
        if sidecar_world_id == self.world_id:
            raise ValueError('old sidecar cannot be reused for a new slot')
        if not save_slot or not coop_world: raise ValueError('slot/world required')
        self.save_slot = save_slot; self.coop_world = coop_world
        self.profiles = {}; self.receipts = {}; self.revision = 0
        return self.world_binding()

    def grant_reward(self, reward_id, command_id, receipt, before, after):
        if not all((reward_id, command_id, receipt)):
            raise ValueError('reward identity required')
        key = (reward_id, command_id)
        if key in self.receipts:
            return {'duplicate': True, 'receipt': self.receipts[key]}
        if before != after:
            raise ValueError('reward fingerprint changed')
        self.receipts[key] = {'receipt': receipt, 'fingerprint': _hash(before)}
        return {'duplicate': False, 'receipt': receipt}

    def reconcile_rewards(self, inventory_fingerprint):
        missing = []
        for (reward_id, command_id), row in self.receipts.items():
            if row['fingerprint'] != _hash(inventory_fingerprint):
                missing.append({'reward_id': reward_id, 'command_id': command_id})
        return {'reconciled': not missing, 'missing': missing}


class MapOwnership:
    def __init__(self, maps):
        if not maps: raise ValueError('maps required')
        self.owner = {map_id: None for map_id in maps}
        self.snapshots = {}

    def acquire(self, map_id):
        if map_id not in self.owner: raise ValueError('unknown map')
        if self.owner[map_id] is not None: raise ValueError('map already owned')
        self.owner[map_id] = 'acquiring'

    def freeze(self, map_id):
        if self.owner.get(map_id) != 'acquiring': raise ValueError('not acquiring')
        self.owner[map_id] = 'frozen'

    def snapshot(self, map_id, value):
        if self.owner.get(map_id) != 'frozen': raise ValueError('not frozen')
        self.snapshots[map_id] = deepcopy(value)
        self.owner[map_id] = 'snapshot'

    def handoff(self, map_id, new_owner):
        if self.owner.get(map_id) != 'snapshot': raise ValueError('snapshot not confirmed')
        if map_id not in self.snapshots: raise ValueError('snapshot missing')
        self.owner[map_id] = new_owner
        return {'map_id': map_id, 'owner': new_owner, 'snapshot': self.snapshots[map_id]}

    def release(self, map_id):
        if map_id in self.owner: self.owner[map_id] = None

    def dormant(self, map_id):
        return self.owner.get(map_id) is None and map_id in self.snapshots
