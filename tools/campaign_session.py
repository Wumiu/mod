"""Continuous native session supervisor, without window or keyboard automation.

The user opens the original or isolated receiver and enters a map. This starts
only adapter helpers; a native lifetime is replaced after its cleanup has been
acknowledged. Host state orders receiver resource travel on the game thread.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from coop.campaign import completion,next_action
from tools.avatar_state import capture_avatar, save_avatar,load_avatar
from tools.character_store import profile_path,load_character,save_character
from tools.capture_evidence import process_metadata
from tools.global_values import verify_profile
from tools.native_profile import verify_native_profile
from tools.windows_process import WindowsProcess


def verify_process_role(pid, role):
    expected = ROOT / ('Blood root.exe' if role == 'host' else '_dev/native-client-game/Blood root.exe')
    with WindowsProcess(pid) as process:
        metadata = process_metadata(process); verify_native_profile(process, metadata)
    if Path(metadata['image_path']).resolve() != expected.resolve():
        raise ValueError('session PID does not belong to the selected original/isolated role')


def run(args):
    if args.stop_file and args.stop_file.exists():
        print(json.dumps({'kind':'cancelled_before_start'}),flush=True);return
    verify_process_role(args.pid, args.role)
    with WindowsProcess(args.pid)as guard:
        return run_session(args,guard)


def run_session(args,guard):
    code = args.join_code or secrets.token_urlsafe(24)
    if not 8<=len(code)<=256: raise ValueError('join code must be 8..256 characters')
    if args.role == 'client' and not args.join_code: raise ValueError('receiver needs the host join code')
    folder = args.output.resolve(); folder.mkdir(parents=True, exist_ok=True)
    session_token=secrets.token_hex(8)
    avatar=folder/('avatar-'+session_token+'.json')
    persistent=profile_path(ROOT,getattr(args,'profile','1'))
    if args.role=='host':
        saved=load_character(persistent)
        if saved is not None:save_avatar(avatar,{**saved,'resume_position':False})
    lock = folder / (args.role + '.lock')
    with lock.open('x', encoding='utf-8') as stream: json.dump({'supervisor_pid': os.getpid(), 'game_pid': args.pid}, stream)
    print(json.dumps({'kind': 'campaign_ready', 'role': args.role, 'join_code': code if args.role == 'host' else None,
                      'port': args.port, 'reports': str(folder)}), flush=True)
    stopping = False; safe = True; child = None; stop = None; count = 0; timeline = []
    try:
        while not stopping:
            if not guard.is_running():raise RuntimeError('The selected game process exited; no replacement process will be attached.')
            stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f')
            name = args.role + '-' + stamp; report = folder / (name + '.json'); stop = folder / (name + '.stop')
            periodic=folder/(name+'.avatar.json');periodic_stamp=None
            command = [sys.executable, '-B', ROOT / ('tools/local_player_probe.py' if args.role == 'host' else 'tools/native_replica_client.py'),
                '--pid', str(args.pid), '--seconds', '300', '--session', '--stop-file', stop, '--output', report]
            if args.role == 'host':
                command += ['--combat', '--vitals', '--network-host', '--listen', args.listen, '--port', str(args.port), '--join-code', code]
                command += ['--checkpoint-file',periodic]
                if avatar.exists(): command += ['--avatar-state', avatar]
            else: command += ['--host', args.host, '--port', str(args.port), '--join-code', code, '--mode', 'keyboard']
            with (folder / (name + '.log')).open('wb') as log:
                child = subprocess.Popen([str(c) for c in command], cwd=ROOT, stdin=subprocess.DEVNULL,
                    stdout=log, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
                safe = False
                while child.poll() is None:
                    if args.role=='host'and periodic.exists():
                        revision=periodic.stat().st_mtime_ns
                        if revision!=periodic_stamp:
                            checkpoint=load_avatar(periodic);save_character(persistent,checkpoint);save_avatar(avatar,checkpoint);periodic_stamp=revision
                    if args.stop_file and args.stop_file.exists() and not stopping:
                        stopping = True; stop.write_text('cancel', encoding='utf-8')
                        print(json.dumps({'kind':'stopping','message':'Waiting for native cleanup; keep the actual map running.'}),flush=True)
                    try: child.wait(timeout=0.25)
                    except subprocess.TimeoutExpired: pass
                    except KeyboardInterrupt:
                        stopping = True; stop.write_text('cancel', encoding='utf-8')
                        print('Stopping after the native game thread acknowledges cleanup. A paused map must resume.', flush=True)
            count += 1
            if report.exists():
                data = json.loads(report.read_text(encoding='utf-8'))
                completion(data);safe=True
                if data.get('handshake_rejected'):
                    print(json.dumps({'kind':'join_rejected','reason':data['handshake_rejected']}),flush=True)
                action = next_action(args.role, data, stopping)
                if args.role == 'host':
                    checkpoint=capture_avatar(data);save_avatar(avatar,checkpoint)
                    if 'character'in checkpoint:save_character(persistent,checkpoint)
                timeline.append({'report': str(report), 'exit': child.returncode, 'next': action})
                print(json.dumps({'kind': 'native_lifetime_cleaned', 'report': str(report), 'next': action}), flush=True)
                if action == 'stop': break
            elif not report.with_suffix('.js').exists():
                # Preflight failed before creating any script; menus/loading
                # can temporarily have no gameplay body or event resource.
                safe = True; timeline.append({'log': str(report.with_suffix('.log')), 'next': 'wait_for_map'})
            else:
                raise RuntimeError('adapter ended without cleanup evidence; no automatic reattachment')
            if not stopping:
                try:
                    for _ in range(20):
                        if args.stop_file and args.stop_file.exists():stopping=True;break
                        time.sleep(0.1)
                except KeyboardInterrupt: stopping = True
    finally:
        # Never terminate an adapter over live objects and never kill the game.
        if child is not None and child.poll() is None:
            stop.write_text('cancel', encoding='utf-8')
            while child.poll() is None:
                try: child.wait(timeout=0.25)
                except (subprocess.TimeoutExpired, KeyboardInterrupt): pass
        result = {'schema': 'bloodroot.campaign_session.v1', 'role': args.role, 'lifetimes': count,
                  'session_id':session_token,'avatar_state':str(avatar)if args.role=='host'else None,
                  'character_profile':str(persistent)if args.role=='host'else None,
                  'clean': safe, 'timeline': timeline, 'game_input_injected': False}
        (folder / (args.role + '-session.json')).write_text(json.dumps(result, indent=2), encoding='utf-8')
        if safe: lock.unlink()


def main():
    from tools.entry_gate import block_retired
    block_retired('tools/campaign_session.py')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--role', required=True, choices=('host', 'client'))
    parser.add_argument('--pid', required=True, type=int)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--listen', default='0.0.0.0')
    parser.add_argument('--port', default=18772, type=int)
    parser.add_argument('--join-code')
    parser.add_argument('--output', type=Path, default=ROOT / '_dev/coop-session')
    parser.add_argument('--profile',choices=('1','2','3'),default='1',help='mod-owned P2 profile; select the same slot for the same host save')
    parser.add_argument('--stop-file', type=Path, help='external request; never force-kills an adapter or the game')
    args = parser.parse_args()
    if not 1 <= args.port <= 65535: parser.error('invalid port')
    if args.role == 'client' and not args.join_code: parser.error('client requires --join-code')
    run(args)


if __name__ == '__main__': main()
