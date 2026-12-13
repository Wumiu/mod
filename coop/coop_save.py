"""Unified three-part co-op slot persistence with identity IDs and rolling backups.

Design contract:
  - Three distinct saves:
      1) Host personal save (Host sandbox .sav on Host PC)
      2) Client personal save (Client sandbox .sav on Client PC, story-protected)
      3) Co-op slot (`_mod_state/saves/slot-N/coop-slot.json` on Host PC)
  - World progress follows Host; Client owns their character.
  - Positions are NOT preserved: Client defaults to spawning on safe ground beside Host.
  - Official statue save (`coop-slot.json`) is written ONLY when Host saves in-game.
    Client saving in-game saves ONLY Client's own personal save and NEVER writes here.
  - Periodic auto-backups (`backups/auto-1..3.json`, rolling 3 snapshots) and clean-exit
    recovery backups (`backups/exit-backup.json`) stay strictly separate from the official
    statue save so vanilla death/statue penalties are never bypassed.
  - Every player profile carries a `character_id` and `owner_id` to prevent accidentally
    overwriting a different friend's character; any replacement writes a pre-replace backup first.
"""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import time

from .character_fields import SKILL_FIELD_COUNTS, SKILL_GLOBALS
from tools import save_sandbox as sandbox

SCHEMA = 'bloodroot.coop_slot.v1'
RESTORE_SCHEMA = 'bloodroot.native_role_restore.v1'
VALID_SLOTS = ('1', '2', '3', '4')
VALID_LOAD_MODES = ('none', 'client', 'both')
VALID_CLIENT_MODES = ('resume_coop', 'personal', 'fresh')
VALID_RESTORE_SOURCES = ('official', 'latest_backup')
MAX_AUTO_BACKUPS = 3
MAX_PRE_REPLACE_BACKUPS = 5

RESOURCE_NAMES = {
    9: '圣堂外围 (R9)',
    10: '血红回廊 (R10)',
    11: '地下水道 (R11)',
    12: '深渊礼堂 (R12)',
    13: '水镜深域 (R13)',
    14: '终焉圣殿 (R14)',
}


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False)


def _checksum(payload):
    body = {k: v for k, v in payload.items() if k != 'checksum'}
    return hashlib.sha256(_canonical(body).encode('utf-8')).hexdigest()


def _slot_dir(slot, root=None):
    if slot not in VALID_SLOTS:
        raise ValueError('联机存档位必须为 1、2、3 或 4。')
    return sandbox.saves_root(root) / ('slot-' + slot)


def slot_file_path(slot, root=None):
    return _slot_dir(slot, root) / 'coop-slot.json'


def host_snapshot_dir(slot, root=None):
    return _slot_dir(slot, root) / 'coop-host'


def backups_dir_path(slot, root=None):
    return _slot_dir(slot, root) / 'backups'


def ensure_machine_identity(root=None):
    """Return a stable per-installation player identity ID stored inside _mod_state/."""
    base = Path(root).resolve() if root is not None else sandbox.ROOT
    state_dir = (base / '_mod_state').resolve()
    path = state_dir / 'player-identity.json'
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            owner_id = data.get('owner_id') if isinstance(data, dict) else None
            if isinstance(owner_id, str) and owner_id.startswith('pc-') and 8 <= len(owner_id) <= 64:
                return owner_id
        except (OSError, ValueError):
            pass
    owner_id = 'pc-' + secrets.token_hex(8)
    state_dir.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name('player-identity.pending.%s.%s' % (os.getpid(), secrets.token_hex(4)))
    payload = {
        'schema': 'bloodroot.player_identity.v1',
        'owner_id': owner_id,
        'created_at': datetime.now(timezone.utc).isoformat(),
    }
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=True, indent=1), encoding='utf-8')
        os.replace(tmp, path)
    except OSError:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
    return owner_id


