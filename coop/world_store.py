"""Crash-safe host progress stored separately from the original game save.

Only trusted native observations call this API. A reward is recorded once;
inventory delivery is reconciled by readback rather than blindly replayed after
a crash. Shared unlocks are world facts, not duplicated inventory grants.
"""
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from .maps import identifier, json_copy


def canonical(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(',', ':'))


def inventory_fingerprint(value):
    if not isinstance(value, dict): raise ValueError('inventory readback must be an object')
    return sha256(canonical(value).encode()).hexdigest()


class WorldStore:
    def __init__(self, path, world_id, build_hash):
        identifier(world_id, 'world_id'); identifier(build_hash, 'build_hash')
        self.path = Path(path)
        if self.path.suffix.lower() not in ('.sqlite3', '.sqlite', '.db'):
            raise ValueError('use a separate SQLite mod state file')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path), timeout=5, isolation_level=None)
        try:
            self.db.row_factory = sqlite3.Row
            self.db.execute('PRAGMA foreign_keys=ON')
            self.db.execute('PRAGMA journal_mode=WAL')
            self.db.execute('PRAGMA synchronous=FULL')
            self.db.executescript('''
              CREATE TABLE IF NOT EXISTS identity(singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                schema TEXT NOT NULL, world_id TEXT NOT NULL, build_hash TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS rewards(reward_id TEXT PRIMARY KEY, kind TEXT NOT NULL,
                owner TEXT, receipt TEXT NOT NULL UNIQUE);
              CREATE TABLE IF NOT EXISTS chests(chest_id TEXT PRIMARY KEY, reward_id TEXT NOT NULL REFERENCES rewards(reward_id));
              CREATE TABLE IF NOT EXISTS commands(command_id TEXT PRIMARY KEY, request TEXT NOT NULL, result TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS grants(receipt TEXT PRIMARY KEY REFERENCES rewards(receipt),
                status TEXT NOT NULL, before_hash TEXT, after_hash TEXT);
              CREATE TABLE IF NOT EXISTS checkpoints(name TEXT PRIMARY KEY, revision INTEGER NOT NULL, payload TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS entitlements(chest_id TEXT NOT NULL, player TEXT NOT NULL,
                reward_id TEXT NOT NULL, command_id TEXT NOT NULL, PRIMARY KEY(chest_id, player));
              CREATE TABLE IF NOT EXISTS role_receipts(event_id TEXT NOT NULL, player TEXT NOT NULL,
                kind TEXT NOT NULL, state TEXT NOT NULL, payload TEXT NOT NULL,
                PRIMARY KEY(event_id, player, kind));
            ''')
            with self.transaction():
                row = self.db.execute('SELECT * FROM identity WHERE singleton=1').fetchone()
                if row is None:
                    self.db.execute('INSERT INTO identity VALUES(1,?,?,?)',
                        ('bloodroot.world_store.v1', world_id, build_hash))
                elif (row['schema'], row['world_id'], row['build_hash']) != ('bloodroot.world_store.v1', world_id, build_hash):
                    raise ValueError('mod state belongs to a different world/build')
            self.world_id = world_id
        except BaseException:
            self.db.close(); raise

    def close(self): self.db.close()
    def __enter__(self): return self
    def __exit__(self, *args): self.close()

    @contextmanager
    def transaction(self):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback(); raise

    def record_reward(self, chest_id, reward_id, kind, command_id, owner=None):
        for value, name in [(chest_id, 'chest_id'), (reward_id, 'reward_id'), (command_id, 'command_id')]: identifier(value, name)
        if kind not in ('shared_unlock', 'unique_item'): raise ValueError('unsupported permanent reward kind')
        if kind == 'unique_item': identifier(owner, 'owner')
        elif owner is not None: raise ValueError('a shared unlock belongs to the world')
        request = canonical({'chest': chest_id, 'reward': reward_id, 'kind': kind, 'owner': owner})
        with self.transaction():
            old = self.db.execute('SELECT * FROM commands WHERE command_id=?', (command_id,)).fetchone()
            if old:
                if old['request'] != request: raise ValueError('command ID reused for a different reward')
                return json.loads(old['result'])
            chest = self.db.execute('SELECT * FROM chests WHERE chest_id=?', (chest_id,)).fetchone()
            reward = self.db.execute('SELECT * FROM rewards WHERE reward_id=?', (reward_id,)).fetchone()
            if chest and chest['reward_id'] != reward_id: raise ValueError('native chest reward identity changed')
            if reward and reward['kind'] != kind: raise ValueError('reward kind changed')
            fresh_reward = reward is None
            if fresh_reward:
                receipt = uuid4().hex
                self.db.execute('INSERT INTO rewards VALUES(?,?,?,?)', (reward_id, kind, owner, receipt))
                reward = {'reward_id': reward_id, 'kind': kind, 'owner': owner, 'receipt': receipt}
                if kind == 'unique_item': self.db.execute('INSERT INTO grants VALUES(?,?,NULL,NULL)', (receipt, 'planned'))
            if not chest: self.db.execute('INSERT INTO chests VALUES(?,?)', (chest_id, reward_id))
            result = {'chest_id': chest_id, 'reward_id': reward_id, 'kind': kind, 'owner': reward['owner'],
                      'receipt': reward['receipt'], 'opened_now': chest is None, 'reward_created': fresh_reward}
            self.db.execute('INSERT INTO commands VALUES(?,?,?)', (command_id, request, canonical(result)))
            return result

    def begin_delivery(self, receipt, before, after):
        identifier(receipt, 'receipt'); a, b = inventory_fingerprint(before), inventory_fingerprint(after)
        if a == b: raise ValueError('unique inventory delivery must change its verified readback')
        with self.transaction():
            row = self.db.execute('SELECT * FROM grants WHERE receipt=?', (receipt,)).fetchone()
            if row is None: raise ValueError('no unique inventory delivery for this receipt')
            if row['status'] != 'planned': raise ValueError('delivery is already applied or needs reconciliation')
            self.db.execute('UPDATE grants SET status=?,before_hash=?,after_hash=? WHERE receipt=?', ('applying', a, b, receipt))

    def reconcile_delivery(self, receipt, observed_inventory):
        fingerprint = inventory_fingerprint(observed_inventory)
        with self.transaction():
            row = self.db.execute('SELECT * FROM grants WHERE receipt=?', (receipt,)).fetchone()
            if row is None: raise ValueError('unknown delivery receipt')
            if row['status'] == 'confirmed': return 'confirmed'
            if row['status'] == 'planned': return 'planned'
            if fingerprint == row['after_hash']: status = 'confirmed'
            elif fingerprint == row['before_hash']: status = 'planned'
            else: status = 'needs_review'
            self.db.execute('UPDATE grants SET status=? WHERE receipt=?', (status, receipt))
            return status

    def pending_deliveries(self, owner):
        identifier(owner, 'owner')
        return [dict(row) for row in self.db.execute('''SELECT r.reward_id,r.receipt,r.owner,g.status
            FROM rewards r JOIN grants g ON r.receipt=g.receipt WHERE r.owner=? AND g.status!='confirmed'
            ORDER BY r.reward_id''', (owner,))]

    def grant_entitlement(self, chest_id, reward_id, player, command_id):
        """Grant one player the right to use a world-unique reward.

        The world opens the container once; every player nevertheless receives
        their own permanent usage right. Replaying the same command or asking
        again after a late join returns the existing row instead of duplicating
        the right or re-opening the container.
        """
        for value, name in ((chest_id, 'chest_id'), (reward_id, 'reward_id'), (command_id, 'command_id')):
            identifier(value, name)
        if player not in ('p1', 'p2'): raise ValueError('unsupported entitlement owner')
        request = canonical({'chest': chest_id, 'reward': reward_id, 'player': player})
        with self.transaction():
            old = self.db.execute('SELECT * FROM commands WHERE command_id=?', (command_id,)).fetchone()
            if old:
                if old['request'] != request: raise ValueError('command ID reused for a different entitlement')
                return json.loads(old['result'])
            chest = self.db.execute('SELECT * FROM chests WHERE chest_id=?', (chest_id,)).fetchone()
            if chest and chest['reward_id'] != reward_id: raise ValueError('native chest reward identity changed')
            reward = self.db.execute('SELECT * FROM rewards WHERE reward_id=?', (reward_id,)).fetchone()
            if reward is None: raise ValueError('entitlement requires an already recorded world reward')
            existing = self.db.execute('SELECT * FROM entitlements WHERE chest_id=? AND player=?',
                                       (chest_id, player)).fetchone()
            if existing:
                if existing['reward_id'] != reward_id: raise ValueError('entitlement reward identity changed')
                result = {'chest_id': chest_id, 'reward_id': reward_id, 'player': player,
                          'granted_now': False, 'command_id': existing['command_id']}
            else:
                self.db.execute('INSERT INTO entitlements VALUES(?,?,?,?)',
                                (chest_id, player, reward_id, command_id))
                result = {'chest_id': chest_id, 'reward_id': reward_id, 'player': player,
                          'granted_now': True, 'command_id': command_id}
            self.db.execute('INSERT INTO commands VALUES(?,?,?)', (command_id, request, canonical(result)))
            return result

    def open_unique(self, chest_id, reward_id, players, command_id):
        """Open a world-unique container once and entitle every current player.

        A later join may call this again with a new command: the world fact and
        the existing rights stay untouched, and only the missing rights are
        added. The container can never be opened twice.
        """
        if not isinstance(players, (list, tuple)) or not players or len(players) > 2:
            raise ValueError('expected one or two entitlement owners')
        if len(set(players)) != len(players): raise ValueError('duplicate entitlement owner')
        opened = self.record_reward(chest_id, reward_id, 'shared_unlock', command_id)
        rights = [self.grant_entitlement(chest_id, reward_id, player,
                                         command_id + ':right:' + player) for player in players]
        return {'opened': opened, 'rights': rights}

    def unlock_access(self, fact_id, players, command_id):
        """Record a shared key/door/exploration fact and grant both players access."""
        if not isinstance(players, (list, tuple)) or not players or len(players) > 2:
            raise ValueError('expected one or two access owners')
        opened = self.record_reward(fact_id, fact_id, 'shared_unlock', command_id)
        rights = [self.grant_entitlement(fact_id, fact_id, player,
                                         command_id + ':right:' + player) for player in players]
        return {'opened': opened, 'rights': rights}

    def rights(self, player):
        if player not in ('p1', 'p2'): raise ValueError('unsupported entitlement owner')
        return [dict(row) for row in self.db.execute(
            'SELECT chest_id, reward_id, command_id FROM entitlements WHERE player=? ORDER BY chest_id',
            (player,))]

    def has_right(self, chest_id, player):
        identifier(chest_id, 'chest_id')
        if player not in ('p1', 'p2'): raise ValueError('unsupported entitlement owner')
        return self.db.execute('SELECT 1 FROM entitlements WHERE chest_id=? AND player=?',
                               (chest_id, player)).fetchone() is not None

    def shared_chests(self):
        """Opened world-unique containers, for idempotent late-join re-grant."""
        return [dict(row) for row in self.db.execute(
            "SELECT c.chest_id,c.reward_id FROM chests c JOIN rewards r ON c.reward_id=r.reward_id "
            "WHERE r.kind='shared_unlock' ORDER BY c.chest_id")]

    def progress(self):
        return {'world_id': self.world_id,
                'opened_chests': [r[0] for r in self.db.execute('SELECT chest_id FROM chests ORDER BY chest_id')],
                'shared_unlocks': [r[0] for r in self.db.execute("SELECT reward_id FROM rewards WHERE kind='shared_unlock' ORDER BY reward_id")],
                'unique_items': [dict(r) for r in self.db.execute("SELECT reward_id,owner,receipt FROM rewards WHERE kind='unique_item' ORDER BY reward_id")],
                'entitlements': [dict(r) for r in self.db.execute(
                    'SELECT chest_id, player, reward_id FROM entitlements ORDER BY chest_id, player')]}

    def record_role_receipt(self, event_id, player, kind, state, payload):
        """Persist a native reward outcome once, scoped to one character.

        Committed and applied observations for the same event must carry the
        same payload. Only an applied receipt suppresses future peer delivery.
        """
        for value, name in ((event_id, 'event_id'), (kind, 'reward kind')):
            identifier(value, name)
        if player not in ('p1', 'p2') or state not in ('committed', 'applied'):
            raise ValueError('invalid role receipt owner/state')
        encoded = canonical(payload)
        with self.transaction():
            row = self.db.execute('SELECT state,payload FROM role_receipts WHERE event_id=? AND player=? AND kind=?',
                                  (event_id, player, kind)).fetchone()
            if row is not None:
                if row['payload'] != encoded:
                    raise ValueError('role receipt payload changed')
                if row['state'] == 'applied' and state == 'committed':
                    return False
                if row['state'] == state:
                    return False
            self.db.execute('INSERT INTO role_receipts VALUES(?,?,?,?,?) ON CONFLICT(event_id,player,kind) DO UPDATE SET state=excluded.state,payload=excluded.payload',
                            (event_id, player, kind, state, encoded))
            return True

    def role_receipt(self, event_id, player, kind):
        for value, name in ((event_id, 'event_id'), (kind, 'reward kind')):
            identifier(value, name)
        if player not in ('p1', 'p2'):
            raise ValueError('invalid role receipt owner')
        row = self.db.execute('SELECT state,payload FROM role_receipts WHERE event_id=? AND player=? AND kind=?',
                              (event_id, player, kind)).fetchone()
        return None if row is None else {'state': row['state'], 'payload': json.loads(row['payload'])}

    def save_checkpoint(self, name, expected_revision, payload):
        identifier(name, 'checkpoint name')
        if type(expected_revision) is not int or expected_revision < 0: raise ValueError('invalid checkpoint revision')
        value = canonical(payload)
        with self.transaction():
            row = self.db.execute('SELECT revision FROM checkpoints WHERE name=?', (name,)).fetchone()
            revision = row['revision'] if row else 0
            if revision != expected_revision: raise ValueError('checkpoint writer has stale state')
            self.db.execute('INSERT INTO checkpoints VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET revision=excluded.revision,payload=excluded.payload',
                            (name, revision + 1, value))
            return revision + 1

    def load_checkpoint(self, name):
        identifier(name, 'checkpoint name')
        row = self.db.execute('SELECT revision,payload FROM checkpoints WHERE name=?', (name,)).fetchone()
        return (row['revision'], json.loads(row['payload'])) if row else (0, None)
