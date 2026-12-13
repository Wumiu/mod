"""PID/Frida-local agent with idempotent coordinator command receipts.

Transport is deliberately injected: the same bounded command contract works for
in-process integration and a future authenticated remote worker. No game process
is launched or attached until an explicit attach command reaches LocalFridaOperations.
"""
from collections import OrderedDict
from copy import deepcopy
import hashlib
import json

from .maps import identifier

SCHEMA = 'bloodroot.local_agent.v1'
KINDS = {'attach', 'compile', 'load', 'rpc', 'unload', 'detach', 'status'}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False)


def command(session_id, agent_id, command_id, kind, payload=None):
    identifier(session_id, 'agent session_id')
    identifier(agent_id, 'agent_id')
    identifier(command_id, 'agent command_id')
    if kind not in KINDS or payload is not None and not isinstance(payload, dict):
        raise ValueError('invalid local agent command')
    return {'schema': SCHEMA, 'session_id': session_id, 'agent_id': agent_id,
            'command_id': command_id, 'kind': kind, 'payload': deepcopy(payload or {})}


class LocalFridaOperations:
    """Own exactly one PID session/script; all methods are local-side effects."""
    def __init__(self, pid, source, device=None, on_message=None, on_detached=None):
        if type(pid) is not int or not 1 <= pid <= 0xFFFFFFFF or (source is not None and (not isinstance(source, str) or not source)):
            raise ValueError('invalid Frida PID/source')
        self.pid, self.source = pid, source
        self.device, self.on_message, self.on_detached = device, on_message, on_detached
        self.session = None
        self.script = None
        self.detaching = False

    def _detached(self, *details):
        # An intentional travel detach releases one native lifetime; it must not
        # be confused with a process loss that terminates the remote worker.
        if not self.detaching and self.session is not None and self.on_detached is not None:
            self.on_detached(*details)

    def _session(self):
        if self.session is None:
            raise RuntimeError('agent is not attached')
        return self.session

    def _script(self):
        if self.script is None:
            raise RuntimeError('agent script is not loaded')
        return self.script

    def attach(self, payload):
        if self.session is not None:
            raise RuntimeError('agent is already attached')
        if self.source is None:
            raise RuntimeError('agent runtime is not prepared')
        if self.device is None:
            import frida
            self.device = frida.get_local_device()
        self.session = self.device.attach(self.pid)
        self.session.on('detached', self._detached)
        return {'pid': self.pid}

    def _source(self, payload):
        if not isinstance(payload, dict) or set(payload) - {'source'}:
            raise ValueError('invalid agent source payload')
        if 'source' in payload:
            source = payload['source']
            if not isinstance(source, str) or not source or len(source.encode('utf-8')) > 8 * 1024 * 1024:
                raise ValueError('invalid Frida source')
            self.source = source
        if self.source is None:
            raise RuntimeError('agent runtime is not prepared')
        return self.source

    def compile(self, payload):
        self._session().compile_script(self._source(payload))
        return {'compiled': True}

    def load(self, payload):
        if self.script is not None:
            raise RuntimeError('agent script already exists')
        self.script = self._session().create_script(self._source(payload))
        if self.on_message is not None:
            self.script.on('message', self.on_message)
        self.script.load()
        return {'loaded': True}

    def rpc(self, payload):
        if set(payload) != {'method', 'args'} or not isinstance(payload['method'], str) \
                or not payload['method'] or not isinstance(payload['args'], list) or len(payload['args']) > 16:
            raise ValueError('invalid agent RPC request')
        result = getattr(self._script().exports_sync, payload['method'])(*payload['args'])
        # RPC results cross process/agent boundaries and must remain portable.
        return json.loads(canonical(result))

    def unload(self, payload):
        if self.script is None:
            return {'loaded': False}
        self.script.unload()
        self.script = None
        return {'loaded': False}

    def detach(self, payload):
        self.unload({})
        if self.session is None:
            return {'attached': False}
        session = self.session
        self.detaching = True
        try:
            session.detach()
        finally:
            self.detaching = False
            self.session = None
        return {'attached': False}

    def status(self, payload):
        return {'pid': self.pid, 'attached': self.session is not None, 'loaded': self.script is not None}


class LocalAgent:
    def __init__(self, session_id, agent_id, operations):
        self.session_id = identifier(session_id, 'agent session_id')
        self.agent_id = identifier(agent_id, 'agent_id')
        self.operations = operations
        self.journal = OrderedDict()
        self.sequence = 0

    def execute(self, request):
        try:
            expected = command(self.session_id, self.agent_id, request.get('command_id'), request.get('kind'), request.get('payload'))
            if request != expected:
                raise ValueError('local agent command fields differ')
        except (AttributeError, TypeError, ValueError) as error:
            return {'schema': SCHEMA, 'session_id': self.session_id, 'agent_id': self.agent_id,
                    'command_id': request.get('command_id') if isinstance(request, dict) else None,
                    'outcome': 'rejected', 'error': str(error)}
        identity = request['command_id']
        digest = hashlib.sha256(canonical(request).encode('utf-8')).hexdigest()
        if identity in self.journal:
            old = self.journal[identity]
            if old['digest'] != digest:
                return self._receipt(identity, 'rejected', error='local agent command identity was reused')
            return deepcopy(old['receipt'])
        while len(self.journal) >= 4096:
            self.journal.popitem(last=False)
        try:
            method = getattr(self.operations, request['kind'], None)
            if method is None or request['kind'] not in KINDS:
                raise ValueError('local agent operation is unavailable')
            result = method(deepcopy(request['payload']))
            receipt = self._receipt(identity, 'applied', result=result)
        except Exception as error:
            receipt = self._receipt(identity, 'rejected', error=str(error))
        self.journal[identity] = {'digest': digest, 'receipt': deepcopy(receipt)}
        self.sequence += 1
        return receipt

    def _receipt(self, command_id, outcome, result=None, error=None):
        row = {'schema': SCHEMA, 'session_id': self.session_id, 'agent_id': self.agent_id,
               'command_id': command_id, 'outcome': outcome}
        if outcome == 'applied':
            row['result'] = deepcopy(result)
        else:
            row['error'] = str(error)
        return row


class AgentCoordinator:
    """Route commands without owning another map's native simulation."""
    def __init__(self):
        self.agents = {}

    def register(self, agent):
        if not isinstance(agent, LocalAgent) or agent.agent_id in self.agents:
            raise ValueError('duplicate/invalid local agent')
        self.agents[agent.agent_id] = agent

    def execute(self, agent_id, command_id, kind, payload=None, session_id=None):
        agent = self.agents.get(agent_id)
        if agent is None:
            raise ValueError('unknown local agent')
        request = command(session_id or agent.session_id, agent_id, command_id, kind, payload)
        receipt = agent.execute(request)
        expected = {'schema', 'session_id', 'agent_id', 'command_id', 'outcome'}
        if not isinstance(receipt, dict) or set(receipt) < expected or any(
                receipt[name] != request[name] for name in ('schema', 'session_id', 'agent_id', 'command_id')):
            raise ValueError('local agent receipt identity differs')
        if receipt['outcome'] not in ('applied', 'rejected'):
            raise ValueError('invalid local agent receipt outcome')
        return receipt