def extract_character(state, extras=None, *, character_id=None, owner_id=None):
    """Extract portable live character data without map position."""
    if not isinstance(state, dict) or not isinstance(state.get('character'), dict):
        raise ValueError('native character observation required')
    c = state['character']
    attrs = c.get('attributes')
    equip = c.get('equipment')
    skills = c.get('skill_rewards')
    inv = c.get('inventory')
    item_state = c.get('item_state')
    if (not isinstance(attrs, list) or len(attrs) != 6
            or not isinstance(equip, list) or len(equip) != 14
            or not isinstance(skills, list) or len(skills) not in SKILL_FIELD_COUNTS
            or not isinstance(inv, list) or len(inv) != 150
            or not isinstance(item_state, list) or len(item_state) != 50):
        raise ValueError('native character field count differs')
    level = c.get('level')
    hp = c.get('hp')
    max_hp = c.get('max_hp')
    mp = c.get('mp')
    max_mp = c.get('max_mp')
    currency = c.get('currency')
    weapon = c.get('weapon', 0)
    category = c.get('category', 0)
    if (type(level) is not int or not 1 <= level <= 589
            or not isinstance(max_hp, (int, float)) or max_hp < 1
            or not isinstance(hp, (int, float)) or hp > max_hp
            or not isinstance(max_mp, (int, float)) or max_mp < 0
            or not isinstance(mp, (int, float)) or mp > max_mp
            or not isinstance(currency, (int, float)) or currency < 0):
        raise ValueError('native character numeric field out of bounds')
    base_max_hp = None
    if isinstance(extras, dict):
        raw_base = extras.get('base_max_hp')
        if type(raw_base) is int and 1 <= raw_base <= 10000000:
            base_max_hp = raw_base
        elif isinstance(raw_base, float) and raw_base.is_integer() and 1 <= int(raw_base) <= 10000000:
            base_max_hp = int(raw_base)
    cid = character_id if (isinstance(character_id, str) and character_id) else ('char-' + secrets.token_hex(6))
    oid = owner_id if (isinstance(owner_id, str) and owner_id) else None
    return {
        'character_id': cid,
        'owner_id': oid,
        'attributes': [int(v) for v in attrs],
        'level': int(level),
        'hp': int(hp) if isinstance(hp, int) or float(hp).is_integer() else float(hp),
        'max_hp': int(max_hp),
        'base_max_hp': base_max_hp,
        'mp': int(mp) if isinstance(mp, int) or float(mp).is_integer() else float(mp),
        'max_mp': int(max_mp),
        'equipment': [int(v) for v in equip],
        'weapon': int(weapon),
        'category': int(category) if isinstance(category, int) or float(category).is_integer() else float(category),
        'currency': int(currency) if isinstance(currency, int) or float(currency).is_integer() else float(currency),
        'skill_rewards': [int(v) for v in skills],
        'inventory': {str(1399 + i): int(v) for i, v in enumerate(inv)},
        'item_state': [int(v) for v in item_state],
    }


def _atomic_write_payload(path, previous_path, payload, root=None):
    resolved = sandbox._assert_inside_saves_root(path, root)
    resolved_prev = sandbox._assert_inside_saves_root(previous_path, root) if previous_path is not None else None
    resolved.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=1).encode('utf-8')
    tmp = resolved.with_name('%s.pending.%s.%s' % (resolved.name, os.getpid(), secrets.token_hex(4)))
    try:
        with tmp.open('wb') as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        if resolved_prev is not None and resolved.is_file():
            try:
                shutil.copy2(resolved, resolved_prev)
            except OSError:
                pass
        os.replace(tmp, resolved)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


def _validate_payload(data, expected_slot=None):
    if not isinstance(data, dict) or data.get('schema') != SCHEMA:
        raise ValueError('invalid coop slot schema')
    if expected_slot is not None and data.get('slot') != expected_slot:
        raise ValueError('coop slot mismatch')
    if data.get('slot') not in VALID_SLOTS:
        raise ValueError('invalid coop slot number')
    if type(data.get('revision')) is not int or data['revision'] < 1:
        raise ValueError('invalid coop slot revision')
    if data.get('checksum') != _checksum(data):
        raise ValueError('coop slot checksum mismatch')
    players = data.get('players')
    if not isinstance(players, dict) or not isinstance(players.get('p1'), dict):
        raise ValueError('coop slot missing p1 data')
    return data


