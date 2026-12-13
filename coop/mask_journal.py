"""Additive crash-mask journal and gated startup recovery planner.

When the coordinator dies mid-combat the game processes keep the 0x4000 mask
bit (and the original "Never" condition rewrites) that the native script set on
the NPC / world-unique / death / encounter groups. The native script publishes a
cumulative snapshot of every masked group here; the coordinator persists it. On
the next startup this module decides, BEFORE any native write, what is safe:

  none     no journal, or the previous lifetime proved it restored (cleared).
  restore  the journal identity matches the live game incarnation exactly, so
           the leaked bits belong to THIS process and can be restored with the
           proven formula ``(current & ~0x4000) | (original & 0x4000)``.
  discard  the identity differs (the game was restarted or is a foreign
           process): the old masks no longer exist here, so the stale journal is
           dropped without writing anything.
  blocked  the journal cannot be verified (corrupt checksum / schema). Nothing
           is proven safe, so the launcher falls back to a manual restart rather
           than blind-writing or silently re-arming (which would double-mask).

The planner never produces a blind ``& ~0x4000``: every restore op preserves the
original 0x4000 bit, and condition restores write back the exact captured bytes.
Offline and read-only; the actual in-process write is a separate gated probe.
"""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os

SCHEMA = 'bloodroot.mask_journal.v1'
IDENTITY_FIELDS = ('role', 'pid', 'process_started_100ns', 'dat_sha256', 'program', 'frame_resource')
ROLES = ('host', 'client')
MASK_BIT = 0x4000
CONDITION_BYTES = 16


