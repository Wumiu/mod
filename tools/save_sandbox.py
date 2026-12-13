"""Sandboxed native save isolation for Blood Root co-op sessions.

Manages per-slot host/client save directories under _mod_state/saves/ and
launches Blood root.exe under a Frida Win32 file/INI redirector so the native
DataGrid/Cypher/INI save engine reads and writes isolated .sav/.ini files
transparently without ever modifying vanilla data/save*.sav.
"""
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
VALID_SLOTS = ('1', '2', '3', '4')
VALID_ROLES = ('host', 'client')
VALID_SYNC_MODES = ('guest', 'shared', 'coop')
SAVE_FILE_RE = re.compile(r'^save[1-4]?\.(?:sav|ini)$', re.IGNORECASE)
ACTIVE_SCHEMA = 'bloodroot.save_sandbox_active.v1'


def _root_path(root=None):
    return Path(root) if root is not None else ROOT


def saves_root(root=None):
    return _root_path(root) / '_mod_state' / 'saves'


def active_dir(root=None):
    return saves_root(root) / 'active'


def sandbox_dir(coop_slot, role, root=None):
    if coop_slot not in VALID_SLOTS:
        raise ValueError('联机存档位必须为 1、2、3 或 4。')
    if role not in VALID_ROLES:
        raise ValueError('存档角色必须为 host 或 client。')
    return saves_root(root) / ('slot-' + coop_slot) / role


def vanilla_data_dir(root=None):
    base = _root_path(root)
    for candidate in (base / 'data', base.parent / 'data'):
        if candidate.is_dir():
            return candidate
    return base / 'data'


def _norm_case_path(path):
    return os.path.normcase(os.path.abspath(str(path)))


def _assert_inside_saves_root(path, root=None):
    saves = saves_root(root).resolve()
    resolved = Path(path).resolve()
    if resolved == saves or saves not in resolved.parents:
        raise ValueError('refusing to modify path outside co-op save sandbox: %s' % resolved)
    if resolved.parent.name.lower() == 'data':
        raise ValueError('refusing to touch vanilla data folder: %s' % resolved)
    return resolved


def list_save_files(directory):
    folder = Path(directory)
    if not folder.is_dir():
        return []
    rows = []
    for item in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
        if not item.is_file() or not SAVE_FILE_RE.match(item.name):
            continue
        stat = item.stat()
        rows.append({
            'name': item.name,
            'path': str(item.resolve()),
            'size': stat.st_size,
            'mtime_ns': stat.st_mtime_ns,
        })
    return rows


def sandbox_summary(coop_slot, root=None):
    if coop_slot not in VALID_SLOTS:
        raise ValueError('联机存档位必须为 1、2、3 或 4。')
    base = _root_path(root)
    host_dir = sandbox_dir(coop_slot, 'host', base)
    client_dir = sandbox_dir(coop_slot, 'client', base)
    van_dir = vanilla_data_dir(base)
    return {
        'slot': coop_slot,
        'host': {'dir': str(host_dir), 'files': list_save_files(host_dir)},
        'client': {'dir': str(client_dir), 'files': list_save_files(client_dir)},
        'vanilla': {'dir': str(van_dir), 'files': list_save_files(van_dir)},
    }


def _atomic_copy(src, dst):
    src = Path(src)
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name('%s.pending.%s.%s' % (dst.name, os.getpid(), secrets.token_hex(4)))
    try:
        data = src.read_bytes()
        with tmp.open('wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, dst)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


def _atomic_write_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name('%s.pending.%s.%s' % (path.name, os.getpid(), secrets.token_hex(4)))
    encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=1).encode('utf-8')
    try:
        with tmp.open('wb') as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


def _clear_role_dir(coop_slot, role, root=None):
    folder = sandbox_dir(coop_slot, role, root)
    if not folder.is_dir():
        return []
    _assert_inside_saves_root(folder, root)
    removed = []
    for item in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
        if not item.is_file() or not SAVE_FILE_RE.match(item.name):
            continue
        resolved = _assert_inside_saves_root(item, root)
        resolved.unlink()
        removed.append(str(resolved))
    return removed


