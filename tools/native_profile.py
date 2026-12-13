"""Validate native entry-point bytes against this PE32 image after relocation."""
import hashlib
from pathlib import Path
import struct

if __package__:
    from .global_values import EXE_SHA256, read_exact, verify_profile
else:
    from global_values import EXE_SHA256, read_exact, verify_profile


ENTRY_POINTS = {'create': 0x26390, 'position': 0x1ADB0, 'overlaps': 0x34F50,
                'rectangle_free': 0x46D90, 'queue_destroy': 0x279B0,
                'flush_destroy': 0x27A50, 'destroy_object': 0x26BF0,
                'subtract_value': 0x1E1A0, 'set_value': 0x1DCA0, 'update_animation': 0x4B4B0,
                'hide_object': 0xE6E0, 'show_object': 0xE730, 'create_action_helper': 0x15870,
                'expression_object': 0x379B0, 'action_object': 0x37C90,
                'resize_values': 0xE9A0,'normal_event_list':0x35EB0,'destroy_selection_scope':0x339E0,
                'set_lives': 0x28A70, 'subtract_lives': 0x28BC0,'add_global':0x425F0,'add_global_expression_index':0x424E0,
                'evaluate_expression': 0x21CA0,
                'counter_normalize': 0x13850, 'counter_set': 0x138F0,'set_text_buffer':0x3F950,
                'center_camera': 0x3C640,
                'goto_frame': 0x3C560,
                'near_border_callback': 0x16DD0,
                'flush_sprite_order': 0x21830,
                'sprite_effect_thunk': 0x5FE85, 'sprite_before_thunk': 0x5FE8F}

DAT_SHA256 = '2dff5608144a3cd95f454c865243a55931e8fc3a790792931f5473656858d4f2'
# Verified against all compiled player-event targets/expressions in this DAT.
UNUSED_PLAYER_SLOTS = (1, 2, 3)


def mapped_pe32(source, live_base):
    """Map a bounded x86 PE and apply HIGHLOW base relocations to a private copy."""
    def span(start, count):
        if start < 0 or count < 0 or start + count > len(source):
            raise ValueError('truncated PE structure')
        return source[start:start + count]
    if span(0, 2) != b'MZ': raise ValueError('not an MZ image')
    pe, = struct.unpack('<I', span(0x3C, 4))
    if span(pe, 4) != b'PE\0\0': raise ValueError('not a PE image')
    machine, sections = struct.unpack('<HH', span(pe + 4, 4))
    optional_size, = struct.unpack('<H', span(pe + 20, 2))
    optional = span(pe + 24, optional_size)
    if machine != 0x14C or not 1 <= sections <= 96 or len(optional) < 144:
        raise ValueError('unsupported PE32 header')
    if struct.unpack_from('<H', optional)[0] != 0x10B:
        raise ValueError('native layout requires PE32')
    preferred, = struct.unpack_from('<I', optional, 28)
    size, headers = struct.unpack_from('<II', optional, 56)
    directories, = struct.unpack_from('<I', optional, 92)
    if not 0 < headers <= size <= 32 * 1024 * 1024 or directories < 6:
        raise ValueError('invalid PE image bounds')
    if not 0 <= live_base <= 0xFFFFFFFF or live_base + size > 0x100000000:
        raise ValueError('PE32 load address out of bounds')
    image = bytearray(size)
    image[:headers] = span(0, headers)
    mapped = [(0, headers)]
    for index in range(sections):
        section = span(pe + 24 + optional_size + index * 40, 40)
        virtual_size, rva, raw_size, raw = struct.unpack_from('<IIII', section, 8)
        extent = max(virtual_size, raw_size)
        if rva < headers or rva + extent > size or any(rva < end and start < rva + extent for start, end in mapped):
            raise ValueError('invalid or overlapping PE section')
        image[rva:rva + raw_size] = span(raw, raw_size)
        mapped.append((rva, rva + extent))
    reloc, length = struct.unpack_from('<II', optional, 136)
    delta = live_base - preferred
    if not length:
        if delta: raise ValueError('rebased image has no relocation directory')
        return image
    if not reloc or reloc + length > size:
        raise ValueError('relocation directory exceeds image')
    cursor, end, seen = reloc, reloc + length, set()
    while cursor < end:
        if cursor + 8 > end: raise ValueError('truncated relocation block')
        page, block_size = struct.unpack_from('<II', image, cursor)
        if block_size < 8 or block_size % 2 or cursor + block_size > end:
            raise ValueError('invalid relocation block size')
        for offset in range(cursor + 8, cursor + block_size, 2):
            entry, = struct.unpack_from('<H', image, offset)
            kind, target = entry >> 12, page + (entry & 0xFFF)
            if kind == 0: continue
            if kind != 3 or target + 4 > size or target in seen:
                raise ValueError('unsupported, duplicate or out-of-bounds relocation')
            if target < end and reloc < target + 4:
                raise ValueError('self-modifying relocation directory')
            seen.add(target)
            value, = struct.unpack_from('<I', image, target)
            struct.pack_into('<I', image, target, (value + delta) & 0xFFFFFFFF)
        cursor += block_size
    return image


_RELOCATED_PREFIX_CACHE = {}


def _expected_entry_prefixes(image_path, live_base):
    path = Path(image_path)
    st = path.stat()
    key = (str(path.resolve()), st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, live_base)
    cached = _RELOCATED_PREFIX_CACHE.get(key)
    if cached is not None:
        return cached
    source = path.read_bytes()
    if hashlib.sha256(source).hexdigest() != EXE_SHA256:
        raise ValueError('executable changed during native preflight')
    image = mapped_pe32(source, live_base)
    entries = []
    for name, rva in ENTRY_POINTS.items():
        expected = bytes(image[rva:rva + 64])
        if len(expected) != 64:
            raise ValueError(f'live native function differs from pinned image: {name}')
        entries.append((name, rva, expected, hashlib.sha256(expected).hexdigest()))
    result = tuple(entries)
    _RELOCATED_PREFIX_CACHE.clear()
    _RELOCATED_PREFIX_CACHE[key] = result
    return result


def verify_native_profile(process, metadata):
    profile = verify_profile(process, metadata)
    checked = []
    for name, rva, expected, prefix_sha in _expected_entry_prefixes(metadata['image_path'], profile['live_base']):
        if read_exact(process, profile['live_base'] + rva, 64) != expected:
            raise ValueError(f'live native function differs from pinned image: {name}')
        checked.append({'name': name, 'rva': rva, 'prefix_sha256': prefix_sha})
    return {**profile, 'native_entry_points': checked}
