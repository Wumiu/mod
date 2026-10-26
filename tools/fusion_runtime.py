"""Read-only Fusion 32-bit observations; SDK layouts remain game-specific candidates.

OCValues holds initial configuration. Mutable instance values are reached through
headerObject.hoOffsetValue -> rVal.rvpValues -> CValue[]. Never conflate them.
"""
from collections import defaultdict
from dataclasses import dataclass
import math
import struct

import numpy as np

PROFILE = 'clickteam-sdk-32-candidate-v1'
HEADER_SIZE = 0x88
MAX_OBJECT_SIZE = 0x20000
VALUE_COUNT = 26
CVALUE_SIZE = 16


@dataclass(frozen=True)
class Region:
    base: int
    size: int
    protection: int


def pointer(value):
    return 0x10000 <= value < 0xFFFF0000


def u32(data, offset):
    return struct.unpack_from('<I', data, offset)[0]


def parse_header(data, address, runheader=None):
    if data is None or len(data) < HEADER_SIZE:
        return None
    number, = struct.unpack_from('<h', data, 0)
    size, run, common = u32(data, 4), u32(data, 8), u32(data, 0x44)
    if not (0 <= number <= 0x7FFF and HEADER_SIZE <= size <= MAX_OBJECT_SIZE and size % 4 == 0):
        return None
    if not (pointer(run) and pointer(common)) or (runheader is not None and run != runheader):
        return None
    return {
        'addr': address, 'num': number, 'size': size, 'runhdr': run,
        'self_pointer_candidate': u32(data, 0x0C),
        'oi': struct.unpack_from('<h', data, 0x12)[0],
        'object_type': struct.unpack_from('<h', data, 0x18)[0],
        'creation_id': struct.unpack_from('<H', data, 0x1A)[0],
        'com': common, 'x': struct.unpack_from('<i', data, 0x4C)[0],
        'y': struct.unpack_from('<i', data, 0x54)[0],
        'flags': struct.unpack_from('<H', data, 0x7C)[0],
        'value_offset': struct.unpack_from('<i', data, 0x80)[0],
    }


