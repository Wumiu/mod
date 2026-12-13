"""Verify P2 progression in an owned hidden x86 helper. Never attaches to a game."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.event_capsule import extract_set_lives,extract_add_global_index
from tools.character_profile import compile_profile
from tools.fusion_chunks import GameFile
from tools.purification_profile import compile_profile as purification_profile


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    if args.output.exists():parser.error('refuse to overwrite retained evidence')
    graph=json.loads((ROOT/'_dev/verification/native-main-and-child-event-scopes-20261028-v2.json').read_text())['graph']
    with GameFile(ROOT/'Blood root.dat')as game:
        frame=next(game.frames([9]));profile=compile_profile(frame,graph);purification=purification_profile(frame,graph)
    state=json.loads((ROOT/'_dev/verification/character-growth-20261028-v2/readonly-state.json').read_text())['state']
    source='\n'.join((ROOT/'tools'/name).read_text(encoding='utf-8')for name in ['native_event_core.js','native_event_capsule.js','character_core.js','native_character.js'])
    source+='\nconst PROFILE='+json.dumps(profile)+';\nconst CHECKPOINT='+json.dumps({'schema':'bloodroot.character.v1','state':state,'requests':[]})+';\n'
    source+='const PURIFICATION_PROFILE='+json.dumps(purification)+';\n'
    capsule=extract_set_lives(ROOT/'Blood root.exe')
    source+='const LIVES_CAPSULE='+json.dumps(capsule)+';\nconst SKILL_CAPSULE='+json.dumps(extract_add_global_index(ROOT/'Blood root.exe'))+';\n'+(ROOT/'tools/character_native_fixture.js').read_text(encoding='utf-8')
    import frida
    helper=subprocess.Popen([str(Path(os.environ['SystemRoot'])/'SysWOW64/cmd.exe'),'/d','/q','/c','pause'],
        stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
    session=script=None;events=[]
    try:
        session=frida.get_local_device().attach(helper.pid);script=session.create_script(source)
        script.on('message',lambda message,data:events.append(message));script.load()
        passed=any(e.get('payload',{}).get('kind')=='native_character_verified'for e in events)and not any(e.get('type')=='error'for e in events)
        report={'schema':'bloodroot.native_character_proof.v1','created_at':datetime.now(timezone.utc).isoformat(),
            'passed':passed,'game_process_attached':False,'game_launched':False,'events':events,
            'source_sha256':hashlib.sha256(source.encode()).hexdigest(),'capsule':{k:v for k,v in capsule.items()if k!='bytes'},
            'limits':['Owned helper proves private numerical writes and original life-slot ABI, not live menu rendering or gameplay.']}
        args.output.parent.mkdir(parents=True,exist_ok=True)
        with args.output.open('x',encoding='utf-8')as out:json.dump(report,out,indent=2)
        print(json.dumps({'output':str(args.output),'passed':passed,'events':events}))
        if not passed:raise RuntimeError('native character fixture failed')
    finally:
        if script:script.unload()
        if session:session.detach()
        if helper.poll()is None:
            helper.stdin.write(b'\n');helper.stdin.flush()
            try:helper.wait(timeout=5)
            except subprocess.TimeoutExpired:helper.terminate();helper.wait(timeout=5)
        helper.stdin.close()


if __name__=='__main__':main()