def _read_validated(path, expected_slot=None):
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise ValueError('存档读取失败（%s）：%s' % (path.name, error)) from error
    return _validate_payload(data, expected_slot=expected_slot)


def _build_plan_from_profile(slot, player, profile, revision, restore_prefix='coop-slot'):
    operations = []

    def add(field, kind, value, index=None):
        row = {
            'key': field if index is None else '%s:%d' % (field, index),
            'field': field,
            'kind': kind,
            'value': deepcopy(value),
        }
        if index is not None:
            row['index'] = index
        operations.append(row)

    for idx, val in enumerate(profile['attributes']):
        add('attributes', 'global', int(val), 63 + idx)
    add('level', 'global', int(profile['level']), 62)

    has_base_max_hp = type(profile.get('base_max_hp')) is int and profile['base_max_hp'] >= 1
    if has_base_max_hp:
        add('base_max_hp', 'global', int(profile['base_max_hp']), 2)

    max_hp = int(profile['max_hp'])
    if has_base_max_hp:
        hp_val = int(round(profile['hp']))
        hp_val = max(1, min(hp_val, max_hp)) if max_hp >= 1 else max(0, hp_val)
        add('hp', 'vitals', hp_val)

    max_mp = int(profile['max_mp'])
    mp_val = max(0, min(int(round(profile['mp'])), max_mp)) if max_mp >= 0 else 0
    add('mp', 'global', mp_val, 3)
    add('max_mp', 'global', max_mp, 4)

    equipment_indices = list(range(24, 33)) + list(range(98, 103))
    for idx, val in zip(equipment_indices, profile['equipment']):
        add('equipment', 'global', int(val), idx)

    add('currency', 'global', int(profile['currency']), 61)
    for idx, val in zip(SKILL_GLOBALS, profile.get('skill_rewards') or []):
        add('skill_rewards', 'global', int(val), idx)
    for key, val in sorted(profile['inventory'].items(), key=lambda row: int(row[0])):
        add('inventory', 'global', int(val), int(key))

    restore_id = '%s:%s:%s:%d' % (restore_prefix, slot, player, revision)
    rebuild = ['attributes', 'equipment', 'skill_rewards']
    if has_base_max_hp:
        rebuild.append('max_hp')
    rebuild.sort()

    plan = {
        'schema': RESTORE_SCHEMA,
        'restore_id': restore_id,
        'world_id': 'coop-slot-' + slot,
        'slot': slot,
        'player': player,
        'bundle_generation': 1,
        'bundle_revision': revision,
        'character_revision': revision,
        'world_revision': revision,
        'operations': operations,
        'required_rebuild': rebuild,
        'barriers': ['identity_validated', 'idle_native_apply', 'original_rebuild',
                     'readback_verified', 'open_gameplay'],
    }
    if profile.get('owner_id'):
        plan['expected_owner_id'] = profile['owner_id']
    plan['sha256'] = hashlib.sha256(_canonical(plan).encode('utf-8')).hexdigest()
    return plan


def fresh_character_plan(slot, player='p2'):
    """Build a verified Lv.1 fresh character restoration plan (no pose overwrite)."""
    if slot not in VALID_SLOTS:
        raise ValueError('联机存档位必须为 1、2、3 或 4。')
    if player not in ('p1', 'p2'):
        raise ValueError('invalid restoration player')
    starter = {
        'character_id': 'char-fresh-' + secrets.token_hex(4),
        'owner_id': None,
        'attributes': [1, 1, 1, 1, 1, 1],
        'level': 1,
        'hp': 100,
        'max_hp': 100,
        'base_max_hp': 100,
        'mp': 50,
        'max_mp': 50,
        'equipment': [0] * 14,
        'weapon': 0,
        'category': 0,
        'currency': 0,
        'skill_rewards': [0] * len(SKILL_GLOBALS),
        'inventory': {str(1399 + i): 0 for i in range(150)},
        'item_state': [0] * 50,
    }
    return _build_plan_from_profile(slot, player, starter, 1, restore_prefix='coop-fresh')


