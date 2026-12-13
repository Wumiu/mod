"""Host-owned co-op profile bundle that never writes the original save.

The vanilla save has one player dimension, one pose slot and an encrypted
container (see the M8 report), so the host keeps a separate sidecar bundle
next to it. The original .sav is only read for binding and integrity checks;
every mod write goes to _mod_state/coop/profiles.

One bundle carries both characters, the world cursor and the late-join
entitlements. Commits are checksummed, atomic and keep a .previous generation.
"""

from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import secrets

from .maps import identifier
from .character_fields import SKILL_FIELD_COUNTS

SCHEMA = 'bloodroot.coop_profile_bundle.v2'
LEGACY_SCHEMA = 'bloodroot.coop_profile_bundle.v1'
MAX_BUNDLE = 512 * 1024
MAX_WORLD = 256 * 1024
SLOTS = ('1', '2', '3', '4')
SAVE_SLOTS = ('1', '2', '3', '4')
PLAYERS = ('p1', 'p2')
ATTRIBUTE_NAMES = ('vitality', 'spirit', 'technique', 'endurance', 'blood', 'root')


def _canonical(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(',', ':'))


def _finite(value, name, minimum=0, maximum=1_000_000_000):
    if type(value) not in (int, float) or not math.isfinite(value) or not minimum <= value <= maximum:
        raise ValueError('invalid ' + name)
    return value


def _int(value, name, minimum=0, maximum=1_000_000):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError('invalid ' + name)
    return value


def validate_player(player, value):
    if player not in PLAYERS:
        raise ValueError('unsupported player identity')
    if not isinstance(value, dict):
        raise ValueError('player profile must be an object')
    required = {'attributes', 'level', 'hp', 'max_hp', 'mp', 'max_mp', 'equipment',
                'skills', 'skill_rewards', 'currency', 'inventory', 'item_state', 'pose', 'flags'}
    observed = value.get('observed_fields')
    if observed is not None:
        required.add('observed_fields')
        if (not isinstance(observed, list) or not observed or len(set(observed)) != len(observed)
                or any(field not in required - {'observed_fields'} for field in observed)):
            raise ValueError('invalid observed character field list')
    if set(value) != required:
        raise ValueError('player profile fields differ')
    attributes = value['attributes']
    if not isinstance(attributes, list) or len(attributes) != 6:
        raise ValueError('player attributes must have six values')
    for item in attributes:
        _int(item, 'character attribute', 1, 99)
    _int(value['level'], 'character level', 1, 589)
    _finite(value['hp'], 'character HP')
    if value['max_hp'] is not None:
        _finite(value['max_hp'], 'character maximum HP', 1)
    elif observed is None or 'max_hp' in observed:
        raise ValueError('unobserved maximum HP requires an explicit partial profile')
    _finite(value['mp'], 'character MP')
    _finite(value['max_mp'], 'character maximum MP', 1)
    if value['max_hp'] is not None and value['hp'] > value['max_hp'] or value['mp'] > value['max_mp']:
        raise ValueError('character resource exceeds its maximum')
    equipment = value['equipment']
    if not isinstance(equipment, list) or len(equipment) != 14:
        raise ValueError('character equipment must have fourteen slots')
    for item in equipment:
        _int(item, 'equipment id', 0, 65535)
    skills = value['skills']
    if not isinstance(skills, list) or len(skills) > 64 or len(set(map(str, skills))) != len(skills):
        raise ValueError('invalid character skill list')
    for item in skills:
        identifier(item, 'skill id')
    for name, count in (('skill_rewards', 7), ('item_state', 50)):
        rows = value[name]
        if rows is None:
            if observed is None or name in observed:
                raise ValueError('unobserved ' + name + ' requires an explicit partial profile')
        else:
            allowed_counts = SKILL_FIELD_COUNTS if name == 'skill_rewards' else (count,)
            if not isinstance(rows, list) or len(rows) not in allowed_counts:
                raise ValueError('invalid ' + name)
            for item in rows:
                _int(item, name + ' value', 0, 65535)
    if value['currency'] is not None:
        _finite(value['currency'], 'character currency')
    elif observed is None or 'currency' in observed:
        raise ValueError('unobserved currency requires an explicit partial profile')
    inventory = value['inventory']
    if not isinstance(inventory, dict) or len(inventory) > 150:
        raise ValueError('invalid character inventory')
    for key, quantity in inventory.items():
        if not isinstance(key, str) or not key.isdigit() or not key.isascii() or not 1399 <= int(key) <= 1548:
            raise ValueError('inventory slot must be a persisted global index')
        _int(quantity, 'inventory value', 0, 65535)
    pose = value['pose']
    if not isinstance(pose, dict) or set(pose) != {'map_id', 'x', 'y'}:
        raise ValueError('invalid character pose')
    identifier(pose['map_id'], 'pose map_id')
    _int(pose['x'], 'pose x', -10_000_000, 10_000_000)
    _int(pose['y'], 'pose y', -10_000_000, 10_000_000)
    flags = value['flags']
    if not isinstance(flags, dict) or len(flags) > 64:
        raise ValueError('invalid character flags')
    for key, flag in flags.items():
        if not isinstance(key, str) or not key.isascii():
            raise ValueError('invalid character flag name')
        if type(flag) is not bool:
            raise ValueError('character flags must be booleans')
    return value