def clear_sandbox_slot(coop_slot, role=None, root=None):
    if coop_slot not in VALID_SLOTS:
        raise ValueError('联机存档位必须为 1、2、3 或 4。')
    roles = VALID_ROLES if role is None else (role,)
    if any(r not in VALID_ROLES for r in roles):
        raise ValueError('存档角色必须为 host 或 client。')
    removed = []
    for r in roles:
        removed.extend(_clear_role_dir(coop_slot, r, root))
    if role is None:
        slot_root = saves_root(root) / ('slot-' + coop_slot)
        for name in ('coop-slot.json', 'coop-slot.json.previous'):
            candidate = slot_root / name
            if candidate.is_file():
                resolved = _assert_inside_saves_root(candidate, root)
                resolved.unlink()
                removed.append(str(resolved))
        for subdir_name in ('coop-host', 'backups'):
            sub = slot_root / subdir_name
            if sub.is_dir():
                resolved_dir = _assert_inside_saves_root(sub, root)
                for item in sorted(resolved_dir.iterdir(), key=lambda p: p.name.lower()):
                    if item.is_file():
                        resolved_item = _assert_inside_saves_root(item, root)
                        resolved_item.unlink()
                        removed.append(str(resolved_item))
                try:
                    resolved_dir.rmdir()
                except OSError:
                    pass
    return sorted(removed)


def _copy_save_set(source_dir, target_dir, root=None, empty_message='未找到可复制的存档。'):
    source_dir = Path(source_dir)
    if not source_dir.is_dir():
        raise ValueError(empty_message)
    files = list_save_files(source_dir)
    if not any(row['name'].lower().endswith('.sav') for row in files):
        raise ValueError(empty_message)
    target = _assert_inside_saves_root(target_dir, root)
    target.parent.mkdir(parents=True, exist_ok=True)

    def ignore_old_saves(directory, names):
        if Path(directory) != target:
            return []
        return [name for name in names if SAVE_FILE_RE.fullmatch(name) and (target / name).is_file()]

    with tempfile.TemporaryDirectory(prefix=f'.{target.name}-import-', dir=target.parent) as work:
        staged = Path(work) / 'incoming'
        if target.is_dir():
            shutil.copytree(target, staged, symlinks=True, ignore=ignore_old_saves)
        else:
            staged.mkdir()
        for row in files:
            _atomic_copy(row['path'], staged / row['name'])

        backup = _assert_inside_saves_root(
            target.with_name(f'.{target.name}-previous-{secrets.token_hex(8)}'), root)
        had_target = target.exists()
        if had_target:
            target.rename(backup)
        try:
            staged.rename(target)
        except BaseException:
            if had_target:
                try:
                    backup.rename(target)
                except OSError as error:
                    raise RuntimeError(f'无法还原联机档目录。原档仍保存在 {backup}。') from error
            raise
        if had_target:
            shutil.rmtree(backup, ignore_errors=True)
    return [row['name'] for row in files]


def import_vanilla_saves(coop_slot, role, root=None):
    """Read-only copy of vanilla data/save*.sav(.ini) into one co-op sandbox."""
    if coop_slot not in VALID_SLOTS:
        raise ValueError('联机存档位必须为 1、2、3 或 4。')
    if role not in VALID_ROLES:
        raise ValueError('存档角色必须为 host 或 client。')
    van = vanilla_data_dir(root)
    target = sandbox_dir(coop_slot, role, root)
    return _copy_save_set(
        van, target, root=root,
        empty_message='未在原版 data 目录找到可导入的存档（%s\\save*.sav）。' % van)


def clone_host_to_client(coop_slot, root=None):
    """Copy host's isolated co-op save files into the client sandbox for shared play."""
    if coop_slot not in VALID_SLOTS:
        raise ValueError('联机存档位必须为 1、2、3 或 4。')
    host_dir = sandbox_dir(coop_slot, 'host', root)
    client_dir = sandbox_dir(coop_slot, 'client', root)
    return _copy_save_set(
        host_dir, client_dir, root=root,
        empty_message='主机联机档 %s 目前没有 .sav 存档；请先在主机游戏中存一次档或从原版导入。' % coop_slot)


