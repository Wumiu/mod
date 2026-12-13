"""Pure decisions for the new no-terminal trial launcher.

The launcher writes control.json itself; the operator never edits it. Every
model function here is testable without a window, a game process or a network
socket.
"""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time

from coop.cleanup import CleanupFault, evaluate, verify_restoration
from tools import entry_gate
from tools import save_sandbox as sandbox
from tools.launcher_model import expected_game, select_game

ROOT = Path(__file__).resolve().parents[1]
TRIAL = ROOT / 'tools' / 'run_original_role_trial.py'
PHASES = ('original', 'shared', 'stop')
TRAVEL = 'native travel'


def validate_options(seconds, max_targets, flags):
    if type(seconds) is not int or not (seconds == 0 or 30 <= seconds <= 3600):
        raise ValueError('联机时长必须为 0（不限）或 30 至 3600 秒。')
    if type(max_targets) is not int or not 0 <= max_targets <= 4096:
        raise ValueError('共享目标数量必须为 0（全部已验证目标）或 1 至 4096。')
    if not isinstance(flags, dict) or set(flags) - {'allow_death', 'absorption_proof', 'client_npc_attacks', 'enemy_lifecycle', 'all_enemy_families', 'dual_target', 'world_facts', 'boss_bars', 'encounter_events', 'enemy_attack_replay'}:
        raise ValueError('unknown trial flag')
    if any(type(value) is not bool for value in flags.values()):
        raise ValueError('trial flags must be booleans')
    if flags.get('absorption_proof') and not flags.get('allow_death'):
        raise ValueError('吸收验证必须同时启用死亡试验。')
    if flags.get('enemy_attack_replay') and flags.get('client_npc_attacks'):
        raise ValueError('主机下发敌弹时必须关闭二号本地敌人开火。')
    return True


def delete_coop_slot(coop_slot, root=None):
    """Remove one co-op slot's sidecar files. The original save is never a candidate."""
    if coop_slot not in ('1', '2', '3', '4'):
        raise ValueError('联机存档位必须为 1、2、3 或 4。')
    root = Path(root) if root is not None else ROOT
    state = (root / '_mod_state').resolve()
    coop = root / '_mod_state' / 'coop'
    folders = (
        (coop / 'profiles', ('profile-%s.json' % coop_slot, 'profile-%s.json.*' % coop_slot)),
        (coop, ('world-%s.sqlite3' % coop_slot, 'world-%s.sqlite3-*' % coop_slot)),
        (root / '_mod_state' / 'characters', ('player2-%s.json' % coop_slot, 'player2-%s.json.*' % coop_slot)),
    )
    removed, seen = [], set()
    for folder, patterns in folders:
        if not folder.is_dir():
            continue
        matches = []
        for pattern in patterns:
            matches.extend(folder.glob(pattern))
        for path in matches:
            if not path.is_file():
                continue
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            if resolved != state and state not in resolved.parents:
                raise ValueError('refusing to delete a file outside co-op state')
            if resolved.suffix.lower() == '.sav' or resolved.name.lower() == 'save.sav':
                raise ValueError('refusing to delete the original save')
            path.unlink()
            removed.append(str(resolved))
    return sorted(removed)


def persistence_options(coop_slot='1', root=None, original_save=None):
    """Bind a co-op slot to the existing original save without writing that save."""
    root = Path(root) if root is not None else ROOT
    if coop_slot not in ('1', '2', '3', '4'):
        raise ValueError('联机存档位必须为 1、2、3 或 4。')
    original_save = Path(original_save) if original_save is not None else None
    if original_save is None:
        # The co-op tree may sit inside the game dir (game/mod + game/data) or
        # be the game dir itself (mod/data). Prefer whichever layout exists.
        for candidate in (root.parent / 'data' / 'save.sav', root / 'data' / 'save.sav'):
            if candidate.is_file():
                original_save = candidate
                break
    if original_save is None or not original_save.is_file():
        raise ValueError('未找到原版存档：%s；默认位置是游戏目录 data/save.sav。联机助手不会创建或修改它。'
                         % (root.parent / 'data' / 'save.sav'))
    return {'state_root': str(root), 'original_save': str(original_save),
            'coop_slot': coop_slot, 'original_save_slot': '1'}