class CoopSlotStore:
    """Atomic two-player co-op slot storage with rolling backups anchored inside _mod_state/saves/."""

    def __init__(self, root, slot):
        if slot not in VALID_SLOTS:
            raise ValueError('联机存档位必须为 1、2、3 或 4。')
        self.root = Path(root).resolve()
        self.slot = slot
        self.slot_dir = _slot_dir(slot, self.root)
        self.path = slot_file_path(slot, self.root)
        self.previous_path = self.slot_dir / 'coop-slot.json.previous'
        self.host_dir = host_snapshot_dir(slot, self.root)
        self.backups_dir = backups_dir_path(slot, self.root)
        self.exit_backup_path = self.backups_dir / 'exit-backup.json'
        self.exit_backup_previous_path = self.backups_dir / 'exit-backup.json.previous'

    def exists(self):
        return self.path.is_file()

    def load(self):
        if not self.path.is_file():
            return None
        try:
            return _read_validated(self.path, expected_slot=self.slot)
        except ValueError as error:
            raise ValueError('联机档 %s 读取失败：%s' % (self.slot, error)) from error

    def list_backups(self):
        """Return valid recovery backups sorted newest-first (auto-1..3 + exit-backup)."""
        if not self.backups_dir.is_dir():
            return []
        candidates = []
        names = ['exit-backup.json'] + ['auto-%d.json' % i for i in range(1, MAX_AUTO_BACKUPS + 1)]
        for name in names:
            p = self.backups_dir / name
            if not p.is_file():
                continue
            try:
                data = _read_validated(p, expected_slot=self.slot)
            except ValueError:
                continue
            if data is None:
                continue
            candidates.append({
                'kind': data.get('record_kind') or ('exit_backup' if name == 'exit-backup.json' else 'auto_backup'),
                'name': name,
                'path': p,
                'saved_at': data.get('saved_at') or '',
                'revision': data.get('revision', 0),
                'host_resource': (data.get('world') or {}).get('resource'),
                'p1_level': (data.get('players', {}).get('p1') or {}).get('level'),
                'p2_level': (data.get('players', {}).get('p2') or {}).get('level') if isinstance(data.get('players', {}).get('p2'), dict) else None,
                'data': data,
            })
        candidates.sort(key=lambda row: (row['saved_at'], row['revision']), reverse=True)
        return candidates

    def load_with_fallback(self, source='official'):
        """Load official save or latest backup, falling back cleanly if primary file was damaged."""
        if source not in VALID_RESTORE_SOURCES:
            raise ValueError('invalid restore source: ' + str(source))
        if source == 'latest_backup':
            backups = self.list_backups()
            if backups:
                return backups[0]['data'], backups[0]['kind']
            data = self.load()
            return data, 'official'
        if self.path.is_file():
            try:
                return _read_validated(self.path, expected_slot=self.slot), 'official'
            except ValueError:
                pass
        if self.previous_path.is_file():
            try:
                return _read_validated(self.previous_path, expected_slot=self.slot), 'previous_backup'
            except ValueError:
                pass
        backups = self.list_backups()
        if backups:
            return backups[0]['data'], backups[0]['kind']
        return None, None

    def has_player(self, player, source='official'):
        if player not in ('p1', 'p2'):
            return False
        data, _ = self.load_with_fallback(source=source)
        return bool(data and isinstance(data.get('players', {}).get(player), dict))

    def check_client_identity(self, client_owner_id, source='official'):
        """Check whether incoming Client owner_id matches saved P2's owner_id."""
        data, used_source = self.load_with_fallback(source=source)
        p2 = (data.get('players') or {}).get('p2') if isinstance(data, dict) else None
        if not isinstance(p2, dict):
            return {
                'has_saved_p2': False,
                'matches': True,
                'saved_owner_id': None,
                'saved_character_id': None,
                'saved_level': None,
                'source': used_source,
            }
        saved_owner = p2.get('owner_id')
        matches = (not saved_owner) or (not client_owner_id) or (saved_owner == client_owner_id)
        return {
            'has_saved_p2': True,
            'matches': matches,
            'saved_owner_id': saved_owner,
            'saved_character_id': p2.get('character_id'),
            'saved_level': p2.get('level'),
            'source': used_source,
        }

    def commit_pre_replace_backup(self, reason='replace'):
        """Snapshot current official slot before replacing a character or switching friends."""
        if not self.path.is_file():
            return None
        try:
            existing = _read_validated(self.path, expected_slot=self.slot)
        except ValueError:
            return None
        if existing is None:
            return None
        self.backups_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f')
        dest = self.backups_dir / ('pre-replace-%s.json' % stamp)
        copy_payload = deepcopy(existing)
        copy_payload['record_kind'] = 'pre_replace_backup'
        copy_payload['backup_reason'] = str(reason)
        copy_payload['backed_up_at'] = datetime.now(timezone.utc).isoformat()
        copy_payload['checksum'] = _checksum(copy_payload)
        _atomic_write_payload(dest, None, copy_payload, root=self.root)
        # Prune older pre-replace backups beyond MAX_PRE_REPLACE_BACKUPS
        pre_files = sorted(self.backups_dir.glob('pre-replace-*.json'), key=lambda p: p.name)
        for old in pre_files[:-MAX_PRE_REPLACE_BACKUPS]:
            try:
                sandbox._assert_inside_saves_root(old, self.root).unlink()
            except OSError:
                pass
        return str(dest)

    def _build_payload(self, existing, host_state, client_state, *, host_extras=None,
                       client_extras=None, world_checkpoint=None, story_globals=None,
                       session_id=None, record_kind='statue_save',
                       host_owner_id=None, client_owner_id=None):
        existing_p1 = (existing.get('players') or {}).get('p1') if isinstance(existing, dict) else None
        existing_p2 = (existing.get('players') or {}).get('p2') if isinstance(existing, dict) else None

        p1_cid = None
        if isinstance(existing_p1, dict):
            same_host = (not existing_p1.get('owner_id')) or (not host_owner_id) or (existing_p1.get('owner_id') == host_owner_id)
            if same_host:
                p1_cid = existing_p1.get('character_id')
        p1 = extract_character(
            host_state, host_extras,
            character_id=p1_cid,
            owner_id=host_owner_id or (existing_p1.get('owner_id') if isinstance(existing_p1, dict) else None),
        )

        p2_replaced_owner = False
        if client_state is not None:
            p2_cid = None
            if isinstance(existing_p2, dict):
                same_client = (not existing_p2.get('owner_id')) or (not client_owner_id) or (existing_p2.get('owner_id') == client_owner_id)
                if same_client:
                    p2_cid = existing_p2.get('character_id')
                else:
                    p2_replaced_owner = True
            p2 = extract_character(
                client_state, client_extras,
                character_id=p2_cid,
                owner_id=client_owner_id or (existing_p2.get('owner_id') if isinstance(existing_p2, dict) and not p2_replaced_owner else None),
            )
        elif isinstance(existing_p2, dict):
            p2 = deepcopy(existing_p2)
        else:
            p2 = None

        revision = 1 if existing is None else int(existing.get('revision', 0)) + 1
        saved_at = datetime.now(timezone.utc).isoformat()
        host_resource = host_state.get('resource')
        if type(host_resource) is not int:
            host_resource = None
        clean_story = {}
        if isinstance(story_globals, dict):
            for k, v in story_globals.items():
                if str(k).isdigit() and type(v) is int:
                    clean_story[str(k)] = v

        payload = {
            'schema': SCHEMA,
            'record_kind': record_kind,
            'slot': self.slot,
            'revision': revision,
            'saved_at': saved_at,
            'session_id': str(session_id or ''),
            'preserve_position': False,
            'world': {
                'authority': 'host',
                'resource': host_resource,
                'world_name': RESOURCE_NAMES.get(host_resource, '未知区域'),
                'story_globals': clean_story,
                'runtime': deepcopy(world_checkpoint) if isinstance(world_checkpoint, dict) else None,
            },
            'players': {
                'p1': p1,
                'p2': p2,
            },
        }
        payload['checksum'] = _checksum(payload)
        return payload, p2_replaced_owner

    def commit_host_save(self, host_state, client_state=None, *, host_extras=None,
                         client_extras=None, world_checkpoint=None, story_globals=None,
                         host_sandbox_dir=None, session_id=None,
                         host_owner_id=None, client_owner_id=None):
        """Commit official statue save (both players' current character data + Host world)."""
        existing = None
        if self.path.is_file():
            try:
                existing = self.load()
            except ValueError:
                existing = None

        payload, p2_replaced_owner = self._build_payload(
            existing, host_state, client_state,
            host_extras=host_extras, client_extras=client_extras,
            world_checkpoint=world_checkpoint, story_globals=story_globals,
            session_id=session_id, record_kind='statue_save',
            host_owner_id=host_owner_id, client_owner_id=client_owner_id,
        )
        pre_replace_backup = None
        if p2_replaced_owner:
            pre_replace_backup = self.commit_pre_replace_backup('friend_switched')
        _atomic_write_payload(self.path, self.previous_path, payload, root=self.root)

        host_files_copied = []
        if host_sandbox_dir is not None:
            src = Path(host_sandbox_dir)
            if src.is_dir():
                for attempt in range(4):
                    try:
                        host_files_copied = sandbox._copy_save_set(
                            src, self.host_dir, root=self.root,
                            empty_message='主机沙盒尚无 .sav 文件。',
                        )
                        break
                    except PermissionError:
                        if attempt < 3:
                            time.sleep(0.05)
                    except ValueError:
                        break

        p1 = payload['players']['p1']
        p2 = payload['players']['p2']
        return {
            'slot': self.slot,
            'record_kind': 'statue_save',
            'revision': payload['revision'],
            'saved_at': payload['saved_at'],
            'host_resource': payload['world']['resource'],
            'p1_level': p1['level'],
            'p2_level': p2['level'] if p2 is not None else None,
            'p1_character_id': p1['character_id'],
            'p2_character_id': p2['character_id'] if p2 is not None else None,
            'has_p2': p2 is not None,
            'p2_reused': client_state is None and p2 is not None,
            'pre_replace_backup': pre_replace_backup,
            'host_files_copied': host_files_copied,
        }

    def commit_auto_backup(self, host_state, client_state, *, host_extras=None,
                           client_extras=None, world_checkpoint=None, story_globals=None,
                           session_id=None, host_owner_id=None, client_owner_id=None):
        """Write a rolling periodic auto-backup (keeps 3 newest, NEVER alters official statue save)."""
        if host_state is None or client_state is None:
            raise ValueError('auto backup requires complete data from both Host and Client')
        existing = None
        backups = [b for b in self.list_backups() if b['kind'] == 'auto_backup']
        if backups:
            existing = backups[0]['data']
        elif self.path.is_file():
            try:
                existing = self.load()
            except ValueError:
                existing = None

        payload, _ = self._build_payload(
            existing, host_state, client_state,
            host_extras=host_extras, client_extras=client_extras,
            world_checkpoint=world_checkpoint, story_globals=story_globals,
            session_id=session_id, record_kind='auto_backup',
            host_owner_id=host_owner_id, client_owner_id=client_owner_id,
        )
        # Rotate rolling ring: pick the first missing slot or overwrite the oldest slot
        self.backups_dir.mkdir(parents=True, exist_ok=True)
        ring = [self.backups_dir / ('auto-%d.json' % i) for i in range(1, MAX_AUTO_BACKUPS + 1)]
        target = None
        oldest = None
        for p in ring:
            if not p.is_file():
                target = p
                break
            try:
                row = _read_validated(p, expected_slot=self.slot)
                stamp = (row.get('saved_at') or '', row.get('revision', 0)) if row else ('', -1)
            except ValueError:
                target = p
                break
            if oldest is None or stamp < oldest[0]:
                oldest = (stamp, p)
        if target is None:
            target = oldest[1]
        _atomic_write_payload(target, None, payload, root=self.root)
        p1 = payload['players']['p1']
        p2 = payload['players']['p2']
        return {
            'slot': self.slot,
            'record_kind': 'auto_backup',
            'backup_file': target.name,
            'revision': payload['revision'],
            'saved_at': payload['saved_at'],
            'host_resource': payload['world']['resource'],
            'p1_level': p1['level'],
            'p2_level': p2['level'] if p2 is not None else None,
        }

    def commit_exit_backup(self, host_state, client_state, *, host_extras=None,
                           client_extras=None, world_checkpoint=None, story_globals=None,
                           session_id=None, host_owner_id=None, client_owner_id=None):
        """Write a clean-exit recovery backup without overwriting official statue save."""
        if host_state is None or client_state is None:
            raise ValueError('exit backup requires complete data from both Host and Client')
        existing = None
        if self.exit_backup_path.is_file():
            try:
                existing = _read_validated(self.exit_backup_path, expected_slot=self.slot)
            except ValueError:
                existing = None
        if existing is None and self.path.is_file():
            try:
                existing = self.load()
            except ValueError:
                existing = None
        payload, _ = self._build_payload(
            existing, host_state, client_state,
            host_extras=host_extras, client_extras=client_extras,
            world_checkpoint=world_checkpoint, story_globals=story_globals,
            session_id=session_id, record_kind='exit_backup',
            host_owner_id=host_owner_id, client_owner_id=client_owner_id,
        )
        _atomic_write_payload(self.exit_backup_path, self.exit_backup_previous_path, payload, root=self.root)
        p1 = payload['players']['p1']
        p2 = payload['players']['p2']
        return {
            'slot': self.slot,
            'record_kind': 'exit_backup',
            'backup_file': self.exit_backup_path.name,
            'revision': payload['revision'],
            'saved_at': payload['saved_at'],
            'host_resource': payload['world']['resource'],
            'p1_level': p1['level'],
            'p2_level': p2['level'] if p2 is not None else None,
        }

    def seed_host_sandbox_if_empty(self):
        """Seed Host's sandbox save dir from the Co-op Slot host snapshot when empty."""
        target = sandbox.sandbox_dir(self.slot, 'host', self.root)
        existing = sandbox.list_save_files(target)
        if any(row['name'].lower().endswith('.sav') for row in existing):
            return []
        snap_files = sandbox.list_save_files(self.host_dir)
        if not any(row['name'].lower().endswith('.sav') for row in snap_files):
            return []
        return sandbox._copy_save_set(
            self.host_dir, target, root=self.root,
            empty_message='联机档主机快照为空。',
        )

    def restoration_plan(self, player, source='official'):
        """Build a native character restoration plan with NO pose overwrite (apply_pose=False)."""
        if player not in ('p1', 'p2'):
            raise ValueError('invalid restoration player')
        data, used_source = self.load_with_fallback(source=source)
        if data is None:
            raise ValueError('联机档 %s 为空，无法恢复角色数据。' % self.slot)
        profile = data['players'].get(player)
        if not isinstance(profile, dict):
            raise ValueError('联机档 %s 尚未保存 %s 的角色数据。' % (self.slot, player))
        prefix = 'coop-backup' if used_source in ('auto_backup', 'exit_backup') else 'coop-slot'
        return _build_plan_from_profile(self.slot, player, profile, data['revision'], restore_prefix=prefix)

    @staticmethod
    def verify_restoration(plan, readback, rebuild_evidence):
        if not isinstance(plan, dict) or plan.get('schema') != RESTORE_SCHEMA:
            raise ValueError('invalid coop slot restoration plan')
        if not isinstance(rebuild_evidence, dict) or set(rebuild_evidence) != {
                'restore_id', 'native_epoch', 'completed', 'source_groups'}:
            raise ValueError('invalid native restoration rebuild evidence')
        if (rebuild_evidence['restore_id'] != plan['restore_id']
                or type(rebuild_evidence['native_epoch']) is not int
                or rebuild_evidence['native_epoch'] < 1
                or sorted(rebuild_evidence['completed']) != plan['required_rebuild']):
            raise ValueError('native restoration rebuild does not match the plan')
        groups = rebuild_evidence['source_groups']
        if (not isinstance(groups, list) or not groups or len(groups) > 512
                or any(type(g) is not int or g < 0 for g in groups)
                or groups != sorted(set(groups))):
            raise ValueError('native restoration source evidence is missing')
        if not isinstance(readback, dict) or set(readback) != {row['key'] for row in plan['operations']}:
            raise ValueError('native restoration readback fields differ')
        for row in plan['operations']:
            if _canonical(readback[row['key']]) != _canonical(row['value']):
                raise ValueError('native restoration readback differs: ' + row['key'])
        return {
            'restore_id': plan['restore_id'],
            'state': 'applied',
            'gameplay_open': True,
        }

    def clear(self):
        removed = []
        for target in (self.path, self.previous_path):
            if target.is_file():
                resolved = sandbox._assert_inside_saves_root(target, self.root)
                resolved.unlink()
                removed.append(str(resolved))
        for folder in (self.host_dir, self.backups_dir):
            if folder.is_dir():
                resolved_dir = sandbox._assert_inside_saves_root(folder, self.root)
                for item in sorted(resolved_dir.iterdir(), key=lambda p: p.name.lower()):
                    if item.is_file():
                        sandbox._assert_inside_saves_root(item, self.root).unlink()
                        removed.append(str(item.resolve()))
                try:
                    resolved_dir.rmdir()
                except OSError:
                    pass
        return sorted(removed)


