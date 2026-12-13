"""Authenticated LAN transport for the PID/Frida-local client agent.

The host coordinator never attaches to a remote PID. It sends bounded local-agent
commands; the worker alone owns its native session. Native messages travel back
as data events, not pointers or Frida objects. The presentation TCP channel is
unchanged and remains independent from this control channel.
"""
import base64
from copy import deepcopy
import hashlib
import hmac
import json
import re
import secrets
import socket
import threading
import time

from .link import encode, decode
from . import tunnel_tls
from .local_agent import LocalAgent, command as agent_command


PROTOCOL = 'bloodroot.remote-agent.v2'
MAX_MESSAGE = 8 * 1024 * 1024
MAX_BUFFER = 12 * 1024 * 1024
LOCAL_KINDS = {'attach', 'compile', 'load', 'rpc', 'unload', 'detach', 'status'}
SESSION_ID = re.compile(r'[A-Za-z0-9_-]{1,128}')
HEARTBEAT_INTERVAL = 8.0
HEARTBEAT_TIMEOUT = 26.0
SEND_TIMEOUT = 20.0


def _configure_keepalive(stream):
    """Enable OS TCP keepalive (and Windows 10s/3s probe intervals) so NAT/FRP
    tunnels do not silently drop idle links and dead peers are detected promptly."""
    try:
        stream.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    except OSError:
        pass
    raw = getattr(stream, '_socket', getattr(stream, 'sock', stream))
    ioctl = getattr(raw, 'ioctl', None)
    if ioctl is not None and hasattr(socket, 'SIO_KEEPALIVE_VALS'):
        try:
            ioctl(socket.SIO_KEEPALIVE_VALS, (1, 10000, 3000))
        except OSError:
            pass


def _sendall_bounded(stream, payload, closed_event, timeout=SEND_TIMEOUT):
    """Send all bytes over a short-poll-timeout socket without aborting on a
    single 250ms WAN/FRP jitter spike. Respects closed_event and a total send
    deadline so a wedged link still fails cleanly and triggers resume."""
    if isinstance(stream, tunnel_tls.RoomStream) or not hasattr(stream, 'send'):
        stream.sendall(payload)
        return
    view = memoryview(payload)
    sent = 0
    total = len(view)
    deadline = time.monotonic() + timeout
    while sent < total:
        if closed_event is not None and closed_event.is_set():
            raise RuntimeError('remote agent connection closed during send')
        try:
            n = stream.send(view[sent:])
            if n <= 0:
                raise ConnectionResetError('remote socket send returned 0')
            sent += n
        except socket.timeout:
            if time.monotonic() >= deadline:
                raise TimeoutError('remote socket send timed out')
            continue


def _data_out(data):
    if data is None:
        return None
    if isinstance(data, bytes):
        return {'base64': base64.b64encode(data).decode('ascii')}
    raise ValueError('native event data must be bytes or null')


def _data_in(data):
    if data is None:
        return None
    if not isinstance(data, dict) or set(data) != {'base64'} or not isinstance(data['base64'], str):
        raise ValueError('invalid native event data')
    try:
        value = base64.b64decode(data['base64'], validate=True)
    except (ValueError, TypeError) as error:
        raise ValueError('invalid native event data encoding') from error
    if len(value) > MAX_MESSAGE:
        raise ValueError('native event data exceeds bound')
    return value


def _hello_read(stream):
    incoming = bytearray()
    deadline = time.monotonic() + 8
    while len(incoming) <= 65536:
        if isinstance(stream, tunnel_tls.RoomStream):
            if time.monotonic() >= deadline:
                raise socket.timeout('FRP handshake timed out')
            # SSLSocket does not implement MSG_PEEK. Only consume the hello,
            # leaving a coalesced first command in the TLS read buffer.
            byte = stream.recv(1)
            if not byte:
                raise ValueError('remote peer closed during handshake')
            if byte == b'\n':
                return decode(bytes(incoming), 65536)
            incoming.extend(byte)
            continue
        # The first command can arrive in the same TCP packet as the welcome.
        block = stream.recv(16384, socket.MSG_PEEK)
        if not block:
            raise ValueError('remote peer closed during handshake')
        end = block.find(b'\n')
        incoming.extend(stream.recv(len(block) if end < 0 else end + 1))
        if incoming.endswith(b'\n'):
            return decode(bytes(incoming[:-1]), 65536)
    raise ValueError('remote handshake exceeds bound')


