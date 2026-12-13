"""Render authoritative players and native Active models in an isolated game.
Six original resources are supported; --session enables party-follow travel.
Compiled client events are temporarily suppressed and numeric save sources are
mirrored with restoration. Independent regions and special renderers are pending.
"""
import argparse
from collections import deque
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import struct
import sys
import threading
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from coop.link import InputClient
from tools.global_values import EXE_SHA256,read_exact
from tools.native_profile import DAT_SHA256
from tools.local_player_probe import configuration,discover_player_context,keyboard_reader,check_keyboard_bindings
from tools.windows_process import WindowsProcess
from tools.fusion_chunks import GameFile
from tools.presentation_evidence import PresentationEvidence
from tools.native_sources import build_replica_source
from tools.progress_wire import unpack as unpack_progress


def main():
    from tools.entry_gate import block_retired
    block_retired('tools/native_replica_client.py')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pid',required=True,type=int)
    parser.add_argument('--host',default='127.0.0.1')
    parser.add_argument('--port',default=18772,type=int)
    parser.add_argument('--join-code',required=True)
    parser.add_argument('--seconds',default=30,type=float)
    parser.add_argument('--mode',choices=('keyboard',),default='keyboard')
    parser.add_argument('--stop-file',type=Path)
    parser.add_argument('--session',action='store_true',help='continuous keyboard receiver with authoritative region changes')
    parser.add_argument('--hud-layer-max',type=int,choices=(0,7,8,9,10,11),default=0,
                        help='experimental host HUD/Boss layer channel ceiling; 0 disables it')
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args()
    if args.stop_file and args.stop_file.exists():parser.error('stop request already exists')
    if not 1<=args.seconds<=300:parser.error('seconds must be 1..300')
    source_path=args.output.with_suffix('.js')
    if args.output.exists() or source_path.exists():parser.error('evidence output already exists')
    with WindowsProcess(args.pid) as process:
        rh=discover_player_context(process)
        metadata,profile,cfg=configuration(process,rh,18000,args.seconds,'rpc')
        image_dir=Path(metadata['image_path']).resolve().parent
        isolated=(ROOT/'_dev/native-client-game').resolve()
        if image_dir!=isolated or not (isolated/'isolation.json').is_file():
            raise ValueError('replica event suppression is restricted to the isolated test game')
        cfg['program']=struct.unpack('<I',read_exact(process,rh+0x88,4))[0]
        with GameFile(ROOT/'Blood root.dat') as game:
            cfg['groups']=[g['runtime_offset'] for g in next(game.frames([cfg['frame_resource']]))['events']['groups']]
        cfg['follow_maps']=args.session
        if args.hud_layer_max:cfg['hud_layer_max']=args.hud_layer_max
        if args.session:cfg['max_ms']=0
    if args.mode=='keyboard':check_keyboard_bindings(isolated/'data/config.ini',True)
    source=build_replica_source(cfg)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with source_path.open('x',encoding='utf8') as output:output.write(source)
    import frida
    events=deque(maxlen=4096);done=threading.Event();failed=threading.Event();ready=threading.Event();gone=threading.Event()
    native_started=threading.Event()
    cleanup={};error=None;client=None;states=deque(maxlen=6000);sequence=0;connection_retryable=False
    evidence=PresentationEvidence()
    def receive(message,data):
        events.append(message)
        p=message.get('payload',{});kind=p.get('kind')
        if message.get('type')=='error' or kind in ['probe_error','cleanup_error']:failed.set()
        if kind=='ready':ready.set()
        if kind=='replica_started':native_started.set()
        if kind=='complete':done.set()
        if kind in ['replica_started','complete','probe_error','cleanup_error']:
            brief={**p,'samples':len(p['samples'])} if kind=='complete' else p
            print(json.dumps(brief),flush=True)
    session=frida.get_local_device().attach(args.pid)
    session.on('detached',lambda reason,crash:gone.set())
    script=session.create_script(source);script.on('message',receive)
    read_keyboard=keyboard_reader(args.pid,True) if args.mode=='keyboard' else None
    cancelled=False;began=time.monotonic();next_input=0
    try:
        script.load()
        if not ready.wait(8):raise ValueError('native replica did not initialize')
        client=InputClient(args.host,args.port,EXE_SHA256,DAT_SHA256,args.join_code)
        while not done.is_set() and not gone.is_set():
            try:
                elapsed=time.monotonic()-began
                if not cancelled:
                    received=client.poll()
                    for state in received:
                        data=state['data']
                        if 'progress' in data:
                            progress=unpack_progress(data['progress'],data['frame_resource'])
                            if progress['tick']>data['tick']:raise ValueError('progress clock exceeds its host snapshot')
                            native_state={**state,'data':{**data,'progress':progress}}
                        else:native_state=state
                        script.exports_sync.state(native_state);states.append(evidence.state(state))
                    if failed.is_set() or client.closed or (not args.session and elapsed>args.seconds) or (args.stop_file and args.stop_file.exists()):
                        if client.closed and not native_started.is_set() and not client.rejection:connection_retryable=True
                        why='adapter_error' if failed.is_set() else ('remote_end' if client.remote_end else 'transport_lost') if client.closed else 'cancelled' if args.stop_file and args.stop_file.exists() else 'duration_finished'
                        script.exports_sync.cancel(why);cancelled=True
                    elif client.welcome and elapsed>=next_input:
                        packet,stop=read_keyboard()
                        script.exports_sync.menu(read_keyboard.menu_state)
                        if stop:script.exports_sync.cancel();cancelled=True
                        if not cancelled:client.send_input(sequence,**packet);sequence+=1;next_input=elapsed+0.025
                done.wait(0.005)
            except KeyboardInterrupt:
                script.exports_sync.cancel();cancelled=True
        if not gone.is_set():cleanup['native']=script.exports_sync.stop()
        else:error='native client process detached unexpectedly'
        if failed.is_set():error='native replica reported an error; inspect evidence'
        completions=[e.get('payload',{}) for e in events if e.get('payload',{}).get('kind')=='complete']
        travelling=bool(completions and completions[-1].get('travel_requested') is not None)
        if not states and not travelling:error=error or 'no authoritative player state was rendered'
        if not completions or (completions[-1].get('updates',0)<1 and not travelling):
            error=error or 'native replica never applied a player state'
        elif completions[-1].get('owned_remaining')!=0 or not completions[-1].get('restored_group_flags'):
            error=error or 'native replica did not restore its client frame'
        elif completions[-1].get('progress') is not None and not completions[-1]['progress'].get('restored'):
            error=error or 'native replica did not restore its original progress'
    except Exception as caught:
        error=str(caught)
        connection_retryable=isinstance(caught,OSError)and not native_started.is_set()
        if ready.is_set() and not gone.is_set():
            script.exports_sync.cancel('transport_lost')
            while not done.wait(0.1) and not gone.is_set():pass
            if not gone.is_set():cleanup['native']=script.exports_sync.stop()
    finally:
        if client:client.close()
        if not gone.is_set():script.unload();session.detach();cleanup['unloaded']=True
        report={'schema':'bloodroot.native_player_replica_experiment.v1','created_at':datetime.now(timezone.utc).isoformat(),
            'process':metadata,'profile':profile,'config':cfg,'script_source':str(source_path),
            'source_sha256':hashlib.sha256(source.encode()).hexdigest(),'events':list(events),'states':list(states),
            'sent_inputs':sequence,'error':error,'cleanup':cleanup,
            'native_started':native_started.is_set(),
            'connection_retryable':connection_retryable,
            'handshake_rejected':client.rejection if client else None,
            'presentation_evidence':evidence.snapshot(),
            'limitations':['Native Active world models only; extension/text/counter adapters remain pending.',
                'Short effects use a bounded one-second history; sustained overload or unsupported render types can still omit effects.',
                'Runtime shader parameters are not synchronized; local constructor shaders are retained.',
                'Original client compiled events and numeric save sources are temporarily changed and restored.',
                'Only an isolated copy of save/config is supported; party-follow travel is not independent-region simulation.']}
        with args.output.open('x',encoding='utf8') as output:json.dump(report,output,indent=1)
    print(json.dumps({'output':str(args.output),'received_states':len(states),'sent_inputs':sequence,'error':error}),flush=True)
    if error:raise SystemExit(1)


if __name__=='__main__':main()
