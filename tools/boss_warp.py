"""Sandbox-only Boss Door Test Warp (first-fight vs rematch) across all 11 Bosses.

Sets the source-audited story/rematch globals on the running sandboxed game(s),
reloads/travels to the Boss's gameplay resource via native GOLEVEL, and places the
player right outside the selected Boss door so graduation saves can test both
first-time encounters and rematches in minutes.

Strictly refuses any PID that does not belong to an active sandboxed launch.
Never modifies vanilla saves (data/*.sav), Blood root.exe, or Blood root.dat.
"""
import argparse
import json
from pathlib import Path
import queue
import struct
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import save_sandbox as sandbox
from tools.capture_evidence import process_metadata
from tools.gameplay_frames import match_live_frame
from tools.global_values import context as global_context, owner_chain, read_exact
from tools.launcher_model import candidate_pids
from tools.native_profile import DAT_SHA256, verify_native_profile
from tools.object_table import enumerate_table
from tools.windows_process import WindowsProcess

SCHEMA = 'bloodroot.boss_warp.v1'
WARP_TIMEOUT_SECONDS = 20.0

BOSS_WARP_CATALOG = (
    {
        'boss_id': 'rapier',
        'resource': 9,
        'label': 'R9 刺剑使 (刺剣使い)',
        'door_x': 2144,
        'door_y': 2240,
        'first_globals': {509: 0, 511: 0, 512: 0},
        'rematch_globals': {509: 3, 511: 1, 512: 8},
        'has_knockdown_rescue': False,
    },
    {
        'boss_id': 'mage',
        'resource': 9,
        'label': 'R9 魔法使 (魔法使い)',
        'door_x': 18320,
        'door_y': 4448,
        'first_globals': {534: 0, 535: 0, 536: 0},
        'rematch_globals': {534: 1, 535: 4, 536: 11},
        'has_knockdown_rescue': False,
    },
    {
        'boss_id': 'blood-knight',
        'resource': 10,
        'label': 'R10 鲜血骑士 (鮮血の騎士)',
        'door_x': 1392,
        'door_y': 308,
        'first_globals': {499: 0, 500: 0},
        'rematch_globals': {499: 4, 500: 1},
        'has_knockdown_rescue': True,
    },
    {
        'boss_id': 'succubus',
        'resource': 10,
        'label': 'R10 梦魔 (夢魔)',
        'door_x': 3392,
        'door_y': 496,
        'rematch_door': (3920, 312),  # Left of the rematch switch at (3986, 321).
        'first_globals': {499: 4, 500: 3, 504: 0},
        'rematch_globals': {499: 4, 500: 3, 504: 2},
        'has_knockdown_rescue': False,
    },
    {
        'boss_id': 'thief',
        'resource': 11,
        'label': 'R11 盗贼 (盗賊)',
        'door_x': 9376,
        'door_y': 1076,
        'first_globals': {559: 0},
        'rematch_globals': {559: 3},
        'has_knockdown_rescue': False,
    },
    {
        'boss_id': 'reaper',
        'resource': 12,
        'label': 'R12 死神 (死神)',
        'door_x': 2352,
        'door_y': 628,
        'first_globals': {519: 0, 520: 0},
        'rematch_globals': {519: 6, 520: 1},
        'has_knockdown_rescue': False,
    },
    {
        'boss_id': 'yuris-r13',
        'resource': 13,
        'label': 'R13 尤里斯初战 (ユリス)',
        'door_x': 14096,
        'door_y': 628,
        'first_globals': {524: 0, 526: 5},
        'rematch_globals': {524: 1, 526: 12},
        'has_knockdown_rescue': False,
    },
    {
        'boss_id': 'water-spirit',
        'resource': 13,
        'label': 'R13 水之精灵 (水の精霊)',
        'door_x': 30768,
        'door_y': 980,
        'first_globals': {564: 0},
        'rematch_globals': {564: 3},
        'has_knockdown_rescue': False,
    },
    {
        'boss_id': 'yuris-r14',
        'resource': 14,
        'label': 'R14 尤里斯决战 (ユリス)',
        'door_x': 17680,
        'door_y': 1140,
        'first_globals': {529: 0, 532: 7, 539: 1},
        'rematch_globals': {529: 1, 532: 50, 539: 1},
        'has_knockdown_rescue': False,
    },
    {
        'boss_id': 'queen-shadow',
        'resource': 14,
        'label': 'R14 女王之影 (女王の影)',
        'door_x': 17680,
        'door_y': 1140,
        'first_globals': {529: 0, 532: 50, 539: 0},
        'rematch_globals': {529: 1, 532: 50, 539: 1},
        'has_knockdown_rescue': False,
    },
    {
        'boss_id': 'bloated-root',
        'resource': 14,
        'label': 'R14 肥大腐根 (肥大腐根)',
        'door_x': 18944,
        'door_y': 3280,
        'first_globals': {569: 0},
        'rematch_globals': {569: 1},
        'has_knockdown_rescue': False,
    },
)

