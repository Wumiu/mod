"""Transactional co-operative map transition.

The native transition is not atomic: the level number, landing point, handoff
flags and the frame jump are separate side effects of one event group. This
module turns that into one host transaction: validate the target against the
pinned resource graph, raise a barrier, collect one confirmation per player,
and only then expose the committed target.

It never reads or writes the game. A native adapter supplies the confirmed
resource/landing/epoch and applies the frame jump on the game thread.
"""

from dataclasses import dataclass, field
import json
import math
from pathlib import Path

from .maps import identifier

SCHEMA = 'bloodroot.transition.v1'
MAX_PLAYERS = 2


class TransitionRejected(ValueError):
    """The target is malformed, dangling or outside the playable graph."""


class TransitionBlocked(ValueError):
    """A command arrived while the co-op barrier was active."""


@dataclass(frozen=True)
class TransitionPlan:
    command_id: str
    from_resource: int
    target_resource: int
    target_map: str
    landing_x: int
    landing_y: int
    epoch: int
    players: tuple
    deadline: float

    def as_dict(self):
        return {'kind': 'transition_plan', 'command_id': self.command_id,
                'from_resource': self.from_resource, 'target_resource': self.target_resource,
                'target_map': self.target_map, 'landing': [self.landing_x, self.landing_y],
                'epoch': self.epoch, 'players': list(self.players), 'deadline': self.deadline}


@dataclass
class _Active:
    plan: TransitionPlan
    confirmations: dict = field(default_factory=dict)
    aborted: str = None


class TransitionGraph:
    """The pinned resource graph and warp dispatch table."""

    def __init__(self, report):
        if report.get('schema') != 'bloodroot.m7.resource_transitions.v1':
            raise ValueError('unexpected resource transition report')
        if report.get('game_instrumented') is not False:
            raise ValueError('transition report must be a read-only extraction')
        self.dat_sha256 = report.get('dat_sha256')
        if not isinstance(self.dat_sha256, str) or len(self.dat_sha256) != 64:
            raise ValueError('transition report has no pinned DAT hash')
        self.resources = {}
        for row in report.get('resources') or []:
            index = row['index']
            if type(index) is not int or not 0 <= index <= 20 or index in self.resources:
                raise ValueError('invalid resource identity')
            width, height = row.get('width'), row.get('height')
            if type(width) is not int or type(height) is not int or width < 1 or height < 1:
                raise ValueError('invalid resource bounds')
            self.resources[index] = {'index': index, 'name': row.get('name', ''),
                'width': width, 'height': height,
                'has_event_program': bool(row.get('has_event_program')),
                'gameplay': bool(row.get('gameplay')),
                'events_sha256': row.get('events_sha256')}
        if len(self.resources) != 21:
            raise ValueError('resource transition report must contain twenty-one resources')
        self.warp = {}
        for resource, rows in (report.get('warp_dispatch_table') or {}).items():
            source = int(resource)
            if source not in self.resources or not isinstance(rows, list):
                raise ValueError('invalid warp source resource')
            self.warp[source] = {}
            for row in rows:
                index = row['warp_room_index']
                if type(index) is not int:
                    raise ValueError('invalid warp room index')
                self.warp[source].setdefault(index, []).append({'resource': row['resource'],
                    'landing_x': row['landing_x'], 'landing_y': row['landing_y'],
                    'group': row['group']})
        self.dangling = set()
        for row in report.get('out_of_range_targets') or []:
            if row.get('reading') != 'one_based':
                continue
            target = row.get('resource')
            if type(target) is int:
                self.dangling.add(target)

    @classmethod
    def from_path(cls, path):
        return cls(json.loads(Path(path).read_text(encoding='utf-8-sig')))

    def resource_id(self, index):
        if index not in self.resources:
            raise TransitionRejected('target resource does not exist')
        row = self.resources[index]
        digest = row.get('events_sha256') or 'no-events'
        return 'sha256:%s/resource:%d/events:%s' % (self.dat_sha256, index, digest[:16])

    def validate(self, target_resource, landing_x, landing_y, gameplay_only=True):
        if type(target_resource) is not int or target_resource not in self.resources:
            raise TransitionRejected('target resource does not exist')
        if target_resource in self.dangling:
            raise TransitionRejected('target resource is a dangling original action')
        row = self.resources[target_resource]
        if not row['has_event_program']:
            raise TransitionRejected('target resource has no event program')
        if gameplay_only and not row['gameplay']:
            raise TransitionRejected('target resource is not a gameplay frame')
        if type(landing_x) is not int or type(landing_y) is not int:
            raise TransitionRejected('landing point must be integer native coordinates')
        if not 0 <= landing_x < row['width'] or not 0 <= landing_y < row['height']:
            raise TransitionRejected('landing point is outside the target resource')
        return row

    def warp_rows(self, source_resource, room_index):
        if source_resource not in self.warp:
            raise TransitionRejected('source resource has no warp dispatch table')
        rows = self.warp[source_resource].get(room_index, [])
        valid = []
        for row in rows:
            try:
                self.validate(row['resource'], row['landing_x'], row['landing_y'])
            except TransitionRejected:
                continue
            valid.append(row)
        return valid

    def warp_target(self, source_resource, room_index, landing_x=None, landing_y=None, gameplay_only=True):
        """Resolve one dispatch row, refusing an ambiguous duplicate index."""
        rows = self.warp_rows(source_resource, room_index)
        if landing_x is not None or landing_y is not None:
            rows = [row for row in rows
                    if row['landing_x'] == landing_x and row['landing_y'] == landing_y]
        if not rows:
            raise TransitionRejected('warp room has no dispatch row in this resource')
        if len(rows) != 1:
            raise TransitionRejected('warp room index is ambiguous without a landing point')
        row = rows[0]
        target = row['resource']
        self.validate(target, row['landing_x'], row['landing_y'], gameplay_only)
        return target, row['landing_x'], row['landing_y'], row['group']