def build_trial_command(python, host_pid, client_pid, folder, seconds, max_targets=0, flags=None,
                        persistence=None, remote=None, checkpoint_minutes=10, sync_mode='guest',
                        auto_shared=False, coop_save=None, enemy_hp_scale=2, frp=False):
    flags = flags or {}
    validate_options(seconds, max_targets, flags)
    if sync_mode not in ('guest', 'shared', 'coop'):
        raise ValueError('剧情同步模式必须为 guest、shared 或 coop。')
    if enemy_hp_scale not in (1, 2):
        raise ValueError('敌怪血量倍率必须为 1 或 2。')
    if type(checkpoint_minutes) is not int or not 1 <= checkpoint_minutes <= 60:
        raise ValueError('自动存档间隔必须为 1 至 60 分钟。')
    if type(host_pid) is not int or host_pid < 1 or (remote is None and (type(client_pid) is not int or client_pid < 1)):
        raise ValueError('未找到对应的游戏窗口。')
    if frp and (not isinstance(remote, dict) or remote.get('listen') != '127.0.0.1'):
        raise ValueError('Sakura FRP 房间应监听 127.0.0.1。')
    if remote is not None:
        if not isinstance(remote, dict) or set(remote) != {'listen', 'port', 'join_code'}:
            raise ValueError('远程主机参数不完整。')
        if not isinstance(remote['listen'], str) or not remote['listen'].strip():
            raise ValueError('远程监听地址不能为空。')
        if type(remote['port']) is not int or not 1 <= remote['port'] <= 65535:
            raise ValueError('远程端口必须为 1 至 65535。')
        join_code = remote['join_code'].strip() if isinstance(remote['join_code'], str) else ''
        if not 8 <= len(join_code) <= 256 or any(char.isspace() for char in join_code):
            raise ValueError('远程加入码必须为 8 至 256 个字符。')
    folder = Path(folder)
    command = [str(python), '-u', str(TRIAL), '--host-pid', str(host_pid),
               '--rediscover', '--seconds', str(seconds),
               '--max-targets', str(max_targets),
               '--checkpoint-seconds', str(checkpoint_minutes * 60), '--output', str(folder)]
    if remote is None:
        command += ['--client-pid', str(client_pid)]
    else:
        command += ['--remote-client', '--remote-listen', remote['listen'],
                    '--remote-port', str(remote['port'])]
        command += ['--frp-tls'] if frp else ['--remote-join-code=' + join_code]
    for name, flag in (('allow_death', '--allow-death'), ('absorption_proof', '--absorption-proof'),
                       ('client_npc_attacks', '--client-npc-attacks'),
                       ('enemy_lifecycle', '--enemy-lifecycle'),
                       ('all_enemy_families', '--all-enemy-families'),
                       ('dual_target', '--dual-target'),
                       ('world_facts', '--world-facts'),
                       ('boss_bars', '--boss-bars'),
                       ('encounter_events', '--encounter-events'),
                       ('enemy_attack_replay', '--enemy-attack-replay')):
        if flags.get(name): command.append(flag)
    # The UI requests absorption on a best-effort basis. A map without the
    # source-audited chain must remain playable; strict CLI proofs stay fatal.
    if flags.get('absorption_proof'): command.append('--absorption-optional')
    if auto_shared: command.append('--auto-shared')
    command += ['--sync-mode', sync_mode]
    if enemy_hp_scale != 2:
        command += ['--enemy-hp-scale', str(enemy_hp_scale)]
    if persistence is not None:
        required = {'state_root', 'original_save', 'coop_slot', 'original_save_slot'}
        if not isinstance(persistence, dict) or set(persistence) != required:
            raise ValueError('双人独立存档参数不完整。')
        if any(not isinstance(persistence[name], (str, os.PathLike)) or not str(persistence[name]).strip()
               for name in ('state_root', 'original_save')):
            raise ValueError('双人独立存档路径不能为空。')
        if any(persistence[name] not in ('1', '2', '3', '4')
               for name in ('coop_slot', 'original_save_slot')):
            raise ValueError('存档位必须为 1、2、3 或 4。')
        for name, flag in (('state_root', '--state-root'), ('coop_slot', '--coop-slot'),
                           ('original_save', '--original-save'),
                           ('original_save_slot', '--original-save-slot')):
            command += [flag, str(persistence[name])]
    if coop_save is not None:
        if not isinstance(coop_save, dict):
            raise ValueError('联机存档参数无效。')
        unknown = set(coop_save) - {'root', 'slot', 'load_mode', 'client_mode', 'restore_source', 'auto_backup_seconds', 'host_sandbox_dir'}
        if unknown:
            raise ValueError('联机存档包含未知参数：' + ', '.join(sorted(unknown)))
        cs_root = coop_save.get('root')
        cs_slot = coop_save.get('slot', '1')
        cs_load = coop_save.get('load_mode', 'none')
        cs_client_mode = coop_save.get('client_mode')
        cs_restore_source = coop_save.get('restore_source', 'official')
        cs_auto_backup = coop_save.get('auto_backup_seconds')
        if not isinstance(cs_root, (str, os.PathLike)) or not str(cs_root).strip():
            raise ValueError('联机存档根目录不能为空。')
        if cs_slot not in ('1', '2', '3', '4'):
            raise ValueError('联机存档位必须为 1、2、3 或 4。')
        if cs_load not in ('none', 'client', 'both'):
            raise ValueError('联机存档读取模式必须为 none、client 或 both。')
        if cs_client_mode is not None and cs_client_mode not in ('auto', 'resume_coop', 'personal', 'fresh'):
            raise ValueError('客机角色模式必须为 auto、resume_coop、personal 或 fresh。')
        if cs_restore_source not in ('official', 'latest_backup'):
            raise ValueError('联机恢复来源必须为 official 或 latest_backup。')
        if cs_auto_backup is not None and (type(cs_auto_backup) is not int or not (cs_auto_backup == 0 or 30 <= cs_auto_backup <= 3600)):
            raise ValueError('联机自动备份间隔必须为 0 或 30 至 3600 秒。')
        command += ['--coop-save-root', str(cs_root), '--coop-save-slot', cs_slot, '--coop-save-load', cs_load]
        if cs_client_mode is not None:
            command += ['--coop-client-mode', cs_client_mode]
        if cs_restore_source != 'official':
            command += ['--coop-restore-source', cs_restore_source]
        if cs_auto_backup is not None and cs_auto_backup != 180:
            command += ['--coop-auto-backup-seconds', str(cs_auto_backup)]
        host_dir = coop_save.get('host_sandbox_dir')
        if host_dir is not None and str(host_dir).strip():
            command += ['--host-sandbox-dir', str(host_dir)]
    return command


