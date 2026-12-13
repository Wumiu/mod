"""Bounded asynchronous lifetime preparation with stale-result invalidation."""
from concurrent.futures import BrokenExecutor, ThreadPoolExecutor
import time


class PreparationDispatcher:
    """At most one outstanding preparation per role/map owner.

    Completion is polled by the coordinator thread. Worker code never touches
    the network, native scripts or the event log. Superseded running work may
    still finish at the OS level, but its ticket can no longer be installed.
    """

    def __init__(self, executor, fallback_factory=None):
        self.executor = executor
        self._fallback_factory = fallback_factory
        self._serial = 0
        self._jobs = {}
        self._retired = {}
        self._deferred = {}
        self.closed = False
        self.stats = {'submitted': 0, 'cancelled': 0, 'completed': 0, 'polls': 0,
                      'max_result_wait_ms': 0.0, 'pool_recoveries': 0}

    def _recover_executor(self):
        old = self.executor
        factory = self._fallback_factory or (lambda: ThreadPoolExecutor(max_workers=1))
        self.executor = factory()
        self.stats['pool_recoveries'] += 1
        self._retired.clear()
        try:
            old.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass

    def _submit_with_recovery(self, function, args):
        try:
            return self.executor.submit(function, *args)
        except BrokenExecutor:
            self._recover_executor()
            return self.executor.submit(function, *args)

    def submit(self, owner, function, *args):
        if self.closed:
            raise RuntimeError('preparation dispatcher is closed')
        if owner in self._jobs:
            self.cancel(owner)
        self._serial += 1
        ticket = {'owner': owner, 'preparation_id': self._serial}
        retired = self._retired.get(owner)
        if retired is not None and not retired.done():
            future = None
            self._deferred[owner] = (function, args)
        else:
            self._retired.pop(owner, None)
            future = self._submit_with_recovery(function, args)
        self._jobs[owner] = (ticket, future)
        self.stats['submitted'] += 1
        return ticket

    def cancel(self, owner):
        job = self._jobs.pop(owner, None)
        if job is None:
            return False
        self._deferred.pop(owner, None)
        future = job[1]
        if future is not None and not future.cancel() and not future.done():
            # A running process-pool call cannot be cancelled. Keep its slot
            # occupied until it finishes; only the newest replacement is kept.
            self._retired[owner] = future
        self.stats['cancelled'] += 1
        return True

    def current(self, ticket):
        if not isinstance(ticket, dict):
            return False
        job = self._jobs.get(ticket.get('owner'))
        return job is not None and job[0] == ticket

    def poll(self):
        self.stats['polls'] += 1
        completed = []
        for owner, (ticket, future) in list(self._jobs.items()):
            if future is None:
                retired = self._retired.get(owner)
                if retired is not None and not retired.done():
                    continue
                self._retired.pop(owner, None)
                function, args = self._deferred.pop(owner)
                try:
                    future = self._submit_with_recovery(function, args)
                except Exception as error:
                    self._jobs.pop(owner, None)
                    self.stats['completed'] += 1
                    completed.append((ticket, None, error))
                    continue
                self._jobs[owner] = (ticket, future)
            if not future.done():
                continue
            self._jobs.pop(owner, None)
            started = time.monotonic()
            try:
                result, error = future.result(), None
            except BrokenExecutor as caught:
                self._recover_executor()
                result, error = None, caught
            except Exception as caught:
                result, error = None, caught
            elapsed = (time.monotonic() - started) * 1000
            self.stats['max_result_wait_ms'] = max(self.stats['max_result_wait_ms'], elapsed)
            self.stats['completed'] += 1
            completed.append((ticket, result, error))
        return completed

    def close(self):
        if self.closed:
            return
        self.closed = True
        for owner in list(self._jobs):
            self.cancel(owner)
        self._deferred.clear()
        self._retired.clear()
        self.executor.shutdown(wait=False, cancel_futures=True)
