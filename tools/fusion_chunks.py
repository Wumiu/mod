"""Read the local Fusion Unicode container and its compiled event records.

This is an offline inspector, not a game patch. Chunk/encoding references:
CTFAK/CTFAK2.0, Core/CTFAK.Core/Memory/Decryption.cs and CCN/Chunks;
event field definitions: Clickteam Windows SDK Inc/Cncf.h.
Unknown opcodes and parameter payloads remain raw; no HP meaning is inferred.
"""
import argparse
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import mmap
from pathlib import Path
import struct
import zlib


MAX_DECODED = 64 * 1024 * 1024


@dataclass(frozen=True)
class Chunk:
    offset: int
    kind: int
    flags: int
    size: int

    @property
    def payload(self):
        return self.offset + 8

    @property
    def end(self):
        return self.payload + self.size


def chunks(data, start, end):
    if not 0 <= start <= end <= len(data):
        raise ValueError('invalid chunk parent bounds')
    while start < end:
        if end - start < 8:
            raise ValueError(f'truncated chunk header at {start:#x}')
        kind, flags, size = struct.unpack_from('<HHI', data, start)
        item = Chunk(start, kind, flags, size)
        if item.end > end:
            raise ValueError(f'chunk {kind:#x} exceeds its parent at {start:#x}')
        yield item
        start = item.end


def inflate(data, expected):
    if not 0 <= expected <= MAX_DECODED:
        raise ValueError('decoded chunk exceeds limit')
    decoder = zlib.decompressobj()
    result = decoder.decompress(data, expected + 1)
    if (len(result) != expected or not decoder.eof or
            decoder.unused_data or decoder.unconsumed_tail):
        raise ValueError('compressed chunk length or stream boundary mismatch')
    return result


def cipher_table(material):
    """Fusion's metadata-derived permutation; byte arithmetic wraps at 256."""
    if len(material) > 254:
        raise ValueError('unsupported metadata key length')
    key = bytearray(256)
    key[:len(material)] = material
    rotation, checksum = 54, 54
    for pos in range(len(material) + 1):
        rotation = ((rotation >> 1) | (rotation << 7)) & 255
        key[pos] ^= rotation
        checksum = (checksum + key[pos] * (2 + (rotation & 1))) & 255
    key[len(material) + 1] = checksum
    table = list(range(256))
    rotation, cursor, keypos = 54, 0, 0
    for pos in range(256):
        rotation = ((rotation >> 1) | (rotation << 7)) & 255
        if rotation == key[keypos]:
            rotation, keypos = 27, 0
        cursor = (cursor + (rotation ^ key[keypos]) + table[pos]) & 255
        table[pos], table[cursor] = table[cursor], table[pos]
        keypos = (keypos + 1) & 255
    return table


def transform(data, initial):
    table = initial.copy()
    cursor = 0
    result = bytearray(len(data))
    for pos, value in enumerate(data):
        i = (pos + 1) & 255
        cursor = (cursor + table[i]) & 255
        table[i], table[cursor] = table[cursor], table[i]
        result[pos] = value ^ table[(table[i] + table[cursor]) & 255]
    return bytes(result)


def decode(data, item, table=None, build=295):
    raw = bytes(data[item.payload:item.end])
    if item.flags == 0:
        return raw
    if item.flags == 2:
        if table is None:
            raise ValueError('encrypted chunk before metadata key')
        return transform(raw, table)
    if item.flags not in (1, 3) or len(raw) < 8:
        raise ValueError('unknown encoding or truncated compressed chunk')
    expected, = struct.unpack_from('<I', raw)
    encoded = bytearray(raw[4:])
    if item.flags == 3:
        if table is None:
            raise ValueError('encrypted chunk before metadata key')
        if item.kind & 1 and build > 284:
            encoded[0] ^= (item.kind ^ (item.kind >> 8)) & 255
        encoded = transform(encoded, table)
    compressed, = struct.unpack_from('<I', encoded)
    if compressed != len(encoded) - 4:
        raise ValueError(f'compressed length mismatch in {item.kind:#x}')
    return inflate(encoded[4:], expected)


EXPRESSION_PARAMS = {15, 22, 23, 27, 28, 45, 46, 52, 53, 54, 59, 62}


