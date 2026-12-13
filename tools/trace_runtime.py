"""Bounded local Frida observation of native creation, Lives and player control.

Does not invoke game functions or write game state. Temporary interception is
removed before detaching. Default duration is ten seconds; maximum sixty.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import struct
import threading
import time

if __package__:
    from .windows_process import WindowsProcess
    from .capture_evidence import find_pid, process_metadata
    from .global_values import verify_profile
    from .native_profile import verify_native_profile
    from .object_table import enumerate_table
else:
    from windows_process import WindowsProcess
    from capture_evidence import find_pid, process_metadata
    from global_values import verify_profile
    from native_profile import verify_native_profile
    from object_table import enumerate_table


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pid', type=int)
    parser.add_argument('--runheader', type=lambda s: int(s, 0), required=True)
    parser.add_argument('--seconds', type=float, default=10)
    parser.add_argument('--attacks', action='store_true', help='capture new instances after frame-event initialization')
    parser.add_argument('--battle', action='store_true', help='track enemy HP, lifecycles and bounded numeric global changes')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not 0 < args.seconds <= 60:
        parser.error('--seconds must be in (0, 60]')
    if args.output.suffix.lower() != '.json' or args.output.exists() or args.output.with_suffix('.js').exists():
        parser.error('use fresh .json report and .js source output paths')
    pid = args.pid or find_pid('Blood root.exe')
    with WindowsProcess(pid) as process:
        metadata = process_metadata(process)
        profile = (verify_native_profile if args.attacks or args.battle else verify_profile)(process, metadata)
        table = enumerate_table(process, args.runheader)
        enemy_objects = []
        if args.battle:
            for row in table['objects']:
                pointer = struct.unpack('<I', process.read(row['addr'] + 0x1C, 4))[0]
                qualifiers = struct.unpack('<8h', process.read(pointer + 0x4A, 16))
                if 3 in qualifiers:
                    enemy_objects.append(row)
    if not table['context_stable']:
        raise ValueError('runtime context changed; take a fresh observation')
    wanted = {17, 18, 122, 703, 727, 748, 1307}
    if args.attacks or args.battle:
        wanted.update({8, 629, 678, 893, 937})
    wanted.update(row['oi'] for row in enemy_objects)
    objects = [r for r in table['objects'] if r['oi'] in wanted]
    source_path = Path(__file__).with_suffix('.js')
    source = source_path.read_text(encoding='utf-8')
    config = {'runheader': args.runheader, 'objects': objects,
              'frame': table['before']['frame'],
              'capture_spawned': args.attacks or args.battle,
              'capture_battle': args.battle, 'enemies': enemy_objects,
              'creation_limit': 1024 if args.battle else 256,
              'initial_table_stable': table['table_stable']}
    script_source = 'const CONFIG = ' + json.dumps(config, ensure_ascii=True) + ';\n' + source
    source_output = args.output.with_suffix('.js')
    source_output.parent.mkdir(parents=True, exist_ok=True)
    with source_output.open('x', encoding='utf-8', newline='\n') as out:
        out.write(script_source)
    events, ready = [], threading.Event()
    def receive(message, data):
        events.append(message)
        if message.get('type') == 'send' and message['payload'].get('kind') == 'ready':
            ready.set()
            print('READY: observation is active.', flush=True)
    import frida
    session = frida.get_local_device().attach(pid)
    script = None
    cleanup = {}
    try:
        script = session.create_script(script_source)
        script.on('message', receive)
        script.load()
        if not ready.wait(10):
            raise RuntimeError('instrumentation did not report ready: ' + repr(events[:3]))
        time.sleep(args.seconds)
    finally:
        if script is not None:
            try:
                cleanup['script'] = script.exports_sync.stop()
                script.unload()
                cleanup['unloaded'] = True
            except Exception as error:
                cleanup['script_error'] = str(error)
        try:
            session.detach()
            cleanup['detached'] = True
        except Exception as error:
            cleanup['detach_error'] = str(error)
        report = {'schema': 'bloodroot.native_runtime_trace.v1',
                  'created_at': datetime.now(timezone.utc).isoformat(), 'process': metadata,
                  'profile': profile, 'config': config,
                  'script_sha256': hashlib.sha256(script_source.encode()).hexdigest(),
                  'script_source_path': str(source_output),
                  'requested_seconds': args.seconds, 'events': events, 'cleanup': cleanup,
                  'limitations': ['Interception temporarily changes code to observe calls, then removes the detours.',
                                  f"Creation capture is capped at {config['creation_limit']} calls.",
                                  'Object values are externally sampled every 100 ms, not atomically.',
                                  'No explicit game-memory writes, native calls, input injection or object creation.']}
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open('x', encoding='utf-8', newline='\n') as out:
            json.dump(report, out, ensure_ascii=True, indent=1)
            out.write('\n')
        print(json.dumps({'output': str(args.output), 'messages': len(events), 'cleanup': cleanup}))


if __name__ == '__main__':
    main()