def new_folder(base=None, clock=None):
    base = Path(base) if base is not None else ROOT / '_dev' / 'role-trial'
    stamp = (clock or (lambda: datetime.now(timezone.utc)))().strftime('%Y%m%d-%H%M%S-%f')
    folder = base / ('ui-' + stamp)
    if folder.exists(): raise ValueError('launcher output folder already exists')
    folder.mkdir(parents=True, exist_ok=False)
    return folder


def trial_paths(session_folder):
    """Reserve launcher logs separately from the runner's fresh output folder."""
    session_folder = Path(session_folder)
    if not session_folder.is_dir():
        raise ValueError('launcher session folder is not available')
    output = session_folder / 'trial'
    if output.exists():
        raise ValueError('trial output already exists; previous evidence cannot be reused')
    return {'output': output, 'log': session_folder / 'launcher.log'}


def control_phase(folder, phase):
    if phase not in PHASES: raise ValueError('invalid trial phase')
    folder = Path(folder)
    if not folder.is_dir(): raise ValueError('trial folder is not available')
    target = folder / 'control.json'
    temporary = folder / ('control.' + str(os.getpid()) + '.pending')
    payload = json.dumps({'phase': phase}, ensure_ascii=True).encode('utf-8')
    with temporary.open('wb') as stream:
        stream.write(payload); stream.flush(); os.fsync(stream.fileno())
    for attempt in range(20):
        try:
            os.replace(temporary, target); return phase
        except PermissionError:
            if attempt == 19: raise
            time.sleep(0.01)
    return phase


def read_status(folder):
    path = Path(folder) / 'status.json'
    if not path.exists(): return None
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def can_start_shared(status):
    if not isinstance(status, dict) or status.get('phase') != 'original' or status.get('closing'):
        return False
    roles = status.get('roles') or {}
    if set(roles) != {'host', 'client'}: return False
    return all(isinstance(row, dict) and row.get('age_seconds', 99) < 2 for row in roles.values())


def detect_game_pids(processes, remote_host=False, root=None):
    """Resolve host/client PIDs using active sandbox records first, then legacy paths."""
    base = Path(root) if root is not None else ROOT
    rows = [(int(pid), Path(path)) for pid, path in (processes or ())]
    active = sandbox.load_active_sandboxes(rows, root=base)
    by_role = {}
    for row in active:
        by_role[row['role']] = row['pid']

    main_exe = (base / 'Blood root.exe').resolve()
    legacy_client = (base / '_dev/native-client-game/Blood root.exe').resolve()
    main_matches = [pid for pid, path in rows if path.resolve() == main_exe]
    legacy_matches = [pid for pid, path in rows if path.resolve() == legacy_client]

    host_pid = by_role.get('host')
    if host_pid is None:
        if root is None and not (not remote_host and len(main_matches) >= 2 and len(legacy_matches) != 1):
            host_pid = select_game('host', rows)
        else:
            if len(main_matches) != 1:
                if not remote_host and len(main_matches) >= 2 and len(legacy_matches) != 1:
                    raise ValueError(
                        '检测到 %d 个同路径游戏窗口（PID %s），且未使用本界面“启动主机游戏／启动二号游戏”开窗；请用本界面按钮启动以自动区分与隔离存档，或手动填入 PID。'
                        % (len(main_matches), '、'.join(str(p) for p in main_matches)))
                raise ValueError('请先打开游戏窗口（推荐使用上方“启动主机游戏／启动二号游戏”按钮），读取存档并进入实际地图；每种角色只保留一个窗口。')
            host_pid = main_matches[0]

    if remote_host:
        return {'host_pid': host_pid, 'client_pid': None,
                'host_sandboxed': 'host' in by_role, 'client_sandboxed': False}

    client_pid = by_role.get('client')
    if client_pid is None:
        if len(legacy_matches) == 1:
            client_pid = legacy_matches[0]
        else:
            remaining = [pid for pid in main_matches if pid != host_pid]
            if 'host' in by_role and len(remaining) == 1:
                client_pid = remaining[0]
            elif root is not None:
                raise ValueError('未找到二号游戏窗口；请点击“启动二号游戏”开启第二个独立存档窗口。')
            else:
                client_pid = select_game('client', rows)
    if host_pid == client_pid:
        raise ValueError('主机与二号不能使用同一个游戏窗口。')
    return {'host_pid': host_pid, 'client_pid': client_pid,
            'host_sandboxed': 'host' in by_role, 'client_sandboxed': 'client' in by_role}


