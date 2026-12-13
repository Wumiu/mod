"""Coordinate an explicitly user-started, keyboard-driven native replica test.

Both game windows must already be loaded by the user. No window automation,
scripted game input, save writes, forced process termination or Git operations.
"""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]


def request_stop(path):
    path.write_text('stop\n',encoding='utf8')


def main():
    from tools.entry_gate import block_retired
    block_retired('tools/run_native_coop_test.py')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host-pid',type=int,required=True)
    parser.add_argument('--client-pid',type=int,required=True)
    parser.add_argument('--seconds',type=int,default=300)
    args=parser.parse_args()
    if args.host_pid==args.client_pid or not 15<=args.seconds<=300:
        parser.error('two distinct game processes and 15..300 seconds are required')
    folder=ROOT/'_dev'/('manual-coop-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    folder.mkdir();host_stop=folder/'host.stop';client_stop=folder/'client.stop'
    code=secrets.token_urlsafe(24)
    environment={**os.environ,'PYTHONIOENCODING':'utf-8','PYTHONUNBUFFERED':'1'}
    flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
    common={'cwd':str(ROOT),'env':environment,'creationflags':flags,'stdin':subprocess.DEVNULL}
    host=None;client=None;error=None
    with (folder/'host.log').open('w',encoding='utf8') as host_log,(folder/'client.log').open('w',encoding='utf8') as client_log:
        try:
            host=subprocess.Popen([sys.executable,'-B',str(ROOT/'tools/local_player_probe.py'),
                '--pid',str(args.host_pid),'--combat','--vitals','--network-host','--join-code',code,
                '--seconds',str(min(300,args.seconds+15)),'--ticks','18000',
                '--stop-file',str(host_stop),'--output',str(folder/'host.json')],
                stdout=host_log,stderr=subprocess.STDOUT,**common)
            deadline=time.monotonic()+20
            while True:
                if host.poll() is not None:raise RuntimeError('native host stopped during initialization; inspect host.log')
                if 'READY:' in (folder/'host.log').read_text(encoding='utf8'):break
                if time.monotonic()>deadline:raise RuntimeError('native host initialization timed out')
                time.sleep(.1)
            client=subprocess.Popen([sys.executable,'-B',str(ROOT/'tools/native_replica_client.py'),
                '--pid',str(args.client_pid),'--join-code',code,'--seconds',str(args.seconds),
                '--mode','keyboard','--stop-file',str(client_stop),'--output',str(folder/'client.json')],
                stdout=client_log,stderr=subprocess.STDOUT,**common)
            print('Native test starting. In the test-copy game: J/L move, I jump, U attack, F10 finish.',flush=True)
            print('Host keeps original controls. Keep both games on the loaded frame-9 map.',flush=True)
            print('Testing native Active world models, including weapons/enemies/drops; special renderers remain pending.',flush=True)
            print('Reports: '+str(folder),flush=True)
            while client.poll() is None:time.sleep(.1)
            if client.returncode:error='native client reported an error; inspect client.log'
        except KeyboardInterrupt:
            error='test cancelled by user'
        except Exception as caught:error=str(caught)
        finally:
            request_stop(client_stop);request_stop(host_stop)
            announced=False
            while any(p and p.poll() is None for p in [host,client]):
                try:
                    if not announced:
                        print('Waiting for native cleanup. If either game is paused, resume its map.',flush=True)
                        announced=True
                    time.sleep(.1)
                except KeyboardInterrupt:pass
    result={'reports':str(folder),'host_exit':host.returncode if host else None,
        'client_exit':client.returncode if client else None,'error':error}
    if not error and host and host.returncode:result['error']='native host reported an error; inspect host.log'
    (folder/'result.json').write_text(json.dumps(result,indent=1),encoding='utf8')
    print(json.dumps(result),flush=True)
    if result['error']:raise SystemExit(1)


if __name__=='__main__':main()
