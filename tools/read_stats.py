"""Capture bounded raw evidence for exact displayed-stat anchors; never write HP."""
import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import struct
import subprocess
import sys

import numpy as np

if __package__:
    from . import fusion_runtime as fusion
    from .capture_evidence import find_pid, process_metadata, sha256_file
    from .windows_process import WindowsProcess
else:
    import fusion_runtime as fusion
    from capture_evidence import find_pid, process_metadata, sha256_file
    from windows_process import WindowsProcess


SCHEMA = 'bloodroot.stat_evidence.v1'
STRIDE = 16
BYTE_LIMIT = 200 * 1024


def validate_anchors(anchors, tolerance):
    if not (4 <= len(anchors) <= 16) or not all(math.isfinite(value) for value in anchors):
        raise ValueError('supply 4..16 finite displayed values in known field order')
    if len(set(anchors)) < 3:
        raise ValueError('anchors need at least three distinct values')
    if not math.isfinite(tolerance) or not (0 <= tolerance <= 0.01):
        raise ValueError('tolerance must be 0..0.01')


def find_runs(data, base, anchors, tolerance=1e-6):
    """Find every matching run at every 4-byte-aligned phase, including the last slot."""
    validate_anchors(anchors, tolerance)
    result = []
    span = (len(anchors) - 1) * STRIDE + 8
    for phase in range(0, STRIDE, 4):
        count = (len(data) - phase - span) // STRIDE + 1
        if count <= 0:
            continue
        mask = np.ones(count, dtype=bool)
        for index, expected in enumerate(anchors):
            values = np.ndarray((count,), dtype='<f8', buffer=data,
                                offset=phase + index * STRIDE, strides=(STRIDE,))
            with np.errstate(invalid='ignore', over='ignore'):
                mask &= np.isfinite(values) & (np.abs(values - expected) <= tolerance)
        result.extend(base + phase + int(index) * STRIDE for index in np.flatnonzero(mask))
    return sorted(result)


def blocks(process, overlap, statistics, block_size=1024 * 1024):
    """Keep only a bounded block, with readable-page recovery and boundary overlap."""
    for region in process.regions():
        if region.protection & 0xFF not in (0x04, 0x08, 0x40, 0x80):
            continue
        end = min(region.base + region.size, 0x100000000)
        for base in range(region.base, end, block_size):
            length = min(block_size + overlap, end - base)
            data = process.read(base, length)
            if data is not None:
                statistics['bytes_read'] += len(data)
                yield base, data
                continue
            statistics['block_read_failures'] += 1
            tail = b''
            for page in range(base, base + length, 0x1000):
                data = process.read(page, min(0x1000, base + length - page))
                if data is None:
                    statistics['unreadable_pages'] += 1
                    tail = b''
                    continue
                statistics['bytes_read'] += len(data)
                yield page - len(tail), tail + data
                tail = (tail + data)[-overlap:] if overlap else b''


def window(process, base, size):
    base = max(0, base)
    size = min(size, 0x100000000 - base)
    data = process.read(base, size)
    return {'base': base, 'size': size, 'hex': data.hex() if data is not None else None}


def inspect_window(candidate, anchors, tolerance=1e-6):
    observed = candidate['window']
    if observed['hex'] is None:
        return {'status': 'unavailable'}
    data = bytes.fromhex(observed['hex'])
    if len(data) != observed['size']:
        raise ValueError('window byte count does not match its declared size')
    offset = candidate['payload_address'] - observed['base']
    if offset < 8 or offset + (len(anchors) - 1) * STRIDE + 16 > len(data):
        raise ValueError('stat anchors fall outside the supplied raw window')
    values, prefix, suffix, prefix_padding, suffix_padding = [], [], [], [], []
    for index in range(len(anchors)):
        position = offset + index * STRIDE
        value, = struct.unpack_from('<d', data, position)
        values.append(value if math.isfinite(value) else None)
        tag, padding = struct.unpack_from('<II', data, position - 8)
        prefix.append(tag)
        prefix_padding.append(padding)
        tag, padding = struct.unpack_from('<II', data, position + 8)
        suffix.append(tag)
        suffix_padding.append(padding)
    return {'status': 'observed', 'values': values,
            'anchors_match': all(value is not None and abs(value - expected) <= tolerance for value, expected in zip(values, anchors)),
            'sdk_prefix': {'type_tags': prefix, 'padding_words': prefix_padding, 'all_double_tags': all(tag == 2 for tag in prefix)},
            'payload_first_suffix': {'type_tags': suffix, 'padding_words': suffix_padding, 'all_double_tags': all(tag == 2 for tag in suffix)},
            'interpretation': 'Repeated 16-byte records can support both shifted views; tags alone do not prove array origin, ownership, or current HP.'}