def _validate_build(build, expected):
    if not isinstance(build, dict) or build != expected:
        raise ValueError('incompatible native build')


class RemoteAgentHost:
    """Coordinator-side connection to one authenticated remote LocalAgent."""

    def __init__(self, listen, port, join_code, session_id, build,
                 on_message=None, on_detached=None, *, tls_context=None):
        if not isinstance(join_code, str) or not 8 <= len(join_code) <= 256:
            raise ValueError('remote join code must be 8..256 characters')
        if not isinstance(session_id, str) or not SESSION_ID.fullmatch(session_id):
            raise ValueError('invalid remote session identity')
        if not isinstance(port, int) or not 1 <= port <= 65535:
            raise ValueError('invalid remote agent port')
        self.session_id, self.agent_id, self.build = session_id, 'client', dict(build)
        self.join_code = join_code
        self.on_message, self.on_detached = on_message, on_detached
        self.tls_context = tls_context
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE') and tls_context is not None:
            self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind((listen, port))
        self.listener.listen(1)
        self.address = self.listener.getsockname()
        self.listener_open = True
        self.socket = None
        self.reader = None
        self.incoming = bytearray()
        self.pending = {}
        self.sequence = 0
        self.request_lock = threading.Lock()
        self.write_lock = threading.Lock()
        self.state_lock = threading.Lock()
        self.closed = threading.Event()
        self.reader_error = None
        self.received_events = 0
        self.pushed_states = 0
        self.coalesced_states = 0
        self.rejected_handshakes = 0
        self._push_cv = threading.Condition()
        self._pending_state = None
        self._pusher_stop = False
        self._pusher = threading.Thread(target=self._push_loop, name='remote-agent-pusher', daemon=True)
        self._pusher.start()

    def accept(self, timeout=300, cancel_check=None, resume=False, tolerate_invalid=False):
        """Accept one authenticated control connection.

        Re-entrant: after a transport loss (``closed`` set) the same host can
        accept again. ``resume=False`` expects a fresh ``hello`` and sends the
        original five-field welcome (byte-identical to the first-connect path);
        ``resume=True`` expects a ``resume`` hello that additionally proves the
        prior ``session_id`` and answers with a ``resumed`` welcome. The listener
        stays open across connections so a transient drop can be resumed without
        rebinding; ``close()`` releases it. The auth boundary is unchanged: exact
        build, fixed agent id, constant-time join code, and (on resume) session
        continuity — all checked before any native attach.
        """
        if not self.listener_open:
            raise RuntimeError('remote agent listener is closed')
        if self.socket is not None and not self.closed.is_set():
            raise RuntimeError('remote agent already connected')
        if self.socket is not None:
            # The prior reader closes its socket before this connection reuses the fields.
            if self.reader is not None:
                self.reader.join(timeout=2)
                if self.reader.is_alive():
                    raise RuntimeError('previous remote reader is still closing')
            # Reset per-connection state for a resume; identity and the monotonic
            # command sequence survive so receipts can never collide across links.
            self.closed.clear()
            self.reader_error = None
            self.incoming = bytearray()
            with self.state_lock:
                self.pending = {}
            with self._push_cv:
                self._pending_state = None
            self.socket = None
            self.reader = None
        deadline = time.monotonic() + timeout
        self.listener.settimeout(.25)
        while True:
            if cancel_check is not None and cancel_check():
                raise RuntimeError('remote agent wait cancelled')
            try:
                stream, _ = self.listener.accept()
            except socket.timeout:
                if time.monotonic() >= deadline:
                    raise TimeoutError('remote agent accept timed out')
                continue
            try:
                stream.settimeout(max(.1, min(8, deadline - time.monotonic())))
                if self.tls_context is not None:
                    stream = tunnel_tls.RoomStream(self.tls_context.wrap_socket(stream, server_side=True))
                hello = _hello_read(stream)
                if not isinstance(hello, dict):
                    raise ValueError('invalid remote agent handshake')
                is_resume = hello.get('kind') == 'resume'
                fields = {'kind', 'protocol', 'agent_id', 'build', 'join_code'}
                if is_resume:
                    fields.add('session_id')
                if set(hello) != fields or hello['kind'] not in ('hello', 'resume'):
                    raise ValueError('invalid remote agent handshake')
                if is_resume != bool(resume):
                    raise ValueError('remote agent resume mode differs')
                if hello['protocol'] != PROTOCOL:
                    raise ValueError('incompatible remote agent protocol')
                if hello['agent_id'] != self.agent_id:
                    raise ValueError('remote agent role differs')
                _validate_build(hello['build'], self.build)
                code = hello['join_code']
                if not isinstance(code, str) or not hmac.compare_digest(code.encode('utf-8'), self.join_code.encode('utf-8')):
                    raise ValueError('wrong join code')
                if is_resume and hello['session_id'] != self.session_id:
                    raise ValueError('remote agent resume session differs')
                welcome = {'kind': 'welcome', 'protocol': PROTOCOL, 'session_id': self.session_id,
                           'agent_id': self.agent_id, 'build': self.build}
                if is_resume:
                    welcome['resumed'] = True
                stream.sendall(encode(welcome))
                stream.settimeout(.25)
                stream.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                _configure_keepalive(stream)
                self.socket = stream
                self.reader = threading.Thread(target=self._read_loop, name='remote-agent-host', daemon=True)
                self.reader.start()
                return {'agent_id': self.agent_id, 'protocol': PROTOCOL, 'build': deepcopy(self.build), 'resumed': is_resume}
            except Exception as error:
                self.rejected_handshakes += 1
                try:
                    reason = 'wrong_code' if str(error) == 'wrong join code' else 'incompatible_build' \
                        if 'incompatible' in str(error) else 'invalid_handshake'
                    stream.sendall(encode({'kind': 'reject', 'reason': reason}))
                except OSError:
                    pass
                stream.close()
                if tolerate_invalid and time.monotonic() < deadline:
                    continue
                raise

    def _send(self, message, timeout=SEND_TIMEOUT):
        payload = encode(message)
        if len(payload) > MAX_MESSAGE:
            raise ValueError('remote agent message exceeds bound')
        with self.write_lock:
            if self.socket is None or self.closed.is_set():
                raise RuntimeError('remote agent is not connected')
            _sendall_bounded(self.socket, payload, self.closed, timeout=timeout)

    def push_state(self, state):
        """Queue a non-blocking one-way state snapshot push (coalesces older unsent states)."""
        if not isinstance(state, dict):
            raise ValueError('remote state push payload must be a dict')
        if self.socket is None or self.closed.is_set():
            return False
        snapshot = deepcopy(state)
        with self._push_cv:
            if self._pending_state is not None:
                self.coalesced_states += 1
            self._pending_state = snapshot
            self._push_cv.notify()
        return True

    def _push_loop(self):
        while True:
            with self._push_cv:
                while self._pending_state is None and not self._pusher_stop:
                    self._push_cv.wait(timeout=0.5)
                if self._pusher_stop:
                    return
                state = self._pending_state
                self._pending_state = None
            if state is None or self.socket is None or self.closed.is_set():
                continue
            envelope = {'schema': PROTOCOL, 'kind': 'state_push',
                        'session_id': self.session_id, 'agent_id': self.agent_id,
                        'state': state}
            try:
                self._send(envelope)
                self.pushed_states += 1
            except (OSError, RuntimeError, ValueError) as caught:
                if not self.closed.is_set():
                    self.reader_error = self.reader_error or str(caught)
                    self.closed.set()

    def request(self, kind, payload=None, timeout=120):
        if self.socket is None:
            raise RuntimeError('remote agent has not been accepted')
        with self.request_lock:
            self.sequence += 1
            command_id = 'remote:%d:%s' % (self.sequence, secrets.token_hex(4))
            request = {'schema': PROTOCOL, 'kind': kind, 'session_id': self.session_id,
                       'agent_id': self.agent_id, 'command_id': command_id,
                       'payload': deepcopy(payload or {})}
            if kind not in LOCAL_KINDS | {'prepare', 'shutdown'}:
                raise ValueError('unsupported remote agent command')
            pending = {'event': threading.Event(), 'receipt': None}
            with self.state_lock:
                self.pending[command_id] = pending
            try:
                self._send(request)
                deadline = time.monotonic() + timeout
                while not pending['event'].wait(.1):
                    if self.closed.is_set():
                        raise RuntimeError(self.reader_error or 'remote agent connection lost')
                    if time.monotonic() >= deadline:
                        raise TimeoutError('remote agent command timed out: ' + kind)
                receipt = pending['receipt']
                if not isinstance(receipt, dict):
                    raise RuntimeError('remote agent returned no receipt')
                if receipt.get('outcome') == 'rejected':
                    raise RuntimeError(str(receipt.get('error', 'remote agent command rejected')))
                if receipt.get('outcome') != 'applied':
                    raise RuntimeError('invalid remote agent outcome')
                return deepcopy(receipt.get('result'))
            finally:
                with self.state_lock:
                    self.pending.pop(command_id, None)

    def prepare(self, options, epoch, previous=None):
        return self.request('prepare', {'options': deepcopy(options), 'epoch': epoch,
                                        'previous': deepcopy(previous)}, timeout=180)

    def _read_loop(self):
        error = None
        last_rx = time.monotonic()
        last_ping = last_rx
        try:
            while not self.closed.is_set():
                try:
                    block = self.socket.recv(65536)
                    if not block:
                        raise RuntimeError('remote agent closed the connection')
                    last_rx = time.monotonic()
                    self.incoming.extend(block)
                except socket.timeout:
                    now = time.monotonic()
                    # Detect half-open WAN/FRP sockets via lightweight ping/pong.
                    # Skip timeout while a long prepare() is running on the worker.
                    with self.state_lock:
                        has_pending = bool(self.pending)
                    if not has_pending and now - last_rx >= HEARTBEAT_TIMEOUT:
                        raise TimeoutError('remote agent heartbeat timed out')
                    if now - last_rx >= HEARTBEAT_INTERVAL and now - last_ping >= HEARTBEAT_INTERVAL:
                        last_ping = now
                        try:
                            self._send({'schema': PROTOCOL, 'kind': 'ping',
                                        'session_id': self.session_id, 'agent_id': self.agent_id}, timeout=5.0)
                        except (OSError, RuntimeError, TimeoutError):
                            raise RuntimeError('remote agent heartbeat send failed')
                    continue
                if len(self.incoming) > MAX_BUFFER:
                    raise ValueError('remote agent receive buffer exceeds bound')
                while True:
                    end = self.incoming.find(b'\n')
                    if end < 0:
                        break
                    line = bytes(self.incoming[:end])
                    del self.incoming[:end + 1]
                    message = decode(line, MAX_MESSAGE)
                    self._dispatch(message)
                if len(self.incoming) > MAX_MESSAGE:
                    raise ValueError('unterminated remote agent message exceeds bound')
        except (OSError, ValueError, TypeError, RuntimeError) as caught:
            error = str(caught)
        finally:
            if error and not self.closed.is_set():
                self.reader_error = error
            self.closed.set()
            with self.state_lock:
                pending = list(self.pending.values())
            for row in pending:
                row['event'].set()
            try:
                if self.socket is not None:
                    self.socket.close()
            except OSError:
                pass

    def _dispatch(self, message):
        if message.get('schema') != PROTOCOL or message.get('session_id') != self.session_id \
                or message.get('agent_id') != self.agent_id:
            raise ValueError('remote agent message identity differs')
        kind = message.get('kind')
        if kind == 'pong':
            if set(message) != {'schema', 'kind', 'session_id', 'agent_id'}:
                raise ValueError('invalid remote agent pong')
            return
        if kind == 'receipt':
            if set(message) != {'schema', 'kind', 'session_id', 'agent_id', 'command_id', 'receipt'}:
                raise ValueError('invalid remote agent receipt envelope')
            with self.state_lock:
                pending = self.pending.get(message['command_id'])
            if pending is None:
                # A timed-out command can still finish locally while the link is live.
                return
            pending['receipt'] = message['receipt']
            pending['event'].set()
            return
        if kind == 'native_event':
            if set(message) != {'schema', 'kind', 'session_id', 'agent_id', 'message', 'data'} \
                    or not isinstance(message['message'], dict):
                raise ValueError('invalid remote native event')
            self.received_events += 1
            if self.on_message is not None:
                self.on_message(message['message'], _data_in(message['data']))
            return
        if kind == 'native_detached':
            if set(message) != {'schema', 'kind', 'session_id', 'agent_id', 'details'} \
                    or not isinstance(message['details'], list):
                raise ValueError('invalid remote detach event')
            if self.on_detached is not None:
                self.on_detached(*message['details'])
            return
        raise ValueError('unexpected remote agent message')

    def summary(self):
        return {'protocol': PROTOCOL, 'address': list(self.address),
                'connected': self.socket is not None and not self.closed.is_set(),
                'commands': self.sequence, 'native_events': self.received_events,
                'pushed_states': self.pushed_states, 'coalesced_states': self.coalesced_states,
                'error': self.reader_error}

    def close(self):
        self.closed.set()
        self.listener_open = False
        with self._push_cv:
            self._pusher_stop = True
            self._pending_state = None
            self._push_cv.notify_all()
        try:
            self.listener.close()
        except OSError:
            pass
        if self.socket is not None:
            try:
                self.socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self.socket.close()
        if self.reader is not None and self.reader is not threading.current_thread():
            self.reader.join(timeout=2)
        if self._pusher is not None and self._pusher is not threading.current_thread():
            self._pusher.join(timeout=1)


