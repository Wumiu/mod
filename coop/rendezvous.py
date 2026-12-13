"""Formal rendezvous barrier driven by a host world-ledger snapshot."""
import hashlib
import json
from copy import deepcopy

from coop.combat_epoch import CombatEpoch


def snapshot_payload(ledger):
    checkpoint = ledger.checkpoint()
    return {'world_id': checkpoint['world_id'], 'map_id': checkpoint['map_id'],
            'population_epoch': checkpoint['population_epoch'],
            'world_revision': checkpoint['revision'],
            'entities': checkpoint['entities'],
            'checksum': checkpoint['checksum']}


class RendezvousBarrier:
    def __init__(self, session_id, ledger, generation):
        self.ledger = ledger
        self.epoch = CombatEpoch(session_id, 1, 1, 1, generation)
        self.snapshot = None

    def begin(self):
        return self.epoch.begin_rendezvous()

    def send_snapshot(self):
        if self.epoch.state != CombatEpoch.SYNCING:
            raise ValueError('barrier not syncing')
        self.snapshot = snapshot_payload(self.ledger)
        self.epoch.snapshot_ready(self.snapshot['checksum'], self.snapshot['world_revision'])
        return deepcopy(self.snapshot)

    def bind(self, bindings):
        return self.epoch.bindings_ready(bindings)

    def apply(self, revision, checksum):
        return self.epoch.snapshot_applied(revision, checksum)

    def ack(self):
        return self.epoch.acknowledge()

    def open(self):
        return self.epoch.open()

    def summary(self):
        return {'snapshot': self.snapshot is not None,
                'checksum': self.snapshot['checksum'] if self.snapshot else None,
                **self.epoch.summary()}
