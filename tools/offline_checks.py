"""Run project verification without launching or instrumenting the game."""
import argparse
import ast
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def source_manifest():
    """Bind one offline result to the exact runtime and test source candidate."""
    groups = {}
    for name, patterns in {
            'runtime': [('coop', '*.py'), ('tools', '*.py'), ('tools', '*.js'), ('tools', '*.c'), ('tools/data', '*.json')],
            'tests': [('tests', '*.py'), ('tests', '*.cjs')],
            'entry': [('.', '*.ps1'), ('.', '*.vbs'), ('.', '*.cmd')]}.items():
        rows = []
        for directory, pattern in patterns:
            for path in sorted((ROOT / directory).glob(pattern)):
                content = path.read_bytes()
                rows.append({'path': path.relative_to(ROOT).as_posix(), 'size': len(content),
                             'sha256': hashlib.sha256(content).hexdigest()})
        encoded = json.dumps(rows, sort_keys=True, separators=(',', ':')).encode('utf-8')
        groups[name] = {'files': len(rows), 'sha256': hashlib.sha256(encoded).hexdigest(), 'entries': rows}
    from coop.link import PROTOCOL
    return {'schema': 'bloodroot.offline_candidate.v1', 'protocol': PROTOCOL, 'groups': groups}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--node', required=True, type=Path)
    parser.add_argument('--verify-abi', action='store_true', help='use a hidden owned x86 system helper, never the game')
    args = parser.parse_args()
    folder = ROOT / '_dev/verification' / ('offline-' + datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f'))
    folder.mkdir(parents=True)
    stages = []; error = None
    candidate = source_manifest()
    env = {**os.environ, 'PYTHONIOENCODING': 'utf-8'}
    options = {'cwd': str(ROOT), 'env': env, 'creationflags': subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0}

    def stage(name, command):
        started = time.monotonic()
        result = subprocess.run([str(c) for c in command], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **options)
        output = result.stdout.decode('utf-8', errors='replace')
        (folder / (name + '.log')).write_text(output, encoding='utf-8')
        tests = re.search(r'Ran (\d+) tests', output) or re.search(r'(?:tests|# tests)\s+(\d+)', output)
        row = {'stage': name, 'exit': result.returncode, 'seconds': round(time.monotonic() - started, 3),
               'tests': int(tests.group(1)) if tests else None}
        stages.append(row); print(json.dumps(row), flush=True)
        if result.returncode: raise RuntimeError('verification failed: ' + name)

    try:
        for package in ['tools', 'coop', 'tests']:
            for path in (ROOT / package).glob('*.py'): ast.parse(path.read_text(encoding='utf-8-sig'))
        stages.append({'stage': 'python-syntax', 'exit': 0})
        stage('python-tests', [sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_*.py'])
        stage('javascript-tests', [args.node, '--test', *sorted((ROOT / 'tests').glob('*.cjs'))])
        for path in sorted((ROOT / 'tools').glob('*.js')):
            result = subprocess.run([str(args.node), '--check', str(path)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **options)
            if result.returncode:
                (folder / 'javascript-syntax.log').write_bytes(result.stdout)
                raise RuntimeError('JavaScript syntax failed: ' + path.name)
        stages.append({'stage': 'javascript-syntax', 'exit': 0})
        if os.name == 'nt':
            command = r'''$errorsFound=@(); $paths=@(Get-ChildItem -LiteralPath . -Filter '*.ps1') + @(Get-Item -LiteralPath 'tools/select-python.ps1'); foreach($p in $paths){$tokens=$null;$parseErrors=$null;[void][System.Management.Automation.Language.Parser]::ParseFile($p.FullName,[ref]$tokens,[ref]$parseErrors);$errorsFound+=@($parseErrors)}; if($errorsFound.Count){$errorsFound | Out-String | Write-Output;exit 1};Write-Output 'PowerShell syntax OK' '''
            stage('powershell-syntax', ['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', command])
            stage('launcher-hidden-self-check',[sys.executable,ROOT/'tools/coop_launcher.py','--self-check'])
        from tools.global_values import EXE_SHA256
        from tools.native_profile import DAT_SHA256
        from tools.platform_profile import verify_platform_getters
        for filename, expected in [('Blood root.exe', EXE_SHA256), ('Blood root.dat', DAT_SHA256)]:
            path = ROOT / filename
            if not path.exists(): raise RuntimeError('missing local build asset: ' + filename)
            digest = hashlib.sha256()
            with path.open('rb') as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b''): digest.update(block)
            if digest.hexdigest() != expected: raise RuntimeError('local build hash differs: ' + filename)
        verify_platform_getters(ROOT / 'Modules/Platform.mfx')
        stages.append({'stage': 'immutable-game-assets-and-platform-getters', 'exit': 0})
        if args.verify_abi:
            from tools.native_sources import build_host_source, build_replica_source
            host = folder / 'host-compile-only.js'; replica = folder / 'replica-compile-only.js'
            host.write_text(build_host_source({'syntax_only': True}, combat=True, vitals=True), encoding='utf-8')
            replica.write_text(build_replica_source({'syntax_only': True}), encoding='utf-8')
            stage('isolated-x86-abi', [sys.executable, ROOT / 'tools/verify_collision_abi.py', '--output', folder / 'abi.json',
                '--compile-source', host, '--compile-source', replica, '--compile-gate','--compile-targeting','--compile-interest', '--verify-progress','--verify-role-globals'])
            stage('isolated-event-interpreter',[sys.executable,ROOT/'tools/verify_event_interpreter.py','--domain','--loops','--counters','--strings','--purification','--output',folder/'event-domain.json'])
            stage('isolated-character-progression',[sys.executable,ROOT/'tools/verify_native_character.py','--output',folder/'character.json'])
    except Exception as caught:
        error = str(caught)
    final_candidate = source_manifest()
    if final_candidate != candidate:
        error = error or 'source candidate changed while offline checks were running'
    report = {'schema': 'bloodroot.offline_checks.v1', 'created_at': datetime.now(timezone.utc).isoformat(),
              'game_launched': False, 'game_instrumented': False, 'game_input_sent': False,
              'candidate': candidate, 'source_stable': final_candidate == candidate,
              'stages': stages, 'passed': error is None, 'error': error,
              'limits': ['Does not certify native gameplay, GPU rendering or full multiplayer acceptance.']}
    (folder / 'result.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps({'report': str(folder / 'result.json'), 'passed': report['passed'], 'error': error}), flush=True)
    if error: raise SystemExit(1)


if __name__ == '__main__': main()