def owner_links(process, rows, candidates, limit=8):
    for candidate in candidates:
        candidate.update(owners=[], owner_candidate_count=0)
    for scanned in rows:
        address = scanned['addr']
        raw = process.read(address, fusion.HEADER_SIZE)
        row = fusion.parse_header(raw, address, scanned['runhdr'])
        if row is None or fusion.identity(row) != fusion.identity(scanned) or row['flags'] & 1:
            continue
        offset = row['value_offset']
        if not (fusion.HEADER_SIZE <= offset <= row['size'] - 4):
            continue
        slot = process.read(address + offset, 4)
        root = struct.unpack('<I', slot)[0] if slot is not None and len(slot) == 4 else 0
        if not fusion.pointer(root):
            continue
        for candidate in candidates:
            payload = candidate['payload_address']
            possibilities = {}
            for name, shift in [('sdk_prefix_index', 8), ('payload_first_index', 0)]:
                delta = payload - root - shift
                # This is a bounded ownership hypothesis, not an asserted array length.
                if delta >= 0 and delta % STRIDE == 0 and delta // STRIDE < 256:
                    possibilities[name] = delta // STRIDE
            if not possibilities:
                continue
            root_window = window(process, root, 32 * STRIDE)
            final = fusion.parse_header(process.read(address, fusion.HEADER_SIZE), address, scanned['runhdr'])
            if (final is None or fusion.identity(final) != fusion.identity(row)
                    or final['value_offset'] != offset or final['flags'] & 1
                    or final['size'] != row['size'] or final['com'] != row['com']
                    or process.read(address + offset, 4) != slot):
                continue
            candidate['owner_candidate_count'] += 1
            if len(candidate['owners']) >= limit:
                continue
            oc = process.read(row['com'], 4)
            oc_size = struct.unpack('<I', oc)[0] if oc is not None else 0
            candidate['owners'].append({'identity': list(fusion.identity(row)), 'size': row['size'],
                'header_hex': raw.hex(), 'value_offset': offset, 'slot_address': address + offset,
                'slot_hex': slot.hex(), 'values_pointer': root, **possibilities,
                'runtime_root_window': root_window,
                'pointer_inside_oc_candidate': 0x40 <= oc_size <= 0x1000000 and row['com'] <= root < row['com'] + oc_size,
                'initial_values': fusion.initial_values(process, row)})


