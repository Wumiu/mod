"""Unified, bounded coordinator event stream and timeline summary."""
from datetime import datetime, timezone
from contextlib import contextmanager
import json
import os
import time

KEY_KINDS = {'presence_sent', 'presence_received', 'native_lifetime_reloaded',
             'native_lifetime_ready', 'native_lifetime_retry', 'combat_open_sent',
             'combat_close_sent', 'combat_ready', 'trial_peer_present', 'peer_proxy_applied',
             'travel_detected', 'old_context_released', 'new_context_validated',
             'cleanup_complete', 'error', 'snapshot_applied', 'snapshot_ack'}
STAGES = ('travel_detected', 'presence_false_sent', 'presence_false_received',
          'native_cleanup_complete', 'old_context_released', 'new_context_validated',
          'runtime_bind', 'peer_state_received', 'peer_proxy_applied',
          'world_snapshot_sent', 'trial_snapshot_applied', 'combat_ready')


class TrialEventLog:
    @contextmanager
    def timed_stage(self, stage, role, local_epoch):
        """Coordinator wall duration; never label it native frame execution time."""
        start = self._mono()
        self.emit('coordinator', 'latency_stage_started', role=role,
                  local_epoch=local_epoch, payload={'stage': stage})
        outcome, failure = 'ok', None
        try:
            yield
        except BaseException as error:
            outcome, failure = 'failed', str(error)
            raise
        finally:
            self.emit('coordinator', 'latency_stage_finished', role=role,
                      local_epoch=local_epoch,
                      payload={'stage': stage, 'outcome': outcome, 'error': failure,
                               'duration_ms': round((self._mono() - start) * 1000, 3)})

    def __init__(self, path, session_id, wall=None, monotonic=None, append=False):
        if not session_id:
            raise ValueError('session_id required')
        self.path = str(path)
        self.session_id = session_id
        self._wall = wall or (lambda: datetime.now(timezone.utc).isoformat())
        self._mono = monotonic or time.monotonic
        self.evidence_incomplete = False
        self.last_write_error = None
        self._index = 0
        self._events = []
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        if append and os.path.exists(self.path):
            try:
                with open(self.path, encoding='utf-8') as stream:
                    for line in stream:
                        if not line.strip():
                            continue
                        row = json.loads(line)
                        self._index = max(self._index, int(row.get('event_index', 0)))
            except (OSError, ValueError, TypeError) as error:
                self.evidence_incomplete = True
                self.last_write_error = str(error)
        else:
            open(self.path, 'w', encoding='utf-8').close()

    def ingest(self, source_path):
        """Copy another completed JSONL stream without losing its timestamps.

        The launcher calls this only after its child exits, so two processes never
        append to the main stream concurrently. Malformed source lines are kept
        as explicit evidence failures instead of disappearing during cleanup.
        """
        copied = 0
        try:
            with open(source_path, encoding='utf-8') as stream:
                for line in stream:
                    if not line.strip():
                        continue
                    try:
                        row = json.loads(line)
                        self.emit(row.get('source', 'launcher'), row.get('kind', 'launcher_event'),
                            role=row.get('role'), resource=row.get('resource'),
                            local_epoch=row.get('local_epoch'), peer_epoch=row.get('peer_epoch'),
                            combat_generation=row.get('combat_generation'),
                            world_revision=row.get('world_revision'),
                            payload=row.get('payload') or {}, key=True,
                            wall_time=row.get('wall_time'), monotonic_time=row.get('monotonic_time'))
                        copied += 1
                    except (ValueError, TypeError) as error:
                        self.emit('launcher', 'launcher_evidence_invalid',
                            payload={'error': str(error), 'line': line[:2000]}, key=True)
                        self.evidence_incomplete = True
        except OSError as error:
            self.evidence_incomplete = True
            self.last_write_error = str(error)
        return copied

    def emit(self, source, kind, role=None, resource=None, local_epoch=None,
             peer_epoch=None, combat_generation=None, world_revision=None,
             payload=None, key=None, wall_time=None, monotonic_time=None):
        self._index += 1
        row = {'event_index': self._index, 'wall_time': wall_time or self._wall(),
               'monotonic_time': self._mono() if monotonic_time is None else monotonic_time, 'session_id': self.session_id,
               'source': source, 'role': role, 'kind': str(kind),
               'resource': resource, 'local_epoch': local_epoch,
               'peer_epoch': peer_epoch, 'combat_generation': combat_generation,
               'world_revision': world_revision, 'payload': payload or {}}
        key = bool(key) if key is not None else kind in KEY_KINDS
        try:
            with open(self.path, 'a', encoding='utf-8') as stream:
                stream.write(json.dumps(row, separators=(',', ':'), allow_nan=False) + '\n')
                stream.flush()
                if key:
                    os.fsync(stream.fileno())
        except (OSError, ValueError, TypeError) as error:
            self.evidence_incomplete = True
            self.last_write_error = str(error)
            return None
        self._events.append(row)
        return row

    def close(self):
        return {'events': len(self._events), 'evidence_incomplete': self.evidence_incomplete,
                'last_write_error': self.last_write_error}

    @classmethod
    def summarize_file(cls, path, session_id='unknown'):
        log = cls.__new__(cls)
        log.path = str(path); log.session_id = session_id; log.evidence_incomplete = False
        log.last_write_error = None; log._events = []
        try:
            with open(path, encoding='utf-8') as stream:
                for line in stream:
                    if line.strip(): log._events.append(json.loads(line))
        except (OSError, ValueError) as error:
            log.evidence_incomplete = True; log.last_write_error = str(error)
        return log.summary()

    def summary(self):
        try:
            latency_stages = [dict(role=row.get('role'), local_epoch=row.get('local_epoch'),
                                   **row['payload']) for row in self._events
                              if row.get('kind') == 'latency_stage_finished']
            groups = {}
            for row in self._events:
                payload = row.get('payload') or {}
                group = payload.get('rendezvous_id') or payload.get('travel_id')
                if group is None:
                    group = row.get('combat_generation')
                if group is None:
                    group = 'session'
                groups.setdefault(str(group), []).append(row)
            result = {'session_id': self.session_id, 'events': len(self._events),
                      'evidence_incomplete': self.evidence_incomplete,
                      'last_error': self.last_write_error, 'groups': {}}
            for name, rows in groups.items():
                stages = {}
                for row in rows:
                    kind = row.get('kind')
                    if kind in STAGES and kind not in stages:
                        stages[kind] = row['monotonic_time']
                durations = {}
                ordered = [stage for stage in STAGES if stage in stages]
                for left, right in zip(ordered, ordered[1:]):
                    durations[left + '_to_' + right] = round(stages[right] - stages[left], 6)
                last = rows[-1]
                payload = last.get('payload') or {}
                result['groups'][name] = {
                    'stages': stages, 'durations': durations,
                    'last_kind': last.get('kind'), 'last_error': payload.get('error'),
                    'unresolved_hits': payload.get('reconciliation_unresolved', 0),
                    'attack_high_water': max((row.get('payload', {}).get('attack_queue', 0)
                                             for row in rows), default=0),
                    'cleanup_ok': bool(payload.get('cleanup_ok', False)),
                    'tcp_single_connection': payload.get('tcp_connections') == 1}
            result['latency_stages'] = latency_stages
            return result
        except Exception as error:  # summary must never break cleanup
            return {'session_id': self.session_id, 'summary_error': str(error),
                    'evidence_incomplete': True}