class RemoteSession:
    def __init__(self, host):
        self.host = host

    def on(self, kind, callback):
        if kind != 'detached':
            raise ValueError('remote session supports detached notifications only')
        # One worker has one session; transport-level detach is already routed.

    def compile_script(self, source):
        return self.host.request('compile', {'source_sha256': hashlib.sha256(source.encode('utf-8')).hexdigest()})

    def create_script(self, source):
        return RemoteScript(self.host, source)

    def detach(self):
        return self.host.request('detach')


class RemoteExports:
    def __init__(self, host):
        self.host = host

    def __getattr__(self, method):
        if not method or method.startswith('_'):
            raise AttributeError(method)
        def call(*args):
            return self.host.request('rpc', {'method': method, 'args': list(args)}, timeout=30)
        return call


class RemoteScript:
    def __init__(self, host, source):
        self.host, self.source = host, source
        self.exports_sync = RemoteExports(host)

    def on(self, kind, callback):
        if kind != 'message':
            raise ValueError('remote script supports message notifications only')
        # Native messages are demultiplexed by RemoteAgentHost for this one script.

    def load(self):
        return self.host.request('load', {'source_sha256': hashlib.sha256(self.source.encode('utf-8')).hexdigest()})

    def unload(self):
        return self.host.request('unload')


