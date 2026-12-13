"""One-click sanitized diagnostics log collector for Blood Root Co-op Mod.

Collects recent host trial logs, remote client logs, sandbox launch logs,
launcher logs, and environment diagnostics into `_dev/诊断日志-<timestamp>.zip`.
Strictly redacts join codes / BR1 / BR2 invite tokens and NEVER includes game
binaries (`Blood root.exe`, `Blood root.dat`) or `.sav` files.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import struct
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_SECRET_PATTERNS = (
    (re.compile(r'\bBR[12]:[A-Za-z0-9._:/=#%+-]{8,512}'), '<REDACTED_INVITE>'),
    (re.compile(r'(--remote-join-code[=\s]+|--join-code[=\s]+)([^\s"\']+)'), r'\1<REDACTED>'),
    (re.compile(r'("join_code"\s*:\s*")([^"]+)(")'), r'\1<REDACTED>\3'),
    (re.compile(r'(BR_COOP_ROOM_CODE\s*=\s*)([^\s"\']+)'), r'\1<REDACTED>'),
)


def redact_text(text):
    out = text
    for pattern, repl in _SECRET_PATTERNS:
        out = pattern.sub(repl, out)
    return out


def _safe_sha256(path, limit_bytes=None):
    try:
        p = Path(path)
        if not p.is_file():
            return None
        size = p.stat().st_size
        if limit_bytes is not None and size > limit_bytes:
            return {'exists': True, 'size': size}
        h = hashlib.sha256()
        with p.open('rb') as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                h.update(chunk)
        return {'exists': True, 'size': size, 'sha256': h.hexdigest()}
    except OSError as err:
        return {'exists': False, 'error': str(err)}


def _module_version(name):
    try:
        mod = __import__(name)
        return getattr(mod, '__version__', 'installed')
    except Exception as err:
        return 'missing (%s)' % err


def collect_environment(root=ROOT):
    base = Path(root)
    mod_dir = base / '_dev' / 'python_modules'
    if mod_dir.is_dir() and str(mod_dir) not in sys.path:
        sys.path.insert(0, str(mod_dir))
    return {
        'schema': 'bloodroot.diagnostics.v1',
        'collected_at_utc': datetime.now(timezone.utc).isoformat(),
        'os': platform.platform(),
        'python': sys.version,
        'pointer_bits': struct.calcsize('P') * 8,
        'packages': {
            'numpy': _module_version('numpy'),
            'frida': _module_version('frida'),
            'cryptography': _module_version('cryptography'),
            'tkinter': _module_version('tkinter'),
        },
        'game_files': {
            'Blood root.exe': _safe_sha256(base / 'Blood root.exe', limit_bytes=50 * 1024 * 1024),
            'Blood root.dat': _safe_sha256(base / 'Blood root.dat', limit_bytes=0),
        },
    }


def _compact_events(path, max_tail=350):
    try:
        lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError as err:
        return json.dumps({'read_error': str(err)}) + '\n'
    key_terms = (
        'error', 'fail', 'disconnect', 'reconnect', 'resumed', 'travel',
        'preflight', 'finished', 'cleanup', 'probe_error', 'skipped',
        'warning', 'stale', 'stray', 'remote_agent', 'boss', 'coop_slot',
    )
    notable = []
    tail_start = max(0, len(lines) - max_tail)
    for idx, line in enumerate(lines[:tail_start]):
        low = line.lower()
        if any(term in low for term in key_terms):
            notable.append(line)
    if len(notable) > 400:
        notable = notable[-400:]
    out = []
    if notable:
        out.append('=== KEY EVENTS BEFORE TAIL (%d of %d total lines) ===' % (len(notable), len(lines)))
        out.extend(notable)
    out.append('=== LAST %d EVENTS (total=%d) ===' % (len(lines) - tail_start, len(lines)))
    out.extend(lines[tail_start:])
    return redact_text('\n'.join(out)) + '\n'


def _read_redacted(path, max_bytes=2 * 1024 * 1024):
    raw = path.read_bytes()
    if len(raw) > max_bytes:
        raw = b'...[truncated head]...\n' + raw[-max_bytes:]
    return redact_text(raw.decode('utf-8', errors='replace'))


def build_diagnostics_zip(output_path=None, root=ROOT, max_sessions=3):
    base = Path(root).resolve()
    dev = base / '_dev'
    dev.mkdir(parents=True, exist_ok=True)
    if output_path is None:
        stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
        output_path = dev / ('诊断日志-' + stamp + '.zip')
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    added = []
    with zipfile.ZipFile(out, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        env_info = collect_environment(base)
        archive.writestr('env-report.json', json.dumps(env_info, ensure_ascii=False, indent=2))
        added.append('env-report.json')

        # 1. Top-level launcher & installer logs
        for name in ('launcher-start.log', 'install.log'):
            p = dev / name
            if p.is_file():
                archive.writestr('launcher/' + name, _read_redacted(p))
                added.append('launcher/' + name)
        ui_logs = sorted(dev.glob('launcher-ui-*.log'), key=lambda p: p.stat().st_mtime, reverse=True)[:4]
        for p in ui_logs:
            arc = 'launcher/' + p.name
            archive.writestr(arc, _read_redacted(p))
            added.append(arc)

        # 2. Recent Host trial sessions
        trial_root = dev / 'role-trial'
        if trial_root.is_dir():
            sessions = sorted(trial_root.glob('ui-*'), key=lambda p: p.name, reverse=True)[:max_sessions]
            for sdir in sessions:
                prefix = 'host/' + sdir.name + '/'
                for rel in ('launcher.log', 'launcher-events.jsonl', 'trial/summary.json',
                            'trial/status.json', 'trial/startup.json', 'trial/result.json'):
                    p = sdir / rel
                    if p.is_file():
                        archive.writestr(prefix + rel, _read_redacted(p))
                        added.append(prefix + rel)
                ev = sdir / 'trial' / 'events.jsonl'
                if ev.is_file():
                    archive.writestr(prefix + 'trial/events-digest.log', _compact_events(ev))
                    added.append(prefix + 'trial/events-digest.log')

        # 3. Recent Remote Client sessions
        rc_root = dev / 'remote-client'
        if rc_root.is_dir():
            clients = sorted(rc_root.glob('client-*'), key=lambda p: p.name, reverse=True)[:max_sessions]
            for cdir in clients:
                prefix = 'client/' + cdir.name + '/'
                for rel in ('client.log', 'worker/client-status.json'):
                    p = cdir / rel
                    if p.is_file():
                        archive.writestr(prefix + rel, _read_redacted(p))
                        added.append(prefix + rel)

        # 4. Recent Sandbox launch logs
        sl_root = dev / 'save-launch'
        if sl_root.is_dir():
            slogs = sorted(sl_root.glob('*.log'), key=lambda p: p.stat().st_mtime, reverse=True)[:max_sessions]
            for p in slogs:
                arc = 'sandbox/' + p.name
                archive.writestr(arc, _read_redacted(p))
                added.append(arc)

    return {
        'ok': True,
        'output': str(out),
        'file_count': len(added),
        'size_bytes': out.stat().st_size,
        'entries': added,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=None)
    parser.add_argument('--max-sessions', type=int, default=3)
    parser.add_argument('--open', action='store_true', help='Reveal generated zip in Explorer')
    args = parser.parse_args()
    result = build_diagnostics_zip(args.output, root=ROOT, max_sessions=max(1, args.max_sessions))
    print('已生成脱敏诊断日志包：' + result['output'])
    print('包含 %d 个日志文件（共 %.1f KB），已自动隐藏邀请码且不含存档/游戏本体。'
          % (result['file_count'], result['size_bytes'] / 1024.0))
    if args.open and os.name == 'nt':
        try:
            subprocess.Popen(['explorer.exe', '/select,' + result['output']])
        except OSError:
            pass


if __name__ == '__main__':
    main()