def validate_world(value):
    if not isinstance(value, dict):
        raise ValueError('world state must be an object')
    size = len(_canonical(value).encode('utf-8'))
    if size > MAX_WORLD:
        raise ValueError('world state exceeds the bundle bound')
    return value


class ProfileBundle:
    """One slot's sidecar bundle; all operations are on the mod state folder."""

    def __init__(self, root, world_id, slot='1', clock=None):
        if slot not in SLOTS:
            raise ValueError('co-op profile slot must be 1, 2, 3 or 4')
        self.root = Path(root)
        self.world_id = identifier(world_id, 'world_id')
        self.slot = slot
        self.clock = clock or (lambda: datetime.now(timezone.utc).isoformat())
        self.path = self.root / '_mod_state' / 'coop' / 'profiles' / ('profile-%s.json' % slot)
        self.backup = self.path.with_name(self.path.name + '.previous')
        self._bound_save_path = None

    def exists(self):
        return self.path.exists()

    def load(self):
        if not self.path.exists():
            raise FileNotFoundError('co-op profile bundle does not exist')
        raw = self.path.read_text(encoding='utf-8')
        if len(raw.encode('utf-8')) > MAX_BUNDLE:
            raise ValueError('co-op profile bundle exceeds the size bound')
        data = json.loads(raw)
        if not isinstance(data, dict) or set(data) != {
                'schema', 'world_id', 'slot', 'generation', 'revision', 'updated_at', 'save',
                'players', 'world', 'session', 'rights', 'checksum'}:
            raise ValueError('co-op profile bundle fields differ')
        legacy = data['schema'] == LEGACY_SCHEMA
        if data['schema'] not in (SCHEMA, LEGACY_SCHEMA) or data['world_id'] != self.world_id or data['slot'] != self.slot:
            raise ValueError('co-op profile bundle belongs to another world or slot')
        if data['checksum'] != self._checksum(data):
            raise ValueError('co-op profile bundle checksum failed')
        _int(data['generation'], 'bundle generation', 1)
        _int(data['revision'], 'bundle revision', 0)
        if not isinstance(data['players'], dict) or set(data['players']) != set(PLAYERS):
            raise ValueError('co-op profile bundle must contain both players')
        if legacy:
            data = deepcopy(data)
            data['schema'] = SCHEMA
            for player in PLAYERS:
                profile = data['players'][player]
                profile.update({'currency': None, 'skill_rewards': None, 'item_state': None})
                profile.setdefault('observed_fields', ['attributes', 'level', 'hp', 'max_hp', 'mp', 'max_mp',
                    'equipment', 'skills', 'inventory', 'pose', 'flags'])
        for player in PLAYERS:
            validate_player(player, data['players'][player])
        validate_world(data['world'])
        if not isinstance(data['rights'], dict) or set(data['rights']) != set(PLAYERS):
            raise ValueError('invalid bundle entitlements')
        for player in PLAYERS:
            if not isinstance(data['rights'][player], list):
                raise ValueError('invalid bundle entitlement list')
        if data['session'] is not None:
            if not isinstance(data['session'], dict) or set(data['session']) != {'id', 'players'}:
                raise ValueError('invalid bundle session')
            identifier(data['session']['id'], 'session id')
            if not isinstance(data['session']['players'], list) or any(p not in PLAYERS for p in data['session']['players']):
                raise ValueError('invalid bundle session players')
        save = data['save']
        if save is not None:
            if not isinstance(save, dict) or set(save) != {'slot', 'sha256', 'size'}:
                raise ValueError('invalid bundle save binding')
            if save['slot'] not in SAVE_SLOTS or not isinstance(save['sha256'], str) or len(save['sha256']) != 64:
                raise ValueError('invalid bundle save binding fields')
            _int(save['size'], 'bound save size', 0, 10**12)
        if legacy:
            data['checksum'] = self._checksum(data)
        return data

    @staticmethod
    def _checksum(data):
        unsigned = {key: value for key, value in data.items() if key != 'checksum'}
        return sha256(_canonical(unsigned).encode('utf-8')).hexdigest()

    @staticmethod
    def read_save(path):
        path = Path(path)
        if not path.is_file():
            raise ValueError('original save path is not a file')
        digest = sha256()
        size = 0
        with path.open('rb') as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(block)
                size += len(block)
        return {'sha256': digest.hexdigest(), 'size': size}

    def bind_save(self, save_slot, original_save):
        if save_slot not in SAVE_SLOTS:
            raise ValueError('original save slot must be 1, 2, 3 or 4')
        binding = self.read_save(original_save)
        binding['slot'] = save_slot
        self._bound_save_path = Path(original_save)
        return binding

    def create(self, players, world, original_save, save_slot, session=None, rights=None, now=None):
        if self.exists():
            raise FileExistsError('co-op profile bundle already exists')
        if not isinstance(players, dict) or set(players) != set(PLAYERS):
            raise ValueError('a bundle must start with both players')
        for player in PLAYERS:
            validate_player(player, players[player])
        world = validate_world(world)
        save = self.bind_save(save_slot, original_save)
        rights = rights or {player: [] for player in PLAYERS}
        if set(rights) != set(PLAYERS):
            raise ValueError('rights must be keyed by both players')
        data = {'schema': SCHEMA, 'world_id': self.world_id, 'slot': self.slot,
                'generation': 1, 'revision': 0, 'updated_at': now or self.clock(),
                'save': save, 'players': deepcopy(players), 'world': deepcopy(world),
                'session': deepcopy(session), 'rights': deepcopy(rights), 'checksum': None}
        data['checksum'] = self._checksum(data)
        self._write(data)
        return deepcopy(data)

    def commit(self, players, world, expected_revision=None, session=None, rights=None, now=None,
               original_save=None):
        current = self.load()
        if original_save is not None:
            self._bound_save_path = Path(original_save)
        if expected_revision is not None and current['revision'] != expected_revision:
            raise ValueError('bundle writer has stale state')
        if not isinstance(players, dict) or set(players) != set(PLAYERS):
            raise ValueError('a bundle commit must contain both players')
        for player in PLAYERS:
            validate_player(player, players[player])
        world = validate_world(world)
        save_untouched = True
        try:
            if current['save'] is not None:
                live = self.read_save(self._save_path(current['save']))
                save_untouched = live == {'sha256': current['save']['sha256'], 'size': current['save']['size']}
        except (OSError, ValueError):
            save_untouched = False
        data = {**current, 'generation': current['generation'] + 1,
                'revision': current['revision'] + 1, 'updated_at': now or self.clock(),
                'players': deepcopy(players), 'world': deepcopy(world),
                'session': deepcopy(session) if session is not None else current['session'],
                'rights': deepcopy(rights) if rights is not None else current['rights'],
                'save': current['save'], 'checksum': None}
        data['checksum'] = self._checksum(data)
        self._write(data)
        return {'bundle': deepcopy(data), 'save_untouched': save_untouched}

    def _save_path(self, binding):
        # The bundle never stores a machine path. The caller supplies the
        # original save path; this helper is only used by tests/adapters that
        # explicitly rebind it.
        path = getattr(self, '_bound_save_path', None)
        if path is None:
            raise OSError('original save path is not bound in this process')
        return path

    def _write(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + '.' + secrets.token_hex(8) + '.pending')
        try:
            encoded = _canonical(data).encode('utf-8')
            if len(encoded) > MAX_BUNDLE:
                raise ValueError('co-op profile bundle exceeds the size bound')
            with temporary.open('xb') as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            if self.path.exists():
                self.load()
                backup_tmp = temporary.with_suffix('.backup.pending')
                try:
                    with backup_tmp.open('xb') as stream:
                        stream.write(self.path.read_bytes())
                        stream.flush()
                        os.fsync(stream.fileno())
                    os.replace(backup_tmp, self.backup)
                finally:
                    if backup_tmp.exists():
                        backup_tmp.unlink()
            os.replace(temporary, self.path)
        finally:
            if temporary.exists():
                temporary.unlink()

    def begin_session(self, session_id, players=PLAYERS):
        identifier(session_id, 'session id')
        data = self.load()
        if not isinstance(players, (list, tuple)) or not players or any(p not in PLAYERS for p in players):
            raise ValueError('invalid session players')
        if len(set(players)) != len(players):
            raise ValueError('duplicate session player')
        if data['session'] is not None and data['session']['id'] != session_id:
            raise ValueError('another co-op session is still active')
        data['session'] = {'id': session_id, 'players': list(players)}
        data['checksum'] = self._checksum(data)
        self._write(data)
        return deepcopy(data['session'])

    def end_session(self, session_id):
        identifier(session_id, 'session id')
        data = self.load()
        if data['session'] is None or data['session']['id'] != session_id:
            raise ValueError('session is not active')
        data['session'] = None
        data['checksum'] = self._checksum(data)
        self._write(data)
        return True

    def join(self, player, session_id):
        """Return the profile plus a reconnect/late-join decision."""
        if player not in PLAYERS: raise ValueError('unsupported player identity')
        identifier(session_id, 'session id')
        data = self.load()
        active = data['session']
        reconnect = active is not None and active['id'] == session_id and player in active['players']
        profile = deepcopy(data['players'][player])
        return {'player': player, 'profile': profile, 'reconnect': reconnect,
                'late_join': not reconnect, 'pose_resume': reconnect, 'slot': self.slot,
                'rights': deepcopy(data['rights'][player]), 'world': deepcopy(data['world']),
                'revision': data['revision']}

    def switch_slot(self, slot):
        """Return another slot's bundle without copying or mutating this one."""
        if slot not in SLOTS: raise ValueError('co-op profile slot must be 1, 2, 3 or 4')
        other = ProfileBundle(self.root, self.world_id, slot, self.clock)
        data = other.load()
        return data

    def assert_original_untouched(self, original_save):
        data = self.load()
        if data['save'] is None:
            raise ValueError('bundle has no original save binding')
        live = self.read_save(original_save)
        return live == {'sha256': data['save']['sha256'], 'size': data['save']['size']}

    def rebind_save(self, original_save):
        """Re-anchor the integrity binding after an in-session original save.

        The original game writes save.sav at statue rests during play. The
        players committed alongside are live-observed, so the binding and the
        profiles stay in step; an attach-time mismatch stays fatal because
        there the change is unexplained (rollback or solo progress).
        """
        data = self.load()
        if data['save'] is None:
            raise ValueError('bundle has no original save binding')
        binding = self.read_save(original_save)
        binding['slot'] = data['save']['slot']
        self._bound_save_path = Path(original_save)
        if binding == data['save']:
            return False
        data['save'] = binding
        data['checksum'] = self._checksum(data)
        self._write(data)
        return True

    def view(self):
        data = self.load()
        return {'slot': self.slot, 'world_id': self.world_id, 'revision': data['revision'],
                'generation': data['generation'], 'save': deepcopy(data['save']),
                'session': deepcopy(data['session']),
                'players': [{'player': player, 'level': data['players'][player]['level'],
                             'hp': data['players'][player]['hp'],
                             'max_hp': data['players'][player]['max_hp'],
                             'equipment': list(data['players'][player]['equipment']),
                             'skills': list(data['players'][player]['skills'])}
                            for player in PLAYERS],
                'rights': deepcopy(data['rights']), 'world_revision': data['world'].get('revision')}
