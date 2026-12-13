"""Detached supervisor that keeps save redirection alive for one sandboxed game window."""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import save_sandbox as sandbox
from tools.windows_process import WindowsProcess


# Original numeric bindings recorded in the game's config.ini. The menu
# resolves numeric button codes to labels; fallback strings such as "z"
# cannot be resolved by the equipment menu.
_CONTROL_DEFAULTS = {
    'key': ('y=90 n=88 b1=90 b2=88 b3=86 b4=65 b5=67 b6=83 up=38 Right=39 '
            'Left=37 Down=40 b7=75 m3=86 m4=65 m5=68 com=68').split()
           + ['wscl=4 numeric', 'wscr=6 numeric', 'swc=8 numeric',
              'mc=2 numeric', 'ac=5 numeric', 'map=77'],
    'joy': ('y=3 n=2 b1=1 b2=2 b3=3 b4=8 b5=5 b6=6 b7=10 m3=1 m4=4 m5=6 '
            'com=4 map=9 xinput=0').split(),
}


def _seed_missing_controls(root):
    """Keep custom controls intact, including partially configured keyboards."""
    folder = Path(root).resolve() / 'data'
    path = folder / 'config.ini'
    lock = folder / '.coop-controls.lck'
    if folder.is_symlink() or folder.resolve() != folder:
        return False
    folder.mkdir(exist_ok=True)
    # Hold an exclusive file until close. Windows removes temporary files
    # even if a supervisor exits while a second window is starting.
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_TEMPORARY', 0)
    for _ in range(25):
        try:
            lock_fd = os.open(lock, flags, 0o600)
            break
        except (FileExistsError, PermissionError):
            time.sleep(0.02)
    else:
        return False
    try:
        if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
            return False
        existed = path.exists()
        raw = path.read_bytes() if existed else b''
        if b'\x00' in raw:
            return False
        sections = {s.strip().lower() for s in re.findall(
            rb'(?m)^[ \t]*\[([^\]\r\n]+)\]', raw.removeprefix(b'\xef\xbb\xbf').replace(b'\r', b'\n'))}
        if b'key' in sections:
            return False
        lines = []
        for name, entries in _CONTROL_DEFAULTS.items():
            if name.encode('ascii') not in sections:
                lines.extend([f'[{name}]', *entries, ''])
        sep = b'\r\n' if raw and not raw.endswith((b'\r', b'\n')) else b''
        updated = raw + sep + '\r\n'.join(lines).encode('ascii')
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(dir=folder, delete=False) as output:
                tmp = Path(output.name)
                output.write(updated)
            if path.is_symlink() or path.exists() != existed or (
                    existed and (path.stat().st_nlink != 1 or path.read_bytes() != raw)):
                return False
            os.replace(tmp, path)
            return True
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
    finally:
        os.close(lock_fd)
        if not hasattr(os, 'O_TEMPORARY'):
            lock.unlink(missing_ok=True)


def _write_ready(path, payload):
    if path is None:
        return
    sandbox._atomic_write_json(Path(path), payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--role', choices=sandbox.VALID_ROLES, required=True)
    parser.add_argument('--coop-slot', choices=sandbox.VALID_SLOTS, default='1')
    parser.add_argument('--exe', type=Path, default=ROOT / 'Blood root.exe')
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--ready-file', type=Path)
    args = parser.parse_args()

    state_root = args.root.resolve()
    exe_path = args.exe.resolve()
    box = sandbox.sandbox_dir(args.coop_slot, args.role, state_root)

    stopped = threading.Event()

    def on_detached(*details):
        stopped.set()

    pid = None
    session = None
    script = None
    try:
        if exe_path == state_root / 'Blood root.exe' and exe_path.is_file():
            try:
                _seed_missing_controls(state_root)
            except OSError as exc:
                print(f'未能初始化默认按键，保留现有配置。{exc}', file=sys.stderr)
        spawned = sandbox.spawn_sandboxed_game(
            exe_path, box, args.role, args.coop_slot, root=state_root,
            on_detached=on_detached)
        pid = spawned['pid']
        session = spawned['session']
        script = spawned['script']
        if stopped.is_set():
            raise RuntimeError('游戏窗口在启动完成前已关闭。')
        started_100ns = None
        try:
            with WindowsProcess(pid) as proc:
                started_100ns = proc.metadata().get('process_started_100ns')
        except OSError:
            started_100ns = None
        sandbox.write_active_record(
            pid, args.role, args.coop_slot, box, exe_path,
            started_100ns=started_100ns, root=state_root, supervisor_pid=os.getpid())
        info = {
            'ok': True,
            'pid': pid,
            'role': args.role,
            'coop_slot': args.coop_slot,
            'sandbox_dir': str(box.resolve()),
            'exe_path': str(exe_path),
            'started_100ns': started_100ns,
        }
        _write_ready(args.ready_file, info)
        print(json.dumps(info, ensure_ascii=False), flush=True)
        while not stopped.wait(0.5):
            pass
    except Exception as caught:
        info = {'ok': False, 'role': args.role, 'coop_slot': args.coop_slot, 'error': str(caught)}
        try:
            print(json.dumps(info, ensure_ascii=False), flush=True)
            _write_ready(args.ready_file, info)
        finally:
            if pid is not None:
                # A running game retains its redirector even if status publication fails.
                stopped.wait()
        raise SystemExit(1)
    finally:
        if pid is not None:
            sandbox.remove_active_record(pid, root=state_root)
        if script is not None:
            try:
                script.unload()
            except Exception:
                pass
        if session is not None:
            try:
                session.detach()
            except Exception:
                pass


if __name__ == '__main__':
    main()
