"""Bounded TCP input/state link for one authoritative native P2.

This module never reads or writes the game. The host polls it on its control
thread and delivers validated inputs to the native game-thread mailbox.
"""
import base64
import hashlib
import hmac
import json
import secrets
import socket
import time
import re
from dataclasses import dataclass, field

PROTOCOL = 'bloodroot.native-presentation.v5'
MAX_MESSAGE = 4096
MAX_BUFFER = 65536
# Larger host presentation snapshots do not enlarge the accepted input surface.
MAX_STATE_MESSAGE = 256 * 1024
MAX_STATE_BUFFER = 1024 * 1024
MAX_STATE_PAYLOAD = 512 * 1024
STATE_CHUNK_BYTES = 96 * 1024
MAX_STATE_CHUNKS = (MAX_STATE_PAYLOAD + STATE_CHUNK_BYTES - 1) // STATE_CHUNK_BYTES


def encode(message):
    return json.dumps(message, separators=(',', ':'), allow_nan=False).encode('utf-8') + b'\n'


def decode(line, limit=MAX_MESSAGE):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result: raise ValueError('duplicate message field')
            result[key] = value
        return result
    if not line or len(line) > limit: raise ValueError('message size exceeds bound')
    value = json.loads(line, object_pairs_hook=unique,
        parse_constant=lambda _: (_ for _ in ()).throw(ValueError('non-finite JSON')))
    if not isinstance(value, dict): raise ValueError('message must be an object')
    return value


def state_lines(session, revision, state):
    """Encode one immutable state, fragmenting only the existing host channel."""
    normal = encode({'kind': 'state', 'session': session, 'revision': revision, 'data': state})
    if len(normal) <= MAX_STATE_MESSAGE:
        return [normal]
    raw = json.dumps(state, separators=(',', ':'), allow_nan=False).encode('utf-8')
    if not raw or len(raw) > MAX_STATE_PAYLOAD:
        raise ValueError('state exceeds wire bound')
    checksum = hashlib.sha256(raw).hexdigest()
    count = (len(raw) + STATE_CHUNK_BYTES - 1) // STATE_CHUNK_BYTES
    if not 2 <= count <= MAX_STATE_CHUNKS:
        raise ValueError('state chunk count exceeds bound')
    rows = []
    for index in range(count):
        part = base64.b64encode(raw[index * STATE_CHUNK_BYTES:(index + 1) * STATE_CHUNK_BYTES]).decode('ascii')
        line = encode({'kind': 'state_chunk', 'session': session, 'revision': revision,
                       'chunk_index': index, 'chunk_count': count, 'checksum': checksum, 'data': part})
        if len(line) > MAX_STATE_MESSAGE:
            raise AssertionError('state chunk exceeds its own wire bound')
        rows.append(line)
    return rows