def slot_summary(slot, root=None):
    """Read-only summary of a Co-op Slot and its recovery backups for launcher display."""
    if slot not in VALID_SLOTS:
        raise ValueError('联机存档位必须为 1、2、3 或 4。')
    base = Path(root).resolve() if root is not None else sandbox.ROOT
    store = CoopSlotStore(base, slot)
    has_host_snap = any(row['name'].lower().endswith('.sav') for row in sandbox.list_save_files(store.host_dir))
    backups = store.list_backups()
    auto_count = sum(1 for b in backups if b['kind'] == 'auto_backup')
    latest_backup = None
    if backups:
        b = backups[0]
        latest_backup = {
            'kind': b['kind'],
            'name': b['name'],
            'saved_at': b['saved_at'],
            'revision': b['revision'],
            'host_resource': b['host_resource'],
            'world_name': RESOURCE_NAMES.get(b['host_resource'], '未知区域'),
            'p1_level': b['p1_level'],
            'p2_level': b['p2_level'],
        }
    if not store.exists():
        return {
            'exists': False,
            'slot': slot,
            'revision': 0,
            'saved_at': None,
            'host_resource': None,
            'world_name': None,
            'p1_level': None,
            'p2_level': None,
            'p1_character_id': None,
            'p2_character_id': None,
            'p2_owner_id': None,
            'has_p2': False,
            'has_host_snapshot': has_host_snap,
            'auto_backup_count': auto_count,
            'latest_backup': latest_backup,
            'error': None,
        }
    try:
        data = store.load()
        p1 = data['players'].get('p1') or {}
        p2 = data['players'].get('p2')
        res = (data.get('world') or {}).get('resource')
        return {
            'exists': True,
            'slot': slot,
            'revision': data['revision'],
            'saved_at': data.get('saved_at'),
            'host_resource': res,
            'world_name': (data.get('world') or {}).get('world_name') or RESOURCE_NAMES.get(res),
            'p1_level': p1.get('level'),
            'p2_level': p2.get('level') if isinstance(p2, dict) else None,
            'p1_character_id': p1.get('character_id'),
            'p2_character_id': p2.get('character_id') if isinstance(p2, dict) else None,
            'p2_owner_id': p2.get('owner_id') if isinstance(p2, dict) else None,
            'has_p2': isinstance(p2, dict),
            'has_host_snapshot': has_host_snap,
            'auto_backup_count': auto_count,
            'latest_backup': latest_backup,
            'error': None,
        }
    except ValueError as error:
        return {
            'exists': True,
            'slot': slot,
            'revision': 0,
            'saved_at': None,
            'host_resource': None,
            'world_name': None,
            'p1_level': None,
            'p2_level': None,
            'p1_character_id': None,
            'p2_character_id': None,
            'p2_owner_id': None,
            'has_p2': False,
            'has_host_snapshot': has_host_snap,
            'auto_backup_count': auto_count,
            'latest_backup': latest_backup,
            'error': str(error),
        }