def format_sandbox_summary(coop_slot, sync_mode, remote_host=False, root=None):
    info = sandbox.sandbox_summary(coop_slot, root=root)
    h_count = sum(1 for row in info['host']['files'] if row['name'].lower().endswith('.sav'))
    c_count = sum(1 for row in info['client']['files'] if row['name'].lower().endswith('.sav'))
    v_count = sum(1 for row in info['vanilla']['files'] if row['name'].lower().endswith('.sav'))
    if sync_mode == 'coop':
        from coop import coop_save
        cs = coop_save.slot_summary(coop_slot, root=root)
        if cs['error']:
            slot_note = '联机档读取异常（%s）' % cs['error']
        elif cs['exists']:
            p1_lv = '?' if cs['p1_level'] is None else str(cs['p1_level'])
            world_part = (cs['world_name'] + ' · ') if cs.get('world_name') else ''
            date_part = ''
            if isinstance(cs.get('saved_at'), str) and len(cs['saved_at']) >= 10:
                date_part = ' ' + cs['saved_at'][:10]
            if cs['has_p2']:
                p2_lv = '?' if cs['p2_level'] is None else str(cs['p2_level'])
                slot_note = '%s主机 Lv.%s / 客机 Lv.%s（第 %d 次保存%s）' % (
                    world_part, p1_lv, p2_lv, cs['revision'], date_part)
            else:
                slot_note = '%s已存主机 Lv.%s（客机待保存，第 %d 次保存%s）' % (
                    world_part, p1_lv, cs['revision'], date_part)
        else:
            slot_note = '尚无联机档记录（主机在石像存档时自动存入两人数据）'
        backup_parts = []
        if cs.get('auto_backup_count', 0) > 0:
            backup_parts.append('自动备份 %d/3' % cs['auto_backup_count'])
        if cs.get('latest_backup') and cs['latest_backup'].get('kind') == 'exit_backup':
            backup_parts.append('含退出恢复备份')
        backup_note = ('｜' + '·'.join(backup_parts)) if backup_parts else ''
        counts_note = ('主机 %d 档（原版 %d 档）' % (h_count, v_count) if remote_host
                       else '主机 %d 档 / 二号 %d 档（原版 %d 档）' % (h_count, c_count, v_count))
        return '联机档 %s｜%s%s｜%s｜世界进度随主机·客机默认在主机旁安全出生·客机存档仅存自身' % (
            coop_slot, slot_note, backup_note, counts_note)
    mode_label = '共同推图模式（同步剧情到客机）' if sync_mode == 'shared' else '做客模式（保护客机剧情）'
    if remote_host:
        return '联机档 %s（%s）｜主机已有 %d 个存档（原版 %d 个）｜原版只读隔离' % (
            coop_slot, mode_label, h_count, v_count)
    return '联机档 %s（%s）｜主机 %d 档 / 二号 %d 档（原版 %d 档）｜原版只读隔离' % (
        coop_slot, mode_label, h_count, c_count, v_count)


def persistence_text(status):
    if not isinstance(status, dict) or not isinstance(status.get('persistence'), dict):
        return '独立原生存档：等待联机助手状态。'
    value = status['persistence']
    if value.get('mode') == 'coop_slot':
        hp_tag = '·敌怪血量×%d' % (1 if value.get('enemy_hp_scale') == 1 else 2)
        prefix = '联机档 %s（世界进度随主机·客机默认在主机旁%s）' % (value.get('slot', '?'), hp_tag)
        if value.get('last_error'):
            return prefix + '：写入联机档失败：' + str(value['last_error'])
        host_saves = int(value.get('host_saves') or 0)
        client_saves = int(value.get('client_saves') or 0)
        auto_backups = int(value.get('auto_backups') or 0)
        parts = []
        if value.get('identity_mismatch'):
            parts.append('检测到新朋友身份，已保留原角色并在覆盖前自动备份旧档')
        if host_saves > 0:
            p1_lv = '?' if value.get('p1_level') is None else str(value['p1_level'])
            p2_lv = '?' if value.get('p2_level') is None else str(value['p2_level'])
            parts.append('主机已存 %d 次（已同步存入主机档与联机档双人数据：Lv.%s / Lv.%s）' % (host_saves, p1_lv, p2_lv))
        elif int(value.get('revision') or 0) > 0:
            parts.append('已有第 %d 次联机记录；主机游戏内存档时同时更新主机档与联机档两人数据' % int(value['revision']))
        else:
            parts.append('主机游戏内存档时同时存入主机档与联机档两人数据')
        if auto_backups > 0:
            parts.append('已自动备份 %d 次（独立于石像正式档）' % auto_backups)
        if client_saves > 0:
            parts.append('客机自身游戏存档已保存 %d 次（不改动联机档）' % client_saves)
        else:
            parts.append('客机存档仅存入客机自身游戏存档')
        return prefix + '：' + '；'.join(parts) + '。'
    if not value.get('enabled'):
        if value.get('mode') == 'native_sandbox':
            mode_name = '共同推图模式' if value.get('sync_mode') == 'shared' else '做客模式·保护客机剧情'
            return '独立原生存档（%s）：游戏内石像存档直接生效，原版存档零改动。' % mode_name
        return '双人独立存档：未启用。'
    prefix = '联机档 %s（P1／P2 各自加点、装备、背包）' % value.get('slot', '?')
    if value.get('last_error'):
        return prefix + '：保存错误：' + str(value['last_error'])
    if 'revision' in value:
        return prefix + '：自动保存已提交，代次 %s／revision %s。' % (
            value.get('generation', '?'), value['revision'])
    if value.get('restored'):
        return prefix + '：已找到旧档，等待两端原生恢复确认。'
    return prefix + '：等待双方角色齐全后创建新档。'


