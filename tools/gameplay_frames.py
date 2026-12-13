"""Build-local gameplay profiles and exact live event-program matching.

Frame dimensions only narrow the candidates. Every event boundary and opcode
must match the pinned DAT before a template or native pointer can be used.
Menus, loading screens and the unfinished white-rose frame are not gameplay.
"""
import argparse
import hashlib
import json
from pathlib import Path
import struct

if __package__:
    from .fusion_chunks import GameFile, chunks, decode, event_groups
    from .global_values import read_exact
    from .native_profile import DAT_SHA256
    from .runtime_map import digest, opcode_changes
else:
    from fusion_chunks import GameFile, chunks, decode, event_groups
    from global_values import read_exact
    from native_profile import DAT_SHA256
    from runtime_map import digest, opcode_changes

GAMEPLAY_FRAMES = tuple(range(9, 15))


def frame_dimensions(game, indices=GAMEPLAY_FRAMES):
    """Read only frame headers from an open GameFile, never events/instances.

    Use the same chunk boundaries, decoding and header layout as GameFile.frames.
    None selects all frame headers; an empty selection selects none.
    """
    selected = None if indices is None else set(indices)
    dimensions = {}
    for index, frame in enumerate(item for item in game.items if item.kind == 0x3333):
        if selected is not None and index not in selected:
            continue
        if frame.flags:
            raise ValueError('encoded outer frames not supported')
        children = {c.kind: c for c in chunks(game.data, frame.payload, frame.end)}
        if 0x3334 not in children:
            raise ValueError('missing frame header')
        header = decode(game.data, children[0x3334], game.table, game.build)
        if len(header) < 8:
            raise ValueError('truncated frame header')
        dimensions[index] = struct.unpack_from('<2I', header)
    return dimensions


def template_profile(frame, objects):
    if frame['index'] not in GAMEPLAY_FRAMES or not frame.get('events', {}).get('groups'):
        raise ValueError('not a supported original gameplay resource')
    instances = frame['instances']
    for oi in (122, 937, 629, 893, 8, 490, 748, 991, 718):
        if not any(i['oi'] == oi for i in instances):
            raise ValueError('missing shared player-context template: ' + str(oi))
    platforms = {i['oi'] for i in instances if objects[i['oi']]['type'] == 32}
    if len(platforms) != 1: raise ValueError('ambiguous original movement extension')
    roots = {p['created_object']['hfii'] for g in frame['events']['groups'] for a in g['actions']
             for p in a['parameters'] if p.get('created_object', {}).get('oi') == 1631}
    if len(roots) != 1: raise ValueError('ambiguous native dagger constructor template')
    arrows = [i for i in instances if i['oi'] == 1454]
    if len(arrows) > 1: raise ValueError('ambiguous teammate guide constructor template')
    return {'frame_resource': frame['index'], 'name': frame['name'], 'width': frame['width'],
            'height': frame['height'], 'platform_oi': next(iter(platforms)),
            'root_oi': 1631, 'root_hfii': next(iter(roots)), 'hitbox_oi': 1629,
            'guide_hfii': arrows[0]['handle'] if arrows else None,
            'groups': len(frame['events']['groups']), 'event_digest': digest(frame['events']['groups'])}


_UNPACK_GROUP = struct.Struct('<hBB').unpack_from
_UNPACK_EVENT = struct.Struct('<HhhH').unpack_from
_UNPACK_PARAM = struct.Struct('<HH').unpack_from