def expression_tokens(raw):
    if len(raw) < 6:
        raise ValueError('truncated expression')
    comparison, = struct.unpack_from('<H', raw)
    pos, tokens = 2, []
    while pos + 4 <= len(raw):
        kind, opcode = struct.unpack_from('<hh', raw, pos)
        if kind == opcode == 0:
            if pos + 4 != len(raw):
                raise ValueError('trailing expression bytes')
            return {'comparison': comparison, 'tokens': tokens}
        if len(raw) - pos < 6:
            raise ValueError('truncated expression token')
        size, = struct.unpack_from('<H', raw, pos + 4)
        if size < 6 or pos + size > len(raw):
            raise ValueError('expression token exceeds parameter')
        payload = raw[pos + 6:pos + size]
        token = {'type': kind, 'opcode': opcode, 'raw_hex': payload.hex(), 'offset': pos}
        if kind == -1 and opcode == 0 and len(payload) == 4:
            token['integer'] = struct.unpack('<i', payload)[0]
        elif kind == -1 and opcode == 3:
            token['string'] = payload.decode('utf-16le').rstrip('\0')
        elif kind == -1 and opcode == 24 and len(payload) == 6:
            token['global_index'] = struct.unpack_from('<H', payload, 4)[0]
        elif kind >= 0 and len(payload) >= 4:
            token['oi'], token['oi_list'] = struct.unpack_from('<Hh', payload)
            if opcode == 16 and len(payload) == 6:
                token['alterable_index'] = struct.unpack_from('<H', payload, 4)[0]
        tokens.append(token)
        pos += size
    raise ValueError('missing expression terminator')


def object_parameters(code, payload):
    """Decode SDK object/position/create references, retaining unknown forms raw.

    Build-295 compiled parameters can include trailing alignment bytes. These
    references are control/data dependencies, not proof of player ownership.
    """
    result = {}
    if code == 1 and len(payload) in (6, 8):
        oilist, oi, kind = struct.unpack_from('<hHh', payload)
        result['object_reference'] = {'oi': oi, 'oi_list': oilist, 'type': kind}
    if code in (9, 16) and len(payload) >= 22:
        # PositionParam is 22 bytes with SDK packing; compiled records may pad.
        parent, flags, x, y, slope, angle, direction, kind, oilist, layer = struct.unpack_from('<HHhhhhIhhh', payload)
        result['position'] = {'parent_oi': parent, 'flags': flags, 'x': x, 'y': y,
                              'slope': slope, 'angle': angle, 'direction': direction,
                              'parent_type': kind, 'oi_list': oilist, 'layer': layer}
        if code == 9 and len(payload) in (30, 32):
            hfii, oi = struct.unpack_from('<HH', payload, 22)
            result['created_object'] = {'oi': oi, 'hfii': hfii}
    if code == 69 and len(payload) >= 8:
        count, = struct.unpack_from('<I', payload)
        if count <= 32768 and len(payload) == 8 + 4 * count and payload[-4:] == b'\xff' * 4:
            result['selection_objects'] = [{'oi': oi, 'oi_list': oilist}
                for oi, oilist in (struct.unpack_from('<Hh', payload, 4 + 4*i) for i in range(count))]
    return result


# Observed numeric-global dispatch in this build's native system-action table.
# The paired optimized handlers use direct indexes (odd) or one-based expression
# indexes (even). E.g. opcode 32, RVA 0x424E0, adds to array[expression - 1].
GLOBAL_WRITES = {3: ('set', 'direct'), 4: ('subtract', 'direct'), 5: ('add', 'direct')}
for _opcode in range(27, 39):
    GLOBAL_WRITES[_opcode] = ('set' if _opcode < 31 else 'add' if _opcode < 35 else 'subtract',
                              'direct' if _opcode % 2 else 'one_based_expression')