def scan_block(data, base, runheader=None):
    """Bounded aligned scan; retain high slots, negative coordinates and >2GiB pointers."""
    if data is None or len(data) < HEADER_SIZE:
        return []
    words = np.frombuffer(data[:len(data) // 4 * 4], dtype='<u4')
    count = (len(data) - HEADER_SIZE) // 4 + 1
    size, run, common = words[1:count + 1], words[2:count + 2], words[17:count + 17]
    mask = ((words[:count] & 0xFFFF) <= 0x7FFF)
    mask &= (size >= HEADER_SIZE) & (size <= MAX_OBJECT_SIZE) & ((size & 3) == 0)
    mask &= (run >= 0x10000) & (run < 0xFFFF0000) & (common >= 0x10000) & (common < 0xFFFF0000)
    if runheader is not None:
        mask &= run == runheader
    result = []
    for index in np.flatnonzero(mask):
        offset = int(index) * 4
        row = parse_header(data[offset:offset + HEADER_SIZE], base + offset, runheader)
        if row is not None:
            result.append(row)
    return result


def scan_objects(process, runheader=None, block_size=4 * 1024 * 1024):
    if block_size < HEADER_SIZE or block_size % 4:
        raise ValueError('scan block size must be aligned and at least one header')
    rows = {}
    for region in process.regions():
        if region.protection & 0xFF not in (0x04, 0x08, 0x40, 0x80):
            continue
        end = min(region.base + region.size, 0x100000000)
        for base in range(region.base, end, block_size):
            # Header overlap catches objects straddling block boundaries.
            length = min(block_size + HEADER_SIZE - 4, end - base)
            data = process.read(base, length)
            if data is None:
                # A single decommitted page must not discard the whole region.
                for page in range(base, min(base + block_size, end), 0x1000):
                    for row in scan_block(process.read(page, min(0x1000, end - page)), page, runheader):
                        rows[row['addr']] = row
                continue
            for row in scan_block(data, base, runheader):
                rows[row['addr']] = row
    return sorted(rows.values(), key=lambda row: row['addr'])


def frame_observation(process, runheader):
    data = process.read(runheader, 0xE0)
    if data is None or len(data) < 0xE0:
        return None
    frame = u32(data, 0x1C)
    width, height, camera_x, camera_y = struct.unpack_from('<4i', data, 0xA8)
    if not pointer(frame) or not (0 < width <= 10000000 and 0 < height <= 10000000):
        return None
    return {'runhdr': runheader, 'frame_pointer_candidate': frame,
            'width': width, 'height': height, 'camera_x_candidate': camera_x,
            'camera_y_candidate': camera_y, 'loop_count_candidate': u32(data, 0xD0),
            'timer_candidate': u32(data, 0xD4)}


def discover_runheaders(process, rows, minimum_objects=16):
    """Return competing hypotheses rather than silently choosing a dense <300 table."""
    groups = defaultdict(list)
    for row in rows:
        groups[row['runhdr']].append(row)
    hypotheses = []
    for runheader, members in groups.items():
        slots = {row['num'] for row in members}
        if len(slots) < minimum_objects or len(slots) / len(members) < 0.9:
            continue
        frame = frame_observation(process, runheader)
        if frame is None:
            continue
        common = process.read(members[0]['com'], 4)
        if common is None or len(common) != 4 or not (0x40 <= u32(common, 0) <= 0x1000000):
            continue
        hypotheses.append({'runhdr': runheader, 'objects': len(members),
                           'unique_slots': len(slots), 'frame': frame})
    return sorted(hypotheses, key=lambda item: (-item['unique_slots'], item['runhdr']))


def decode_cvalues(data, count=VALUE_COUNT):
    if data is None or len(data) != count * CVALUE_SIZE:
        raise ValueError('incomplete CValue array')
    values = []
    for index in range(count):
        offset = index * CVALUE_SIZE
        tag = u32(data, offset)
        if tag == 0:
            values.append({'kind': 'integer', 'value': struct.unpack_from('<i', data, offset + 8)[0]})
        elif tag == 2:
            value, = struct.unpack_from('<d', data, offset + 8)
            if not math.isfinite(value):
                raise ValueError(f'non-finite CValue at index {index}')
            values.append({'kind': 'double', 'value': value})
        elif tag == 1:
            # Do not dereference or guess at string contents.
            values.append({'kind': 'string_pointer', 'address': u32(data, offset + 8)})
        else:
            raise ValueError(f'unknown CValue type {tag} at index {index}')
    return values


def initial_values(process, row):
    """Return explicitly labelled OC defaults, never current HP."""
    data = process.read(row['com'], 0x40)
    if data is None or len(data) != 0x40:
        return {'status': 'unavailable', 'reason': 'OC unreadable'}
    size, offset = u32(data, 0), struct.unpack_from('<H', data, 0x26)[0]
    if not (0x40 <= size <= 0x1000000 and 0x28 <= offset <= size - 2):
        return {'status': 'unavailable', 'reason': 'OC bounds invalid'}
    count_data = process.read(row['com'] + offset, 2)
    if count_data is None or len(count_data) != 2:
        return {'status': 'unavailable', 'reason': 'OC value count unreadable'}
    count, = struct.unpack('<H', count_data)
    if count > 1024 or offset + 2 + count * 4 > size:
        return {'status': 'unavailable', 'reason': 'OC value count out of bounds'}
    data = process.read(row['com'] + offset + 2, count * 4)
    if data is None or len(data) != count * 4:
        return {'status': 'unavailable', 'reason': 'OC values unreadable'}
    return {'status': 'observed', 'source': 'OC.initial_values',
            'values': list(struct.unpack(f'<{count}i', data))}


def identity(row):
    return tuple(row[key] for key in ('addr', 'num', 'creation_id', 'oi', 'runhdr'))


def observe_object(process, scanned):
    """Bracket external reads with header checks; fail closed on detected reuse."""
    address = scanned['addr']
    header = process.read(address, HEADER_SIZE)
    row = parse_header(header, address, scanned['runhdr'])
    if row is None or identity(row) != identity(scanned):
        return None
    row['initial_values'] = initial_values(process, row)
    runtime = {'status': 'unavailable', 'source': 'rVal.rvpValues.CValue',
               'layout_verified_in_game': False}
    offset = row['value_offset']
    if not (HEADER_SIZE <= offset <= row['size'] - 4):
        runtime['reason'] = 'hoOffsetValue outside object'
    else:
        raw_pointer = process.read(address + offset, 4)
        values_pointer = u32(raw_pointer, 0) if raw_pointer is not None and len(raw_pointer) == 4 else 0
        if not pointer(values_pointer):
            runtime['reason'] = 'rvpValues unavailable'
        else:
            raw = process.read(values_pointer, VALUE_COUNT * CVALUE_SIZE)
            try:
                runtime.update(status='candidate', values=decode_cvalues(raw),
                               values_pointer=values_pointer, raw_hex=raw.hex())
            except ValueError as error:
                runtime['reason'] = str(error)
    row['runtime_values'] = runtime
    row['header_hex'] = header.hex()
    final = parse_header(process.read(address, HEADER_SIZE), address, scanned['runhdr'])
    if final is None or identity(final) != identity(row) or final['value_offset'] != offset or final['com'] != row['com']:
        return None
    # Destruction may start without changing the slot or generation yet.
    if row['flags'] & 1 or final['flags'] & 1:
        return None
    if runtime['status'] == 'candidate':
        # A relocation of the instance value array also invalidates this observation.
        again = process.read(address + offset, 4)
        if again != raw_pointer:
            return None
    return row


def compare_snapshots(capture, before_index, after_index):
    if capture.get('schema') != 'bloodroot.evidence.v1':
        raise ValueError('unsupported evidence schema; legacy baselines are not live-value evidence')
    if before_index < 0 or after_index <= before_index:
        raise ValueError('select two snapshots in increasing order')
    before, after = capture['snapshots'][before_index], capture['snapshots'][after_index]
    if before['frame_epoch'] != after['frame_epoch']:
        raise ValueError('frame transition observed; instance identities are not comparable')
    if not before['frame_stable'] or not after['frame_stable']:
        raise ValueError('capture overlaps a frame transition')
    before_frame, after_frame = before['frame'], after['frame']
    context = ('runhdr', 'frame_pointer_candidate', 'width', 'height')
    if any(before_frame[key] != after_frame[key] for key in context):
        raise ValueError('different frame context')
    if after_frame['loop_count_candidate'] < before_frame['loop_count_candidate']:
        raise ValueError('frame loop counter reset')
    a = {identity(row): row for row in before['objects']}
    b = {identity(row): row for row in after['objects']}
    changes = []
    for key in sorted(a.keys() & b.keys()):
        old, new = a[key]['runtime_values'], b[key]['runtime_values']
        if old['status'] != 'candidate' or new['status'] != 'candidate':
            continue
        for index, (x, y) in enumerate(zip(old['values'], new['values'])):
            if x['kind'] == y['kind'] and x['kind'] in ('integer', 'double') and x['value'] != y['value']:
                changes.append({'addr': key[0], 'num': key[1], 'creation_id': key[2],
                                'oi': key[3], 'value_index': index,
                                'before': x['value'], 'after': y['value']})
    return {'matched_instances': len(a.keys() & b.keys()), 'gone': len(a.keys() - b.keys()),
            'new': len(b.keys() - a.keys()), 'numeric_changes': changes,
            'interpretation': 'SDK-layout candidates; changes do not identify HP or establish atomic snapshots'}
