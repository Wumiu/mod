"""Current-original-role LAN client. Attach only to a game on this computer.

Start the host coordinator first, then run this worker with its address and join
code. No game is launched and no keyboard/menu input is automated. The worker
accepts no host filesystem paths; preparation output stays on this computer.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from coop.local_agent import LocalFridaOperations
from coop.remote_agent import RemoteAgentWorker, worker_connect
from tools.global_values import EXE_SHA256
from tools.native_profile import DAT_SHA256


OPTION_KEYS = {
    'rediscover', 'host_runheader', 'client_runheader', 'seconds', 'attack_replay',
    'all_enemy_families', 'dual_target', 'world_facts', 'client_npc_attacks',
    'enemy_attack_replay', 'max_targets', 'boss_bars', 'encounter_events',
    'enemy_lifecycle', 'allow_death', 'absorption_proof', 'absorption_optional',
    'sync_mode', 'enemy_hp_scale', 'role_restore_plan'
}


def _log_event(kind, **fields):
    row = {'at': datetime.now(timezone.utc).isoformat(), 'kind': kind, **fields}
    print(json.dumps(row, ensure_ascii=False), flush=True)


def write_status(path, **fields):
    temporary = path.with_suffix('.pending')
    encoded = json.dumps(fields, ensure_ascii=True, allow_nan=False, indent=1)
    for attempt in range(10):
        try:
            temporary.write_text(encoded, encoding='utf-8')
            temporary.replace(path)
            return
        except PermissionError:
            if attempt >= 9:
                try:
                    if temporary.exists():
                        temporary.unlink()
                except OSError:
                    pass
                return
            time.sleep(0.02 * (attempt + 1))
        except OSError:
            try:
                if temporary.exists():
                    temporary.unlink()
            except OSError:
                pass
            return


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pid', required=True, type=int)
    parser.add_argument('--host', required=True)
    parser.add_argument('--port', type=int, default=18773)
    auth = parser.add_mutually_exclusive_group(required=True)
    auth.add_argument('--join-code')
    auth.add_argument('--tls-pin')
    parser.add_argument('--connect-timeout', type=float, default=45.0)
    parser.add_argument('--reconnect-seconds', type=float, default=45.0)
    parser.add_argument('--stop-file', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.tls_pin is not None:
        args.join_code = os.environ.pop('BR_COOP_ROOM_CODE', '')
    if not 1 <= args.port <= 65535:
        parser.error('invalid remote agent port')
    if not 8 <= len(args.join_code) <= 256:
        parser.error('join code must contain 8..256 characters')
    if args.stop_file is not None and args.stop_file.exists():
        parser.error('stop request already exists')
    stream = None
    worker = None
    error = None
    folder = args.output.resolve() if args.output is not None else None
    created_here = False
    try:
        if folder is not None:
            folder.mkdir(parents=True, exist_ok=False)
            created_here = True
            write_status(folder / 'client-status.json', state='connecting', pid=args.pid,
                         host=args.host, port=args.port)
        # Fail fast with a clear message if the chosen local game PID already closed.
        from tools.windows_process import WindowsProcess
        with WindowsProcess(args.pid) as _probe_proc:
            if not _probe_proc.is_running():
                raise ProcessLookupError('客机游戏窗口（PID %s）已关闭，请重新打开游戏进入地图后再加入房间。' % (args.pid,))
        connect_deadline = time.monotonic() + max(0.0, float(args.connect_timeout))
        session_id = None
        last_dial_error = None
        while True:
            if args.stop_file is not None and args.stop_file.exists():
                if folder is not None:
                    write_status(folder / 'client-status.json', state='stopped', cleanup={'clean': True})
                return
            try:
                stream, session_id = worker_connect(
                    args.host, args.port, args.join_code,
                    {'exe': EXE_SHA256, 'dat': DAT_SHA256},
                    timeout=min(5.0, max(1.0, connect_deadline - time.monotonic() + 1.0)),
                    tls_pin=args.tls_pin,
                )
                break
            except ValueError as auth_err:
                msg = str(auth_err)
                if 'wrong_code' in msg:
                    raise ValueError('加入码不匹配，请粘贴房主本次开房生成的完整邀请码。') from auth_err
                if 'incompatible_build' in msg:
                    raise ValueError('游戏或联机协议版本不同，请确认两端使用同版本游戏和补丁。') from auth_err
                if '房间指纹' in msg:
                    raise
                last_dial_error = msg
            except (OSError, TimeoutError) as net_err:
                last_dial_error = str(net_err)
            if time.monotonic() >= connect_deadline:
                raise RuntimeError('连接房主超时。请确认房主已启动联机，并在房主电脑核对 TCP 隧道和本地端口。' + str(last_dial_error or 'timeout'))
            time.sleep(0.35)
        if folder is None:
            folder = ROOT / '_dev' / 'remote-agent' / session_id
            folder.mkdir(parents=True, exist_ok=False)
        status_path = folder / 'client-status.json'
        write_status(status_path, state='connected', session_id=session_id, pid=args.pid)
        from types import SimpleNamespace
        from coop.coop_save import ensure_machine_identity
        from tools import run_original_role_trial as trial
        from tools.gameplay_frames import GAMEPLAY_FRAMES
        from tools import save_sandbox as sandbox
        local_owner_id = ensure_machine_identity(ROOT)
        epoch_attempts = {}
        warmed_lock = threading.Lock()
        warmed_started = {'started': False}
        stop = threading.Event()

        def _client_is_sandboxed(pid, meta):
            try:
                live_row = [(pid, meta.get('image_path') or '', meta.get('process_started_100ns'))]
                active = sandbox.load_active_sandboxes(live_row, root=ROOT)
                return any(row.get('pid') == pid for row in active)
            except Exception:
                return False

        def _warm_client_profiles(opts):
            if stop.wait(4.0):
                return
            for frame_res in GAMEPLAY_FRAMES:
                if stop.is_set():
                    return
                try:
                    trial.warm_static_profiles(
                        (frame_res,),
                        bool(opts.get('all_enemy_families')),
                        bool(opts.get('dual_target')),
                        bool(opts.get('allow_death', True)),
                        bool(opts.get('world_facts')),
                    )
                except Exception:
                    pass
                if stop.wait(0.15):
                    return

        def prepare(options, epoch, previous):
            if not isinstance(options, dict) or set(options) != OPTION_KEYS:
                raise ValueError('remote preparation options differ')
            if type(epoch) is not int or epoch < 1:
                raise ValueError('invalid remote native epoch')
            epoch_attempts[epoch] = epoch_attempts.get(epoch, 0) + 1
            allow_scan = epoch == 1 or epoch_attempts[epoch] >= 25
            values = dict(options)
            restore_plan = values.pop('role_restore_plan')
            restore_skipped_mismatch = False
            if isinstance(restore_plan, dict) and restore_plan.get('expected_owner_id'):
                if restore_plan['expected_owner_id'] != local_owner_id:
                    restore_plan = None
                    restore_skipped_mismatch = True
            # The host owns the bundle. Only its P2 restoration plan crosses the
            # network; the client never opens or commits the host sidecar.
            values['state_root'] = None
            values['role_restore_plan'] = restore_plan
            values['rediscover'] = True
            values['client_runheader'] = None
            native_args = SimpleNamespace(**values)
            t_prep = time.monotonic()
            try:
                result = trial.prepare_lifetime('client', args.pid, session_id, native_args,
                                                folder, epoch, previous, remote_client=True,
                                                allow_full_scan=allow_scan)
            except Exception as prep_err:
                _log_event('remote_client_prepare_failed', epoch=epoch, attempt=epoch_attempts[epoch],
                           duration_ms=round((time.monotonic() - t_prep) * 1000, 1), error=str(prep_err))
                raise
            cfg, meta, profile, source = result
            _log_event('remote_client_prepared', epoch=epoch, resource=cfg.get('frame_resource'),
                       attempt=epoch_attempts[epoch], duration_ms=round((time.monotonic() - t_prep) * 1000, 1))
            with warmed_lock:
                if not warmed_started['started']:
                    warmed_started['started'] = True
                    threading.Thread(target=_warm_client_profiles, args=(dict(options),),
                                     name='remote-client-warm', daemon=True).start()
            if isinstance(meta, dict):
                meta = dict(meta)
                meta['sandboxed'] = _client_is_sandboxed(args.pid, meta)
                meta['owner_id'] = local_owner_id
                if restore_skipped_mismatch:
                    meta['restore_skipped_owner_mismatch'] = True
            return {'config': cfg, 'process': meta, 'profile': profile, 'source': source}

        worker_holder = {}
        operations = LocalFridaOperations(args.pid, None,
            on_message=lambda message, data=None: worker_holder['worker'].on_native(message, data),
            on_detached=lambda *details: worker_holder['worker'].on_detached(*details))
        worker = RemoteAgentWorker(stream, session_id, operations, prepare)
        worker_holder['worker'] = worker
        stop_path = args.stop_file
        def watch_stop():
            while not stop.wait(.2):
                if stop_path is not None and stop_path.exists():
                    stop.set()
                    break
        watcher = threading.Thread(target=watch_stop, name='remote-client-stop', daemon=True)
        watcher.start()
        _log_event('remote_client_ready', session_id=session_id, pid=args.pid, output=str(folder))
        reconnect_window = max(0.0, float(args.reconnect_seconds))
        while True:
            worker.serve(stop_event=stop)
            if stop.is_set() or worker.shutdown_requested.is_set() or worker.native_detached or reconnect_window <= 0:
                break
            deadline = time.monotonic() + reconnect_window
            reconnected = False
            last_reconnect_error = None
            write_status(status_path, state='reconnecting', session_id=session_id, pid=args.pid)
            _log_event('remote_client_reconnecting', session_id=session_id, grace_seconds=reconnect_window)
            while not stop.is_set() and not worker.native_detached and time.monotonic() < deadline:
                try:
                    new_stream, _ = worker_connect(
                        args.host, args.port, args.join_code,
                        {'exe': EXE_SHA256, 'dat': DAT_SHA256},
                        timeout=min(4.0, max(0.5, deadline - time.monotonic())),
                        resume_session_id=session_id,
                        tls_pin=args.tls_pin,
                    )
                    stream = new_stream
                    worker.rebind_stream(new_stream)
                    reconnected = True
                    write_status(status_path, state='connected', session_id=session_id, pid=args.pid, resumed=True)
                    _log_event('remote_client_resumed', session_id=session_id)
                    break
                except Exception as conn_err:
                    last_reconnect_error = str(conn_err)
                    stop.wait(0.6)
            if not reconnected:
                if not stop.is_set() and not worker.native_detached:
                    raise RuntimeError('remote connection lost and resume timed out: ' + str(last_reconnect_error or 'disconnected'))
                break
        cleanup = worker.safe_cleanup()
        write_status(status_path, state='stopped', session_id=session_id, cleanup=cleanup)
        _log_event('remote_client_stopped', cleanup=cleanup)
    except Exception as caught:
        error = str(caught)
        if worker is None and created_here:
            write_status(folder / 'client-status.json', state='connection_failed', error=error)
        if worker is not None:
            try:
                cleanup = worker.safe_cleanup()
                if folder is not None:
                    write_status(folder / 'client-status.json', state='error_cleaned', error=error, cleanup=cleanup)
            except Exception as cleanup_error:
                if folder is not None:
                    write_status(folder / 'client-status.json', state='blocked_safe',
                                 error=error, cleanup_error=str(cleanup_error))
                error += '; cleanup: ' + str(cleanup_error)
        _log_event('remote_client_error', error=error)
    finally:
        if stream is not None:
            try:
                stream.close()
            except OSError:
                pass
    if error:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
