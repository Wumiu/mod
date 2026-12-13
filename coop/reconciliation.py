"""Full-generation operation receipts and bounded reconciliation.

Every hit/attack is identified by session, map, both native lifetimes, combat
Generation, channel and sequence. Closing a queue never means that its operations
completed: unresolved hits must be reconciled with a later authoritative snapshot.
This module performs no native calls.
"""
from dataclasses import dataclass, field

OUTCOMES = ('awaiting_reconciliation', 'committed', 'rejected',
            'cancelled', 'superseded_by_snapshot')
KEY_FIELDS = ('session_id', 'resource', 'host_epoch', 'client_epoch',
              'combat_generation', 'channel', 'sequence')


def validate_key(key, channel=None):
    if not isinstance(key, dict) or set(key) != set(KEY_FIELDS):
        raise ValueError('incomplete operation key')
    if not isinstance(key['session_id'], str) or not key['session_id']:
        raise ValueError('session_id required')
    if key['channel'] not in ('hit', 'attack') or channel and key['channel'] != channel:
        raise ValueError('invalid operation channel')
    for name in ('resource', 'host_epoch', 'client_epoch', 'combat_generation', 'sequence'):
        if type(key[name]) is not int or key[name] < 0:
            raise ValueError('invalid ' + name)
    if key['host_epoch'] < 1 or key['client_epoch'] < 1 or key['combat_generation'] < 1:
        raise ValueError('operation lifetime/generation must start at 1')
    return dict(key)


def identity(key):
    key = validate_key(key)
    return tuple(key[name] for name in KEY_FIELDS)


@dataclass
class Operation:
    key: dict
    target: str
    outcome: str = 'awaiting_reconciliation'
    receipt: str = None
    reason: str = None
    snapshot_id: str = None
    payload: dict = field(default_factory=dict)

    def as_dict(self):
        return {**self.key, 'target': self.target, 'outcome': self.outcome,
                'receipt': self.receipt, 'reason': self.reason,
                'snapshot_id': self.snapshot_id}


class OperationLedger:
    def __init__(self, session_id):
        if not isinstance(session_id, str) or not session_id:
            raise ValueError('session_id required')
        self.session_id = session_id
        self._rows = {}
        self._order = []

    def register(self, key, target, payload=None):
        key = validate_key(key)
        if key['session_id'] != self.session_id:
            raise ValueError('operation session differs')
        ident = identity(key)
        if ident in self._rows:
            raise ValueError('duplicate operation')
        if not isinstance(target, str) or not target:
            raise ValueError('target required')
        row = Operation(key, target, payload=dict(payload or {}))
        self._rows[ident] = row
        self._order.append(ident)
        return row

    def _get(self, key):
        row = self._rows.get(identity(key))
        if row is None:
            raise ValueError('unknown operation')
        return row

    def resolve(self, key, outcome, receipt, reason=None):
        row = self._get(key)
        if outcome not in ('committed', 'rejected', 'cancelled'):
            raise ValueError('invalid terminal outcome')
        if row.outcome not in ('awaiting_reconciliation', outcome):
            raise ValueError('operation already resolved')
        if not isinstance(receipt, str) or not receipt:
            raise ValueError('receipt required')
        if row.receipt is not None and row.receipt != receipt:
            raise ValueError('conflicting receipt')
        row.outcome = outcome
        row.receipt = receipt
        row.reason = None if reason is None else str(reason)[:200]
        return row

    def mark_committed(self, key, receipt):
        return self.resolve(key, 'committed', receipt)

    def mark_rejected(self, key, receipt, reason):
        return self.resolve(key, 'rejected', receipt, reason)

    def close_generation(self, generation, reason='presence lost'):
        if type(generation) is not int or generation < 1:
            raise ValueError('invalid generation')
        for ident in self._order:
            row = self._rows[ident]
            if row.key['combat_generation'] != generation:
                continue
            if row.outcome != 'awaiting_reconciliation':
                continue
            if row.key['channel'] == 'attack':
                row.outcome = 'cancelled'
                row.reason = str(reason)[:200]
            else:
                # A hit may already have changed host HP. Only the next host
                # snapshot can prove whether it committed; do not cancel it here.
                row.reason = str(reason)[:200]
        return self.summary()

    def apply_snapshot(self, snapshot_id, checksum, committed=(), world_revision=0):
        if not snapshot_id or not checksum:
            raise ValueError('snapshot identity required')
        if type(world_revision) is not int or world_revision < 0:
            raise ValueError('invalid world revision')
        committed = {identity(key) for key in committed}
        for ident in self._order:
            row = self._rows[ident]
            if row.outcome != 'awaiting_reconciliation':
                continue
            if ident in committed:
                row.outcome = 'committed'
                row.receipt = snapshot_id
            elif row.key['channel'] == 'hit':
                row.outcome = 'superseded_by_snapshot'
                row.snapshot_id = snapshot_id
                row.reason = str(checksum)[:200]
            else:
                row.outcome = 'cancelled'
                row.snapshot_id = snapshot_id
                row.receipt = snapshot_id
        return self.summary()

    def unresolved(self):
        return [row.as_dict() for row in self._rows.values()
                if row.outcome == 'awaiting_reconciliation']

    def summary(self):
        rows = [row.as_dict() for row in self._rows.values()]
        counts = {name: 0 for name in OUTCOMES}
        for row in rows:
            counts[row['outcome']] += 1
        return {'session_id': self.session_id, 'operations': len(rows),
                'counts': counts, 'unresolved': self.unresolved(),
                'complete': not any(row['outcome'] == 'awaiting_reconciliation' for row in rows)}

    def finalize(self):
        result = self.summary()
        result['final'] = result['complete']
        return result