def worker_connect(host, port, join_code, build, timeout=8, resume_session_id=None, *, tls_pin=None):
    if not isinstance(join_code, str) or not 8 <= len(join_code) <= 256:
        raise ValueError('remote join code must be 8..256 characters')
    if resume_session_id is not None and (not isinstance(resume_session_id, str)
                                          or not SESSION_ID.fullmatch(resume_session_id)):
        raise ValueError('invalid resume session id')
    stream = socket.create_connection((host, port), timeout=timeout)
    try:
        if tls_pin is not None:
            stream = tunnel_tls.connect(stream, tls_pin)
        hello = {'kind': 'hello', 'protocol': PROTOCOL, 'agent_id': 'client',
                 'build': dict(build), 'join_code': join_code}
        if resume_session_id is not None:
            hello['kind'] = 'resume'
            hello['session_id'] = resume_session_id
        stream.sendall(encode(hello))
        stream.settimeout(timeout)
        welcome = _hello_read(stream)
        if welcome.get('kind') == 'reject':
            raise ValueError('host rejected remote client: ' + str(welcome.get('reason')))
        fields = {'kind', 'protocol', 'session_id', 'agent_id', 'build'}
        if resume_session_id is not None:
            fields.add('resumed')
        if set(welcome) != fields or welcome['kind'] != 'welcome' or welcome['protocol'] != PROTOCOL \
                or welcome['agent_id'] != 'client':
            raise ValueError('invalid host welcome')
        if resume_session_id is not None and welcome.get('resumed') is not True:
            raise ValueError('host did not acknowledge the resume')
        _validate_build(welcome['build'], build)
        if not isinstance(welcome['session_id'], str) or not SESSION_ID.fullmatch(welcome['session_id']):
            raise ValueError('invalid host session identity')
        if resume_session_id is not None and welcome['session_id'] != resume_session_id:
            raise ValueError('host resume session differs')
        stream.settimeout(.25)
        stream.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        _configure_keepalive(stream)
        return stream, welcome['session_id']
    except Exception:
        stream.close()
        raise