def _pid_is_alive(pid):
    if type(pid) is not int or pid < 1:
        return False
    if os.name == 'nt':
        import ctypes
        kernel32 = ctypes.windll.kernel32
        SYNCHRONIZE = 0x00100000
        WAIT_TIMEOUT = 0x00000102
        handle = kernel32.OpenProcess(SYNCHRONIZE, False, int(pid))
        if not handle:
            # Error 5 (ACCESS_DENIED) means process exists under higher privilege; 87 means gone.
            return ctypes.get_last_error() == 5 or kernel32.GetLastError() == 5
        try:
            return kernel32.WaitForSingleObject(handle, 0) == WAIT_TIMEOUT
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _short_path_ascii(path):
    if os.name != 'nt':
        return ''
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(1024)
        n = ctypes.windll.kernel32.GetShortPathNameW(str(path), buf, len(buf))
        if 0 < n < len(buf):
            short = buf.value
            if short and all(ord(ch) < 128 for ch in short):
                return short.replace('/', '\\')
    except Exception:
        pass
    return ''


def write_active_record(pid, role, coop_slot, sandbox_path, exe_path, started_100ns=None, root=None, supervisor_pid=None):
    if type(pid) is not int or pid < 1:
        raise ValueError('invalid active sandbox pid')
    if role not in VALID_ROLES or coop_slot not in VALID_SLOTS:
        raise ValueError('invalid active sandbox role or slot')
    target = _assert_inside_saves_root(active_dir(root) / ('%d.json' % pid), root)
    payload = {
        'schema': ACTIVE_SCHEMA,
        'pid': pid,
        'role': role,
        'coop_slot': coop_slot,
        'sandbox_dir': str(Path(sandbox_path).resolve()),
        'exe_path': str(Path(exe_path).resolve()),
        'started_100ns': started_100ns,
    }
    if type(supervisor_pid) is int and supervisor_pid >= 1:
        payload['supervisor_pid'] = supervisor_pid
    _atomic_write_json(target, payload)
    return target


def remove_active_record(pid, root=None):
    if type(pid) is not int or pid < 1:
        return False
    target = active_dir(root) / ('%d.json' % pid)
    if not target.exists():
        return False
    try:
        _assert_inside_saves_root(target, root)
        target.unlink()
        return True
    except OSError:
        return False


def load_active_sandboxes(live_processes, root=None):
    """Return active sandbox records verified against live OS processes and prune stale ones."""
    folder = active_dir(root)
    if not folder.is_dir():
        return []
    live = {}
    for row in live_processes or ():
        pid = row[0]
        img = row[1]
        started = row[2] if len(row) > 2 else None
        live[pid] = (_norm_case_path(img), started)
    records = []
    for item in sorted(folder.glob('*.json')):
        if not item.is_file():
            continue
        stale = False
        try:
            data = json.loads(item.read_text(encoding='utf-8'))
            if not isinstance(data, dict) or data.get('schema') != ACTIVE_SCHEMA:
                stale = True
            else:
                pid = data.get('pid')
                if type(pid) is not int or pid not in live:
                    stale = True
                else:
                    live_img, live_started = live[pid]
                    if _norm_case_path(data.get('exe_path', '')) != live_img:
                        stale = True
                    elif (data.get('started_100ns') is not None and live_started is not None
                          and data['started_100ns'] != live_started):
                        stale = True
                    elif (type(data.get('supervisor_pid')) is int
                          and not _pid_is_alive(data['supervisor_pid'])):
                        stale = True
                    else:
                        records.append(data)
        except (OSError, ValueError, TypeError):
            stale = True
        if stale:
            try:
                _assert_inside_saves_root(item, root)
                item.unlink()
            except (OSError, ValueError):
                pass
    return records


