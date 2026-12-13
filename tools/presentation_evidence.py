"""Bound world-presentation evidence without altering live network payloads."""
from collections import deque


class PresentationEvidence:
    def __init__(self, full_interval=60, recent_limit=20):
        if type(full_interval) is not int or full_interval < 1 or type(recent_limit) is not int or not 1 <= recent_limit <= 100:
            raise ValueError('invalid evidence retention bounds')
        self.interval = full_interval; self.recent = deque(maxlen=recent_limit); self.count = 0

    def state(self, state):
        data = state.get('data', state)
        if not isinstance(data, dict) or not isinstance(data.get('world'), dict): return state
        self.count += 1; self.recent.append(state)
        if (self.count - 1) % self.interval == 0: return state
        world = data['world']
        summary = {key: value for key, value in world.items() if key not in ('entities', 'transients')}
        summary.update(evidence_compacted=True, entity_count=len(world.get('entities', [])),
            entity_ids=[[e['id'], e['oi']] for e in world.get('entities', [])], transient_count=len(world.get('transients', [])))
        compact = {**data, 'world': summary}
        return {**state, 'data': compact} if 'data' in state else compact

    def message(self, message):
        payload = message.get('payload')
        if not isinstance(payload, dict) or payload.get('kind') != 'sample' or 'world' not in payload: return message
        return {**message, 'payload': self.state(payload)}

    def snapshot(self):
        return {'layout': 'periodic_full_with_recent_ring.v1', 'full_interval': self.interval,
                'states': self.count, 'recent_full_states': list(self.recent)}