def format_user_error(raw):
    text = str(raw or '').strip()
    if not text:
        return ''
    low = text.lower()
    if 'remote client control connection lost' in low or 'remote connection lost' in low:
        return '与远程客机的网络连接已中断（超过重连超时）。'
    if 'wrong join code' in low or 'wrong_code' in low:
        return '加入码不正确，请核对房主当前邀请码后重试。'
    if 'incompatible' in low:
        return '两端游戏本体或 Mod 版本不一致，请确认使用相同补丁包。'
    if 'process-terminated' in low or 'trial process detached' in low:
        return '检测到游戏窗口已关闭。'
    if 'expected exactly one current gameplay context, found []' in low:
        return '请先在游戏窗口读档或选择 New Game，进入实际地图后再启动联机。'
    if 'acknowledgement timeout' in low:
        return '等待游戏恢复超时（游戏可能停留在标题画面或菜单中）；请关闭并重开游戏窗口后重试。'
    if 'unable to find method' in low or 'script is destroyed' in low or 'script has been destroyed' in low:
        return '游戏窗口在切图或关闭瞬间中断了脚本连接；请重开游戏窗口后重试。'
    if 'leaked mask journal' in low or 'mask recovery' in low:
        return '检测到上次异常中断残留的事件位，请关闭游戏窗口并用启动器按钮重新打开后再试。'
    return text


def status_text(status, running=True):
    if not running: return '联机已停止。'
    if not isinstance(status, dict): return '正在核对游戏与地图；请保持两个窗口在实际地图中。'
    if status.get('error'): return '联机错误：' + format_user_error(status['error'])
    phase = status.get('phase')
    remote_info = status.get('remote_agent') or {}
    if isinstance(remote_info, dict) and remote_info.get('reconnecting'):
        return '检测到远程客机网络闪断，正在保持当前世界等待自动重连（已恢复 %s 次）…' % remote_info.get('resumes', 0)
    travel = status.get('travel') or {}
    if travel:
        roles = '、'.join('主机' if role == 'host' else '二号' for role in sorted(travel))
        return '正在切换地图（持续会话保持）：%s恢复原生对象；TCP 与配对身份未断开。' % roles
    counts = status.get('counts') or {}
    targets = status.get('targets')
    if phase == 'original':
        return '已进入 original 阶段：两端确认角色后，点击“开始共享战斗”。'
    if phase == 'shared':
        features = status.get('features') or {}
        mode = '' if features.get('allow_death', True) else '；当前地图为非致死模式'
        return ('共享阶段：目标 %s 只，提交 %s 次，死亡 %s，尸体 %s，吸收 %s%s。'
                % (len(targets or []), counts.get('commits', 0), counts.get('deaths', 0),
                   counts.get('corpses', 0), counts.get('absorption_applied', 0), mode))
    if phase == 'stop':
        return '正在恢复游戏；请保持实际地图运行。'
    return '阶段：' + str(phase)