def global_write(event):
    """Describe a known numeric-global action; leave dynamic targets unresolved."""
    if event['type'] != -1 or event['opcode'] not in GLOBAL_WRITES:
        return None
    operation, mode = GLOBAL_WRITES[event['opcode']]
    target = event['parameters'][0] if event['parameters'] else {}
    result = {'index': None, 'opcode': event['opcode'], 'operation': operation,
              'index_mode': mode, 'parameter_code': target.get('code'),
              'raw_hex': target.get('raw_hex')}
    if mode == 'direct' and target.get('code') == 49 and 'index' in target:
        result['index'] = target['index']
    elif mode == 'one_based_expression' and target.get('code') == 52:
        tokens = target.get('expression', {}).get('tokens', [])
        if len(tokens) == 1 and type(tokens[0].get('integer')) is int:
            number = tokens[0]['integer']
            result['source_index_number'] = number
            if 1 <= number <= 65536:
                result['index'] = number - 1
            else:
                # Negative indexes can select engine-special globals; they are
                # not members of the ordinary application CValue array.
                result['engine_special_or_invalid_index'] = True
    return result


def parse_event(data, offset, end, condition):
    header = 16 if condition else 14
    if end - offset < header:
        raise ValueError(f'truncated event at {offset:#x}')
    size, kind, opcode, oi, oilist, flags, flags2, count, deftype = struct.unpack_from('<HhhHhBBBB', data, offset)
    stop = offset + size
    if size < header or stop > end:
        raise ValueError(f'invalid event boundary at {offset:#x}')
    params, pos = [], offset + header
    for _ in range(count):
        if pos + 4 > stop:
            raise ValueError('truncated parameter header')
        length, code = struct.unpack_from('<HH', data, pos)
        if length < 4 or pos + length > stop:
            raise ValueError('parameter exceeds event')
        payload = data[pos + 4:pos + length]
        param = {'code': code, 'raw_hex': payload.hex()}
        if code in (3, 4, 10, 11, 12, 14, 17, 26, 31, 43, 44, 49, 50, 57, 58, 60, 61) and len(payload) == 2:
            param['short'] = struct.unpack('<h', payload)[0]
        if code in (49, 50) and len(payload) in (2, 4, 6):
            param['index'] = struct.unpack_from('<H', payload)[0]
        param.update(object_parameters(code, payload))
        if code in EXPRESSION_PARAMS:
            # Some extension parameters use an expression code with a private
            # representation. Preserve the original bytes if it is not standard.
            try:
                param['expression'] = expression_tokens(payload)
            except (ValueError, UnicodeError) as error:
                param['expression_error'] = str(error)
        params.append(param)
        pos += length
    if pos != stop:
        raise ValueError(f'unconsumed event bytes at {offset:#x}: {stop - pos}')
    return {'offset': offset, 'size': size, 'type': kind, 'opcode': opcode,
            'oi': oi, 'oi_list': oilist, 'flags': flags, 'flags2': flags2,
            'parameters': params}, stop


def event_groups(data, build=295):
    pos = 0
    runtime_offset = 0
    result = {'groups': []}
    while pos < len(data):
        marker = data[pos:pos + 4]
        pos += 4
        if marker == b'ER>>':
            if len(data) - pos < 42:
                raise ValueError('truncated event program header')
            result['max_objects'], result['max_oi'], result['players'] = struct.unpack_from('<3H', data, pos)
            qualifiers, = struct.unpack_from('<H', data, pos + 40)
            if pos + 42 + qualifiers * 4 > len(data):
                raise ValueError('qualifiers exceed event program')
            result['qualifiers'] = [list(struct.unpack_from('<Hh', data, pos + 42 + i * 4))
                                    for i in range(qualifiers)]
            pos += 42 + qualifiers * 4
        elif marker in (b'ERes', b'ERop'):
            if len(data) - pos < 4:
                raise ValueError('truncated event section')
            result[marker.decode()] = struct.unpack_from('<I', data, pos)[0]
            pos += 4
        elif marker == b'ERev':
            if len(data) - pos < 4:
                raise ValueError('truncated event group section')
            length, = struct.unpack_from('<I', data, pos)
            pos += 4
            stop = pos + length
            if stop > len(data):
                raise ValueError('event groups exceed program')
            while pos < stop:
                header_size = 16 if build >= 284 else 14
                if stop - pos < header_size:
                    raise ValueError('truncated event group')
                size, ncond, nact, flags = struct.unpack_from('<hBBH', data, pos)
                end = pos - size
                if size >= 0 or end > stop or -size < header_size:
                    raise ValueError(f'invalid group size at {pos:#x}')
                group = {'offset': pos, 'runtime_offset': runtime_offset, 'size': -size, 'flags': flags,
                         'conditions': [], 'actions': []}
                cursor = pos + header_size
                for is_condition, count, name in ((True, ncond, 'conditions'), (False, nact, 'actions')):
                    for _ in range(count):
                        event, cursor = parse_event(data, cursor, end, is_condition)
                        event['runtime_offset'] = runtime_offset + event['offset'] - pos
                        group[name].append(event)
                if cursor != end:
                    raise ValueError(f'unconsumed group bytes at {pos:#x}: {end - cursor}')
                result['groups'].append(group)
                runtime_offset += group['size']
                pos = end
        elif marker == b'<<ER':
            if pos != len(data):
                raise ValueError('trailing event program bytes')
            return result
        else:
            raise ValueError(f'unknown event section {marker!r} at {pos - 4:#x}')
    raise ValueError('missing end of event program')


