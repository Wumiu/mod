"""Verified Platform.mfx value getters for the pinned game build (read only).

The extension moves in hundredths of a pixel: HandleRunObject compares its
fractional accumulators with 100 and subtracts 100 per pixel. This is separate
from its editor menu names. This build never calls its SetObject action; these
are NOT proof of the velocity settings used by the game's event controller.
"""
from pathlib import Path
import hashlib
import struct

if __package__:
    from .native_profile import mapped_pe32
else:
    from native_profile import mapped_pe32

PLATFORM_SHA256 = '722e0aeb4d6424e95df58c01e5b787a7bcc0b1e1f1c0cf86b18388c42980cfcd'

FIELDS = {'max_fall': (0x1460, 0x180), 'gravity': (0x1490, 0x19c),
          'jump_strength': (0x14a0, 0x1a0), 'jump_hold': (0x14b0, 0x1a4),
          'step_up': (0x14c0, 0x1a8), 'step_down': (0x14d0, 0x1ac)}


def verify_platform_getters(path):
    raw = Path(path).read_bytes()
    if hashlib.sha256(raw).hexdigest() != PLATFORM_SHA256:
        raise ValueError('unsupported Platform.mfx build')
    image = mapped_pe32(raw, 0x10000000)
    for name, (rva, offset) in FIELDS.items():
        expected = bytes.fromhex('8b4424048b80') + struct.pack('<I', offset) + bytes.fromhex('c20800')
        if image[rva:rva + len(expected)] != expected:
            raise ValueError('unsupported Platform.mfx getter: ' + name)
    return {'sha256': hashlib.sha256(raw).hexdigest(), 'units_per_pixel': 100,
            'fields': {name: offset for name, (_, offset) in FIELDS.items()}}