def cleanup_verdict(folder, child_running=False):
    folder = Path(folder)
    result = folder / 'result.json'
    if child_running:
        return {'state': 'pending', 'message': '等待原生清理完成。'}
    if not result.exists():
        startup = folder / 'startup.json'
        try:
            proof = json.loads(startup.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            proof = None
        if (isinstance(proof, dict) and proof.get('schema') == 'bloodroot.trial_startup.v1'
                and proof.get('stage') in ('preflight', 'prepared', 'preflight_failed')
                and proof.get('native_attach_attempted') is False
                and isinstance(proof.get('trial'), str) and len(proof['trial']) == 32
                and all(c in '0123456789abcdef' for c in proof['trial'])):
            return {'state': 'not_attached', 'message': '启动在接入游戏前结束，可以修正后重试。',
                    'detail': startup_failure_detail(folder)}
        return {'state': 'unknown', 'message': '没有找到 result.json；不能据此重新开始。'}
    try:
        data = json.loads(result.read_text(encoding='utf-8'))
        evaluate(data)
        return {'state': 'clean', 'message': '清理已确认：owned_remaining=0，事件位与血量已恢复。',
                'report': data}
    except CleanupFault as fault:
        cleanup_state = data.get('cleanup_state') if isinstance(data, dict) else None
        exited_roles = [r for r in ((cleanup_state or {}).get('exited_roles') or ()) if r in ('host', 'client')]
        remote_disconnected = bool((cleanup_state or {}).get('remote_disconnected'))
        if (isinstance(cleanup_state, dict) and cleanup_state.get('state') == 'clean'
                and not cleanup_state.get('blocked') and (exited_roles or remote_disconnected)):
            surviving = tuple(
                r for r in ('host', 'client')
                if r not in exited_roles and not (r == 'client' and remote_disconnected)
            )
            try:
                if surviving:
                    verify_restoration({**data, 'detached': {}}, roles=surviving, require_fields=True)
            except CleanupFault as cleanup_fault:
                return {'state': 'blocked', 'code': cleanup_fault.code,
                        'message': format_user_error(cleanup_fault), 'raw_message': str(cleanup_fault)}
            if remote_disconnected:
                msg = '远程客机已断开连接，本机房主端已安全清理恢复，可随时重新启动联机等待好友。'
                reason = 'remote_disconnected'
            else:
                labels = '、'.join('主机' if r == 'host' else '二号' for r in exited_roles)
                msg = '检测到%s游戏窗口已关闭，其余窗口已安全清理恢复；重新打开游戏窗口后即可再次启动联机。' % labels
                reason = 'process_exited'
            return {'state': 'clean_error', 'reason': reason, 'exited_roles': exited_roles,
                    'remote_disconnected': remote_disconnected, 'message': msg,
                    'session_error': format_user_error(data.get('error')) or msg, 'report': data}
        if fault.code == 'native_error':
            try:
                verify_restoration(data, require_fields=True)
            except CleanupFault as cleanup_fault:
                return {'state': 'blocked', 'code': cleanup_fault.code,
                        'message': format_user_error(cleanup_fault), 'raw_message': str(cleanup_fault)}
            return {'state': 'clean_error', 'message': '联机运行失败，但两端清理已确认，可以修正后重试。',
                    'session_error': format_user_error(data.get('error')), 'report': data}
        return {'state': 'blocked', 'code': fault.code, 'message': format_user_error(fault), 'raw_message': str(fault)}
    except ValueError as error:
        return {'state': 'blocked', 'code': 'invalid_report', 'message': format_user_error(error), 'raw_message': str(error)}


def startup_failure_detail(folder):
    folder = Path(folder)
    for path in (folder.parent / 'launcher.log', folder / 'launcher.log'):
        try:
            # Only the tail is useful, and a runaway helper must not grow UI RAM.
            with path.open('rb') as stream:
                stream.seek(max(0, path.stat().st_size - 8192))
                lines = stream.read(8192).decode('utf-8', errors='replace').splitlines()
            lines = [line.strip() for line in lines if line.strip()]
            if lines:
                return format_user_error(lines[-1][:1600])
        except OSError:
            continue
    return '尚未产生原生接入记录；详见本轮启动日志。'


def merge_launcher_evidence(session_folder):
    """Merge launcher evidence after the coordinator has exited.

    The coordinator remains the sole writer of trial/events.jsonl while it is
    alive. This post-exit merge avoids competing writers and never participates
    in native cleanup. Any failure is returned and recorded as incomplete
    evidence rather than changing the child's cleanup verdict.
    """
    from coop.event_log import TrialEventLog
    session_folder = Path(session_folder)
    folder = session_folder / 'trial'
    source = session_folder / 'launcher-events.jsonl'
    target = folder / 'events.jsonl'
    if not source.exists() or not target.exists():
        return {'merged': 0, 'evidence_incomplete': not source.exists()}
    try:
        startup = json.loads((folder / 'startup.json').read_text(encoding='utf-8'))
        log = TrialEventLog(target, startup['trial'], append=True)
        merged = log.ingest(source)
        result = {'merged': merged, 'evidence_incomplete': log.evidence_incomplete,
                  'last_write_error': log.last_write_error}
        summary = TrialEventLog.summarize_file(target, startup['trial'])
        summary['launcher_merge'] = result
        temporary = folder / 'summary.json.pending'
        temporary.write_text(json.dumps(summary, ensure_ascii=True, allow_nan=False, indent=1), encoding='utf-8')
        os.replace(temporary, folder / 'summary.json')
        return result
    except (OSError, ValueError, TypeError, KeyError) as error:
        return {'merged': 0, 'evidence_incomplete': True, 'last_write_error': str(error)}


def travel_follow(verdict, attempts_left=None):
    """Only a clean native-travel ending may auto-continue; None means unlimited."""
    if not isinstance(verdict, dict) or verdict.get('state') != 'clean':
        return False
    if attempts_left is not None and attempts_left < 1:
        return False
    report = verdict.get('report') or {}
    if report.get('error') is not None: return False
    reasons = {row.get('reason') for row in (report.get('completions') or {}).values()
               if isinstance(row, dict)}
    return TRAVEL in reasons


def gate(processes=()):
    return entry_gate.assert_entry('tools/coop_launcher.py', processes=processes, root=ROOT)


def build_boss_warp_command(python_executable, boss_id, mode, pids, root=ROOT):
    """Build the subprocess command to invoke sandbox-only Boss door test warp."""
    from tools import boss_warp
    plan = boss_warp.warp_plan(boss_id, mode)
    clean_pids = [int(pid) for pid in pids]
    if not clean_pids:
        raise ValueError('未提供任何沙盒游戏窗口 PID')
    script = Path(root) / 'tools' / 'boss_warp.py'
    return [
        str(python_executable),
        str(script),
        '--boss', plan['boss_id'],
        '--mode', plan['mode'],
        '--pids', ','.join(str(p) for p in clean_pids),
    ]


def detect_client_only_pid(processes, root=None):
    """Resolve the local client game PID when joining a remote host."""
    base = Path(root) if root is not None else ROOT
    rows = [(int(pid), Path(path)) for pid, path in (processes or ())]
    active = sandbox.load_active_sandboxes(rows, root=base)
    for row in active:
        if row.get('role') == 'client':
            return {'client_pid': row['pid'], 'client_sandboxed': True, 'coop_slot': row.get('coop_slot')}
    for row in active:
        return {'client_pid': row['pid'], 'client_sandboxed': True, 'coop_slot': row.get('coop_slot')}
    main_exe = (base / 'Blood root.exe').resolve()
    legacy_client = (base / '_dev/native-client-game/Blood root.exe').resolve()
    matches = [pid for pid, path in rows if path.resolve() in (main_exe, legacy_client)]
    if len(matches) == 1:
        return {'client_pid': matches[0], 'client_sandboxed': False, 'coop_slot': None}
    if len(matches) > 1:
        raise ValueError('检测到多个游戏窗口（PID %s）；客机加入远程房间时请只保留一个客机窗口，或手动填入 PID。'
                         % '、'.join(str(p) for p in matches))
    raise ValueError('未找到客机游戏窗口；请先点击“启动客机游戏”开窗并读档进入实际地图。')


def new_remote_client_folder(root=None):
    base = (Path(root) if root is not None else ROOT) / '_dev' / 'remote-client'
    stamp = datetime.now(timezone.utc).strftime('client-%Y%m%d-%H%M%S-%f')
    folder = base / stamp
    folder.mkdir(parents=True, exist_ok=False)
    return {
        'session': folder,
        'output': folder / 'worker',
        'stop_file': folder / 'stop.request',
        'log': folder / 'client.log',
    }


def build_remote_client_command(python_executable, pid, host, port, join_code,
                                stop_file, output_dir, reconnect_seconds=45.0, root=ROOT, tls_pin=None):
    from tools import invite_code
    clean_host, clean_port = invite_code.parse_endpoint(host, default_port=int(port))
    code = str(join_code).strip()
    if not 8 <= len(code) <= 256 or any(ch.isspace() for ch in code):
        raise ValueError('加入码长度必须为 8 至 256 位且不含空格。')
    client_pid = int(pid)
    if client_pid <= 0:
        raise ValueError('客机游戏窗口 PID 无效。')
    script = Path(root) / 'tools' / 'remote_role_agent.py'
    if tls_pin is not None:
        from coop.tunnel_tls import PIN
        if not PIN.fullmatch(tls_pin):
            raise ValueError('请重新粘贴完整的 BR2 邀请码。')
    return [
        str(python_executable), '-B', '-u', str(script),
        '--pid', str(client_pid),
        '--host', clean_host,
        '--port', str(clean_port),
        *(['--tls-pin', tls_pin] if tls_pin is not None else ['--join-code=' + code]),
        '--reconnect-seconds', str(float(reconnect_seconds)),
        '--stop-file', str(Path(stop_file)),
        '--output', str(Path(output_dir)),
    ]


def read_remote_client_status(output_dir):
    if output_dir is None:
        return None
    path = Path(output_dir) / 'client-status.json'
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def remote_client_status_text(status, running=True):
    if not running:
        return '客机连接已断开。'
    if not isinstance(status, dict):
        return '正在连接房主并等待握手验证…'
    state = status.get('state')
    if state == 'connecting':
        return '正在等待房主开启房间并建立连接（最多自动重试 45 秒）…'
    if state == 'connected':
        note = '（已自动无感重连）' if status.get('resumed') else ''
        return '已连接房主%s。请保持在地图内，等待双方角色出现。' % note
    if state == 'connection_failed':
        return '未能连接房主。' + str(status.get('error', ''))
    if state == 'reconnecting':
        return '网络波动断开，正在自动重连房主（保留当前地图与角色状态）…'
    if state == 'stopped':
        return '已断开连接并完成客机原生清理。'
    if state == 'error_cleaned':
        return '连接异常断开（已完成原生清理）：' + format_user_error(status.get('error', ''))
    if state == 'blocked_safe':
        return '清理未完成：' + format_user_error(status.get('cleanup_error') or status.get('error') or '')
    return '客机状态：' + str(state)


def remote_client_cleanup_verdict(output_dir, log_path=None, child_running=False):
    if child_running:
        return {'state': 'pending', 'message': '等待客机原生清理完成。'}
    status = read_remote_client_status(output_dir)
    if status is None:
        detail = ''
        if log_path is not None and Path(log_path).is_file():
            try:
                lines = [ln.strip() for ln in Path(log_path).read_text(encoding='utf-8', errors='replace').splitlines() if ln.strip()]
                if lines:
                    detail = lines[-1][:400]
            except OSError:
                pass
        return {'state': 'not_attached', 'message': '连接在接入游戏前结束，可检查地址/端口/加入码后重试。', 'detail': detail}
    state = status.get('state')
    cleanup = status.get('cleanup') or {}
    if state == 'connection_failed':
        return {'state': 'not_attached', 'detail': status.get('error', ''), 'message': '未能连接房主。'}
    if state == 'stopped' and cleanup.get('clean') is True:
        return {'state': 'clean', 'message': '客机清理已确认，可以随时重新连接。'}
    if state == 'error_cleaned' and cleanup.get('clean') is True:
        return {'state': 'clean_error', 'message': '客机连接结束，但原生清理已确认，可以重试。',
                'session_error': status.get('error', '')}
    if state == 'blocked_safe':
        return {'state': 'blocked', 'message': str(status.get('cleanup_error') or status.get('error') or '未知清理错误')}
    # If connected was written before attach completed or exited before load:
    if state == 'connected' and log_path is not None and Path(log_path).is_file():
        text = Path(log_path).read_text(encoding='utf-8', errors='replace')
        if '"clean": true' in text:
            return {'state': 'clean_error', 'message': '客机连接结束，清理已完成。', 'session_error': text.splitlines()[-1][:400]}
    return {'state': 'unknown', 'message': '未找到完整客机清理记录；请确认游戏画面正常后再重连。'}


def pick_loopback_port(preferred=18773):
    """Return an available 127.0.0.1 TCP port, preferring `preferred` when free."""
    import socket
    candidates = []
    if isinstance(preferred, int) and 1 <= preferred <= 65535:
        candidates.append(preferred)
    candidates.append(0)
    for port in candidates:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(('127.0.0.1', port))
            return int(sock.getsockname()[1])
        except OSError:
            continue
        finally:
            try:
                sock.close()
            except OSError:
                pass
    raise OSError('无法在 127.0.0.1 分配空闲模拟远程端口。')


def build_local_remote_sim_plan(python_executable, host_pid, client_pid, trial_folder,
                                client_paths, seconds, max_targets=0, flags=None,
                                port=18773, join_code=None, sync_mode='coop',
                                auto_shared=True, coop_save=None, enemy_hp_scale=2,
                                use_tls=False, reconnect_seconds=45.0, root=ROOT):
    """Build paired Host (--remote-client on 127.0.0.1) and remote_role_agent.py
    commands so a single PC exercises the full remote co-op TCP/TLS stack locally."""
    import secrets as _secrets
    if type(host_pid) is not int or host_pid < 1 or type(client_pid) is not int or client_pid < 1:
        raise ValueError('本地模拟异地需要同时检测到主机与二号两个游戏窗口。')
    if host_pid == client_pid:
        raise ValueError('主机与二号不能使用同一个游戏窗口。')
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('模拟远程端口必须为 1 至 65535。')
    code = str(join_code).strip() if join_code else _secrets.token_urlsafe(24)
    if not 8 <= len(code) <= 256 or any(ch.isspace() for ch in code):
        raise ValueError('模拟远程加入码必须为 8 至 256 位且不含空格。')
    remote = {'listen': '127.0.0.1', 'port': port, 'join_code': code}
    host_cmd = build_trial_command(
        python_executable, host_pid, 0, trial_folder, seconds, max_targets, flags,
        persistence=None, remote=remote, sync_mode=sync_mode, auto_shared=auto_shared,
        coop_save=coop_save, enemy_hp_scale=enemy_hp_scale, frp=bool(use_tls))
    client_cmd = None
    if not use_tls:
        client_cmd = build_remote_client_command(
            python_executable, client_pid, '127.0.0.1', port, code,
            client_paths['stop_file'], client_paths['output'],
            reconnect_seconds=reconnect_seconds, root=root, tls_pin=None)
    return {
        'host_command': host_cmd,
        'client_command': client_cmd,
        'remote': remote,
        'use_tls': bool(use_tls),
        'client_pid': client_pid,
        'reconnect_seconds': float(reconnect_seconds),
    }