class JournalFault(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def validate_identity(identity):
    if not isinstance(identity, dict) or set(identity) != set(IDENTITY_FIELDS):
        raise JournalFault('identity_fields', 'mask journal identity fields differ')
    if identity['role'] not in ROLES:
        raise JournalFault('identity_fields', 'invalid role')
    for name in ('pid', 'process_started_100ns', 'program', 'frame_resource'):
        if type(identity[name]) is not int:
            raise JournalFault('identity_fields', '%s must be an integer' % name)
    if identity['pid'] <= 0 or identity['program'] <= 0:
        raise JournalFault('identity_fields', 'pid/program must be positive')
    if not 9 <= identity['frame_resource'] <= 14:
        raise JournalFault('identity_fields', 'frame resource out of gameplay range')
    dat = identity['dat_sha256']
    if not isinstance(dat, str) or len(dat) != 64 or any(c not in '0123456789abcdef' for c in dat):
        raise JournalFault('identity_fields', 'dat_sha256 must be lowercase hex')
    return deepcopy(identity)


def validate_snapshot(snapshot, program):
    """Check offsets/values and prove every address derives from this program base."""
    if not isinstance(snapshot, dict) or set(snapshot) != {'masks', 'conditions'}:
        raise JournalFault('snapshot_fields', 'mask snapshot fields differ')
    if not isinstance(snapshot['masks'], list) or not isinstance(snapshot['conditions'], list):
        raise JournalFault('snapshot_fields', 'mask snapshot lists differ')
    masks, conditions, seen = [], [], set()
    for row in snapshot['masks']:
        if not isinstance(row, dict) or set(row) != {'offset', 'value', 'source'}:
            raise JournalFault('mask_fields', 'mask row fields differ')
        if type(row['offset']) is not int or row['offset'] < 0:
            raise JournalFault('mask_fields', 'mask offset must be a non-negative integer')
        if type(row['value']) is not int or not 0 <= row['value'] <= 0xFFFF:
            raise JournalFault('mask_fields', 'mask original value must be a u16')
        if row['source'] is not None and type(row['source']) not in (int, str):
            raise JournalFault('mask_fields', 'mask source must be int/string/null')
        address = program + row['offset'] + 4
        if address in seen:
            raise JournalFault('mask_fields', 'duplicate mask address')
        seen.add(address)
        masks.append({'offset': row['offset'], 'value': row['value'], 'source': row['source'], 'address': address})
    for row in snapshot['conditions']:
        if not isinstance(row, dict) or set(row) != {'offset', 'raw'}:
            raise JournalFault('condition_fields', 'condition row fields differ')
        if type(row['offset']) is not int or row['offset'] < 0:
            raise JournalFault('condition_fields', 'condition offset must be a non-negative integer')
        raw = row['raw']
        if not isinstance(raw, list) or len(raw) != CONDITION_BYTES or any(type(b) is not int or not 0 <= b <= 255 for b in raw):
            raise JournalFault('condition_fields', 'condition raw must be 16 bytes')
        conditions.append({'offset': row['offset'], 'raw': list(raw), 'address': program + row['offset']})
    return {'masks': masks, 'conditions': conditions}


def restore_ops(snapshot):
    """Ordered, idempotent restore operations. Conditions first, then mask bits.

    Each mask op carries the original value so the executor preserves the
    original 0x4000 bit; nothing here ever clears a bit that was originally set.
    """
    ops = []
    for condition in snapshot['conditions']:
        ops.append({'kind': 'condition', 'address': condition['address'], 'raw': list(condition['raw'])})
    for mask in snapshot['masks']:
        ops.append({'kind': 'mask', 'address': mask['address'], 'value': mask['value'],
                    'formula': '(current & ~0x4000) | (value & 0x4000)'})
    return ops


class MaskJournal:
    def __init__(self, path):
        self.path = str(path)

    def _write(self, record):
        tmp = self.path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as stream:
            json.dump(record, stream, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, self.path)

    def record(self, identity, snapshot):
        identity = validate_identity(identity)
        validate_snapshot(snapshot, identity['program'])
        payload = {'identity': identity, 'snapshot': deepcopy(snapshot)}
        record = {'schema': SCHEMA, 'status': 'armed', 'checksum': _hash(payload),
                  'payload': payload, 'at': datetime.now(timezone.utc).isoformat()}
        self._write(record)
        return {'masks': len(snapshot['masks']), 'conditions': len(snapshot['conditions'])}

    def clear(self, identity):
        identity = validate_identity(identity)
        record = {'schema': SCHEMA, 'status': 'cleared', 'identity': identity,
                  'at': datetime.now(timezone.utc).isoformat()}
        self._write(record)

    def load(self):
        if not os.path.exists(self.path):
            return None
        try:
            with open(self.path, encoding='utf-8') as stream:
                record = json.load(stream)
        except (OSError, ValueError):
            raise JournalFault('journal_corrupt', 'mask journal is unreadable')
        if not isinstance(record, dict) or record.get('schema') != SCHEMA:
            raise JournalFault('journal_corrupt', 'unsupported mask journal schema')
        if record.get('status') == 'cleared':
            validate_identity(record.get('identity'))
            return record
        if record.get('status') != 'armed':
            raise JournalFault('journal_corrupt', 'unknown mask journal status')
        payload = record.get('payload')
        if not isinstance(payload, dict) or _hash(payload) != record.get('checksum'):
            raise JournalFault('journal_corrupt', 'mask journal checksum mismatch')
        validate_identity(payload.get('identity'))
        validate_snapshot(payload.get('snapshot'), payload['identity']['program'])
        return record

    def plan_recovery(self, current_identity):
        current_identity = validate_identity(current_identity)
        try:
            record = self.load()
        except JournalFault as fault:
            return {'action': 'blocked', 'code': fault.code, 'message': str(fault)}
        if record is None or record.get('status') == 'cleared':
            return {'action': 'none'}
        stored = record['payload']['identity']
        if stored != current_identity:
            differing = [name for name in IDENTITY_FIELDS if stored.get(name) != current_identity.get(name)]
            return {'action': 'discard', 'code': 'identity_mismatch', 'differing': differing,
                    'message': 'mask journal belongs to another game incarnation; stale masks are not present here'}
        snapshot = validate_snapshot(record['payload']['snapshot'], current_identity['program'])
        return {'action': 'restore', 'identity': deepcopy(current_identity),
                'snapshot': deepcopy(snapshot), 'ops': restore_ops(snapshot)}


def restore_probe_source(plan):
    """Build the gated frida probe that executes a proven restore plan.

    The probe is idempotent and uses the same preserve-original-bit formula as
    native cleanup. It reports per-class verification so the coordinator can
    refuse to proceed (block) if the live write did not take.
    """
    if plan.get('action') != 'restore':
        raise ValueError('restore probe requires a restore plan')
    snapshot = plan['snapshot']
    body = {
        'conditions': [{'address': c['address'], 'raw': c['raw']} for c in snapshot['conditions']],
        'masks': [{'address': m['address'], 'value': m['value']} for m in snapshot['masks']],
    }
    return (
        "const J=" + json.dumps(body, sort_keys=True) + ";\n"
        "rpc.exports={recover(){\n"
        "for(const c of J.conditions){ptr(c.address).writeByteArray(c.raw);}\n"
        "for(const m of J.masks){const p=ptr(m.address);p.writeU16((p.readU16()&~0x4000)|(m.value&0x4000));}\n"
        "const conditionsOk=J.conditions.every(c=>{const now=Array.from(new Uint8Array(ptr(c.address).readByteArray(16)));return c.raw.every((v,i)=>v===now[i]);});\n"
        "const masksOk=J.masks.every(m=>(ptr(m.address).readU16()&0x4000)===(m.value&0x4000));\n"
        "return {kind:'mask_recovery_applied',conditions_ok:conditionsOk,masks_ok:masksOk,conditions:J.conditions.length,masks:J.masks.length};\n"
        "}};\n"
    )