# Observed in every instance section of the pinned local build. Preserve this
# format check without guessing whether the fixed trailer is a checksum/magic.
INSTANCE_SECTION_TRAILER = bytes.fromhex('9c70e1fb')


def frame_instances(raw, known_objects=None):
    """Decode the local build's 20-byte placement records, preserving auxiliaries."""
    if len(raw) < 4:
        raise ValueError('truncated frame-instance count')
    count, = struct.unpack_from('<I', raw)
    if count > 65536 or len(raw) != 8 + count * 20 or raw[-4:] != INSTANCE_SECTION_TRAILER:
        raise ValueError('invalid frame-instance record boundaries')
    rows, handles = [], set()
    for index in range(count):
        handle, oi, x, y, aux0, aux1, layer, aux2 = struct.unpack_from('<HHiiHHHH', raw, 4 + index * 20)
        if handle in handles:
            raise ValueError('duplicate frame-instance handle')
        if known_objects is not None and oi not in known_objects:
            raise ValueError('frame instance references an unknown object')
        handles.add(handle)
        rows.append({'handle': handle, 'oi': oi, 'x': x, 'y': y, 'layer': layer,
                     'aux_words': [aux0, aux1, aux2], 'source_record_index': index})
    return rows


class GameFile:
    def __init__(self, path):
        self.path = Path(path)
        self.file = self.path.open('rb')
        self.data = None
        try:
            self.data = mmap.mmap(self.file.fileno(), 0, access=mmap.ACCESS_READ)
            self._load()
        except BaseException:
            self.close()
            raise

    def _load(self):
        if len(self.data) < 48 or self.data[32:36] != b'PAMU':
            raise ValueError('expected local Unicode Fusion container at offset 32')
        self.build = struct.unpack_from('<I', self.data, 44)[0]
        self.items = list(chunks(self.data, 48, len(self.data)))
        by_kind = {c.kind: c for c in self.items}
        self.metadata = {kind: decode(self.data, by_kind[kind]).decode('utf-16le').rstrip('\0')
                         for kind in (0x2224, 0x223B, 0x222E)}
        order = (0x2224, 0x223B, 0x222E) if self.build > 284 else (0x222E, 0x2224, 0x223B)
        material = bytes(b for kind in order for b in self.metadata[kind].encode('utf-16le') if b)
        self.table = cipher_table(material)
        names = decode(self.data, by_kind[0x2254]).decode('utf-16le').split('\0')
        headers = decode(self.data, by_kind[0x2253])
        if len(headers) % 16 or len(names) != len(headers) // 16 + 1 or names[-1]:
            raise ValueError('object header/name bank mismatch')
        self.objects = {}
        for index in range(len(headers) // 16):
            handle, kind, flags, ink, effect = struct.unpack_from('<HhIII', headers, index * 16)
            self.objects[handle] = {'handle': handle, 'type': kind, 'flags': flags, 'name': names[index]}

    def close(self):
        if self.data is not None:
            self.data.close()
        self.file.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def frames(self, indices=None, include_instances=False):
        index = 0
        for frame in self.items:
            if frame.kind != 0x3333:
                continue
            current = index
            index += 1
            if indices and current not in indices:
                continue
            if frame.flags:
                raise ValueError('encoded outer frames not supported')
            children = {c.kind: c for c in chunks(self.data, frame.payload, frame.end)}
            plain = lambda kind: decode(self.data, children[kind], self.table, self.build)
            header = plain(0x3334)
            name = plain(0x3335).decode('utf-16le').rstrip('\0')
            width, height = struct.unpack_from('<2I', header)
            row = {'index': current, 'offset': frame.offset, 'name': name, 'width': width, 'height': height}
            if include_instances:
                row['instances'] = frame_instances(plain(0x3338), self.objects) if 0x3338 in children else []
            if 0x333D in children:
                raw = plain(0x333D)
                row['events_sha256'] = hashlib.sha256(raw).hexdigest()
                row['events'] = event_groups(raw, self.build)
            yield row


@contextmanager
def frame_source(path, resource, game=None, include_instances=False):
    """Yield one parsed frame, borrowing a cached catalog frame when supplied.

    ``game`` is a StaticGameCatalog (or any object exposing
    ``frames(indices, include_instances=, copy=)``); the borrowed frame is
    read-only and must not be mutated. Without it the DAT is opened and parsed
    here, exactly as before. This lets every profile compiler in one prepare
    share the single parse the live match already paid for.
    """
    if game is not None:
        yield next(game.frames([resource], include_instances=True, copy=False))
    else:
        with GameFile(path) as raw:
            yield next(raw.frames([resource], include_instances=include_instances))


def references(event):
    """Keep expression reads as well as direct event targets in searches."""
    objects = {event['oi']} if event['type'] >= 0 else set()
    globals_ = set()
    for param in event['parameters']:
        objects.update(row['oi'] for row in param.get('selection_objects', []))
        if 'object_reference' in param:
            objects.add(param['object_reference']['oi'])
        if 'position' in param:
            objects.add(param['position']['parent_oi'])
        if 'created_object' in param:
            objects.add(param['created_object']['oi'])
        if param['code'] == 49 and 'index' in param:
            globals_.add(param['index'])
        for token in param.get('expression', {}).get('tokens', []):
            if 'oi' in token:
                objects.add(token['oi'])
            if 'global_index' in token:
                globals_.add(token['global_index'])
    write = global_write(event)
    if write is not None and write['index'] is not None:
        globals_.add(write['index'])
    objects.discard(0xFFFF)  # Absolute positions and selection-list terminators.
    return objects, globals_


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('game', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--object', type=int, action='append', default=[])
    parser.add_argument('--frame', type=int, action='append', default=[])
    parser.add_argument('--global-value', type=int, action='append', default=[])
    parser.add_argument('--inputs', action='store_true', help='include keyboard/player input groups')
    args = parser.parse_args()
    with GameFile(args.game) as game:
        report = {'schema': 'bloodroot.static_events.v1', 'build': game.build,
                  'source_sha256': hashlib.sha256(game.data).hexdigest(),
                  'objects': list(game.objects.values()), 'frames': [],
                  'limitations': ['Compiled events are not proof of runtime ownership or independent player control.',
                                  'Frame index is build-local; runtime frame mapping remains to be verified.',
                                  'Unknown expression and extension parameters retain raw bytes.']}
        for frame in game.frames(args.frame):
            program = frame.pop('events', None)
            if program:
                groups = program.pop('groups')
                frame['program'] = program
                frame['group_count'] = len(groups)
                frame['condition_opcodes'] = dict(Counter(f"{e['type']}:{e['opcode']}" for g in groups for e in g['conditions']))
                frame['action_opcodes'] = dict(Counter(f"{e['type']}:{e['opcode']}" for g in groups for e in g['actions']))
                selected = []
                for group in groups:
                    events = group['conditions'] + group['actions']
                    matched = not (args.object or args.global_value or args.inputs)
                    for event in events:
                        oi, global_values = references(event)
                        matched |= bool(oi.intersection(args.object) or global_values.intersection(args.global_value))
                    matched |= args.inputs and any(e['type'] in (-6, -7) for e in group['conditions'])
                    if matched:
                        selected.append(group)
                frame['groups'] = selected
            report['frames'].append(frame)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open('x', encoding='utf-8', newline='\n') as out:
            json.dump(report, out, ensure_ascii=True, allow_nan=False, separators=(',', ':'))
            out.write('\n')
        print(json.dumps({'output': str(args.output), 'objects': len(game.objects),
                          'frames': [{k: f.get(k) for k in ('index', 'name', 'width', 'height', 'group_count')} for f in report['frames']]}, ensure_ascii=True))


if __name__ == '__main__':
    main()
