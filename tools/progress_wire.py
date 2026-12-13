"""Bounded numeric save-source transport; unrelated to client input privileges."""
import base64
import binascii
import hashlib
import json
import math
import zlib
from tools.native_profile import DAT_SHA256

KEYS = {'globals', 'warps', 'status', 'switches', 'markers'}
MAX_RAW = 512 * 1024
MAX_PACKED = 96 * 1024


def validate(value, resource=None):
    if (not isinstance(value, dict) or set(value) != {'schema', 'dat', 'resource', 'tick', 'arrays'}
            or type(value['schema']) is not int or value['schema'] != 1 or value['dat'] != DAT_SHA256
            or type(value['resource']) is not int or value['resource'] not in range(9, 15)
            or (resource is not None and value['resource'] != resource)
            or type(value['tick']) is not int or not 0 <= value['tick'] <= 2**53-1
            or not isinstance(value['arrays'], list) or len(value['arrays']) != 5):
        raise ValueError('invalid progress envelope')
    seen, total = set(), 0
    for array in value['arrays']:
        if (not isinstance(array, dict) or set(array) != {'key', 'count', 'entries'}
                or not isinstance(array['key'], str) or array['key'] not in KEYS or array['key'] in seen
                or type(array['count']) is not int or not 1 <= array['count'] <= 8192
                or not isinstance(array['entries'], list) or len(array['entries']) > array['count']):
            raise ValueError('invalid progress array')
        seen.add(array['key']); total += array['count']; previous = -1
        if total > 32768: raise ValueError('progress total exceeds bound')
        for e in array['entries']:
            if (not isinstance(e, list) or len(e) != 3 or type(e[0]) is not int
                    or not previous < e[0] < array['count'] or type(e[1]) is not int or e[1] not in (0, 2)
                    or type(e[2]) not in (int, float)):
                raise ValueError('invalid progress entry')
            try: finite = math.isfinite(e[2])
            except OverflowError: finite = False
            if not finite or (e[1] == 0 and (int(e[2]) != e[2] or not -2**31 <= e[2] < 2**31)):
                raise ValueError('invalid numeric progress value')
            previous = e[0]
    return value


def pack(value):
    validate(value)
    raw = json.dumps(value, separators=(',', ':'), allow_nan=False, sort_keys=True).encode('ascii')
    if len(raw) > MAX_RAW: raise ValueError('progress text exceeds bound')
    data = base64.b64encode(zlib.compress(raw, 6)).decode('ascii')
    if len(data) > MAX_PACKED: raise ValueError('compressed progress exceeds bound')
    return {'schema': 1, 'codec': 'zlib-base64', 'sha256': hashlib.sha256(raw).hexdigest(), 'data': data}


def unpack(wire, resource=None):
    if (not isinstance(wire, dict) or set(wire) != {'schema', 'codec', 'sha256', 'data'}
            or type(wire['schema']) is not int or wire['schema'] != 1 or wire['codec'] != 'zlib-base64'
            or not isinstance(wire['sha256'], str) or len(wire['sha256']) != 64
            or not isinstance(wire['data'], str) or len(wire['data']) > MAX_PACKED):
        raise ValueError('invalid compressed progress')
    try:
        data = base64.b64decode(wire['data'], validate=True)
        stream = zlib.decompressobj(); raw = stream.decompress(data, MAX_RAW + 1)
        if len(raw) > MAX_RAW or not stream.eof or stream.unused_data or stream.unconsumed_tail:
            raise ValueError('progress decompression exceeds bound or has trailing data')
        if hashlib.sha256(raw).hexdigest() != wire['sha256']: raise ValueError('progress checksum mismatch')
        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result: raise ValueError('duplicate progress field')
                result[key] = value
            return result
        value = json.loads(raw, object_pairs_hook=unique)
    except (binascii.Error, zlib.error, UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError('malformed compressed progress') from error
    return validate(value, resource)