class TransitionCoordinator:
    """One host transaction at a time, with a barrier and per-player confirmations."""

    def __init__(self, graph, clock):
        self.graph = graph
        self.clock = clock
        self._active = None
        self._last = None
        self._commands = set()
        self._pause_blocks = 0

    def blocked(self):
        return self._active is not None or self._pause_blocks > 0

    def guard(self, command_id):
        if self._active is not None:
            raise TransitionBlocked('co-op transition barrier is active')
        if self._pause_blocks:
            raise TransitionBlocked('animation pause barrier is active')

    def pause(self):
        self._pause_blocks += 1

    def resume(self):
        if not self._pause_blocks: raise TransitionBlocked('no pause barrier is active')
        self._pause_blocks -= 1

    def begin(self, command_id, from_resource, target_resource, landing_x, landing_y,
              epoch, players=('p1', 'p2'), deadline_seconds=30.0):
        identifier(command_id, 'command_id')
        if command_id in self._commands:
            raise TransitionRejected('transition command was already used')
        if self._active is not None:
            raise TransitionBlocked('co-op transition barrier is active')
        if type(from_resource) is not int or from_resource not in self.graph.resources:
            raise TransitionRejected('source resource does not exist')
        if type(epoch) is not int or epoch < 0:
            raise TransitionRejected('invalid target population epoch')
        if not isinstance(players, (list, tuple)) or not 1 <= len(players) <= MAX_PLAYERS:
            raise TransitionRejected('transition needs one or two players')
        if len(set(players)) != len(players) or any(player not in ('p1', 'p2') for player in players):
            raise TransitionRejected('invalid transition player set')
        if type(deadline_seconds) not in (int, float) or not math.isfinite(deadline_seconds) or not 1 <= deadline_seconds <= 300:
            raise TransitionRejected('invalid transition deadline')
        row = self.graph.validate(target_resource, landing_x, landing_y)
        target_map = self.graph.resource_id(target_resource)
        plan = TransitionPlan(command_id, from_resource, target_resource, target_map,
                              landing_x, landing_y, epoch, tuple(players),
                              self.clock() + deadline_seconds)
        self._active = _Active(plan, {})
        self._commands.add(command_id)
        return plan.as_dict()

    def confirm(self, player, target_map, landing_x, landing_y, epoch):
        if self._active is None:
            raise TransitionBlocked('no co-op transition is active')
        entry = self._active
        if entry.aborted is not None:
            raise TransitionBlocked('transition was aborted')
        plan = entry.plan
        if player not in plan.players:
            raise TransitionRejected('player is not part of this transition')
        if player in entry.confirmations:
            return self.status()
        if target_map != plan.target_map or epoch != plan.epoch:
            raise TransitionRejected('player loaded a different target map or epoch')
        if (landing_x, landing_y) != (plan.landing_x, plan.landing_y):
            raise TransitionRejected('player landed outside the committed point')
        entry.confirmations[player] = {'target_map': target_map, 'landing': [landing_x, landing_y],
                                       'epoch': epoch}
        return self.status()

    def status(self):
        if self._active is None:
            return {'blocked': self.blocked(), 'active': None, 'committed': False}
        entry = self._active
        plan = entry.plan
        confirmed = sorted(entry.confirmations)
        committed = len(confirmed) == len(plan.players)
        return {'blocked': True, 'active': plan.as_dict(), 'confirmed': confirmed,
                'committed': committed, 'aborted': entry.aborted,
                'result': self._result() if committed else None}

    def _result(self):
        plan = self._active.plan
        return {'kind': 'transition_committed', 'command_id': plan.command_id,
                'from_resource': plan.from_resource, 'target_resource': plan.target_resource,
                'target_map': plan.target_map, 'landing': [plan.landing_x, plan.landing_y],
                'epoch': plan.epoch, 'players': list(plan.players)}

    def abort(self, reason):
        if self._active is None:
            return False
        if not isinstance(reason, str) or not reason or len(reason) > 256:
            raise ValueError('invalid abort reason')
        self._last = {'kind': 'transition_aborted', 'command_id': self._active.plan.command_id,
                      'reason': reason}
        self._active = None
        return True

    def expire(self):
        if self._active is None:
            return False
        if self.clock() < self._active.plan.deadline:
            return False
        return self.abort('transition timeout')

    def finish(self):
        """Release a committed barrier and return the committed result."""
        if self._active is None:
            raise TransitionBlocked('no co-op transition is active')
        if len(self._active.confirmations) != len(self._active.plan.players):
            raise TransitionBlocked('not every player confirmed the transition')
        result = self._result()
        self._last = result
        self._active = None
        return result

    def last(self):
        return self._last
