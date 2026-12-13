from concurrent.futures import ThreadPoolExecutor
import threading
import time
import unittest

from coop.preparation import PreparationDispatcher


class PreparationDispatcherTests(unittest.TestCase):
    def setUp(self):
        self.dispatcher = PreparationDispatcher(ThreadPoolExecutor(max_workers=2))

    def tearDown(self):
        self.dispatcher.close()

    def wait(self, count=1):
        deadline = time.monotonic() + 2
        rows = []
        while len(rows) < count and time.monotonic() < deadline:
            rows.extend(self.dispatcher.poll())
            time.sleep(.005)
        self.assertEqual(len(rows), count)
        return rows

    def test_slow_work_does_not_block_poll_and_failure_is_returned(self):
        gate = threading.Event()
        self.dispatcher.submit('host', lambda: gate.wait(.2) or 'slow')
        self.dispatcher.submit('client', lambda: (_ for _ in ()).throw(ValueError('bad map')))
        initial = self.dispatcher.poll()
        self.assertFalse(any(row[0]['owner'] == 'host' for row in initial))
        rows = initial + self.wait(2 - len(initial))
        self.assertEqual({row[0]['owner'] for row in rows}, {'host', 'client'})
        self.assertEqual([str(row[2]) for row in rows if row[0]['owner'] == 'client'], ['bad map'])
        self.assertEqual(self.dispatcher.stats['submitted'], 2)
        self.assertEqual(self.dispatcher.stats['completed'], 2)
        self.assertGreaterEqual(self.dispatcher.stats['polls'], 1)
        self.assertLess(self.dispatcher.stats['max_result_wait_ms'], 100)
        gate.set()

    def test_superseded_ticket_cannot_install(self):
        first = self.dispatcher.submit('host', lambda: 'old')
        second = self.dispatcher.submit('host', lambda: 'new')
        self.assertFalse(self.dispatcher.current(first))
        self.assertTrue(self.dispatcher.current(second))
        ticket, result, error = self.wait()[0]
        self.assertEqual((ticket, result, error), (second, 'new', None))

    def test_running_replacements_coalesce_without_starving_other_role(self):
        started, release = threading.Event(), threading.Event()
        calls = []
        def slow():
            calls.append('old')
            started.set()
            release.wait(2)
            return 'obsolete'
        self.dispatcher.submit('host', slow)
        self.assertTrue(started.wait(1))
        try:
            for number in range(50):
                latest = self.dispatcher.submit('host', lambda n=number: calls.append(n) or n)
                self.assertEqual(self.dispatcher.poll(), [])
            self.dispatcher.submit('client', lambda: 'peer-responsive')
            rows = self.wait()
            self.assertEqual(rows[0][1], 'peer-responsive')
            self.assertEqual(calls, ['old'])
            self.assertTrue(self.dispatcher.current(latest))
            release.set()
            rows = self.wait()
            self.assertEqual(rows[0], (latest, 49, None))
            self.assertEqual(calls, ['old', 49])
        finally:
            release.set()

    def test_cancel_deferred_replacement_never_executes_it(self):
        started, release = threading.Event(), threading.Event()
        calls = []
        def slow():
            started.set()
            release.wait(2)
        self.dispatcher.submit('host', slow)
        self.assertTrue(started.wait(1))
        try:
            ticket = self.dispatcher.submit('host', lambda: calls.append('cancelled'))
            self.dispatcher.cancel('host')
            release.set()
            self.assertFalse(self.dispatcher.current(ticket))
            self.assertEqual(self.dispatcher.poll(), [])
            self.assertEqual(calls, [])
            last = self.dispatcher.submit('host', lambda: 'fresh')
            self.assertEqual(self.wait()[0], (last, 'fresh', None))
        finally:
            release.set()


if __name__ == '__main__':
    unittest.main()
