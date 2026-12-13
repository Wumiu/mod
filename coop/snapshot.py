"""Complete, checksummed world snapshots split into bounded native RPC batches."""
from copy import deepcopy
from hashlib import sha256
import json
import math

SCHEMA = 'bloodroot.world_snapshot_chunks.v1'
CHUNK_SIZE = 32
MAX_CHUNKS = 128
MAX_ENTITIES = CHUNK_SIZE * MAX_CHUNKS
BASE_FIELDS = {'session_id', 'host_epoch', 'client_epoch', 'resource', 'world_revision',
               'population_epoch', 'generation', 'entities', 'attacks', 'receipts'}
CHUNK_FIELDS = BASE_FIELDS | {'checksum', 'chunk_index', 'chunk_count', 'total_entities'}


def canonical_body(command):
    if not isinstance(command, dict) or set(command) != BASE_FIELDS | {'checksum'}:
        raise ValueError('world snapshot fields differ')
    body = {name: command[name] for name in BASE_FIELDS}
    encoded = json.dumps(body, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')
    return body, sha256(encoded).hexdigest()


def chunks(command, chunk_size=CHUNK_SIZE):
    """Return every page; callers must not acknowledge a partial installation."""
    if type(chunk_size) is not int or not 1 <= chunk_size <= CHUNK_SIZE:
        raise ValueError('invalid world snapshot chunk size')
    body, checksum = canonical_body(command)
    if command['checksum'] != checksum:
        raise ValueError('world snapshot checksum differs')
    entities = body['entities']
    if not isinstance(entities, list) or len(entities) > MAX_ENTITIES:
        raise ValueError('world snapshot entity count exceeds bound')
    identities = [row.get('id') if isinstance(row, dict) else None for row in entities]
    if any(not isinstance(identity, str) or not identity for identity in identities) or len(set(identities)) != len(identities):
        raise ValueError('invalid/duplicate world snapshot entity')
    total = len(entities)
    count = max(1, math.ceil(total / chunk_size))
    if count > MAX_CHUNKS:
        raise ValueError('world snapshot chunk count exceeds bound')
    rows = []
    for index in range(count):
        page = deepcopy(body)
        page['entities'] = deepcopy(entities[index * chunk_size:(index + 1) * chunk_size])
        page.update(checksum=checksum, chunk_index=index, chunk_count=count, total_entities=total)
        if set(page) != CHUNK_FIELDS:
            raise AssertionError('snapshot chunk schema drift')
        rows.append(page)
    return rows
