"""Package a clean, lightweight Mod-only patch archive for friend co-op testing.

Bundles only the co-op runtime (`coop/`, `tools/`), unified launcher (`启动联机.vbs`),
dependency list (`requirements-friend.txt`), and guides. Strictly excludes game
binaries (`Blood root.exe`, `Blood root.dat`, `Modules/`), vanilla saves
(`data/*.sav`), sandbox saves (`_mod_state/`), and logs (`_dev/`).
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ''):
    sys.path.insert(0, str(ROOT))

ROOT_FILES = (
    '一键安装.bat',
    '启动联机.vbs',
    '一键导出日志.bat',
    'MOD玩之前读我！！！！！使用须知.txt',
    'requirements-friend.txt',
    'README.md',
    'CONTRIBUTING.md',
    'LICENSE',
)
REQUIRED_RUNTIME = (
    'coop/remote_agent.py',
    'coop/tunnel_tls.py',
    'tools/frp_tunnel.py',
    'tools/invite_code.py',
    'tools/coop_launcher.py',
    'tools/launch_sandboxed_game.py',
    'tools/native_role_trial.js',
    'tools/remote_role_agent.py',
    'tools/run_original_role_trial.py',
    'tools/runtime_probe.py',
    'tools/select-python.ps1',
    'tools/start_coop.ps1',
    'tools/install_coop.ps1',
    'tools/collect_logs.py',
    'tools/data/enemy_families.json',
    'tools/data/reward_inventory.json',
)

DIR_PATTERNS = (
    ('coop', ('*.py',)),
    ('tools', ('*.py', '*.js', '*.c', '*.ps1')),
    ('tools/data', ('*.json',)),
)

FORBIDDEN_NAMES = frozenset({
    'blood root.exe',
    'blood root.dat',
})


def collect_entries(root=ROOT):
    base = Path(root).resolve()
    missing = [name for name in (*ROOT_FILES, *REQUIRED_RUNTIME) if not (base / name).is_file()]
    if missing:
        raise FileNotFoundError('missing required patch files: ' + ', '.join(missing))
    entries = []
    seen = set()
    for name in ROOT_FILES:
        path = base / name
        seen.add(name)
        entries.append((name, path))
    for folder, patterns in DIR_PATTERNS:
        sub = base / folder
        if not sub.is_dir():
            continue
        for pat in patterns:
            for path in sorted(sub.glob(pat)):
                if not path.is_file():
                    continue
                rel = path.relative_to(base).as_posix()
                if rel in seen:
                    continue
                if path.name.lower() in FORBIDDEN_NAMES or path.suffix.lower() == '.sav':
                    raise ValueError('refusing to bundle protected game/save file: ' + rel)
                seen.add(rel)
                entries.append((rel, path))
    entries.sort(key=lambda item: item[0])
    for rel, path in entries:
        if path.resolve() != path:
            raise ValueError('refusing to bundle a linked file: ' + rel)
    return entries


def build_patch_zip(output_path, root=ROOT, dry_run=False, frp_endpoint=None):
    entries = collect_entries(root=root)
    preset = None
    if frp_endpoint is not None:
        from tools.frp_tunnel import public_address
        preset = (public_address(frp_endpoint) + '\n').encode('ascii')
    def build_manifest(archive=None):
        manifest = []
        for rel, path in entries:
            raw = path.read_bytes()
            if archive is not None:
                archive.writestr(rel, raw)
            manifest.append({'path': rel, 'size': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()})
        if preset is not None:
            if archive is not None:
                archive.writestr('SakuraFRP.txt', preset)
            manifest.append({'path': 'SakuraFRP.txt', 'size': len(preset), 'sha256': hashlib.sha256(preset).hexdigest()})
        return manifest

    if dry_run:
        manifest = build_manifest()
    else:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.patch-', dir=out.parent) as work:
            pending = Path(work) / 'patch.zip'
            with zipfile.ZipFile(pending, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
                manifest = build_manifest(archive)
            pending.replace(out)
    return {
        'schema': 'bloodroot.mod_patch_bundle.v1',
        'file_count': len(manifest),
        'total_bytes': sum(row['size'] for row in manifest),
        'output': None if dry_run else str(Path(output_path)),
        'entries': manifest,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / '_dist' / 'BloodRoot-Coop-ModPatch.zip')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--frp-endpoint', help='Optional public host:port for this private friend bundle only')
    args = parser.parse_args()
    summary = build_patch_zip(args.output, root=ROOT, dry_run=args.dry_run, frp_endpoint=args.frp_endpoint)
    print(json.dumps({
        'ok': True,
        'dry_run': args.dry_run,
        'file_count': summary['file_count'],
        'total_bytes': summary['total_bytes'],
        'output': summary['output'],
    }, ensure_ascii=False))


if __name__ == '__main__':
    main()
