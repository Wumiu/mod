"""Atomic co-operative travel: transition barrier plus staged map presence.

The transition coordinator validates the target and collects both player
confirmations. Only after every player confirms do we mutate a fork of the map
coordinator, move both presences to the destination and adopt the fork. An
abort or a failed enter leaves the live map state untouched.
"""

from copy import deepcopy

from .transition import TransitionBlocked, TransitionCoordinator, TransitionRejected


class TravelSession:
    def __init__(self, graph, maps, clock):
        self.graph = graph
        self.maps = maps
        self.transition = TransitionCoordinator(graph, clock)
        self.plan = None
        self.staged = None
        self.finished = False
        self.aborted = None

    def begin(self, command_id, from_map, from_resource, target_resource, landing_x, landing_y,
              epoch, players=('p1', 'p2'), deadline_seconds=30.0):
        if self.plan is not None: raise TransitionBlocked('travel session already started')
        try:
            view = self.maps.view(from_map)
        except ValueError:
            raise TransitionRejected('source map is not loaded')
        if set(players) - set(view.occupants):
            raise TransitionRejected('player is not present in the source map')
        plan = self.transition.begin(command_id, from_resource, target_resource, landing_x, landing_y,
                                     epoch, players, deadline_seconds)
        self.plan = plan
        self.staged = self.maps.fork()
        return plan

    def confirm(self, player, target_map, landing_x, landing_y, epoch):
        status = self.transition.confirm(player, target_map, landing_x, landing_y, epoch)
        return status

    def finish(self):
        if self.plan is None: raise TransitionBlocked('no travel session is active')
        status = self.transition.status()
        if not status.get('committed'): raise TransitionBlocked('not every player confirmed the transition')
        plans = []
        for player in self.plan['players']:
            plans.extend(self.staged.enter(player, self.plan['target_map']).reset_plans)
        result = self.transition.finish()
        self.maps.adopt(self.staged)
        self.finished = True
        return {**result, 'reset_plans': plans, 'from_map': self.plan.get('from_map')}

    def abort(self, reason):
        if self.plan is None: return False
        self.aborted = reason
        self.staged = None
        return self.transition.abort(reason)

    def status(self):
        status = self.transition.status()
        return {**status, 'finished': self.finished, 'aborted': self.aborted,
                'staged': self.staged is not None,
                'from_map': self.plan.get('from_map') if self.plan else None}