def binary_signature(groups):
    """Build a compact structural+opcode verification signature for raw ERev bytes."""
    total = 0
    rows = []
    for g in groups:
        gsize = g['size']
        total += gsize
        evs = []
        for hdr, key in ((16, 'conditions'), (14, 'actions')):
            for e in g[key]:
                params = tuple((len(p['raw_hex']) // 2 + 4, p['code']) for p in e['parameters'])
                evs.append((hdr, e['size'], e['type'], e['opcode'], e['oi'], params))
        rows.append((gsize, len(g['conditions']), len(g['actions']), tuple(evs)))
    return total, tuple(rows)


def _verify_raw_events(raw, sig, build=295):
    """Verify live event-program bytes match every group, event, opcode and param boundary."""
    expected_len, rows = sig
    mv = memoryview(raw)
    n = len(mv)
    if n != expected_len:
        return False
    header_size = 16 if build >= 284 else 14
    unpack_grp = _UNPACK_GROUP
    unpack_ev = _UNPACK_EVENT
    unpack_prm = _UNPACK_PARAM
    pos = 0
    for gsize, ncond, nact, evs in rows:
        if pos + header_size > n:
            return False
        sz, nc, na = unpack_grp(mv, pos)
        if sz >= 0 or -sz != gsize or gsize < header_size or nc != ncond or na != nact:
            return False
        end = pos + gsize
        if end > n:
            return False
        cur = pos + header_size
        for hdr, esize, etype, eop, eoi, params in evs:
            if cur + hdr > end:
                return False
            s, k, op, oi = unpack_ev(mv, cur)
            if s != esize or s < hdr or k != etype or op != eop or oi != eoi:
                return False
            if mv[cur + 12] != len(params):
                return False
            estop = cur + esize
            if estop > end:
                return False
            pcur = cur + hdr
            for plen, pcode in params:
                if pcur + 4 > estop:
                    return False
                l, c = unpack_prm(mv, pcur)
                if l != plen or l < 4 or c != pcode:
                    return False
                pcur += l
            if pcur != estop:
                return False
            cur = estop
        if cur != end:
            return False
        pos = end
    return pos == n


def match_live_frame(process, runheader, game):
    dimensions = struct.unpack('<II', read_exact(process, runheader + 0xa8, 8))
    program, = struct.unpack('<I', read_exact(process, runheader + 0x88, 4))
    matches = []
    # StaticGameCatalog keeps source-derived frames read-only. Sharing them here
    # avoids a multi-second deep copy for every candidate during each map match.
    # Plain GameFile callers retain their existing API and freshly parsed frames.
    options = {'include_instances': True}
    fresh = getattr(game, 'fresh', None)
    if callable(fresh):
        if not fresh():
            raise ValueError('static DAT changed before matching its event program')
        options['copy'] = False
    candidates = GAMEPLAY_FRAMES
    select = getattr(game, 'candidate_indices', None)
    if callable(select):
        candidates = select(dimensions)
    elif isinstance(game, GameFile):
        candidates = tuple(index for index, size in frame_dimensions(game).items() if size == dimensions)
    # GameFile.frames([]) means ALL frames, not no frames. Never call it with
    # an empty candidate set (and retain the original API for plain callers).
    for frame in game.frames(candidates, **options) if candidates else ():
        if (frame['width'], frame['height']) != dimensions: continue
        source = frame['events']['groups']
        sig = frame.get('_binary_sig') or binary_signature(source)
        length = sig[0]
        try:
            raw = read_exact(process, program, length)
            if not _verify_raw_events(raw, sig, game.build): continue
        except (ValueError, struct.error): continue
        matches.append((frame, source))
    if len(matches) != 1:
        raise ValueError('current event program is not one unique verified gameplay resource')
    if (read_exact(process, runheader + 0xa8, 8) != struct.pack('<II', *dimensions) or
            struct.unpack('<I', read_exact(process, runheader + 0x88, 4))[0] != program):
        raise ValueError('native resource changed while matching its event program')
    if callable(fresh) and not fresh():
        raise ValueError('static DAT changed while matching its event program')
    frame, live = matches[0]
    return frame, live, program


def map_id(source_hash, frame_resource):
    if source_hash != DAT_SHA256 or type(frame_resource) is not int or frame_resource not in GAMEPLAY_FRAMES:
        raise ValueError('unverified native map identity')
    return 'sha256:' + source_hash + '/frame:' + str(frame_resource)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game', type=Path, default=Path(__file__).resolve().parents[1] / 'Blood root.dat')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists(): parser.error('refuse to overwrite retained evidence')
    with GameFile(args.game) as game:
        sha = hashlib.sha256(game.data).hexdigest()
        if sha != DAT_SHA256: raise ValueError('unsupported DAT build')
        rows = [template_profile(f, game.objects) for f in game.frames(GAMEPLAY_FRAMES, include_instances=True)]
    result = {'schema': 'bloodroot.gameplay_frames.v1', 'dat_sha256': sha, 'frames': rows,
              'game_instrumented': False, 'limits': ['Native gameplay acceptance is separate from static template verification.']}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as stream: json.dump(result, stream, ensure_ascii=True, indent=2)
    print(json.dumps({'output': str(args.output), 'frames': len(rows)}))


if __name__ == '__main__': main()