_BY_ID = {row['boss_id']: row for row in BOSS_WARP_CATALOG}


def boss_choices():
    """Return ordered (boss_id, label) tuples for the launcher selector."""
    return [(row['boss_id'], row['label']) for row in BOSS_WARP_CATALOG]


def warp_plan(boss_id, mode='first'):
    """Build an immutable warp plan for one Boss and mode ('first' or 'rematch')."""
    if boss_id not in _BY_ID:
        raise ValueError(f'unknown boss_id: {boss_id!r}')
    if mode not in ('first', 'rematch'):
        raise ValueError(f"mode must be 'first' or 'rematch', got {mode!r}")
    row = _BY_ID[boss_id]
    globals_map = dict(row['first_globals'] if mode == 'first' else row['rematch_globals'])
    door_x, door_y = row['door_x'], row['door_y']
    if mode == 'rematch':
        door_x, door_y = row.get('rematch_door', (door_x, door_y))
    return {
        'schema': SCHEMA,
        'boss_id': row['boss_id'],
        'label': row['label'],
        'mode': mode,
        'resource': row['resource'],
        'door_x': door_x,
        'door_y': door_y,
        'globals': {str(k): int(v) for k, v in globals_map.items()},
        'has_knockdown_rescue': bool(row['has_knockdown_rescue'] and mode == 'first'),
    }


def verify_sandbox_pids(pids, active_sandboxes):
    """Ensure every target PID belongs to an active isolated sandbox."""
    if not pids:
        raise ValueError('未提供任何沙盒游戏窗口 PID')
    allowed = {row['pid']: row for row in (active_sandboxes or ()) if isinstance(row, dict) and 'pid' in row}
    verified = []
    for raw in pids:
        pid = int(raw)
        if pid not in allowed:
            raise ValueError(f'拒绝操作非沙盒进程 PID {pid}：测试传送只允许用于通过启动器打开的独立沙盒窗口')
        verified.append(allowed[pid])
    return verified


