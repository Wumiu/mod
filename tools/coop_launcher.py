"""Blood Root unified co-op launcher (Local Dual-Window, Remote Host, Remote Client).

Supports:
  - local         (本机双开): one-click dual sandboxed game launch, shared co-op, unified co-op slot save
  - remote_host   (我是房主): auto IP/VPN discovery, one-click BR1 invite token copy, auto-reconnect host
  - remote_client (我是客机): one-click BR1 invite token paste, isolated client save sandbox, clean detach
"""
from datetime import datetime, timezone
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from coop import coop_save
from tools import entry_gate
from tools import frp_tunnel
from tools import invite_code
from tools import save_sandbox as sandbox
from tools import trial_launcher_model as model
from tools.launcher_model import candidate_pids


def inspect_processes():
    from tools.windows_process import WindowsProcess
    result = subprocess.run(
        ['tasklist', '/FI', 'IMAGENAME eq Blood root.exe', '/FO', 'CSV', '/NH'],
        capture_output=True, text=True, errors='replace', check=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    rows = []
    denied = []
    for pid in candidate_pids(result.stdout):
        try:
            with WindowsProcess(pid) as process:
                rows.append((pid, process.metadata()['image_path']))
        except PermissionError:
            denied.append(pid)
        except OSError:
            continue
    return rows, denied


def processes():
    return inspect_processes()[0]


class Launcher:
    def __init__(self, window, self_check=False, initial_mode='local', sakura=False):
        self.window = window
        self.self_check = self_check
        self.child = None
        self.sim_client_child = None
        self.sim_client_log = None
        self.sim_client_paths = None
        self.sim_client_pending = None
        self.active_run_kind = None
        self.folder = None
        self.remote_client_paths = None
        self.log = None
        self.launcher_events = None
        self.last_status_mtime = None
        self.last_status_change = time.monotonic()
        self.heartbeat_stale = False
        self.closing = False

        valid_modes = ('local', 'local_remote_sim', 'remote_host', 'remote_client')
        self.net_mode = tk.StringVar(value=initial_mode if initial_mode in valid_modes else 'local')
        self._cli_forced_mode = initial_mode in ('local_remote_sim', 'remote_host', 'remote_client')
        self.remote_host = tk.BooleanVar(value=(self.net_mode.get() == 'remote_host'))
        self.sim_use_tls = tk.BooleanVar(value=False)
        self.host_pid = tk.StringVar()
        self.client_pid = tk.StringVar()
        self.remote_port = tk.StringVar(value='18773')
        self.join_code = tk.StringVar(value=secrets.token_urlsafe(16))
        self.public_endpoint = tk.StringVar(value='')
        self.use_frp = tk.BooleanVar(value=False)
        self.tunnel_hint = tk.StringVar()
        self.room_pin = None
        self.client_pin = None
        self.checking_tunnel = False
        self.invite_preview = tk.StringVar(value='')
        self.client_target_host = tk.StringVar(value='')
        self.client_target_port = tk.StringVar(value='18773')
        self.client_join_code = tk.StringVar(value='')

        self._ip_label_to_ip = {'127.0.0.1（仅本机测试）': '127.0.0.1'}
        self.selected_ip_label = tk.StringVar(value='127.0.0.1（仅本机测试）')

        self.coop_slot = tk.StringVar(value='1')
        self.sync_mode = tk.StringVar(value='coop')
        self.coop_client_mode = tk.StringVar(value='resume_coop')
        self.double_enemy_hp = tk.BooleanVar(value=True)
        self.restore_host_coop = tk.BooleanVar(value=False)
        self.restore_from_backup = tk.BooleanVar(value=False)
        self._has_latest_backup = False
        self.coop_load_mode = tk.StringVar(value='client')
        self._prefs_loading = False
        if not self.self_check:
            self._load_prefs()
        if sakura:
            self.use_frp.set(True)
        preset = ROOT / 'SakuraFRP.txt'
        if not self.public_endpoint.get() and preset.is_file():
            try:
                self.public_endpoint.set(frp_tunnel.public_address(preset.read_text(encoding='utf-8-sig')))
            except (OSError, ValueError):
                pass
        self._sync_coop_load_mode()

        self.pending_launches = {}
        self.shared_requested = False
        self.stopping = False
        self.follow_after_id = None
        self.status = tk.StringVar(value='点击“一键开双窗”或“启动主机／二号游戏”开窗读档，进入地图后点“启动联机”。')
        self.save_status = tk.StringVar(value='联机档 1｜主机游戏内存档时自动存入主机档与联机档两人数据；客机存档仅存自身。')
        self.gate_note = tk.StringVar(value='')
        self.verdict = None
        self.blocked_pids = set()

        window.title('Blood Root 联机启动器')
        window.minsize(620, 360)
        panel = ttk.Frame(window, padding=(16, 14))
        panel.pack(fill='both', expand=True)
        ttk.Label(panel, text='Blood Root 联机', font=('Microsoft YaHei UI', 15, 'bold')).grid(
            row=0, column=0, columnspan=4, sticky='w')

        # Row 1: Connection Mode Selector (4 modes)
        net_bar = ttk.Frame(panel)
        net_bar.grid(row=1, column=0, columnspan=4, sticky='w', pady=(8, 4))
        ttk.Label(net_bar, text='联机方式').pack(side='left', padx=(0, 8))
        self.mode_local_radio = ttk.Radiobutton(
            net_bar, text='本机双开', variable=self.net_mode, value='local', command=self.on_net_mode_changed)
        self.mode_local_radio.pack(side='left', padx=(0, 8))
        self.mode_sim_radio = ttk.Radiobutton(
            net_bar, text='本地模拟异地', variable=self.net_mode, value='local_remote_sim', command=self.on_net_mode_changed)
        self.mode_sim_radio.pack(side='left', padx=(0, 8))
        self.mode_host_radio = ttk.Radiobutton(
            net_bar, text='我是房主（远程开房）', variable=self.net_mode, value='remote_host', command=self.on_net_mode_changed)
        self.mode_host_radio.pack(side='left', padx=(0, 8))
        self.mode_client_radio = ttk.Radiobutton(
            net_bar, text='我是客机（远程加入）', variable=self.net_mode, value='remote_client', command=self.on_net_mode_changed)
        self.mode_client_radio.pack(side='left')

        # Row 2: Game Windows & One-Click Launch
        games = ttk.Frame(panel)
        games.grid(row=2, column=0, columnspan=4, sticky='ew', pady=(6, 4))
        self.launch_both_button = ttk.Button(games, text='一键开双窗', command=self.launch_both_games)
        self.launch_both_button.pack(side='left', padx=(0, 10))
        self.host_pid_label = ttk.Label(games, text='主机PID')
        self.host_pid_label.pack(side='left')
        self.host_pid_entry = ttk.Entry(games, textvariable=self.host_pid, width=7)
        self.host_pid_entry.pack(side='left', padx=(4, 4))
        self.launch_host_button = ttk.Button(games, text='启动主机', command=lambda: self.launch_game('host'))
        self.launch_host_button.pack(side='left', padx=(0, 10))
        self.client_pid_label = ttk.Label(games, text='二号PID')
        self.client_pid_label.pack(side='left')
        self.client_pid_entry = ttk.Entry(games, textvariable=self.client_pid, width=7)
        self.client_pid_entry.pack(side='left', padx=(4, 4))
        self.launch_client_button = ttk.Button(games, text='启动二号', command=lambda: self.launch_game('client'))
        self.launch_client_button.pack(side='left', padx=(0, 8))
        self.detect_button = ttk.Button(games, text='检测窗口', command=self.detect)
        self.detect_button.pack(side='left')

        # Row 3: Dynamic Remote Host / Remote Client Panel
        self.net_container = ttk.Frame(panel)
        self.net_container.grid(row=3, column=0, columnspan=4, sticky='ew', pady=(4, 2))

        self.host_net_frame = ttk.LabelFrame(self.net_container, text='远程开房', padding=(8, 6))
        host_row1 = ttk.Frame(self.host_net_frame)
        host_row1.pack(fill='x', pady=(0, 4))
        self.direct_radio = ttk.Radiobutton(host_row1, text='局域网或组网', variable=self.use_frp,
                                            value=False, command=self._change_host_route)
        self.direct_radio.pack(side='left', padx=(0, 12))
        self.frp_radio = ttk.Radiobutton(host_row1, text='Sakura FRP（TCP）', variable=self.use_frp,
                                         value=True, command=self._change_host_route)
        self.frp_radio.pack(side='left', padx=(0, 18))
        ttk.Label(host_row1, text='本地端口').pack(side='left')
        self.remote_port_entry = ttk.Entry(host_row1, textvariable=self.remote_port, width=7)
        self.remote_port_entry.pack(side='left', padx=(4, 8))
        self.route_frame = ttk.Frame(self.host_net_frame)
        self.route_frame.pack(fill='x', pady=(0, 4))
        self.direct_row = ttk.Frame(self.route_frame)
        ttk.Label(self.direct_row, text='本机或组网 IP').pack(side='left')
        self.host_ip_picker = ttk.Combobox(
            self.direct_row, textvariable=self.selected_ip_label, values=list(self._ip_label_to_ip),
            state='readonly', width=25)
        self.host_ip_picker.pack(side='left', padx=(4, 8))
        self.host_ip_picker.bind('<<ComboboxSelected>>', lambda _e: self.update_invite_preview())
        self.frp_row = ttk.Frame(self.route_frame)
        ttk.Label(self.frp_row, text='隧道公网地址').pack(side='left')
        self.public_endpoint_entry = ttk.Entry(self.frp_row, textvariable=self.public_endpoint, width=27)
        self.public_endpoint_entry.pack(side='left', padx=(4, 8))
        self.paste_tunnel_button = ttk.Button(self.frp_row, text='粘贴隧道', command=self.paste_tunnel)
        self.paste_tunnel_button.pack(side='left', padx=(0, 6))
        self.check_tunnel_button = ttk.Button(self.frp_row, text='测试隧道', command=self.test_tunnel)
        self.check_tunnel_button.pack(side='left')
        ttk.Label(self.host_net_frame, textvariable=self.tunnel_hint, wraplength=600).pack(anchor='w', pady=(0, 4))

        host_row2 = ttk.Frame(self.host_net_frame)
        host_row2.pack(fill='x')
        ttk.Label(host_row2, text='一键邀请码').pack(side='left')
        self.invite_entry = ttk.Entry(host_row2, textvariable=self.invite_preview, width=42, state='readonly')
        self.invite_entry.pack(side='left', padx=(4, 6))
        self.copy_invite_button = ttk.Button(host_row2, text='复制邀请码', command=self.copy_invite)
        self.copy_invite_button.pack(side='left', padx=(0, 6))
        self.refresh_code_button = ttk.Button(host_row2, text='换加入码', command=self.regenerate_join_code)
        self.refresh_code_button.pack(side='left')

        self.client_net_frame = ttk.LabelFrame(self.net_container, text='加入朋友房间 · 粘贴完整 BR2 隧道邀请码或 BR1 局域网邀请码', padding=(8, 6))
        client_row = ttk.Frame(self.client_net_frame)
        client_row.pack(fill='x')
        self.paste_invite_button = ttk.Button(client_row, text='粘贴邀请码', command=self.paste_invite)
        self.paste_invite_button.pack(side='left', padx=(0, 8))
        ttk.Label(client_row, text='房主地址').pack(side='left')
        self.client_host_entry = ttk.Entry(client_row, textvariable=self.client_target_host, width=18)
        self.client_host_entry.pack(side='left', padx=(4, 8))
        ttk.Label(client_row, text='端口').pack(side='left')
        self.client_port_entry = ttk.Entry(client_row, textvariable=self.client_target_port, width=6)
        self.client_port_entry.pack(side='left', padx=(4, 8))
        ttk.Label(client_row, text='加入码').pack(side='left')
        self.client_code_entry = ttk.Entry(client_row, textvariable=self.client_join_code, width=20, show='*')
        self.client_code_entry.pack(side='left', padx=(4, 0))

        self.sim_net_frame = ttk.LabelFrame(
            self.net_container,
            text='本地模拟异地联机 · 本机 127.0.0.1 走完整远程 TCP 代理通道（单机实测异地联机流程）',
            padding=(8, 6),
        )
        sim_row = ttk.Frame(self.sim_net_frame)
        sim_row.pack(fill='x')
        self.sim_tls_check = ttk.Checkbutton(
            sim_row, text='启用 TLS 加密隧道（模拟 Sakura FRP）', variable=self.sim_use_tls)
        self.sim_tls_check.pack(side='left', padx=(0, 12))
        ttk.Label(
            sim_row,
            text='点“一键开双窗”进地图后直接点“启动联机”，自动配对房主与远程客机代理。',
        ).pack(side='left')

        for var in (self.remote_port, self.join_code, self.public_endpoint, self.use_frp):
            var.trace_add('write', lambda *_args: (self.update_invite_preview(), self._save_prefs()))
        for var in (self.net_mode, self.coop_slot, self.coop_client_mode,
                    self.double_enemy_hp, self.restore_host_coop, self.sim_use_tls,
                    self.client_target_port):
            var.trace_add('write', lambda *_args: self._save_prefs())

        # Row 4: Coop Save Slot, Enemy HP x2 & Backup Recovery
        mode_row = ttk.Frame(panel)
        mode_row.grid(row=4, column=0, columnspan=4, sticky='w', pady=(8, 2))
        ttk.Label(mode_row, text='联机档').pack(side='left')
        self.slot_picker = ttk.Combobox(mode_row, textvariable=self.coop_slot, values=('1', '2', '3', '4'),
                                        state='readonly', width=3)
        self.slot_picker.pack(side='left', padx=(6, 12))
        self.slot_picker.bind('<<ComboboxSelected>>', lambda _event: self.refresh_sandbox_summary())
        self.double_hp_check = ttk.Checkbutton(
            mode_row, text='敌怪血量×2（双人平衡）', variable=self.double_enemy_hp)
        self.double_hp_check.pack(side='left', padx=(0, 10))
        self.restore_host_check = ttk.Checkbutton(
            mode_row, text='主机也读联机档', variable=self.restore_host_coop,
            command=self._on_coop_option_changed)
        self.restore_host_check.pack(side='left', padx=(0, 10))
        self.restore_backup_check = ttk.Checkbutton(
            mode_row, text='从最近备份恢复（断线应急）', variable=self.restore_from_backup,
            command=self._on_coop_option_changed)
        self.restore_backup_check.pack(side='left')

        # Row 5: Client Character 3-Way Selector
        char_row = ttk.Frame(panel)
        char_row.grid(row=5, column=0, columnspan=4, sticky='w', pady=(2, 4))
        ttk.Label(char_row, text='客机角色').pack(side='left', padx=(0, 6))
        self.client_resume_radio = ttk.Radiobutton(
            char_row, text='继续上次联机角色',
            variable=self.coop_client_mode, value='resume_coop',
            command=self._on_coop_option_changed)
        self.client_resume_radio.pack(side='left', padx=(0, 8))
        self.client_personal_radio = ttk.Radiobutton(
            char_row, text='使用当前个人角色',
            variable=self.coop_client_mode, value='personal',
            command=self._on_coop_option_changed)
        self.client_personal_radio.pack(side='left', padx=(0, 8))
        self.client_fresh_radio = ttk.Radiobutton(
            char_row, text='创建全新角色 (Lv.1)',
            variable=self.coop_client_mode, value='fresh',
            command=self._on_coop_option_changed)
        self.client_fresh_radio.pack(side='left')

        # Row 6: Save Sandbox Management
        save_tools = ttk.Frame(panel)
        save_tools.grid(row=6, column=0, columnspan=4, sticky='w', pady=(2, 4))
        self.import_host_button = ttk.Button(save_tools, text='导入原版→主机',
                                             command=lambda: self.import_vanilla('host'))
        self.import_host_button.pack(side='left', padx=(0, 6))
        self.import_client_button = ttk.Button(save_tools, text='导入原版→二号',
                                               command=lambda: self.import_vanilla('client'))
        self.import_client_button.pack(side='left', padx=(0, 6))
        self.clone_button = ttk.Button(save_tools, text='同步主机→二号', command=self.clone_host_save)
        self.clone_button.pack(side='left', padx=(0, 6))
        self.delete_button = ttk.Button(save_tools, text='清空联机档', command=self.delete_save)
        self.delete_button.pack(side='left')

        # Row 7: Save Rules Summary
        ttk.Label(
            panel,
            text='存档规则：世界进度随主机，客机安全出生在主机旁且可临时借用主机探索能力（退出撤销）；主机石像存主机档与联机档并自动轮转备份3份，客机存档仅存自身。',
            wraplength=600,
        ).grid(row=7, column=0, columnspan=4, sticky='w', pady=(4, 2))

        # Row 8: Session Control Buttons
        buttons = ttk.Frame(panel)
        buttons.grid(row=8, column=0, columnspan=4, sticky='w', pady=(10, 4))
        self.start_button = ttk.Button(buttons, text='启动联机', command=self.start)
        self.start_button.pack(side='left')
        self.shared_button = ttk.Button(buttons, text='开始共享战斗', command=self.start_shared, state='disabled')
        self.shared_button.pack(side='left', padx=8)
        self.stop_button = ttk.Button(buttons, text='停止并恢复', command=self.request_stop, state='disabled')
        self.stop_button.pack(side='left')

        # Rows 9-11: Status Readouts
        ttk.Label(panel, textvariable=self.status, wraplength=600).grid(row=9, column=0, columnspan=4, sticky='w', pady=(8, 0))
        ttk.Label(panel, textvariable=self.save_status, wraplength=600).grid(row=10, column=0, columnspan=4, sticky='w')
        ttk.Label(panel, textvariable=self.gate_note, wraplength=600).grid(row=11, column=0, columnspan=4, sticky='w')
        panel.columnconfigure(0, weight=1)

        if not self_check:
            self.refresh_local_ips()
        self.update_invite_preview()
        self._show_host_route()
        self._apply_mode_layout()
        window.update_idletasks()
        self.required_size = (window.winfo_reqwidth(), window.winfo_reqheight())
        window.minsize(max(620, self.required_size[0]), max(350, self.required_size[1]))
        window.geometry('%dx%d' % self.required_size)
        window.protocol('WM_DELETE_WINDOW', self.close)
        if not self_check:
            self.refresh_sandbox_summary()
            window.after(160, self.poll)
            self.show_gate()
            if initial_mode in ('local_remote_sim', 'remote_host', 'remote_client'):
                self.on_net_mode_changed()

    def refresh_local_ips(self):
        rows = invite_code.detect_local_addresses()
        self._ip_label_to_ip = {row['label']: row['ip'] for row in rows}
        self.host_ip_picker.configure(values=list(self._ip_label_to_ip))
        first_label = rows[0]['label']
        self.selected_ip_label.set(first_label)
        self.update_invite_preview()

    def _show_host_route(self):
        self.direct_row.pack_forget()
        self.frp_row.pack_forget()
        (self.frp_row if self.use_frp.get() else self.direct_row).pack(fill='x')
        self.update_invite_preview()

    def _change_host_route(self):
        self._show_host_route()
        self.on_net_mode_changed()

    def paste_tunnel(self):
        try:
            address = frp_tunnel.extract_address(self.window.clipboard_get())
        except (ValueError, tk.TclError) as exc:
            self.status.set(str(exc) if isinstance(exc, ValueError) else '请先复制隧道的公网地址。')
            return
        self.public_endpoint.set(address)
        self.status.set('已填入公网地址。确认本地端口与 Sakura 的 TCP 隧道一致后，可点击“测试隧道”。')

    def test_tunnel(self):
        if self.child is not None or self.checking_tunnel:
            return
        try:
            port = frp_tunnel.local_port(self.remote_port.get())
            endpoint = frp_tunnel.public_address(self.public_endpoint.get())
        except ValueError as exc:
            self.status.set(str(exc))
            return
        self.checking_tunnel = True
        self._set_idle_controls(False)
        self.status.set('正在验证公网入口能否双向转发回本机，请稍候…')
        result = []

        def check():
            try:
                result.append(frp_tunnel.check_tunnel(port, endpoint))
            except Exception as exc:
                result.append(str(exc))

        def finish():
            if not result:
                self.window.after(100, finish)
                return
            self.checking_tunnel = False
            self._set_idle_controls(True)
            self.status.set(result[0])

        threading.Thread(target=check, name='coop-tunnel-check', daemon=True).start()
        self.window.after(100, finish)

    def update_invite_preview(self):
        try:
            base_ip = self._ip_label_to_ip.get(self.selected_ip_label.get(), '127.0.0.1')
            port = frp_tunnel.local_port(self.remote_port.get())
            if self.use_frp.get():
                endpoint = frp_tunnel.public_address(self.public_endpoint.get())
                self.tunnel_hint.set(f'朋友连接 {endpoint}  →  本机 127.0.0.1:{port}    启动联机后生成 BR2 邀请码')
                token = invite_code.format_tunnel_invite(endpoint, self.join_code.get(), self.room_pin) if self.room_pin else ''
            else:
                self.tunnel_hint.set('请使用双方都能访问的局域网或组网地址。')
                token = invite_code.format_invite(base_ip, port, self.join_code.get().strip())
            self.invite_preview.set(token)
        except ValueError as exc:
            self.tunnel_hint.set(str(exc))
            self.invite_preview.set('')

    def regenerate_join_code(self):
        if self.child is not None:
            return
        self.join_code.set(secrets.token_urlsafe(16))
        self.update_invite_preview()
        self.status.set('已生成新的加入码与邀请码。')

    def copy_invite(self):
        self.update_invite_preview()
        token = self.invite_preview.get().strip()
        if not token:
            self.status.set('无法生成邀请码。请核对地址、端口及加入码，或点击“换加入码”生成新口令。')
            return
        self.window.clipboard_clear()
        self.window.clipboard_append(token)
        self.window.update_idletasks()
        self.status.set('已复制完整邀请码。请私下发给朋友，不要发送 Sakura 访问密钥。')

    def _fill_invite(self, parsed):
        self.client_pin = parsed.get('tls_pin')
        self.client_target_host.set(parsed['host'])
        self.client_target_port.set(str(parsed['port']))
        self.client_join_code.set(parsed['join_code'])

    def paste_invite(self):
        if self.child is not None:
            return
        try:
            clip = self.window.clipboard_get()
        except tk.TclError:
            self.status.set('剪贴板为空，请先复制房主的完整邀请码。')
            return
        try:
            parsed = invite_code.parse_invite(clip)
            self._fill_invite(parsed)
            self.status.set('已填入房主地址 %s:%s。启动客机进入地图后点“连接房主”。'
                            % (parsed['host'], parsed['port']))
        except ValueError as error:
            self.status.set(str(error))

    def _apply_mode_layout(self):
        mode = self.net_mode.get()
        self.remote_host.set(mode == 'remote_host')
        self.host_net_frame.pack_forget()
        self.client_net_frame.pack_forget()
        self.sim_net_frame.pack_forget()
        if mode == 'remote_host':
            self.host_net_frame.pack(fill='x')
            self.client_pid.set('')
            self.client_pid_label.configure(text='二号PID')
            self.launch_client_button.configure(text='启动二号')
            self.import_client_button.configure(text='导入原版→二号')
            self.detect_button.configure(text='检测主机')
            self.start_button.configure(text='启动联机')
            self.stop_button.configure(text='停止并恢复')
        elif mode == 'remote_client':
            self.client_net_frame.pack(fill='x')
            self.host_pid.set('')
            self.client_pid_label.configure(text='客机PID')
            self.launch_client_button.configure(text='启动客机')
            self.import_client_button.configure(text='导入原版→客机')
            self.detect_button.configure(text='检测客机')
            self.start_button.configure(text='连接房主')
            self.stop_button.configure(text='断开并恢复')
        elif mode == 'local_remote_sim':
            self.sim_net_frame.pack(fill='x')
            self.client_pid_label.configure(text='客机PID')
            self.launch_client_button.configure(text='启动二号')
            self.import_client_button.configure(text='导入原版→二号')
            self.detect_button.configure(text='检测窗口')
            self.start_button.configure(text='启动模拟异地')
            self.stop_button.configure(text='停止并恢复')
        else:
            self.client_pid_label.configure(text='二号PID')
            self.launch_client_button.configure(text='启动二号')
            self.import_client_button.configure(text='导入原版→二号')
            self.detect_button.configure(text='检测窗口')
            self.start_button.configure(text='启动联机')
            self.stop_button.configure(text='停止并恢复')
        if self.child is None:
            self._set_idle_controls(True)
        try:
            self.window.update_idletasks()
            req_w, req_h = self.window.winfo_reqwidth(), self.window.winfo_reqheight()
            cur_w, cur_h = self.window.winfo_width(), self.window.winfo_height()
            if req_w > cur_w or req_h > cur_h:
                self.window.geometry('%dx%d' % (max(req_w, cur_w), max(req_h, cur_h)))
        except tk.TclError:
            pass

    def on_net_mode_changed(self):
        mode = self.net_mode.get()
        self._apply_mode_layout()
        self.refresh_sandbox_summary()
        if mode == 'remote_host':
            self.status.set('先启动 Sakura TCP 隧道，测试通过后点“启动主机”进入地图，再点“启动联机”并复制邀请码。'
                            if self.use_frp.get() else '启动主机进入地图，启动联机后复制邀请码发给朋友。')
        elif mode == 'remote_client':
            self.status.set('客机模式：点“粘贴邀请码” → 点“启动客机”读档进地图 → 点“连接房主”。')
        elif mode == 'local_remote_sim':
            self.status.set('本地模拟异地：点“一键开双窗”读档进入地图后，点“启动模拟异地”（走 127.0.0.1 真实远程通道）。')
        else:
            self.status.set('本机双开：点“一键开双窗”读档进入地图后，点“启动联机”。')

    def toggle_remote(self):
        self.net_mode.set('remote_host' if self.remote_host.get() else 'local')
        self.on_net_mode_changed()

    def _sync_coop_load_mode(self):
        if self.restore_host_coop.get():
            self.coop_load_mode.set('both')
        elif self.coop_client_mode.get() == 'resume_coop':
            self.coop_load_mode.set('client')
        else:
            self.coop_load_mode.set('none')

    def _on_coop_option_changed(self):
        self._sync_coop_load_mode()
        self.refresh_sandbox_summary()

    def refresh_sandbox_summary(self):
        try:
            mode = self.net_mode.get()
            slot = self.coop_slot.get().strip()
            if mode == 'remote_client':
                info = sandbox.sandbox_summary(slot, root=ROOT)
                c_count = sum(1 for row in info['client']['files'] if row['name'].lower().endswith('.sav'))
                v_count = sum(1 for row in info['vanilla']['files'] if row['name'].lower().endswith('.sav'))
                self.save_status.set('客机独立联机档 %s｜客机已有 %d 个存档（本机原版 %d 个）｜世界进度随房主·客机安全出生在房主旁·客机存档仅存自身'
                                     % (slot, c_count, v_count))
                return
            cs = coop_save.slot_summary(slot, root=ROOT)
            if cs.get('exists') and cs.get('has_p2') and cs.get('p2_level') is not None:
                self.client_resume_radio.configure(text='继续上次联机角色 (Lv.%s)' % cs['p2_level'])
            elif cs.get('latest_backup') and cs['latest_backup'].get('p2_level') is not None:
                self.client_resume_radio.configure(text='继续上次联机角色 (备份 Lv.%s)' % cs['latest_backup']['p2_level'])
            else:
                self.client_resume_radio.configure(text='继续上次联机角色（尚无记录）')
            self._has_latest_backup = bool(cs.get('latest_backup'))
            if not self._has_latest_backup and self.restore_from_backup.get():
                self.restore_from_backup.set(False)
            if self.child is None:
                self.restore_backup_check.configure(state='normal' if self._has_latest_backup else 'disabled')
            self.save_status.set(model.format_sandbox_summary(
                slot,
                'coop',
                remote_host=(mode == 'remote_host'),
                root=ROOT))
        except ValueError as error:
            self.save_status.set(str(error))

    def _set_idle_controls(self, enabled):
        mode = self.net_mode.get()
        is_local = mode in ('local', 'local_remote_sim')
        is_host = mode in ('local', 'local_remote_sim', 'remote_host')
        is_client_role = mode in ('local', 'local_remote_sim', 'remote_client')
        base = 'normal' if enabled else 'disabled'

        self.mode_local_radio.configure(state=base)
        self.mode_sim_radio.configure(state=base)
        self.mode_host_radio.configure(state=base)
        self.mode_client_radio.configure(state=base)
        self.sim_tls_check.configure(state='normal' if (enabled and mode == 'local_remote_sim') else 'disabled')

        blocked_active = bool(getattr(self, 'blocked_pids', None) and (self._current_pid_set() & self.blocked_pids))
        self.start_button.configure(state='normal' if (enabled and not blocked_active) else 'disabled')
        self.detect_button.configure(state=base)
        self.launch_both_button.configure(state='normal' if (enabled and is_local) else 'disabled')
        self.launch_host_button.configure(state='normal' if (enabled and is_host) else 'disabled')
        self.host_pid_entry.configure(state='normal' if (enabled and is_host) else 'disabled')
        self.launch_client_button.configure(state='normal' if (enabled and is_client_role) else 'disabled')
        self.client_pid_entry.configure(state='normal' if (enabled and is_client_role) else 'disabled')

        self.host_ip_picker.configure(state='readonly' if (enabled and mode == 'remote_host') else 'disabled')
        self.remote_port_entry.configure(state='normal' if (enabled and mode == 'remote_host') else 'disabled')
        self.public_endpoint_entry.configure(state='normal' if (enabled and mode == 'remote_host') else 'disabled')
        for control in (self.direct_radio, self.frp_radio, self.paste_tunnel_button, self.check_tunnel_button):
            control.configure(state='normal' if enabled and mode == 'remote_host' else 'disabled')
        can_copy = mode == 'remote_host' and (not self.use_frp.get() or self.room_pin is not None)
        self.copy_invite_button.configure(state='normal' if can_copy else 'disabled')
        self.refresh_code_button.configure(state='normal' if (enabled and mode == 'remote_host' and not self.use_frp.get()) else 'disabled')

        client_remote_state = 'normal' if (enabled and mode == 'remote_client') else 'disabled'
        self.paste_invite_button.configure(state=client_remote_state)
        self.client_host_entry.configure(state=client_remote_state)
        self.client_port_entry.configure(state=client_remote_state)
        self.client_code_entry.configure(state=client_remote_state)

        self.slot_picker.configure(state='readonly' if enabled else 'disabled')
        host_opt_state = 'normal' if (enabled and is_host) else 'disabled'
        self.double_hp_check.configure(state=host_opt_state)
        self.restore_host_check.configure(state=host_opt_state)
        self.restore_backup_check.configure(state='normal' if (enabled and is_host and self._has_latest_backup) else 'disabled')
        self.client_resume_radio.configure(state=host_opt_state)
        self.client_personal_radio.configure(state=host_opt_state)
        self.client_fresh_radio.configure(state=host_opt_state)
        self.import_host_button.configure(state=host_opt_state)
        self.import_client_button.configure(state='normal' if (enabled and is_client_role) else 'disabled')
        self.clone_button.configure(state='normal' if (enabled and is_local) else 'disabled')
        self.delete_button.configure(state=base)

    def _prefs_path(self):
        return ROOT / '_mod_state' / 'launcher-prefs.json'

    def _load_prefs(self):
        path = self._prefs_path()
        if not path.is_file():
            return
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(data, dict):
                return
            self._prefs_loading = True
            if not self._cli_forced_mode and data.get('net_mode') in ('local', 'local_remote_sim', 'remote_host', 'remote_client'):
                self.net_mode.set(data['net_mode'])
                self.remote_host.set(data['net_mode'] == 'remote_host')
            if isinstance(data.get('sim_use_tls'), bool):
                self.sim_use_tls.set(data['sim_use_tls'])
            if data.get('coop_slot') in ('1', '2', '3', '4'):
                self.coop_slot.set(data['coop_slot'])
            if data.get('coop_client_mode') in ('resume_coop', 'personal', 'fresh'):
                self.coop_client_mode.set(data['coop_client_mode'])
            elif data.get('coop_load_mode') == 'both':
                self.coop_client_mode.set('resume_coop')
            if isinstance(data.get('double_enemy_hp'), bool):
                self.double_enemy_hp.set(data['double_enemy_hp'])
            if isinstance(data.get('restore_host_coop'), bool):
                self.restore_host_coop.set(data['restore_host_coop'])
            elif data.get('coop_load_mode') == 'both':
                self.restore_host_coop.set(True)
            if isinstance(data.get('remote_port'), str) and data['remote_port'].isdigit():
                self.remote_port.set(data['remote_port'])
            self.use_frp.set(data.get('use_frp', bool(data.get('public_endpoint'))) is True)
            if isinstance(data.get('public_endpoint'), str):
                self.public_endpoint.set(data['public_endpoint'])
            if isinstance(data.get('client_target_port'), str) and data['client_target_port'].isdigit():
                self.client_target_port.set(data['client_target_port'])
        except (OSError, ValueError):
            pass
        finally:
            self._prefs_loading = False

    def _save_prefs(self):
        if self.self_check or getattr(self, '_prefs_loading', False):
            return
        try:
            path = self._prefs_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                'net_mode': self.net_mode.get(),
                'coop_slot': self.coop_slot.get(),
                'coop_client_mode': self.coop_client_mode.get(),
                'double_enemy_hp': bool(self.double_enemy_hp.get()),
                'restore_host_coop': bool(self.restore_host_coop.get()),
                'coop_load_mode': self.coop_load_mode.get(),
                'remote_port': self.remote_port.get().strip() if self.remote_port.get().strip().isdigit() else '18773',
                'use_frp': bool(self.use_frp.get()),
                'sim_use_tls': bool(self.sim_use_tls.get()),
                'public_endpoint': self._public_pref(),
                'client_target_port': self.client_target_port.get().strip() if self.client_target_port.get().strip().isdigit() else '18773',
            }
            tmp = path.with_suffix('.json.pending')
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding='utf-8')
            tmp.replace(path)
        except OSError:
            pass

    def _public_pref(self):
        try:
            return frp_tunnel.public_address(self.public_endpoint.get())
        except ValueError:
            return ''

    def show_gate(self):
        try:
            model.gate(processes())
            self.gate_note.set('')
        except entry_gate.LegacyEntry as error:
            self.gate_note.set(str(error) + '。' + entry_gate.explain())
            self.start_button.configure(state='disabled')
        except Exception as error:
            self.gate_note.set('入口检查失败：' + str(error))

    def launch_both_games(self):
        if self.child is not None:
            self.status.set('联机进行中，不能重开游戏窗口。')
            return
        self.launch_game('host', auto_seed=True)
        self.launch_game('client', auto_seed=True)

    def launch_game(self, role, auto_seed=True):
        if self.child is not None:
            self.status.set('联机进行中，不能重开游戏窗口。')
            return
        if role in self.pending_launches:
            self.status.set('正在启动%s窗口，请稍候…' % ('主机' if role == 'host' else '二号'))
            return
        slot = self.coop_slot.get().strip()
        label = '主机' if role == 'host' else ('客机' if self.net_mode.get() == 'remote_client' else '二号')
        try:
            rows = processes()
            model.gate(rows)
            active = sandbox.load_active_sandboxes(rows, root=ROOT)
            existing = next((row for row in active if row.get('role') == role), None)
            if existing is not None:
                (self.host_pid if role == 'host' else self.client_pid).set(str(existing['pid']))
                existing_slot = str(existing.get('coop_slot') or '?')
                if existing_slot != slot:
                    self.coop_slot.set(existing_slot if existing_slot in ('1', '2', '3', '4') else slot)
                    self.refresh_sandbox_summary()
                    self.status.set('检测到%s窗口已在运行（PID %s，绑定在联机档 %s），已自动切回联机档 %s；若要换档请先关闭该游戏窗口。' % (
                        label, existing['pid'], existing_slot, existing_slot))
                else:
                    self.status.set('检测到%s独立档窗口已在运行（PID %s，联机档 %s）。' % (
                        label, existing['pid'], existing_slot))
                return
            info = sandbox.sandbox_summary(slot, root=ROOT)
            role_has_sav = any(f['name'].lower().endswith('.sav') for f in info[role]['files'])
            van_has_sav = any(f['name'].lower().endswith('.sav') for f in info['vanilla']['files'])
            host_has_sav = any(f['name'].lower().endswith('.sav') for f in info['host']['files'])
            seeded_note = ''
            if not role_has_sav and role == 'host' and (self.restore_host_coop.get() or self.coop_client_mode.get() == 'resume_coop'):
                restored_host = coop_save.CoopSlotStore(ROOT, slot).seed_host_sandbox_if_empty()
                if restored_host:
                    role_has_sav = True
                    seeded_note = '（已从联机档主机快照恢复初始存档）'
                    self.refresh_sandbox_summary()
            if not role_has_sav and van_has_sav:
                should_seed = auto_seed or messagebox.askyesno(
                    '初始化独立联机档',
                    '联机档 %s 的%s目录目前是空的。\n是否从原版 data/ 只读复制现有存档进去，方便直接读档联机？\n（原版存档不会被改动）'
                    % (slot, label),
                    parent=self.window)
                if should_seed:
                    sandbox.import_vanilla_saves(slot, role, root=ROOT)
                    role_has_sav = True
                    seeded_note = '（已从原版只读复制初始存档）'
                    self.refresh_sandbox_summary()
            elif not role_has_sav and role == 'client' and host_has_sav and self.net_mode.get() == 'local':
                sandbox.clone_host_to_client(slot, root=ROOT)
                role_has_sav = True
                seeded_note = '（已从主机联机档复制初始存档）'
                self.refresh_sandbox_summary()

            exe_path = ROOT / 'Blood root.exe'
            if not exe_path.is_file():
                raise ValueError('未找到游戏主程序：%s' % exe_path)
            launch_dir = ROOT / '_dev' / 'save-launch'
            launch_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f')
            ready_file = launch_dir / ('%s-%s.ready.json' % (role, stamp))
            log_file = launch_dir / ('%s-%s.log' % (role, stamp))
            launcher_script = ROOT / 'tools' / 'launch_sandboxed_game.py'
            cmd = [sys.executable, '-B', str(launcher_script),
                   '--role', role, '--coop-slot', slot,
                   '--exe', str(exe_path), '--root', str(ROOT),
                   '--ready-file', str(ready_file)]
            flags = (subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == 'nt' else 0
            stream = log_file.open('wb')
            try:
                proc = subprocess.Popen(
                    cmd, cwd=ROOT, stdin=subprocess.DEVNULL,
                    stdout=stream, stderr=subprocess.STDOUT,
                    env={**os.environ, 'PYTHONIOENCODING': 'utf-8'},
                    creationflags=flags)
            finally:
                stream.close()
            self.pending_launches[role] = {
                'proc': proc, 'ready_file': ready_file, 'log_file': log_file,
                'role': role, 'label': label, 'slot': slot, 'has_sav': role_has_sav,
                'deadline': time.monotonic() + 15.0}
            self.status.set('正在以独立联机档 %s 启动%s游戏%s，请稍候…' % (slot, label, seeded_note))
        except (OSError, ValueError, subprocess.SubprocessError, entry_gate.LegacyEntry) as error:
            self.status.set(str(error))

    def _poll_launches(self):
        for role, item in list(self.pending_launches.items()):
            ready_file = item['ready_file']
            if ready_file.exists():
                try:
                    data = json.loads(ready_file.read_text(encoding='utf-8'))
                except (OSError, ValueError):
                    data = None
                if isinstance(data, dict):
                    try:
                        ready_file.unlink()
                    except OSError:
                        pass
                    self.pending_launches.pop(role, None)
                    if data.get('ok'):
                        pid_str = str(data['pid'])
                        (self.host_pid if role == 'host' else self.client_pid).set(pid_str)
                        self._maybe_unlock_after_fresh_pids()
                        if self.host_pid.get().strip() and self.client_pid.get().strip() and self.net_mode.get() in ('local', 'local_remote_sim'):
                            btn = '启动模拟异地' if self.net_mode.get() == 'local_remote_sim' else '启动联机'
                            self.status.set('双窗口均已就绪（主机 %s / 二号 %s）；请在两窗读档进入地图后点“%s”。'
                                            % (self.host_pid.get(), self.client_pid.get(), btn))
                        else:
                            hint = '请读档进入地图' if item.get('has_sav', True) else '当前无旧档，请在标题画面选 NEW GAME 新建游戏进入地图（存档将自动写入独立联机档）'
                            self.status.set('已以独立联机档 %s 启动%s游戏（PID %s）；%s。' % (
                                item['slot'], item['label'], pid_str, hint))
                    else:
                        self.status.set('启动%s失败：%s' % (item['label'], data.get('error', '未知错误')))
                    continue
            code = item['proc'].poll()
            if code is not None or time.monotonic() >= item['deadline']:
                self.pending_launches.pop(role, None)
                detail = ''
                log_file = item.get('log_file')
                if log_file is not None and log_file.is_file():
                    try:
                        lines = [ln.strip() for ln in log_file.read_text(encoding='utf-8', errors='replace').splitlines() if ln.strip()]
                        if lines:
                            detail = '｜' + lines[-1][:300]
                    except OSError:
                        pass
                self.status.set('启动%s超时或提前退出（exit=%s）%s' % (item['label'], code, detail))

    def detect(self):
        denied = []
        mode = self.net_mode.get()
        try:
            rows, denied = inspect_processes()
            if mode == 'remote_client':
                found = model.detect_client_only_pid(rows, root=ROOT)
                self.host_pid.set('')
                self.client_pid.set(str(found['client_pid']))
                self._maybe_unlock_after_fresh_pids()
                warn = '' if found.get('client_sandboxed') else '（提示：该窗口非启动器按钮开启，未启用独立存档重定向）'
                self.status.set('已检测到客机窗口（PID %s）%s；进入实际地图后点击“连接房主”。' % (found['client_pid'], warn))
                return True
            found = model.detect_game_pids(rows, remote_host=(mode == 'remote_host'), root=ROOT)
            self.host_pid.set(str(found['host_pid']))
            if mode == 'remote_host':
                self.client_pid.set('')
                self._maybe_unlock_after_fresh_pids()
                warn = '' if found.get('host_sandboxed') else '（提示：该窗口非启动器按钮开启，未启用独立存档重定向）'
                self.status.set('已检测到主机窗口（PID %s）%s；进入地图后点“启动联机”，然后复制邀请码。' % (found['host_pid'], warn))
            else:
                self.client_pid.set(str(found['client_pid']))
                self._maybe_unlock_after_fresh_pids()
                warn = '' if (found.get('host_sandboxed') and found.get('client_sandboxed')) else '（提示：存在非启动器按钮开启的窗口，未启用独立存档重定向）'
                self.status.set('已检测到两个窗口（主机 %s / 二号 %s）%s；进入实际地图后点击“启动联机”。' % (
                    found['host_pid'], found['client_pid'], warn))
            return True
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            if denied:
                self.status.set(
                    '检测到游戏窗口 PID %s 权限不足（拒绝访问）：请关闭以管理员身份运行的游戏窗口并用本界面按钮重开，或以管理员身份运行本启动器。'
                    % '、'.join(str(p) for p in denied))
            else:
                self.status.set(str(error))
            return False

    def _slot_busy_with_game(self, slot, role=None):
        active = sandbox.load_active_sandboxes(processes(), root=ROOT)
        for row in active:
            if str(row.get('coop_slot')) == str(slot) and (role is None or row.get('role') == role):
                return row
        return None

    def import_vanilla(self, role):
        if self.child is not None:
            self.status.set('联机进行中，不能改动存档。')
            return
        slot = self.coop_slot.get().strip()
        busy_win = self._slot_busy_with_game(slot, role=role)
        if busy_win is not None:
            self.status.set('请先关闭正在使用联机档 %s 的游戏窗口（PID %s），再导入覆盖存档。' % (slot, busy_win['pid']))
            return
        label = '主机' if role == 'host' else ('客机' if self.net_mode.get() == 'remote_client' else '二号')
        try:
            info = sandbox.sandbox_summary(slot, root=ROOT)
            if any(f['name'].lower().endswith('.sav') for f in info[role]['files']):
                if not messagebox.askyesno(
                        '覆盖确认',
                        '联机档 %s 的%s目录已有存档，是否用原版 data/ 的存档覆盖它？\n（原版存档保持只读不变）' % (slot, label),
                        parent=self.window):
                    return
            copied = sandbox.import_vanilla_saves(slot, role, root=ROOT)
            self.refresh_sandbox_summary()
            self.status.set('已从原版只读导入 %d 个存档文件到联机档 %s（%s）。' % (len(copied), slot, label))
        except (OSError, ValueError) as error:
            self.status.set(str(error))

    def clone_host_save(self):
        if self.child is not None:
            self.status.set('联机进行中，不能改动存档。')
            return
        slot = self.coop_slot.get().strip()
        busy_win = self._slot_busy_with_game(slot, role='client')
        if busy_win is not None:
            self.status.set('请先关闭正在使用联机档 %s 的二号游戏窗口（PID %s），再同步覆盖存档。' % (slot, busy_win['pid']))
            return
        try:
            info = sandbox.sandbox_summary(slot, root=ROOT)
            if any(f['name'].lower().endswith('.sav') for f in info['client']['files']):
                if not messagebox.askyesno(
                        '同步覆盖确认',
                        '联机档 %s 的二号目录已有存档，是否用当前主机联机档覆盖二号档？' % slot,
                        parent=self.window):
                    return
            copied = sandbox.clone_host_to_client(slot, root=ROOT)
            self.refresh_sandbox_summary()
            self.status.set('已将主机联机档 %s（%d 个文件）同步复制到二号档。' % (slot, len(copied)))
        except (OSError, ValueError) as error:
            self.status.set(str(error))

    def delete_save(self):
        if self.child is not None:
            self.status.set('联机进行中，不能删除存档。')
            return
        slot = self.coop_slot.get().strip()
        busy_win = self._slot_busy_with_game(slot)
        if busy_win is not None:
            self.status.set('请先关闭正在使用联机档 %s 的游戏窗口（PID %s），再清空该槽存档。' % (slot, busy_win['pid']))
            return
        if not messagebox.askokcancel(
                '清空联机存档',
                '清空联机档 %s 的所有独立存档（含主机与二号）？原版 data/ 存档不会改动。此操作不能撤销。' % slot,
                parent=self.window):
            return
        try:
            removed = sandbox.clear_sandbox_slot(slot, root=ROOT)
            self.refresh_sandbox_summary()
            self.status.set('联机档 %s 已清空（移除 %s 个文件）。原版存档未改动。' % (slot, len(removed))
                            if removed else '联机档 %s 本来就是空的。原版存档未改动。' % slot)
        except (OSError, ValueError) as error:
            self.status.set(str(error))

    def _flags(self):
        return {'allow_death': True, 'absorption_proof': True, 'client_npc_attacks': False,
                'enemy_lifecycle': True, 'all_enemy_families': True, 'dual_target': True,
                'world_facts': True, 'boss_bars': True, 'encounter_events': True,
                'enemy_attack_replay': True}

    def _start_remote_client(self):
        model.gate(processes())
        # Auto-unpack if user pasted full BR1:... token directly into host or code box:
        for candidate_field in (self.client_target_host.get().strip(), self.client_join_code.get().strip()):
            if candidate_field.upper().startswith(('BR1:', 'BR2:')) or candidate_field.lower().startswith('br1://'):
                parsed = invite_code.parse_invite(candidate_field)
                self._fill_invite(parsed)
                break
        if not self.client_pid.get().strip():
            if not self.detect():
                return
        client_pid = int(self.client_pid.get().strip())
        host_text = self.client_target_host.get().strip()
        port_text = self.client_target_port.get().strip() or '18773'
        code_text = self.client_join_code.get().strip()
        paths = model.new_remote_client_folder(root=ROOT)
        command = model.build_remote_client_command(
            sys.executable, client_pid, host_text, int(port_text), code_text,
            paths['stop_file'], paths['output'], root=ROOT, tls_pin=self.client_pin)
        self.remote_client_paths = paths
        self.active_run_kind = 'remote_client'
        self.log = paths['log'].open('xb')
        env = {**os.environ, 'PYTHONIOENCODING': 'utf-8'}
        if self.client_pin:
            env['BR_COOP_ROOM_CODE'] = code_text
        self.child = subprocess.Popen(
            [str(part) for part in command], cwd=ROOT,
            stdin=subprocess.DEVNULL, stdout=self.log, stderr=subprocess.STDOUT,
            env=env,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
        )
        self.status.set('正在连接房主 %s:%s…请保持游戏处于实际地图画面。' % (host_text, port_text))
        self.gate_note.set('客机日志目录：' + str(paths['session']))
        self._set_idle_controls(False)
        self.stop_button.configure(state='normal')
        self.shared_button.configure(state='disabled')

    def start(self, follow=False):
        if self.child is not None or self.checking_tunnel:
            return
        if not follow:
            self.stopping = False
        if self.net_mode.get() == 'remote_client':
            try:
                self._start_remote_client()
            except (OSError, ValueError, subprocess.SubprocessError, entry_gate.LegacyEntry) as error:
                self.status.set(str(error))
                self._set_idle_controls(True)
                if self.log is not None:
                    self.log.close()
                    self.log = None
                self.remote_client_paths = None
                self.active_run_kind = None
            return
        try:
            rows = processes()
            model.gate(rows)
            remote_mode = (self.net_mode.get() == 'remote_host')
            sim_mode = (self.net_mode.get() == 'local_remote_sim')
            if not self.host_pid.get().strip() or (not remote_mode and not self.client_pid.get().strip()):
                if not self.detect():
                    return
                rows = processes()
            host = int(self.host_pid.get())
            client = 0 if remote_mode else int(self.client_pid.get())
            frp = (remote_mode and self.use_frp.get()) or (sim_mode and self.sim_use_tls.get())
            if frp:
                if remote_mode:
                    frp_tunnel.public_address(self.public_endpoint.get())
                try:
                    from cryptography import x509  # noqa: F401
                except ImportError as exc:
                    raise ValueError('TLS 加密房间缺少依赖。请在游戏目录执行 python -m pip install -r requirements-friend.txt 后重开启动器。') from exc
                self.room_pin = None
                self.join_code.set(secrets.token_urlsafe(24))
            sim_port = model.pick_loopback_port() if sim_mode else None
            sim_code = secrets.token_urlsafe(24) if sim_mode else None
            remote = ({'listen': '127.0.0.1', 'port': sim_port, 'join_code': sim_code} if sim_mode else
                      ({'listen': frp_tunnel.LISTEN if frp else '0.0.0.0',
                        'port': frp_tunnel.local_port(self.remote_port.get()),
                        'join_code': self.join_code.get()} if remote_mode else None))
            seconds, targets = 0, 0
            sync_mode = 'coop'
            coop_slot = self.coop_slot.get().strip()
            self._sync_coop_load_mode()
            client_mode = self.coop_client_mode.get()
            if client_mode not in ('resume_coop', 'personal', 'fresh'):
                client_mode = 'resume_coop'
            restore_source = 'latest_backup' if (self.restore_from_backup.get() and self._has_latest_backup) else 'official'
            load_mode = self.coop_load_mode.get()
            enemy_hp_scale = 2 if self.double_enemy_hp.get() else 1
            active_sandboxes = sandbox.load_active_sandboxes(rows, root=ROOT)
            host_rec = next((r for r in active_sandboxes if r.get('pid') == host), None)
            host_sandbox_dir = host_rec.get('save_dir') if isinstance(host_rec, dict) and host_rec.get('save_dir') else None
            coop_save_cfg = {
                'root': str(ROOT),
                'slot': coop_slot,
                'load_mode': load_mode,
                'client_mode': client_mode,
                'restore_source': restore_source,
            }
            if host_sandbox_dir:
                coop_save_cfg['host_sandbox_dir'] = host_sandbox_dir
            flags = self._flags()
            model.validate_options(seconds, targets, flags)
            if flags['absorption_proof']:
                flags['allow_death'] = True
            session_folder = model.new_folder()
            paths = model.trial_paths(session_folder)
            folder = paths['output']
            sim_plan = None
            sim_client_paths = None
            if sim_mode:
                sim_client_paths = model.new_remote_client_folder(root=ROOT)
                sim_plan = model.build_local_remote_sim_plan(
                    sys.executable, host, client, folder, sim_client_paths, seconds, targets, flags,
                    port=sim_port, join_code=sim_code, sync_mode=sync_mode, auto_shared=True,
                    coop_save=coop_save_cfg, enemy_hp_scale=enemy_hp_scale, use_tls=frp, root=ROOT)
                command = sim_plan['host_command']
            else:
                command = model.build_trial_command(
                    sys.executable, host, client, folder, seconds, targets, flags,
                    persistence=None, remote=remote, sync_mode=sync_mode, auto_shared=True,
                    coop_save=coop_save_cfg, enemy_hp_scale=enemy_hp_scale, frp=frp)
            self.folder = folder
            self.active_run_kind = 'coordinator'
            from coop.event_log import TrialEventLog
            self.launcher_events = TrialEventLog(session_folder / 'launcher-events.jsonl', 'launcher')
            self.launcher_events.emit('launcher', 'launcher_start', key=True,
                payload={'host_pid': host, 'client_pid': client, 'trial_folder': str(folder),
                         'coop_slot': coop_slot, 'sync_mode': sync_mode, 'coop_load_mode': load_mode,
                         'coop_client_mode': client_mode, 'restore_source': restore_source,
                         'enemy_hp_scale': enemy_hp_scale,
                         'native_sandbox': True, 'remote_client': remote_mode or sim_mode,
                         'local_remote_sim': sim_mode})
            self.last_status_mtime = None
            self.last_status_change = time.monotonic()
            self.heartbeat_stale = False
            self.log = paths['log'].open('xb')
            env = {**os.environ, 'PYTHONIOENCODING': 'utf-8'}
            if frp:
                env['BR_COOP_ROOM_CODE'] = remote['join_code']
            self.child = subprocess.Popen([str(part) for part in command], cwd=ROOT,
                stdin=subprocess.DEVNULL, stdout=self.log, stderr=subprocess.STDOUT,
                env=env,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            if sim_mode:
                self.sim_client_paths = sim_client_paths
                if sim_plan['use_tls']:
                    self.sim_client_pending = {
                        'client_pid': client, 'port': sim_port, 'join_code': sim_code,
                        'paths': sim_client_paths, 'reconnect_seconds': sim_plan['reconnect_seconds'],
                    }
                else:
                    self._spawn_sim_client(sim_plan['client_command'], sim_client_paths, code=None)
            self.shared_requested = False
            self.update_invite_preview()
            self.status.set('正在启动本地模拟异地联机（127.0.0.1:%s%s），自动连接远程客机代理…'
                            % (sim_port, ' + TLS' if frp else '') if sim_mode else
                            '正在创建 Sakura FRP 房间，监听就绪后即可复制邀请码。' if frp else
                            '房主正在监听端口 %s；请点击“复制邀请码”发给朋友，朋友在启动器选“我是客机”点“粘贴邀请码→连接房主”。'
                            % remote['port'] if remote_mode else
                            '已启动联机助手；等待两端角色心跳（就绪后自动进入共享战斗）。')
            self.refresh_sandbox_summary()
            self.gate_note.set(('输出目录：%s｜模拟客机日志：%s' % (folder, sim_client_paths['session'])) if sim_mode else ('输出目录：' + str(folder)))
            self._set_idle_controls(False)
            self.stop_button.configure(state='normal')
            self.shared_button.configure(state='disabled')
        except (OSError, ValueError, subprocess.SubprocessError, entry_gate.LegacyEntry) as error:
            self.status.set(str(error))
            self._set_idle_controls(True)
            if self.launcher_events is not None:
                self.launcher_events.emit('launcher', 'launcher_start_failed', key=True, payload={'error': str(error)})
            try:
                if self.log is not None:
                    self.log.write((json.dumps({'kind': 'launcher_start_failed', 'error': str(error),
                        'at': time.time()}, separators=(',', ':')) + '\n').encode('utf-8'))
                    self.log.flush()
            except (OSError, ValueError):
                pass
            if self.log is not None:
                self.log.close()
                self.log = None
            if self.folder is not None and not (self.folder / 'result.json').exists():
                self.folder = None
            self.active_run_kind = None

    def _spawn_sim_client(self, command, paths, code=None):
        self.sim_client_log = paths['log'].open('xb')
        env = {**os.environ, 'PYTHONIOENCODING': 'utf-8'}
        if code:
            env['BR_COOP_ROOM_CODE'] = code
        self.sim_client_child = subprocess.Popen(
            [str(part) for part in command], cwd=ROOT,
            stdin=subprocess.DEVNULL, stdout=self.sim_client_log, stderr=subprocess.STDOUT,
            env=env,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
        )

    def _poll_sim_client_pending(self):
        if self.sim_client_pending is None or self.folder is None:
            return
        from coop.tunnel_tls import PIN
        pending = self.sim_client_pending
        try:
            ready = json.loads((self.folder / 'frp-ready.json').read_text(encoding='utf-8'))
            pin = ready['pin']
            if ready['port'] != pending['port'] or not PIN.fullmatch(pin):
                return
        except (OSError, ValueError, KeyError, TypeError):
            return
        self.sim_client_pending = None
        client_cmd = model.build_remote_client_command(
            sys.executable, pending['client_pid'], '127.0.0.1', pending['port'], pending['join_code'],
            pending['paths']['stop_file'], pending['paths']['output'],
            reconnect_seconds=pending['reconnect_seconds'], root=ROOT, tls_pin=pin)
        self._spawn_sim_client(client_cmd, pending['paths'], code=pending['join_code'])

    def _cleanup_sim_client(self, signal_stop=False):
        self.sim_client_pending = None
        if signal_stop and self.sim_client_paths is not None:
            try:
                stop_file = self.sim_client_paths['stop_file']
                if not stop_file.exists():
                    stop_file.write_text('stop\n', encoding='utf-8')
            except OSError:
                pass
        if self.sim_client_child is not None:
            try:
                self.sim_client_child.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                pass
            if self.sim_client_child.poll() is not None:
                self.sim_client_child = None
        if self.sim_client_child is None and self.sim_client_log is not None:
            try:
                self.sim_client_log.close()
            except OSError:
                pass
            self.sim_client_log = None
            self.sim_client_paths = None

    def start_shared(self):
        if self.child is None or self.folder is None or self.active_run_kind != 'coordinator':
            return
        try:
            model.control_phase(self.folder, 'shared')
            self.shared_requested = True
            if self.launcher_events is not None:
                self.launcher_events.emit('launcher', 'launcher_phase_request', key=True, payload={'phase': 'shared'})
            self.status.set('已请求进入共享战斗阶段。')
            self.shared_button.configure(state='disabled')
        except (OSError, ValueError) as error:
            self.status.set(str(error))

    def request_stop(self):
        self.stopping = True
        if self.follow_after_id is not None:
            try:
                self.window.after_cancel(self.follow_after_id)
            except tk.TclError:
                pass
            self.follow_after_id = None
        if self.child is None:
            return
        if self.active_run_kind == 'remote_client':
            try:
                if self.remote_client_paths is not None:
                    self.remote_client_paths['stop_file'].write_text('stop\n', encoding='utf-8')
                self.status.set('已请求断开客机；请保持实际地图画面，等待客机原生清理完成。')
                self.stop_button.configure(state='disabled')
            except OSError as error:
                self.status.set(str(error))
            return
        if self.folder is None:
            return
        try:
            model.control_phase(self.folder, 'stop')
            self.status.set('已请求停止；请保持实际地图运行，等待原生清理。')
            self.shared_button.configure(state='disabled')
            self.stop_button.configure(state='disabled')
        except (OSError, ValueError) as error:
            self.status.set(str(error))

    def _finish_remote_client(self):
        code = self.child.poll() if self.child is not None else None
        if self.log is not None:
            self.log.close()
            self.log = None
        self.child = None
        paths = self.remote_client_paths
        self.remote_client_paths = None
        self.active_run_kind = None
        verdict = model.remote_client_cleanup_verdict(
            paths['output'] if paths else None,
            log_path=paths['log'] if paths else None,
            child_running=False,
        )
        self.verdict = verdict
        state = verdict.get('state')
        if state == 'clean':
            self.status.set('客机已断开且清理已确认（退出码 %s）。可以随时重新连接。' % code)
        elif state == 'not_attached':
            detail = verdict.get('detail') or ''
            self.status.set('客机尚未接入游戏即结束，请核对地址/端口/加入码后重试。' + ('详情：' + detail if detail else ''))
        elif state == 'clean_error':
            self.status.set('客机连接中断，但原生清理已确认，可以重连。原因：' + str(verdict.get('session_error', ''))[:400])
        else:
            self.status.set('客机连接结束（退出码 %s）：%s' % (code, verdict.get('message', '')))
        self._set_idle_controls(True)
        self.start_button.configure(state='normal' if state in ('clean', 'clean_error', 'not_attached', 'unknown') else 'disabled')
        self.shared_button.configure(state='disabled')
        self.stop_button.configure(state='disabled')
        self.refresh_sandbox_summary()
        if self.closing:
            self.window.destroy()

    def _current_pid_set(self):
        pids = set()
        for raw in (self.host_pid.get().strip(), self.client_pid.get().strip()):
            if raw.isdigit():
                pids.add(int(raw))
        return pids

    def _maybe_unlock_after_fresh_pids(self):
        blocked = getattr(self, 'blocked_pids', None)
        if not blocked:
            return
        current = self._current_pid_set()
        if current and not (current & blocked):
            self.blocked_pids = set()
            if self.child is None:
                self.start_button.configure(state='normal')

    def _finish(self):
        if self.active_run_kind == 'remote_client':
            self._finish_remote_client()
            return
        code = self.child.poll() if self.child is not None else None
        if self.log is not None:
            self.log.close()
            self.log = None
        self.child = None
        self._cleanup_sim_client(signal_stop=True)
        self.active_run_kind = None
        self.room_pin = None
        self.update_invite_preview()
        if self.launcher_events is not None:
            self.launcher_events.emit('launcher', 'launcher_child_exit', key=True, payload={'exit_code': code})
            self.launcher_events.close()
            self.launcher_events = None
        if self.folder is not None:
            model.merge_launcher_evidence(self.folder.parent)
        self.verdict = model.cleanup_verdict(self.folder) if self.folder is not None else {'state': 'unknown', 'message': ''}
        state = self.verdict.get('state')
        if state == 'clean':
            self.blocked_pids = set()
            self.status.set('清理已确认（退出码 %s）。可以重新启动。' % code)
        elif state == 'not_attached':
            self.blocked_pids = set()
            self.status.set('启动未成功，尚未接入游戏，可以重试。' + self.verdict.get('detail', ''))
        elif state == 'clean_error':
            self.blocked_pids = set()
            reason = self.verdict.get('reason')
            if reason in ('remote_disconnected', 'process_exited'):
                self.status.set(self.verdict.get('message', '联机已结束，存活窗口已安全清理，可以重新启动。'))
            else:
                self.status.set('联机运行失败，但两端清理已确认，可以修正后重试。原因：'
                                + str(self.verdict.get('session_error', ''))[:600])
        elif state == 'blocked':
            self.blocked_pids = self._current_pid_set()
            self.status.set('清理未确认：%s。请关闭当前游戏窗口后用本界面重新启动游戏，按钮会自动解锁。' % self.verdict.get('message'))
        else:
            self.blocked_pids = self._current_pid_set()
            self.status.set('联机已结束（退出码 %s），未收到清理确认；请关闭并重开游戏窗口后再启动联机。' % code)
        self._set_idle_controls(True)
        self.start_button.configure(state='normal' if state in ('clean', 'clean_error', 'not_attached') else 'disabled')
        self.shared_button.configure(state='disabled')
        self.stop_button.configure(state='disabled')
        self.refresh_sandbox_summary()
        if self.closing:
            self.window.destroy()

    def _read_room_pin(self):
        if self.room_pin or not self.folder or not self.use_frp.get() or self.net_mode.get() != 'remote_host':
            return
        from coop.tunnel_tls import PIN
        try:
            ready = json.loads((self.folder / 'frp-ready.json').read_text(encoding='utf-8'))
            pin = ready['pin']
            if ready['port'] != frp_tunnel.local_port(self.remote_port.get()) or not PIN.fullmatch(pin):
                return
        except (OSError, ValueError, KeyError, TypeError):
            return
        self.room_pin = pin
        self.update_invite_preview()
        self.copy_invite_button.configure(state='normal')
        self.status.set('房间已在本机就绪。请复制 BR2 邀请码私发给朋友，保持 Sakura 隧道运行。')

    def poll(self):
        self._poll_launches()
        if self.child is not None:
            if self.active_run_kind == 'remote_client':
                c_status = model.read_remote_client_status(
                    self.remote_client_paths['output'] if self.remote_client_paths else None)
                if c_status is not None:
                    self.status.set(model.remote_client_status_text(c_status, running=True))
                if self.child.poll() is not None:
                    self._finish()
            else:
                self._read_room_pin()
                self._poll_sim_client_pending()
                if self.sim_client_child is not None and self.sim_client_child.poll() is not None:
                    self._cleanup_sim_client(signal_stop=False)
                status = model.read_status(self.folder) if self.folder is not None else None
                try:
                    status_path = self.folder / 'status.json'
                    mtime = status_path.stat().st_mtime_ns if status_path.exists() else None
                except OSError:
                    mtime = self.last_status_mtime
                if mtime != self.last_status_mtime:
                    self.last_status_mtime = mtime
                    self.last_status_change = time.monotonic()
                    self.heartbeat_stale = False
                elif (not self.heartbeat_stale and time.monotonic() - self.last_status_change >= 30
                        and self.child.poll() is None and self.launcher_events is not None):
                    self.heartbeat_stale = True
                    self.launcher_events.emit('launcher', 'launcher_heartbeat_stale', key=True,
                        payload={'seconds_without_status_change': 30, 'status_available': status is not None})
                if status is not None:
                    self.status.set(model.status_text(status, running=True))
                    self.save_status.set(model.persistence_text(status))
                    self.shared_button.configure(state='normal' if model.can_start_shared(status) else 'disabled')
                    if not self.shared_requested and model.can_start_shared(status):
                        self.start_shared()
                if self.child.poll() is not None:
                    self._finish()
        try:
            if not self.window.winfo_exists():
                return
            self.window.after(250, self.poll)
        except tk.TclError:
            pass

    def close(self):
        if self.closing and self.child is not None and self.child.poll() is None:
            if messagebox.askyesno(
                    '仍在等待游戏清理',
                    '联机助手正在等待游戏返回地图完成清理。\n是否立即关闭启动器窗口？（不会强行关闭游戏窗口）',
                    parent=self.window):
                self.window.destroy()
            return
        self.closing = True
        if self.follow_after_id is not None:
            try:
                self.window.after_cancel(self.follow_after_id)
            except tk.TclError:
                pass
            self.follow_after_id = None
        if self.child is not None and self.child.poll() is None:
            self.request_stop()
            self.status.set('正在等待原生清理；完成后窗口会自动关闭（再次点关闭可强制退出界面）。')
        else:
            self.window.destroy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--self-check', action='store_true')
    parser.add_argument('--client-mode', action='store_true', help='Open directly in Remote Client (join friend) mode')
    parser.add_argument('--host-mode', action='store_true', help='Open directly in Remote Host mode')
    parser.add_argument('--local-remote-sim', action='store_true', help='Open directly in Local Remote-Coop Simulation mode')
    parser.add_argument('--sakura-host', action='store_true', help='Open the TCP tunnel host panel')
    parser.add_argument('--enemy-proof', action='store_true', help='Preset the bundled native enemy-projectile acceptance run; waits for the operator to start')
    args = parser.parse_args()
    initial_mode = (
        'remote_client' if args.client_mode else
        'local_remote_sim' if args.local_remote_sim else
        ('remote_host' if args.host_mode or args.sakura_host else 'local')
    )
    window = tk.Tk()
    if args.self_check:
        window.withdraw()
    ui = Launcher(window, self_check=args.self_check, initial_mode=initial_mode, sakura=args.sakura_host)
    if args.self_check:
        window.update_idletasks()
        if window.state() != 'withdrawn' or ui.child is not None or ui.folder is not None or ui.pending_launches:
            raise RuntimeError('launcher self-check started a visible window or helper')
        print(json.dumps({'launcher_constructed': True, 'visible': False, 'game_launched': False,
                          'game_instrumented': False, 'control_file_written': False,
                          'role': 'client' if args.client_mode else 'trial',
                          'net_mode': ui.net_mode.get(),
                          'sync_mode': ui.sync_mode.get(),
                          'coop_load_mode': ui.coop_load_mode.get(),
                          'coop_client_mode': ui.coop_client_mode.get(),
                          'enemy_hp_scale': 2 if ui.double_enemy_hp.get() else 1,
                          'restore_from_backup': bool(ui.restore_from_backup.get()),
                          'boss_warp_removed': not hasattr(ui, 'boss_warp_button'),
                          'required_size': ui.required_size,
                          'minimum_size': window.minsize(), 'defaults': ui._flags()}, ensure_ascii=False))
        window.destroy()
    else:
        window.mainloop()


if __name__ == '__main__':
    main()
