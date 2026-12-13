"""Single gate for the retired replica-P2 entry points.

The current route keeps both original players; the old route hand-wrote a
second character and had no complete menu/statue/absorption chain. Running
both would inject two adapters and can damage the same objects. This module
recognises the retired scripts/modules and refuses to start the new launcher
while one is active. It never kills a process.
"""

from pathlib import Path

LEGACY_SCRIPTS = {
    'Start-LocalP2.ps1', 'Start-LocalP2Combat.ps1', 'Start-NativeCoopTest.ps1',
}
LEGACY_MODULES = {
    'tools/campaign_session.py', 'tools/native_character.py', 'tools/native_character_menu.js',
    'tools/native_replica_probe.js', 'tools/native_replica_client.py',
    'tools/local_player_probe.py', 'tools/run_native_coop_test.py',
}
CURRENT_ENTRIES = {'tools/run_original_role_trial.py', 'tools/run_trial_sessions.py'}
GATE_CODE = 'retired_replica_entry'


class LegacyEntry(ValueError):
    def __init__(self, message, evidence=()):
        super().__init__(message)
        self.code = GATE_CODE
        self.evidence = list(evidence)


def _norm(path):
    return str(path).replace('\\', '/').lower()


def inspect_argv(argv):
    found = []
    for token in argv or ():
        value = _norm(token)
        for legacy in LEGACY_MODULES:
            if value.endswith(legacy) or ('/' + legacy) in value:
                found.append(token)
        for legacy in LEGACY_SCRIPTS:
            if value.endswith(legacy.lower()):
                found.append(token)
    return found


def inspect_processes(rows):
    found = []
    for pid, command in rows or ():
        value = _norm(command)
        for legacy in LEGACY_MODULES:
            if legacy in value:
                found.append({'pid': pid, 'entry': legacy, 'command': command})
        for legacy in LEGACY_SCRIPTS:
            if legacy.lower() in value:
                found.append({'pid': pid, 'entry': legacy, 'command': command})
    return found


def inspect_root(root):
    root = Path(root)
    files = [root / name for name in sorted(LEGACY_SCRIPTS)]
    legacy_files = [str(path) for path in files if path.exists()]
    stale = []
    for folder in (root / '_dev' / 'coop-session',):
        if folder.is_dir():
            for path in sorted(folder.glob('*.stop')):
                stale.append(str(path))
    return {'legacy_files': legacy_files, 'stale_stop_files': stale,
            'current_entries': sorted(CURRENT_ENTRIES)}


def assert_entry(script, argv=(), processes=(), root=None):
    """Raise LegacyEntry with concrete evidence instead of starting both routes."""
    name = _norm(script).split('/')[-1]
    if name in {value.lower() for value in LEGACY_SCRIPTS}:
        raise LegacyEntry('旧复制体入口已停用：' + str(script), [script])
    argv_hits = inspect_argv(argv)
    if argv_hits:
        raise LegacyEntry('参数指向已停用的复制体入口', argv_hits)
    process_hits = inspect_processes(processes)
    if process_hits:
        raise LegacyEntry('检测到旧复制体进程仍在运行；请先停止并恢复它', process_hits)
    if root is not None:
        state = inspect_root(root)
        # Presence of the old files is not itself fatal: they stay for history.
        # A live process or a passed legacy argument is what the gate rejects.
        return {'allowed': True, 'script': script, 'legacy_files': state['legacy_files'],
                'stale_stop_files': state['stale_stop_files']}
    return {'allowed': True, 'script': script}


def explain():
    return ('请从新的双原版入口启动：tools/run_original_role_trial.py 或 tools/run_trial_sessions.py。'
            'Start-LocalP2*、Start-NativeCoopTest、campaign_session.py 与 native_character.py '
            '属于已停用的复制体 P2 路线，不能与新入口同时运行。')


def block_retired(script):
    """Hard gate for the old executable entries; tests import modules directly."""
    import os
    if os.environ.get('BLOODROOT_ALLOW_RETIRED') == '1':
        return
    print('Retired replica-P2 entry: ' + str(script))
    print('Use tools/run_original_role_trial.py or tools/run_trial_sessions.py instead.')
    print('The old route cannot share a game process with the current original-role trial.')
    raise SystemExit(2)
