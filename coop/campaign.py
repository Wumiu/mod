"""Decide whether a completely cleaned native lifetime can be continued.

No process control or game access lives here. Missing completion evidence is
fatal, rather than starting another injection over possibly owned objects.
"""
def completion(report):
    events = report.get('events', [])
    if any(m.get('type') == 'error' or m.get('payload', {}).get('kind') in ('probe_error', 'cleanup_error') for m in events):
        raise ValueError('native adapter reported an error; do not attach another lifetime')
    rows = [m['payload'] for m in events if m.get('payload', {}).get('kind') == 'complete']
    if not rows or rows[-1].get('owned_remaining') != 0:
        raise ValueError('native ownership cleanup was not acknowledged')
    final = rows[-1]
    if 'restored_group_flags' in final and final['restored_group_flags'] is not True:
        raise ValueError('receiver event program was not restored')
    if final.get('vitals') is not None and not final['vitals'].get('restored'):
        raise ValueError('native Lives slot was not restored')
    if final.get('progress') is not None and 'restored' in final['progress'] and not final['progress']['restored']:
        raise ValueError('native progress data was not restored')
    return final


def next_action(role, report, stopped=False):
    if role not in ('host', 'client'): raise ValueError('unknown campaign role')
    final = completion(report)
    if stopped or final.get('reason') == 'cancelled': return 'stop'
    if report.get('error'):
        if report.get('handshake_rejected'):raise ValueError('host rejected the join request; correct its reason before retrying')
        if role == 'client' and report.get('connection_retryable',True) and not report.get('native_started',False) and not any(m.get('payload', {}).get('kind') == 'replica_started' for m in report['events']):
            # Connection refused between host resources is harmless after the
            # receiver has demonstrably restored its own frame and ownership.
            return 'reconnect'
        raise ValueError('native lifetime failed; inspect its retained report')
    if role == 'client': return 'reconnect'
    if (final.get('native_exit') or {}).get('code') not in (None, 0): return 'wait_for_map'
    raise ValueError('host ended without a verified native resource exit')