def _live_game_processes():
    result = subprocess.run(
        ['tasklist', '/FI', 'IMAGENAME eq Blood root.exe', '/FO', 'CSV', '/NH'],
        capture_output=True, text=True, errors='replace', check=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    rows = []
    for pid in candidate_pids(result.stdout):
        try:
            with WindowsProcess(pid) as p:
                meta = p.metadata()
                rows.append((pid, meta['image_path'], meta.get('process_started_100ns')))
        except OSError:
            continue
    return rows


def _read_live_context(process, profile, game):
    from tools.fusion_runtime import discover_runheaders, scan_objects
    current = struct.unpack('<I', read_exact(process, profile['live_base'] + 0x9e5dc, 4))[0]
    candidates = [current] if current else []
    try:
        count, cap, array = struct.unpack('<iiI', read_exact(process, profile['live_base'] + 0x9e5f0, 12))
        if 1 <= count <= cap <= 64 and 0x10000 <= array < 0xFFFF0000:
            raw_apps = read_exact(process, array, count * 4)
            for (app,) in struct.iter_unpack('<I', raw_apps):
                if not (0x10000 <= app < 0xFFFF0000):
                    continue
                frame_ptr = struct.unpack('<I', read_exact(process, app + 0x1d8, 4))[0]
                if not (0x10000 <= frame_ptr < 0xFFFF0000):
                    continue
                rh_ptr = struct.unpack('<I', read_exact(process, frame_ptr + 0x7c, 4))[0]
                if 0x10000 <= rh_ptr < 0xFFFF0000 and rh_ptr not in candidates:
                    candidates.append(rh_ptr)
    except (ValueError, OSError, struct.error):
        pass
    for rh in candidates:
        try:
            pool = enumerate_table(process, rh)
            if pool['context_stable'] and all(sum(r['oi'] == oi for r in pool['objects']) == 1 for oi in (122, 937)):
                frame, _, _ = match_live_frame(process, rh, game)
                body = next(r for r in pool['objects'] if r['oi'] == 122)
                visual = next(r for r in pool['objects'] if r['oi'] == 937)
                app = global_context(process, rh)['app']
                owner = owner_chain(process, app)[-1]['app']
                return {'rh': rh, 'frame': struct.unpack('<I', read_exact(process, rh + 0x1c, 4))[0],
                        'resource': frame['index'], 'body': body, 'visual': visual, 'global_owner': owner}
        except (ValueError, OSError, struct.error):
            pass
    for item in discover_runheaders(process, scan_objects(process), require_native_table=True):
        rh = item['runhdr']
        try:
            pool = enumerate_table(process, rh)
            if not pool['context_stable'] or any(sum(r['oi'] == oi for r in pool['objects']) != 1 for oi in (122, 937)):
                continue
            frame, _, _ = match_live_frame(process, rh, game)
            body = next(r for r in pool['objects'] if r['oi'] == 122)
            visual = next(r for r in pool['objects'] if r['oi'] == 937)
            app = global_context(process, rh)['app']
            owner = owner_chain(process, app)[-1]['app']
            return {'rh': rh, 'frame': struct.unpack('<I', read_exact(process, rh + 0x1c, 4))[0],
                    'resource': frame['index'], 'body': body, 'visual': visual, 'global_owner': owner}
        except (ValueError, OSError, struct.error):
            continue
    raise ValueError('找不到正在运行的游戏地图上下文，请确保窗口已读档进入可玩地图')


def _run_warp_phase(pid, cfg, expected_kind):
    import frida
    source = (
        'const CONFIG=' + json.dumps(cfg, allow_nan=False) + ';\n'
        + (ROOT / 'tools/native_event_core.js').read_text(encoding='utf-8') + '\n'
        + (ROOT / 'tools/native_boss_warp.js').read_text(encoding='utf-8')
    )
    session = frida.get_local_device().attach(pid)
    script = None
    try:
        script = session.create_script(source)
        messages = queue.Queue()
        script.on('message', lambda msg, _data: messages.put_nowait(msg))
        script.load()
        deadline = time.monotonic() + WARP_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            try:
                msg = messages.get(timeout=0.1)
            except queue.Empty:
                continue
            payload = msg.get('payload') if isinstance(msg, dict) else None
            kind = payload.get('kind') if isinstance(payload, dict) else None
            if kind == expected_kind:
                return payload
            if kind == 'boss_warp_failed':
                raise ValueError('Boss 传送脚本失败：' + str(payload.get('error')))
            if msg.get('type') == 'error':
                raise ValueError('Boss 传送脚本异常：' + str(msg.get('description') or msg))
        raise ValueError(f'Boss 传送阶段 {cfg["phase"]} 超时未响应')
    finally:
        if script is not None:
            try:
                script.unload()
            except Exception:
                pass
        try:
            session.detach()
        except Exception:
            pass


def warp_process(pid, boss_id, mode='first', active_sandboxes=None, root=ROOT):
    """Apply Boss story/rematch globals, reload target frame, and place player outside Boss door."""
    from coop.static_profile import get_static_game
    if active_sandboxes is None:
        active_sandboxes = sandbox.load_active_sandboxes(_live_game_processes(), root=root)
    verify_sandbox_pids([pid], active_sandboxes)
    plan = warp_plan(boss_id, mode)
    game = get_static_game(root / 'Blood root.dat', DAT_SHA256)
    with WindowsProcess(pid) as process:
        meta = process_metadata(process)
        profile = verify_native_profile(process, meta)
        ctx = _read_live_context(process, profile, game)
        old_rh = ctx['rh']
        old_body_gen = ctx['body']['creation_id']
        old_body_slot = ctx['body']['num']
        jump_cfg = {
            'phase': 'jump',
            'boss_id': plan['boss_id'],
            'mode': plan['mode'],
            'resource': plan['resource'],
            'door_x': plan['door_x'],
            'door_y': plan['door_y'],
            'globals': plan['globals'],
            'runheader': ctx['rh'],
            'frame': ctx['frame'],
            'global_owner': ctx['global_owner'],
        }
        _run_warp_phase(pid, jump_cfg, 'boss_warp_jumped')
        jump_started = time.monotonic()
        time.sleep(0.12)
        deadline = jump_started + WARP_TIMEOUT_SECONDS
        new_ctx = None
        while time.monotonic() < deadline:
            try:
                candidate = _read_live_context(process, profile, game)
                if candidate['resource'] == plan['resource']:
                    reloaded = (
                        ctx['resource'] != plan['resource']
                        or candidate['rh'] != old_rh
                        or candidate['body']['creation_id'] != old_body_gen
                        or candidate['body']['num'] != old_body_slot
                        or (time.monotonic() - jump_started) >= 0.8
                    )
                    if reloaded:
                        new_ctx = candidate
                        break
            except (ValueError, OSError, struct.error):
                pass
            time.sleep(0.08)
        if new_ctx is None:
            raise ValueError(f'等待切换到地图 R{plan["resource"]} 超时')
        place_cfg = {
            'phase': 'place',
            'boss_id': plan['boss_id'],
            'mode': plan['mode'],
            'resource': plan['resource'],
            'door_x': plan['door_x'],
            'door_y': plan['door_y'],
            'globals': plan['globals'],
            'runheader': new_ctx['rh'],
            'frame': new_ctx['frame'],
            'global_owner': new_ctx['global_owner'],
            'body': new_ctx['body'],
            'visual': new_ctx['visual'],
        }
        placed = _run_warp_phase(pid, place_cfg, 'boss_warp_placed')
    return {
        'pid': pid,
        'boss_id': plan['boss_id'],
        'label': plan['label'],
        'mode': plan['mode'],
        'resource': plan['resource'],
        'door_x': placed['x'],
        'door_y': placed['y'],
        'has_knockdown_rescue': plan['has_knockdown_rescue'],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--list', action='store_true', help='Print available Boss warp targets as JSON')
    parser.add_argument('--boss', choices=sorted(_BY_ID), help='Target Boss ID')
    parser.add_argument('--mode', choices=('first', 'rematch'), default='first')
    parser.add_argument('--pids', help='Comma-separated sandboxed Blood root.exe PIDs')
    args = parser.parse_args()
    if args.list:
        print(json.dumps(list(BOSS_WARP_CATALOG), ensure_ascii=False, indent=2))
        return
    if not args.boss or not args.pids:
        parser.error('--boss and --pids are required unless --list is set')
    pids = [int(part.strip()) for part in args.pids.split(',') if part.strip()]
    active = sandbox.load_active_sandboxes(_live_game_processes(), root=ROOT)
    verify_sandbox_pids(pids, active)
    results = [warp_process(pid, args.boss, args.mode, active_sandboxes=active, root=ROOT) for pid in pids]
    print(json.dumps({'ok': True, 'boss_id': args.boss, 'mode': args.mode, 'results': results}, ensure_ascii=False))


if __name__ == '__main__':
    main()