class StateReassembler:
    """One bounded in-flight revision; partial pages never become a state."""
    def __init__(self):
        self.newest = -1
        self.reset()

    def reset(self):
        self.revision = None
        self.checksum = None
        self.count = None
        self.parts = {}
        self.size = 0

    def push(self, message, last_revision):
        fields = {'kind', 'session', 'revision', 'chunk_index', 'chunk_count', 'checksum', 'data'}
        if not isinstance(message, dict) or set(message) != fields or message['kind'] != 'state_chunk':
            raise ValueError('invalid state chunk fields')
        revision = message['revision']
        if type(revision) is not int or revision < 0:
            raise ValueError('invalid state chunk revision')
        if revision <= last_revision or revision < self.newest:
            return None
        index, count = message['chunk_index'], message['chunk_count']
        if type(index) is not int or type(count) is not int or not 2 <= count <= MAX_STATE_CHUNKS or not 0 <= index < count:
            raise ValueError('invalid state chunk position')
        checksum = message['checksum']
        if not isinstance(checksum, str) or not re.fullmatch(r'[0-9a-f]{64}', checksum):
            raise ValueError('invalid state chunk checksum')
        if not isinstance(message['data'], str) or len(message['data']) > 4 * ((STATE_CHUNK_BYTES + 2) // 3):
            raise ValueError('invalid state chunk payload')
        try:
            part = base64.b64decode(message['data'], validate=True)
        except (ValueError, TypeError) as error:
            raise ValueError('invalid state chunk encoding') from error
        if not part or len(part) > STATE_CHUNK_BYTES:
            raise ValueError('state chunk payload exceeds bound')
        if self.revision != revision:
            self.newest = max(self.newest, revision)
            self.reset()
            self.revision, self.checksum, self.count = revision, checksum, count
        if checksum != self.checksum or count != self.count:
            raise ValueError('state chunk identity differs within a revision')
        previous = self.parts.get(index)
        if previous is not None:
            if previous != part:
                raise ValueError('conflicting state chunk page')
            return None
        if self.size + len(part) > MAX_STATE_PAYLOAD:
            raise ValueError('assembled state exceeds bound')
        self.parts[index] = part
        self.size += len(part)
        if len(self.parts) != self.count:
            return None
        raw = b''.join(self.parts[index] for index in range(self.count))
        if hashlib.sha256(raw).hexdigest() != self.checksum:
            raise ValueError('assembled state checksum differs')
        data = decode(raw, MAX_STATE_PAYLOAD)
        result = {'kind': 'state', 'session': message['session'], 'revision': revision, 'data': data}
        self.reset()
        return result


def input_packet(message):
    required={'kind','sequence','axis','jump','attack'}
    if not required<=set(message) or set(message)-required-{'menu','commands','purify'} or message['kind'] != 'input':
        raise ValueError('unsupported input fields')
    seq, axis = message['sequence'], message['axis']
    if type(seq) is not int or not 0 <= seq <= 2**53 - 1:
        raise ValueError('invalid input sequence')
    if type(axis) is not int or axis not in (-1, 0, 1): raise ValueError('invalid movement axis')
    if type(message['jump']) is not bool or type(message['attack']) is not bool:
        raise ValueError('buttons must be booleans')
    packet={key: message[key] for key in ('sequence', 'axis', 'jump', 'attack')}
    if 'purify'in message:
        if type(message['purify'])is not bool:raise ValueError('purify must be a boolean')
        packet['purify']=message['purify']
    if 'menu'in message:
        if type(message['menu'])is not bool:raise ValueError('menu must be a boolean')
        packet['menu']=message['menu']
    if 'commands'in message:
        commands=message['commands']
        if not isinstance(commands,list)or len(commands)>4:raise ValueError('character command batch exceeds bound')
        for c in commands:
            if not isinstance(c,dict)or set(c)!={'id','type','attribute','points'}or c['type']!='upgrade':raise ValueError('unsupported character command')
            if not isinstance(c['id'],str)or not re.fullmatch(r'[A-Za-z0-9_-]{1,96}',c['id']):raise ValueError('invalid character command id')
            if c['attribute']not in ('vitality','spirit','technique','endurance','blood','root')or type(c['points'])is not int or not 1<=c['points']<=99:
                raise ValueError('invalid character upgrade')
        packet['commands']=[dict(c)for c in commands]
    return packet


@dataclass
class Peer:
    socket: object
    created: float
    incoming: bytearray = field(default_factory=bytearray)
    outgoing: bytearray = field(default_factory=bytearray)
    authenticated: bool = False
    sequence: int = -1
    rate_window: float = 0
    rate_count: int = 0


class InputServer:
    """Single-owner link, explicitly polled; no game calls or worker threads.

    Authentication is per TCP connection. A reconnect can reset its wire sequence,
    while bridge_sequence stays monotonic for the lifetime of the native mailbox.
    State is coalesced by the caller; slow clients are disconnected at MAX_BUFFER.
    """
    def __init__(self, host, port, exe_hash, dat_hash, join_code=None, clock=time.monotonic):
        self.join_code = join_code or secrets.token_urlsafe(24)
        if not 8 <= len(self.join_code) <= 256: raise ValueError('join code must be 8..256 characters')
        self.build = {'exe': exe_hash, 'dat': dat_hash}
        self.clock, self.peers, self.owner = clock, [], None
        self.session_id = secrets.token_hex(16)
        self.bridge_sequence = 0
        self.connected = self.inputs = self.duplicates = self.rejected = self.states = 0
        self.state_revision=0;self.latest_state=None
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.bind((host, port)); self.listener.listen(4); self.listener.setblocking(False)
        self.address = self.listener.getsockname()
        self.closed = False

    def _bridge(self, packet):
        packet = {**packet, 'sequence': self.bridge_sequence}
        self.bridge_sequence += 1
        return packet

    def _drop(self, peer, packets):
        if peer is self.owner:
            self.owner = None
            packets.append(self._bridge({'axis': 0, 'jump': False, 'attack': False}))
        if peer in self.peers: self.peers.remove(peer)
        peer.socket.close()

    def _message(self, peer, message, now, packets):
        if not peer.authenticated:
            if set(message) != {'kind', 'protocol', 'build', 'join_code'} or message['kind'] != 'hello':
                raise ValueError('expected handshake')
            if message['protocol'] != PROTOCOL or message['build'] != self.build:
                raise ValueError('incompatible native build or protocol')
            code = message['join_code']
            if not isinstance(code, str) or not hmac.compare_digest(code, self.join_code):
                raise ValueError('wrong join code')
            if self.owner is not None: raise ValueError('P2 already has an input owner')
            peer.authenticated = True; self.owner = peer; self.connected += 1
            peer.outgoing.extend(encode({'kind': 'welcome', 'protocol': PROTOCOL,
                'session': self.session_id, 'player': 'p2', 'build': self.build}))
            if self.latest_state is not None:
                peer.outgoing.extend(self.latest_state);self.states+=1
            return
        packet = input_packet(message)
        if now - peer.rate_window >= 1:
            peer.rate_window, peer.rate_count = now, 0
        peer.rate_count += 1
        if peer.rate_count > 240: raise ValueError('input rate exceeds bound')
        if packet['sequence'] <= peer.sequence:
            self.duplicates += 1; return
        peer.sequence = packet['sequence']; self.inputs += 1
        packets.append(self._bridge(packet))

    def poll(self):
        if self.closed: return []
        now, packets = self.clock(), []
        for _ in range(8):
            try: stream, _ = self.listener.accept()
            except BlockingIOError: break
            stream.setblocking(False); stream.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            if len(self.peers) >= 8: stream.close(); self.rejected += 1; continue
            self.peers.append(Peer(stream, now, rate_window=now))
        for peer in list(self.peers):
            try:
                if not peer.authenticated and now - peer.created > 5:
                    raise ValueError('handshake timeout')
                try:
                    data = peer.socket.recv(16384)
                    if not data: self._drop(peer, packets); continue
                    peer.incoming.extend(data)
                except BlockingIOError: pass
                if len(peer.incoming) > MAX_BUFFER: raise ValueError('receive buffer exceeds bound')
                for _ in range(64):
                    end = peer.incoming.find(b'\n')
                    if end < 0: break
                    line = bytes(peer.incoming[:end]); del peer.incoming[:end + 1]
                    self._message(peer, decode(line), now, packets)
                if len(peer.incoming) > MAX_MESSAGE and b'\n' not in peer.incoming:
                    raise ValueError('unterminated message exceeds bound')
                if peer.outgoing:
                    try: sent = peer.socket.send(peer.outgoing); del peer.outgoing[:sent]
                    except BlockingIOError: pass
            except (OSError, ValueError, TypeError, RecursionError)as error:
                if not peer.authenticated:
                    reason={'wrong join code':'wrong_code','incompatible native build or protocol':'incompatible_build',
                            'P2 already has an input owner':'owner_busy'}.get(str(error),'invalid_handshake')
                    # Best effort, nonblocking and bounded; no input owner or
                    # game-thread call can wait on a rejected connection.
                    try:peer.socket.send(encode({'kind':'reject','reason':reason}))
                    except OSError:pass
                self.rejected += 1; self._drop(peer, packets)
        return packets

    def publish(self, state):
        lines = state_lines(self.session_id, self.state_revision, state)
        payload = b''.join(lines)
        self.state_revision+=1;self.latest_state=payload
        if self.owner is None:return
        # Reject a stalled consumer before a potentially long game session can
        # grow an unbounded queue. Drop is processed by the next poll.
        if len(self.owner.outgoing) + len(payload) > MAX_STATE_BUFFER:
            try:self.owner.socket.shutdown(socket.SHUT_RDWR)
            except OSError:pass
            return
        self.owner.outgoing.extend(payload); self.states += 1

    def summary(self):
        return {'address': list(self.address), 'connections': self.connected, 'inputs': self.inputs,
            'duplicates': self.duplicates, 'rejected': self.rejected, 'states': self.states,
            'owner_connected': self.owner is not None}

    def finish(self, reason):
        """Send the bounded experiment's end before closing its TCP session."""
        if self.owner is None:return
        peer=self.owner
        peer.outgoing.extend(encode({'kind':'end','session':self.session_id,'reason':str(reason)[:256]}))
        try:
            peer.socket.settimeout(0.25)
            peer.socket.sendall(peer.outgoing);peer.outgoing.clear()
            peer.socket.shutdown(socket.SHUT_WR)
        except OSError:pass

    def close(self):
        if self.closed: return
        for peer in list(self.peers): self._drop(peer, [])
        self.listener.close(); self.closed = True


class InputClient:
    """Test/input sender. Native client-world rendering is a separate adapter."""
    def __init__(self, host, port, exe_hash, dat_hash, join_code):
        self.build = {'exe': exe_hash, 'dat': dat_hash}
        self.socket = socket.create_connection((host, port), timeout=3)
        self.socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.socket.sendall(encode({'kind': 'hello', 'protocol': PROTOCOL,
            'build': self.build, 'join_code': join_code}))
        self.socket.setblocking(False)
        self.incoming = bytearray(); self.outgoing = bytearray()
        self.welcome = None; self.last_revision = -1; self.received = 0; self.closed = False;self.remote_end=None;self.rejection=None
        self.reassembler = StateReassembler()

    def send_input(self, sequence, axis=0, jump=False, attack=False, menu=False, commands=None,purify=False):
        if type(menu)is not bool or type(purify)is not bool:raise ValueError('menu and purify must be booleans')
        message = {'kind': 'input', 'sequence': sequence, 'axis': axis, 'jump': jump, 'attack': attack}
        if menu:message['menu']=menu
        if purify:message['purify']=purify
        if commands is not None:message['commands']=commands
        input_packet(message)
        if self.welcome is None: raise ValueError('wait for handshake before sending input')
        if len(self.outgoing) > MAX_BUFFER: raise ValueError('client send buffer exceeds bound')
        self.outgoing.extend(encode(message))

    def poll(self):
        if self.closed: return []
        if self.outgoing:
            try: sent = self.socket.send(self.outgoing); del self.outgoing[:sent]
            except BlockingIOError: pass
        try:
            data = self.socket.recv(MAX_STATE_MESSAGE)
            if not data: self.close(); return []
            self.incoming.extend(data)
        except BlockingIOError: pass
        if len(self.incoming) > MAX_STATE_BUFFER: raise ValueError('client receive buffer exceeds bound')
        states = []
        for _ in range(64):
            end = self.incoming.find(b'\n')
            if end < 0: break
            message = decode(bytes(self.incoming[:end]), MAX_STATE_MESSAGE if self.welcome else MAX_MESSAGE)
            del self.incoming[:end + 1]
            if self.welcome is None:
                if message.get('kind')=='reject':
                    if set(message)!={'kind','reason'} or message['reason']not in ('wrong_code','incompatible_build','owner_busy','invalid_handshake'):
                        raise ValueError('invalid host rejection')
                    self.rejection=message['reason'];self.close();break
                if message.get('kind') != 'welcome' or message.get('protocol') != PROTOCOL:
                    raise ValueError('invalid host handshake')
                if message.get('build') != self.build or message.get('player') != 'p2':
                    raise ValueError('host selected an incompatible build or player')
                self.welcome = message
            elif message.get('kind') in ('state', 'state_chunk'):
                if message.get('session') != self.welcome['session']: raise ValueError('wrong state session')
                if message['kind'] == 'state_chunk':
                    assembled = self.reassembler.push(message, self.last_revision)
                    if assembled is None: continue
                    message = assembled
                else:
                    revision = message.get('revision')
                    pending = self.reassembler.revision
                    if pending is not None and type(revision) is int and revision <= pending:
                        if revision == pending: raise ValueError('state revision changed encoding')
                        continue
                    self.reassembler.reset()
                revision = message.get('revision')
                if type(revision) is not int or revision <= self.last_revision: continue
                self.last_revision = revision; self.received += 1; states.append(message)
            elif message.get('kind')=='end':
                if message.get('session')!=self.welcome['session'] or not isinstance(message.get('reason'),str):
                    raise ValueError('invalid host termination')
                self.remote_end=message['reason'];self.close();break
            else: raise ValueError('unexpected host message')
        if len(self.incoming) > (MAX_STATE_MESSAGE if self.welcome else MAX_MESSAGE) and b'\n' not in self.incoming:
            raise ValueError('unterminated host message exceeds bound')
        return states

    def close(self):
        if not self.closed: self.socket.close(); self.closed = True