class RemoteAgentWorker:
    """Remote-side request loop. All native effects remain in this process."""

    def __init__(self, stream, session_id, operations, prepare_callback):
        self.stream, self.session_id = stream, session_id
        self.agent = LocalAgent(session_id, 'client', operations)
        self.operations = operations
        self.prepare_callback = prepare_callback
        self.incoming = bytearray()
        self.write_lock = threading.Lock()
        self.closed = threading.Event()
        self.completed = threading.Event()
        self.shutdown_requested = threading.Event()
        self.native_detached = False
        self.native_events = 0
        self.commands = 0
        self.accepted_states = 0

    def rebind_stream(self, stream):
        """Attach a resumed TCP stream while keeping LocalAgent and Frida session intact."""
        with self.write_lock:
            self.stream = stream
            self.incoming = bytearray()
            self.closed.clear()

    def _send(self, message, timeout=SEND_TIMEOUT):
        payload = encode(message)
        if len(payload) > MAX_MESSAGE:
            raise ValueError('remote worker message exceeds bound')
        with self.write_lock:
            if not self.closed.is_set():
                _sendall_bounded(self.stream, payload, self.closed, timeout=timeout)

    def on_native(self, message, data=None):
        if isinstance(message, dict) and message.get('payload', {}).get('kind') == 'complete':
            self.completed.set()
        self.native_events += 1
        try:
            self._send({'schema': PROTOCOL, 'kind': 'native_event', 'session_id': self.session_id,
                        'agent_id': 'client', 'message': message, 'data': _data_out(data)})
        except (OSError, RuntimeError, ValueError):
            self.closed.set()

    def on_detached(self, *details):
        self.native_detached = True
        try:
            self._send({'schema': PROTOCOL, 'kind': 'native_detached', 'session_id': self.session_id,
                        'agent_id': 'client', 'details': [str(value) for value in details]})
        except (OSError, RuntimeError):
            pass
        self.closed.set()

    def _receipt(self, request, outcome, result=None, error=None):
        row = {'schema': PROTOCOL, 'session_id': self.session_id, 'agent_id': 'client',
               'command_id': request.get('command_id'), 'outcome': outcome}
        if outcome == 'applied':
            row['result'] = result
        else:
            row['error'] = str(error)
        return row

    def _execute(self, request):
        fields = {'schema', 'kind', 'session_id', 'agent_id', 'command_id', 'payload'}
        if not isinstance(request, dict) or set(request) != fields or request['schema'] != PROTOCOL \
                or request['session_id'] != self.session_id or request['agent_id'] != 'client' \
                or not isinstance(request['payload'], dict):
            raise ValueError('invalid remote agent request')
        kind = request['kind']
        if kind == 'prepare':
            if set(request['payload']) != {'options', 'epoch', 'previous'}:
                raise ValueError('invalid remote preparation request')
            result = self.prepare_callback(request['payload']['options'], request['payload']['epoch'],
                                           request['payload']['previous'])
            if isinstance(result, dict) and isinstance(result.get('source'), str) and result['source']:
                self.operations.source = result['source']
            return self._receipt(request, 'applied', result=result)
        if kind == 'shutdown':
            if request['payload']:
                raise ValueError('shutdown payload must be empty')
            self.shutdown_requested.set()
            return self._receipt(request, 'applied', result={'shutdown': True})
        if kind not in LOCAL_KINDS:
            raise ValueError('unsupported remote agent command')
        payload = request['payload']
        if kind in ('compile', 'load'):
            source = self.operations.source
            if (not source or set(payload) != {'source_sha256'}
                    or payload['source_sha256'] != hashlib.sha256(source.encode('utf-8')).hexdigest()):
                raise ValueError('remote script does not match the locally prepared runtime')
            payload = {}
        if kind == 'load' and request['command_id'] not in self.agent.journal and self.operations.script is None:
            # A new native lifetime needs its own cleanup acknowledgement; a
            # previous map's completion must never suppress cancellation.
            self.completed.clear()
        local = agent_command(self.session_id, 'client', request['command_id'], kind, payload)
        return self.agent.execute(local)

    def serve(self, stop_event=None):
        try:
            while not self.closed.is_set() and not self.shutdown_requested.is_set() \
                    and not (stop_event is not None and stop_event.is_set()):
                try:
                    block = self.stream.recv(65536)
                    if not block:
                        break
                    self.incoming.extend(block)
                except socket.timeout:
                    continue
                except OSError:
                    break
                if len(self.incoming) > MAX_BUFFER:
                    raise ValueError('remote worker receive buffer exceeds bound')
                pending_push_state = None
                def _flush_push():
                    nonlocal pending_push_state
                    if pending_push_state is None:
                        return
                    state = pending_push_state
                    pending_push_state = None
                    script = getattr(self.operations, 'script', None)
                    if script is not None:
                        try:
                            script.exports_sync.accept(state)
                            self.accepted_states += 1
                        except Exception:
                            pass
                while True:
                    end = self.incoming.find(b'\n')
                    if end < 0:
                        break
                    line = bytes(self.incoming[:end])
                    del self.incoming[:end + 1]
                    request = decode(line, MAX_MESSAGE)
                    if isinstance(request, dict) and request.get('kind') == 'ping':
                        if (set(request) != {'schema', 'kind', 'session_id', 'agent_id'}
                                or request.get('schema') != PROTOCOL
                                or request.get('session_id') != self.session_id
                                or request.get('agent_id') != 'client'):
                            raise ValueError('invalid remote heartbeat ping')
                        try:
                            self._send({'schema': PROTOCOL, 'kind': 'pong',
                                        'session_id': self.session_id, 'agent_id': 'client'}, timeout=5.0)
                        except (OSError, RuntimeError, TimeoutError):
                            break
                        continue
                    if isinstance(request, dict) and request.get('kind') == 'state_push':
                        if (set(request) != {'schema', 'kind', 'session_id', 'agent_id', 'state'}
                                or request.get('schema') != PROTOCOL
                                or request.get('session_id') != self.session_id
                                or request.get('agent_id') != 'client'
                                or not isinstance(request.get('state'), dict)):
                            raise ValueError('invalid remote state push')
                        # Coalesce consecutive buffered state_push frames so jitter bursts
                        # apply only the latest snapshot and never stall RPC/cancel commands.
                        pending_push_state = request['state']
                        continue
                    _flush_push()
                    self.commands += 1
                    try:
                        receipt = self._execute(request)
                    except Exception as error:
                        receipt = self._receipt(request if isinstance(request, dict) else {},
                                                'rejected', error=error)
                    try:
                        self._send({'schema': PROTOCOL, 'kind': 'receipt', 'session_id': self.session_id,
                                    'agent_id': 'client', 'command_id': receipt['command_id'], 'receipt': receipt},
                                   timeout=30.0)
                    except (OSError, RuntimeError, TimeoutError):
                        break
                _flush_push()
                if len(self.incoming) > MAX_MESSAGE:
                    raise ValueError('unterminated remote worker message exceeds bound')
        finally:
            self.closed.set()
            try:
                self.stream.close()
            except OSError:
                pass

    def safe_cleanup(self):
        """Best-effort native cleanup after transport loss; never force-kills the game."""
        if self.native_detached:
            try:
                self.operations.detach({})
            except Exception:
                pass
            return {'clean': True, 'process_exited': True, 'native_events': self.native_events, 'commands': self.commands}
        script = getattr(self.operations, 'script', None)
        try:
            if script is not None and not self.completed.is_set():
                script.exports_sync.cancel('remote control lost')
                if not self.completed.wait(15):
                    raise RuntimeError('remote native cleanup acknowledgement timeout')
            if script is not None:
                script.exports_sync.stop()
        finally:
            try:
                self.operations.detach({})
            except Exception:
                pass
        return {'clean': True, 'native_events': self.native_events, 'commands': self.commands}
