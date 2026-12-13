"""Create an isolated native client experiment: shared assets, private save/config.

Hard links are only for the unchanged EXE/DAT/Modules. Never modify these assets
through either path. Mutable data and screenshots use independent directories.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
from datetime import datetime, timezone


def prepare(source, destination):
    source,destination=Path(source).resolve(),Path(destination).resolve()
    if destination.exists():raise ValueError('client test directory already exists')
    if source==destination or source not in destination.parents:
        raise ValueError('client test must be a new directory inside this workspace')
    from tools.global_values import EXE_SHA256
    from tools.native_profile import DAT_SHA256
    from tools.capture_evidence import sha256_file
    for name,expected in [('Blood root.exe',EXE_SHA256),('Blood root.dat',DAT_SHA256)]:
        if sha256_file(source/name)!=expected:
            raise ValueError('unsupported source game assets')
    files=[source/'Blood root.exe',source/'Blood root.dat',*(source/'Modules').rglob('*')]
    destination.mkdir(parents=True)
    linked=[]
    for original in files:
        if not original.is_file():continue
        if source not in original.resolve().parents:raise ValueError('asset link escapes workspace')
        relative=original.relative_to(source);target=destination/relative
        target.parent.mkdir(parents=True,exist_ok=True)
        os.link(original,target);linked.append(str(relative))
    shutil.copytree(source/'data',destination/'data')
    (destination/'ss').mkdir()
    manifest={'schema':'bloodroot.isolated_client_game.v1','created_at':datetime.now(timezone.utc).isoformat(),
        'source':str(source),'destination':str(destination),'linked_immutable_assets':linked,
        'private_data':[{ 'file':str(p.relative_to(destination)),
            'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in (destination/'data').rglob('*') if p.is_file()],
        'warning':'EXE/DAT/Modules are shared hard links. Never edit them through this test directory.'}
    (destination/'isolation.json').write_text(json.dumps(manifest,indent=1),encoding='utf8')
    return manifest


def main():
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    result=prepare(Path(__file__).resolve().parents[1],args.output)
    print(json.dumps({'output':result['destination'],'assets':len(result['linked_immutable_assets']),
        'private_data_files':len(result['private_data'])}))


if __name__=='__main__':main()
