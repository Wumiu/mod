"""Input/state client for the bounded native P2 network experiment.

The host game is authoritative. This does not render its world in another game
window, synchronize enemies to a client, or implement cross-map play.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from coop.link import InputClient
from tools.native_profile import DAT_SHA256
from tools.global_values import EXE_SHA256


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host',default='127.0.0.1')
    parser.add_argument('--port',type=int,default=18772)
    parser.add_argument('--join-code',required=True)
    parser.add_argument('--seconds',type=float,default=10)
    parser.add_argument('--mode',choices=('scripted','keyboard'),default='scripted')
    parser.add_argument('--pid',type=int,help='game window whose foreground keyboard is read')
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args()
    if not 1<=args.seconds<=300:parser.error('seconds must be 1..300')
    if args.output.exists():parser.error('refuse to overwrite network evidence')
    read_keyboard=None
    if args.mode=='keyboard':
        from tools.local_player_probe import keyboard_reader,check_keyboard_bindings
        from tools.capture_evidence import find_pid
        check_keyboard_bindings(Path(__file__).resolve().parents[1]/'data/config.ini',True)
        read_keyboard=keyboard_reader(args.pid or find_pid('Blood root.exe'),True)
    client=InputClient(args.host,args.port,EXE_SHA256,DAT_SHA256,args.join_code)
    start=time.monotonic();sequence=0;states=[];error=None;next_input=0
    try:
        while time.monotonic()-start<args.seconds and not client.closed:
            elapsed=time.monotonic()-start
            states.extend(client.poll())
            if client.welcome and elapsed>=next_input:
                if read_keyboard:
                    packet,stop=read_keyboard()
                    if stop:break
                else:
                    packet={'axis':1 if elapsed<2 else -1 if elapsed<4 else 0,
                        'jump':1<=elapsed<1.25 or 4<=elapsed<4.25,'attack':6<=elapsed<6.25}
                client.send_input(sequence,**packet);sequence+=1;next_input=elapsed+0.025
            time.sleep(0.005)
        if not client.welcome:raise ValueError('host did not accept the handshake')
        if client.closed and client.remote_end is None:raise ValueError('host closed the link during the test')
        if not client.closed:client.send_input(sequence);client.poll()
    except (Exception,KeyboardInterrupt) as caught:
        error=str(caught) or type(caught).__name__
    finally:
        client.close()
        report={'schema':'bloodroot.native_network_input_experiment.v1',
            'created_at':datetime.now(timezone.utc).isoformat(),
            'host':args.host,'port':args.port,'mode':args.mode,'welcome':client.welcome,
            'sent_inputs':sequence,'received_states':len(states),'states':states,'error':error,
            'host_end':client.remote_end,
            'limitations':['Input reaches a native host P2; no native client-world renderer.',
                'Same verified frame-9 bounded experiment; no cross-map play.']}
        args.output.parent.mkdir(parents=True,exist_ok=True)
        with args.output.open('x',encoding='utf8') as output:json.dump(report,output,indent=1)
    print(json.dumps({'output':str(args.output),'sent_inputs':sequence,
        'received_states':len(states),'first_state':states[0] if states else None,
        'last_state':states[-1] if states else None,'error':error}),flush=True)
    if error:raise SystemExit(1)


if __name__=='__main__':main()
