"""Bounded cleanup calls which never leave a non-daemon waiter behind."""
import queue
import threading


class CleanupCallTimeout(TimeoutError):
    pass


def bounded_call(function, timeout, *args, **kwargs):
    """Run one cleanup RPC and return, or report that safety is still unknown.

    A timed-out native call is never followed by force-unload. The daemon worker
    is deliberately abandoned to the already-failing process; no new injection
    or second native operation is started on that role.
    """
    if not callable(function) or type(timeout) not in (int, float) or not 0 < timeout <= 60:
        raise ValueError('invalid bounded cleanup call')
    result = queue.Queue(maxsize=1)

    def invoke():
        try:
            result.put((True, function(*args, **kwargs)))
        except BaseException as error:
            result.put((False, error))

    worker = threading.Thread(target=invoke, name='bloodroot-cleanup-rpc', daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        raise CleanupCallTimeout('native cleanup RPC exceeded %.3f seconds' % timeout)
    try:
        ok, value = result.get_nowait()
    except queue.Empty as error:
        raise CleanupCallTimeout('native cleanup RPC returned no result') from error
    if not ok:
        raise value
    return value