def pointer_references(process, candidates, statistics, limit=16):
    targets = {}
    for index, candidate in enumerate(candidates):
        candidate['references'] = []
        for prefix in range(33):
            for shift, interpretation in [(8, 'sdk_prefix'), (0, 'payload_first')]:
                target = candidate['payload_address'] - shift - prefix * STRIDE
                if fusion.pointer(target):
                    targets.setdefault(target, []).append((index, prefix, interpretation))
    if not targets:
        return
    query = np.array(sorted(targets), dtype='<u4')
    seen = set()
    for base, data in blocks(process, 4, statistics):
        words = np.frombuffer(data[:len(data) // 4 * 4], dtype='<u4')
        for offset in np.flatnonzero(np.isin(words, query)):
            address, target = base + int(offset) * 4, int(words[offset])
            if address in seen:
                continue
            if not any(len(candidates[index]['references']) < limit for index, _, _ in targets[target]):
                continue
            seen.add(address)
            for index, prefix, interpretation in targets[target]:
                found = candidates[index]['references']
                if len(found) < limit:
                    found.append({'address': address, 'target': target, 'word_hex': struct.pack('<I', target).hex(),
                                  'preceding_records_candidate': prefix, 'interpretation': interpretation})
        if all(len(candidate['references']) >= limit for candidate in candidates):
            break


def module_location(address, modules):
    for module in modules:
        if module['base'] <= address < module['base'] + module['size']:
            return {'module': module['name'], 'rva': address - module['base']}
    return None


def capture(process, anchors, tolerance=1e-6, max_candidates=8, references=False):
    validate_anchors(anchors, tolerance)
    metadata = process_metadata(process)
    # Share fingerprints and load mappings, not machine-specific absolute paths.
    metadata.pop('image_path', None)
    for module in metadata.get('modules', []):
        module.pop('path', None)
        if 'hash_error' in module:
            module['hash_error'] = 'unavailable'
    statistics = {'bytes_read': 0, 'block_read_failures': 0, 'unreadable_pages': 0}
    addresses = set()
    capped = False
    for base, data in blocks(process, len(anchors) * STRIDE, statistics):
        addresses.update(find_runs(data, base, anchors, tolerance))
        if len(addresses) > max_candidates:
            capped = True
            break
    candidates = []
    for address in sorted(addresses)[:max_candidates]:
        candidate = {'payload_address': address, 'window': window(process, address - 32, 32 + 18 * STRIDE)}
        candidate['analysis'] = inspect_window(candidate, anchors, tolerance)
        candidates.append(candidate)
    rows = fusion.scan_objects(process) if candidates else []
    owner_links(process, rows, candidates)
    runheaders = []
    for hypothesis in fusion.discover_runheaders(process, rows):
        runheader = dict(hypothesis, functions=[])
        for name, offset in [('move_candidate', 0x3E4), ('position_candidate', 0x3F0), ('collision_candidate', 0x3EC)]:
            raw = process.read(hypothesis['runhdr'] + offset, 4)
            address = struct.unpack('<I', raw)[0] if raw is not None else None
            runheader['functions'].append({'role_candidate': name, 'field_offset': offset,
                'word_hex': raw.hex() if raw is not None else None, 'address': address,
                'module_location': module_location(address, metadata.get('modules', [])) if address is not None else None})
        runheaders.append(runheader)
    reference_statistics = {'bytes_read': 0, 'block_read_failures': 0, 'unreadable_pages': 0}
    if references:
        pointer_references(process, candidates, reference_statistics)
    return {'schema': SCHEMA, 'evidence_kind': 'process_observation', 'created_at': datetime.now(timezone.utc).isoformat(),
            'process': metadata, 'layout_verified_in_game': False,
            'query': {'anchors': anchors, 'stride': STRIDE, 'alignment': 4, 'tolerance': tolerance},
            'scan': statistics, 'candidate_limit_reached': capped, 'candidates': candidates,
            'object_headers_examined': len(rows), 'runheaders': runheaders,
            'reference_scan': {'requested': references, 'maximum_per_candidate': 16, **reference_statistics},
            'limitations': ['Exact displayed-value matches do not establish current HP or authoritative storage.',
                            'Mutable memory reads are not atomic.', 'Owner links and function offsets remain SDK-layout hypotheses.',
                            'Only writable pages and bounded pointer prefixes were searched.',
                            'No writes, injection, or gameplay input were performed.']}


def inspect_evidence(evidence):
    if evidence.get('schema') != SCHEMA:
        raise ValueError('unsupported stat evidence schema')
    query = evidence['query']
    validate_anchors(query['anchors'], query['tolerance'])
    results = []
    for candidate in evidence['candidates']:
        result = {'payload_address': candidate['payload_address'],
                  'analysis': inspect_window(candidate, query['anchors'], query['tolerance']), 'owners': []}
        for owner in candidate.get('owners', []):
            row = fusion.parse_header(bytes.fromhex(owner['header_hex']), owner['identity'][0])
            root, = struct.unpack('<I', bytes.fromhex(owner['slot_hex']))
            if row is None or list(fusion.identity(row)) != owner['identity'] or root != owner['values_pointer']:
                raise ValueError('owner metadata does not match its raw bytes')
            if owner['slot_address'] != row['addr'] + row['value_offset'] or owner['value_offset'] != row['value_offset']:
                raise ValueError('owner value-slot address is inconsistent')
            delta = candidate['payload_address'] - root
            for name, shift in [('sdk_prefix_index', 8), ('payload_first_index', 0)]:
                if name in owner and delta != owner[name] * STRIDE + shift:
                    raise ValueError('owner index does not match its pointer relationship')
            checked_owner = {'identity': owner['identity'], 'values_pointer': root,
                             'pointer_relationship_consistent': True}
            root_window = owner.get('runtime_root_window')
            if root_window is not None and root_window['hex'] is not None:
                raw = bytes.fromhex(root_window['hex'])
                if root_window['base'] != root or len(raw) != root_window['size'] or len(raw) % STRIDE:
                    raise ValueError('runtime root window is inconsistent')
                try:
                    checked_owner['runtime_values_candidate'] = fusion.decode_cvalues(raw, len(raw) // STRIDE)
                except ValueError as error:
                    checked_owner['runtime_decode_error'] = str(error)
                checked_owner['array_length_verified'] = False
            result['owners'].append(checked_owner)
        results.append(result)
    return {'schema': SCHEMA, 'evidence_kind': evidence.get('evidence_kind', 'unspecified'), 'candidates': results,
            'interpretation': 'Raw-byte consistency verified only; current/max HP, live ownership and enemy layout still require independent evidence.'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    live = commands.add_parser('capture')
    live.add_argument('--values', required=True, help='Known displayed values in order, e.g. 311,100,50,35,70,80')
    live.add_argument('--pid', type=int)
    live.add_argument('--output', type=Path, required=True)
    live.add_argument('--references', action='store_true')
    live.add_argument('--max-candidates', type=int, default=8)
    live.add_argument('--tolerance', type=float, default=1e-6)
    replay = commands.add_parser('inspect')
    replay.add_argument('evidence', type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == 'inspect':
            if args.evidence.stat().st_size > BYTE_LIMIT:
                raise ValueError('stat evidence exceeds the 200 KiB artifact limit')
            with args.evidence.open(encoding='utf-8-sig') as source:
                evidence = json.load(source)
            print(json.dumps(inspect_evidence(evidence), ensure_ascii=False, allow_nan=False, indent=2))
            return 0
        if args.output.exists():
            raise ValueError(f'refusing to overwrite {args.output}')
        anchors = [float(value) for value in args.values.split(',')]
        validate_anchors(anchors, args.tolerance)
        if not (1 <= args.max_candidates <= 8) or (args.pid is not None and args.pid <= 0):
            raise ValueError('max candidates must be 1..8 and PID must be positive')
        with WindowsProcess(args.pid if args.pid is not None else find_pid('Blood root.exe')) as process:
            evidence = capture(process, anchors, args.tolerance, args.max_candidates, args.references)
        repo = Path(__file__).resolve().parents[1]
        evidence['source'] = {'tool_sha256': sha256_file(__file__),
                              'fusion_runtime_sha256': sha256_file(Path(__file__).with_name('fusion_runtime.py')),
                              'process_reader_sha256': sha256_file(Path(__file__).with_name('windows_process.py'))}
        commit = subprocess.run(['git', '-C', str(repo), 'rev-parse', 'HEAD'], capture_output=True, text=True)
        if commit.returncode == 0:
            evidence['source']['commit'] = commit.stdout.strip()
        evidence['offline_check'] = inspect_evidence(evidence)
        encoded = json.dumps(evidence, ensure_ascii=False, allow_nan=False, indent=2).encode('utf-8')
        if len(encoded) > BYTE_LIMIT:
            raise ValueError('evidence exceeds 200 KiB; reduce --max-candidates')
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open('xb') as target:
            target.write(encoded)
        print(f'Saved {len(evidence["candidates"])} stat candidates, {len(encoded)} bytes: {args.output}')
        return 0 if evidence['candidates'] else 1
    except (OSError, ValueError, KeyError, struct.error) as error:
        parser.exit(1, f'stat evidence failed: {error}\n')


if __name__ == '__main__':
    raise SystemExit(main())
