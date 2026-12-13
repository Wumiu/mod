import threading
import time
import unittest

from coop.bounded_call import CleanupCallTimeout, bounded_call


class BoundedCallTests(unittest.TestCase):
    def test_result_and_exception_are_preserved(self):
        self.assertEqual(bounded_call(lambda a: a + 1, 1, 2), 3)
        with self.assertRaisesRegex(ValueError, 'bad'):
            bounded_call(lambda: (_ for _ in ()).throw(ValueError('bad')), 1)

    def test_hung_call_times_out_without_blocking_process_exit(self):
        gate = threading.Event()
        started = time.monotonic()
        with self.assertRaises(CleanupCallTimeout):
            bounded_call(gate.wait, 0.02)
        self.assertLess(time.monotonic() - started, 0.5)
        gate.set()


if __name__ == '__main__':
    unittest.main()
