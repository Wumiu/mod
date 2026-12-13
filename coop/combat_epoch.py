"""Strict combat-generation and rendezvous barrier state machine.

The coordinator owns the generation. Native scripts may only act after OPEN.
Old generations are rejected by the complete key, never by resource alone.
"""
class CombatEpoch:
    CLOSED = 'CLOSED'
    SYNCING = 'SYNCING'
    OPEN = 'OPEN'
    DEGRADED = 'DEGRADED'

    def __init__(self, session_id, resource, host_epoch, client_epoch, generation):
        for value, name in ((resource, 'resource'), (host_epoch, 'host_epoch'),
                            (client_epoch, 'client_epoch'), (generation, 'generation')):
            if type(value) is not int or value < 0:
                raise ValueError('invalid ' + name)
        if generation < 1:
            raise ValueError('generation must start at 1')
        if not session_id:
            raise ValueError('session required')
        self.session_id = session_id
        self.resource = resource
        self.host_epoch = host_epoch
        self.client_epoch = client_epoch
        self.generation = generation
        self.state = self.CLOSED
        self.snapshot_checksum = None
        self.world_revision = None
        self.bindings = None
        self.applied_revision = None
        self.applied_checksum = None
        self.failure = None
        self.receipts = {}
        self._next_hit = 0
        self._next_attack = 0
        self._events = []

    def key(self):
        return {'session_id': self.session_id, 'resource': self.resource,
                'host_epoch': self.host_epoch, 'client_epoch': self.client_epoch,
                'combat_generation': self.generation}

    def _advance(self, step):
        self._events.append(step)
        return step

    def begin_rendezvous(self):
        if self.state not in (self.CLOSED, self.DEGRADED):
            raise ValueError('rendezvous already active')
        self.state = self.SYNCING
        self.failure = None
        return self._advance('syncing')

    def snapshot_ready(self, checksum, world_revision):
        if self.state != self.SYNCING: raise ValueError('barrier is not syncing')
        if not isinstance(checksum, str) or not checksum: raise ValueError('checksum required')
        if type(world_revision) is not int or world_revision < 0: raise ValueError('invalid world revision')
        self.snapshot_checksum = checksum; self.world_revision = world_revision
        return self._advance('snapshot_ready')

    def bindings_ready(self, bindings):
        if self.state != self.SYNCING or self.snapshot_checksum is None:
            raise ValueError('snapshot must be ready before binding')
        if not isinstance(bindings, dict): raise ValueError('bindings required')
        for entity, row in bindings.items():
            if not isinstance(entity, str) or not entity: raise ValueError('invalid entity')
            if not isinstance(row, dict) or set(row) != {'slot', 'creation_id'}:
                raise ValueError('binding must contain slot/creation_id')
            if type(row['slot']) is not int or type(row['creation_id']) is not int:
                raise ValueError('invalid binding identity')
        self.bindings = {key: dict(value) for key, value in bindings.items()}
        return self._advance('bindings_ready')

    def snapshot_applied(self, revision, checksum):
        if self.state != self.SYNCING or self.bindings is None:
            raise ValueError('bindings must be ready before apply')
        if revision != self.world_revision or checksum != self.snapshot_checksum:
            raise ValueError('applied snapshot differs')
        self.applied_revision = revision; self.applied_checksum = checksum
        return self._advance('snapshot_applied')

    def acknowledge(self):
        if self.state != self.SYNCING or self.applied_revision is None:
            raise ValueError('snapshot must be applied before ack')
        return self._advance('snapshot_ack')

    def open(self):
        if self.state != self.SYNCING or self.applied_revision is None:
            raise ValueError('barrier incomplete')
        self.state = self.OPEN
        self._next_hit = 0; self._next_attack = 0
        return self._advance('combat_open')

    def fail(self, reason):
        self.state = self.DEGRADED; self.failure = str(reason)[:300]
        return self._advance('degraded')

    def close(self, reason='closed'):
        self.state = self.CLOSED; self.failure = str(reason)[:300]
        self._next_hit = 0; self._next_attack = 0
        return self._advance('closed')

    def _accept(self, channel, packet):
        if self.state != self.OPEN:
            return {'accepted': False, 'reason': 'combat closed'}
        required = {'session_id', 'resource', 'host_epoch', 'client_epoch',
                    'combat_generation', 'channel', 'sequence'}
        if not isinstance(packet, dict) or not required <= set(packet):
            return {'accepted': False, 'reason': 'incomplete key'}
        if packet['session_id'] != self.session_id or packet['resource'] != self.resource:
            return {'accepted': False, 'reason': 'stale key'}
        if packet['host_epoch'] != self.host_epoch or packet['client_epoch'] != self.client_epoch:
            return {'accepted': False, 'reason': 'stale epoch'}
        if packet['combat_generation'] != self.generation:
            return {'accepted': False, 'reason': 'stale generation'}
        if packet['channel'] != channel:
            return {'accepted': False, 'reason': 'wrong channel'}
        sequence = packet['sequence']
        if type(sequence) is not int or sequence < 0:
            return {'accepted': False, 'reason': 'invalid sequence'}
        expected = self._next_hit if channel == 'hit' else self._next_attack
        if sequence < expected:
            return {'accepted': False, 'reason': 'duplicate or stale sequence'}
        if sequence != expected:
            return {'accepted': False, 'reason': 'sequence gap'}
        if channel == 'hit': self._next_hit += 1
        else: self._next_attack += 1
        return {'accepted': True, 'sequence': sequence, 'key': self.key()}

    def accept_hit(self, packet):
        return self._accept('hit', packet)

    def accept_attack(self, packet):
        return self._accept('attack', packet)

    def acknowledge_channel(self, channel, sequence, receipt):
        if channel not in ('hit', 'attack'): raise ValueError('invalid channel')
        if not isinstance(receipt, str) or not receipt: raise ValueError('receipt required')
        self.receipts[(channel, sequence)] = receipt
        return {'channel': channel, 'sequence': sequence, 'receipt': receipt, **self.key()}

    def summary(self):
        return {'key': self.key(), 'state': self.state, 'failure': self.failure,
                'snapshot_checksum': self.snapshot_checksum,
                'world_revision': self.world_revision,
                'applied_revision': self.applied_revision,
                'next_hit': self._next_hit, 'next_attack': self._next_attack,
                'bindings': 0 if self.bindings is None else len(self.bindings),
                'receipts': len(self.receipts), 'events': list(self._events)}