def build_redirect_source(sandbox_path, role, coop_slot, exe_dir=None, root=None):
    if role not in VALID_ROLES:
        raise ValueError('存档角色必须为 host 或 client。')
    if coop_slot not in VALID_SLOTS:
        raise ValueError('联机存档位必须为 1、2、3 或 4。')
    base = _root_path(root)
    abs_box = Path(sandbox_path).resolve()
    _assert_inside_saves_root(abs_box, base)
    rel_box = ''
    if exe_dir is not None:
        try:
            rel_box = str(abs_box.relative_to(Path(exe_dir).resolve())).replace('/', '\\')
        except ValueError:
            rel_box = ''
    cfg = {
        'sandbox_dir': str(abs_box).replace('/', '\\'),
        'relative_sandbox_dir': rel_box,
        'short_sandbox_dir': _short_path_ascii(abs_box),
        'role': role,
        'coop_slot': coop_slot,
    }
    core_path = ROOT / 'tools' / 'save_redirect_core.js'
    hook_path = ROOT / 'tools' / 'native_save_redirect.js'
    return (
        'const CONFIG=' + json.dumps(cfg, ensure_ascii=True, allow_nan=False) + ';\n'
        + core_path.read_text(encoding='utf-8') + '\n'
        + hook_path.read_text(encoding='utf-8')
    )


def spawn_sandboxed_game(exe_path, sandbox_path, role, coop_slot, root=None,
                         frida_module=None, on_message=None, on_detached=None):
    """Spawn Blood root.exe suspended under Frida save redirection, then resume it."""
    if role not in VALID_ROLES:
        raise ValueError('存档角色必须为 host 或 client。')
    if coop_slot not in VALID_SLOTS:
        raise ValueError('联机存档位必须为 1、2、3 或 4。')
    exe = Path(exe_path).resolve()
    if not exe.is_file():
        raise ValueError('未找到游戏可执行文件：%s' % exe)
    box = _assert_inside_saves_root(sandbox_path, root)
    box.mkdir(parents=True, exist_ok=True)
    source = build_redirect_source(box, role, coop_slot, exe_dir=exe.parent, root=root)
    if frida_module is None:
        import frida as frida_module
    device = frida_module.get_local_device()
    pid = device.spawn([str(exe)], cwd=str(exe.parent))
    session = None
    script = None
    resumed = False
    ready = threading.Event()
    detached = threading.Event()
    init_error = None

    def redirect_message(message, data):
        nonlocal init_error
        if message.get('type') == 'error':
            init_error = str(message.get('description') or message)
            ready.set()
        elif message.get('type') == 'send':
            payload = message.get('payload')
            if isinstance(payload, dict) and payload.get('kind') == 'save_redirect_ready':
                hooks = payload.get('hooked')
                if type(hooks) is not int or hooks < 1:
                    init_error = '未安装存档隔离钩子。'
                ready.set()
        if on_message is not None:
            on_message(message, data)

    def redirect_detached(*details):
        detached.set()
        ready.set()
        if on_detached is not None:
            on_detached(*details)

    try:
        session = device.attach(pid)
        session.on('detached', redirect_detached)
        script = session.create_script(source)
        script.on('message', redirect_message)
        script.load()
        if not ready.wait(timeout=5.0) or detached.is_set():
            raise RuntimeError('存档隔离脚本未能及时就绪。')
        if init_error is not None:
            raise RuntimeError(f'存档隔离脚本初始化失败：{init_error}')
        device.resume(pid)
        resumed = True
        return {
            'pid': pid,
            'session': session,
            'script': script,
            'sandbox_dir': str(box),
            'exe_path': str(exe),
        }
    except Exception:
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
        if not resumed:
            try:
                device.kill(pid)
            except Exception:
                pass
        raise


def _cli():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='cmd', required=True)
    p_status = sub.add_parser('status')
    p_status.add_argument('--coop-slot', choices=VALID_SLOTS, default='1')
    p_status.add_argument('--root', type=Path, default=ROOT)
    p_import = sub.add_parser('import-vanilla')
    p_import.add_argument('--coop-slot', choices=VALID_SLOTS, default='1')
    p_import.add_argument('--role', choices=VALID_ROLES, default='client')
    p_import.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args()
    if args.cmd == 'status':
        print(json.dumps(sandbox_summary(args.coop_slot, root=args.root), ensure_ascii=False))
    elif args.cmd == 'import-vanilla':
        copied = import_vanilla_saves(args.coop_slot, args.role, root=args.root)
        print(json.dumps({'copied': copied}, ensure_ascii=False))


if __name__ == '__main__':
    _cli()
