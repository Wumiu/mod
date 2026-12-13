"""Cleanup verification and fault-injection decisions for native sessions.

A session may be stopped, a map may be loading, or a process may disappear
before it can report. The launcher must not start another lifetime until the
previous one has proven that it restored its hooks, event flags, health and
owned objects. This module makes that decision explicit and testable without
touching a game process.
"""

SCHEMA = 'bloodroot.cleanup.v1'
PLAYERS = ('host', 'client')


class CleanupFault(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _completion(report, role):
    completions = report.get('completions') or {}
    value = completions.get(role)
    if not isinstance(value, dict):
        raise CleanupFault('missing_completion', 'role %s has no cleanup completion' % role)
    return value


def evaluate(report, roles=PLAYERS):
    """Return a cleanup verdict or raise a coded fault.

    The report is the existing run_original_role_trial result.json shape.
    Fault injection uses the same function, so a partial native load, a lost
    process and a leaked owned object all fail with a distinct code.
    """
    if not isinstance(report, dict):
        raise CleanupFault('invalid_report', 'cleanup report must be an object')
    if report.get('error') is not None:
        raise CleanupFault('native_error', 'native session reported an error: %s' % report.get('error'))
    return verify_restoration(report, roles)


def verify_restoration(report, roles=PLAYERS, require_fields=False):
    """Verify native cleanup separately from whether the session succeeded.

    A runtime exception does not imply leaked native state. The launcher may
    offer a retry only when both roles explicitly prove restoration. This does
    not turn a failed session into a passing gameplay/acceptance report.
    """
    if not isinstance(report, dict):
        raise CleanupFault('invalid_report', 'cleanup report must be an object')
    cleanup_state = report.get('cleanup_state')
    if cleanup_state is not None and (not isinstance(cleanup_state, dict) or cleanup_state.get('state') != 'clean'):
        raise CleanupFault('cleanup_blocked', 'native cleanup is not proven: %s' % cleanup_state)
    detached = report.get('detached') or {}
    if detached:
        raise CleanupFault('process_lost', 'native process detached before cleanup: %s' % sorted(detached))
    if not isinstance(roles, (list, tuple)) or not roles or any(role not in PLAYERS for role in roles):
        raise CleanupFault('invalid_roles', 'cleanup requires host/client roles')
    verdicts = {}
    for role in roles:
        value = _completion(report, role)
        if value.get('owned_remaining') != 0:
            raise CleanupFault('ownership_leak', 'role %s still owns %s objects' % (role, value.get('owned_remaining')))
        for field, code, label in (('restored_groups', 'groups_not_restored', 'event groups'),
                                   ('restored_health', 'health_not_restored', 'enemy health'),
                                   ('restored_group_flags', 'flags_not_restored', 'receiver flags'),
                                   ('restored_conditions', 'conditions_not_restored', 'enemy attack conditions'),
                                   ('restored_interest', 'interest_not_restored', 'world interest flags and viewport'),
                                   ('restored_phase', 'phase_not_restored', 'enemy phases')):
            required = require_fields and field in ('restored_groups', 'restored_health')
            if (required or field in value) and value.get(field) is not True:
                raise CleanupFault(code, 'role %s did not restore %s' % (role, label))
        if value.get('error') is not None:
            raise CleanupFault('role_error', 'role %s cleanup error: %s' % (role, value.get('error')))
        if 'health_outcomes' in value:
            outcomes = value['health_outcomes']
            if not isinstance(outcomes, list):
                raise CleanupFault('health_not_restored', 'invalid health disposition list')
            for outcome in outcomes:
                if not isinstance(outcome, dict):
                    raise CleanupFault('health_not_restored', 'invalid health disposition')
                disposition = outcome.get('disposition'); current = outcome.get('current')
                valid = (disposition == 'expired' and current is None or
                         disposition == 'restored' and current == outcome.get('initial') or
                         disposition == 'preserved_dead' and type(current) in (int, float) and current <= 0
                         and outcome.get('target') in value.get('preserved_dead', [])
                         and outcome.get('target') in value.get('death_observed', []))
                if not valid:
                    raise CleanupFault('health_not_restored', 'unproven health disposition: %s' % disposition)
        verdicts[role] = {'owned_remaining': 0,
                          'groups': value.get('restored_groups'),
                          'health': value.get('restored_health'),
                          'flags': value.get('restored_group_flags'),
                          'reason': value.get('reason')}
    return {'schema': SCHEMA, 'clean': True, 'roles': verdicts}


def needs_wait(report):
    """True while a cooperative cleanup is still pending, not a failure."""
    if not isinstance(report, dict):
        return False
    if report.get('error') is not None or report.get('detached'):
        return False
    completions = report.get('completions') or {}
    return len(completions) < 2


def next_action(report):
    """Map a report to the only safe launcher action."""
    try:
        evaluate(report)
    except CleanupFault as fault:
        if fault.code == 'missing_completion' and needs_wait(report):
            return {'action': 'wait', 'code': fault.code, 'message': str(fault)}
        return {'action': 'blocked', 'code': fault.code, 'message': str(fault)}
    return {'action': 'restart', 'code': None, 'message': 'cleanup proven; a new lifetime may start'}


def stop_requested(report):
    completions = report.get('completions') or {}
    reasons = {value.get('reason') for value in completions.values() if isinstance(value, dict)}
    return bool(reasons & {'cancelled', 'operator stop', 'duration or native travel'})
