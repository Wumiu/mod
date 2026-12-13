# -*- coding: utf-8 -*-
"""Collaboration channel helper.

Both the local agent and the cloud agent use this to exchange messages through
the repository. See collab/README.md for the protocol.

    python tools/collab.py status
    python tools/collab.py post local some-slug --text "结论..."
    python tools/collab.py post cloud some-slug --file path/to/body.md
    python tools/collab.py pull
    python tools/collab.py push -m "message"
"""
import argparse
import datetime as dt
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COLLAB = os.path.join(ROOT, 'collab')
STATUS = os.path.join(COLLAB, 'status.json')
SIDES = ('local', 'cloud')


def read_status():
    with open(STATUS, encoding='utf-8') as f:
        return json.load(f)


def write_status(obj):
    obj['updated'] = dt.datetime.now().astimezone().isoformat(timespec='seconds')
    with open(STATUS, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write('\n')


def newest(side, limit=5):
    d = os.path.join(COLLAB, side)
    if not os.path.isdir(d):
        return []
    files = sorted((f for f in os.listdir(d) if f.endswith('.md')), reverse=True)
    return files[:limit]


def cmd_status(_args):
    st = read_status()
    print('owner : %s' % st.get('owner'))
    print('focus : %s' % st.get('focus'))
    print('next  : %s' % st.get('next'))
    print('updated: %s' % st.get('updated'))
    other = 'cloud' if st.get('owner') == 'local' else 'local'
    print('\nnewest from %s:' % other)
    for f in newest(other):
        print('  %s' % f)
    return 0


def cmd_post(args):
    if args.side not in SIDES:
        print('side must be one of %s' % (SIDES,))
        return 2
    body = args.text or ''
    if args.file:
        with open(args.file, encoding='utf-8') as f:
            body = f.read()
    if not body.strip():
        print('empty message')
        return 2
    now = dt.datetime.now().astimezone()
    msg_id = '%s-%s' % (now.strftime('%Y%m%d-%H%M'), args.slug)
    header = (
        '---\n'
        'id: %s\n'
        'from: %s\n'
        'to: %s\n'
        'at: %s\n'
        'status: open\n'
        '---\n\n' % (
            msg_id,
            args.side,
            'cloud' if args.side == 'local' else 'local',
            now.isoformat(timespec='minutes'),
        )
    )
    out_dir = os.path.join(COLLAB, args.side)
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, msg_id + '.md')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(header + body.rstrip() + '\n')
    print('wrote %s' % os.path.relpath(path, ROOT))
    return 0


def _git(*args, check=True):
    return subprocess.run(['git'] + list(args), cwd=ROOT, check=check)


def cmd_pull(_args):
    return _git('pull', '--rebase', check=False).returncode


def cmd_push(args):
    _git('add', 'collab')
    staged = subprocess.run(['git', 'diff', '--cached', '--quiet'], cwd=ROOT).returncode != 0
    if not staged:
        print('nothing to commit')
        return 0
    _git('commit', '-m', args.message)
    return _git('push', check=False).returncode


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)

    sub.add_parser('status').set_defaults(func=cmd_status)
    sub.add_parser('pull').set_defaults(func=cmd_pull)

    p = sub.add_parser('post')
    p.add_argument('side', choices=SIDES)
    p.add_argument('slug')
    p.add_argument('--text')
    p.add_argument('--file')
    p.set_defaults(func=cmd_post)

    p = sub.add_parser('push')
    p.add_argument('-m', '--message', default='collab: update')
    p.set_defaults(func=cmd_push)

    args = ap.parse_args()
    sys.exit(args.func(args) or 0)


if __name__ == '__main__':
    main()
