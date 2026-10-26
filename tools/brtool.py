
# -*- coding: utf-8 -*-
"""Low-level Windows helpers: DPI-aware window capture, input injection, process memory."""
import ctypes, ctypes.wintypes as wt, time, subprocess, struct
from ctypes import wintypes

u32 = ctypes.WinDLL("user32", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)

# ---- DPI awareness ----
try:
    ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)  # PER_MONITOR_DPI_AWARE
except Exception:
    try:
        u32.SetProcessDPIAware()
    except Exception:
        pass

class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

def find_pid(name="Blood root.exe"):
    p = subprocess.run(["tasklist", "/FI", "IMAGENAME eq %s" % name, "/FO", "CSV", "/NH"],
                       capture_output=True, text=True)
    pids = []
    for line in p.stdout.splitlines():
        parts = [x.strip('"') for x in line.split('","')]
        if len(parts) > 1 and parts[0].lower() == name.lower():
            pids.append(int(parts[1]))
    return pids

def _iter_windows(pid):
    res = []
    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def cb(h, l):
        p = wt.DWORD()
        u32.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid and u32.IsWindowVisible(h):
            res.append(h)
        return True
    u32.EnumWindows(cb, 0)
    return res

def window_title(h):
    n = u32.GetWindowTextLengthW(h)
    b = ctypes.create_unicode_buffer(n + 2)
    u32.GetWindowTextW(h, b, n + 2)
    return b.value

def main_hwnd(pid):
    best = 0; bestarea = 0
    for h in _iter_windows(pid):
        r = RECT(); u32.GetWindowRect(h, ctypes.byref(r))
        a = (r.right - r.left) * (r.bottom - r.top)
        if a > bestarea:
            bestarea = a; best = h
    return best

def focus(h):
    u32.ShowWindow(h, 9)
    u32.SetForegroundWindow(h)
    time.sleep(0.15)

def client_box(h):
    cr = RECT(); u32.GetClientRect(h, ctypes.byref(cr))
    pt = POINT(0, 0); u32.ClientToScreen(h, ctypes.byref(pt))
    return (pt.x, pt.y, pt.x + cr.right, pt.y + cr.bottom)

def capture(h, path):
    from PIL import ImageGrab
    box = client_box(h)
    img = ImageGrab.grab(bbox=box, all_screens=True)
    img.save(path)
    return box, img.size

# ---- input ----
KEYEVENTF_KEYUP = 0x0002
INPUT_KEYBOARD = 1
VK = dict(left=0x25, up=0x26, right=0x27, down=0x28, z=0x5A, x=0x58, c=0x43, v=0x56,
          a=0x41, s=0x53, d=0x44, m=0x4D, k=0x4B, esc=0x1B, ret=0x0D, space=0x20,
          f5=0x74, f7=0x76, f8=0x77, i=0x49, enter=0x0D, shift=0x10, tab=0x09)

# The game reads DirectInput8, which ignores virtual-key SendInput. Inject raw scan codes.
SC = dict(left=0x4B, up=0x48, right=0x4D, down=0x50, z=0x2C, x=0x2D, c=0x2E, v=0x2F,
          k=0x25, m=0x32, a=0x1E, s=0x1F, d=0x20, esc=0x01, ret=0x1C, space=0x39,
          i=0x17, f5=0x3F, f7=0x41, f8=0x42)
EXTENDED = {'left', 'up', 'right', 'down'}
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_SCANCODE = 0x0008

class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]

class _INPUTunion(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("pad", ctypes.c_byte * 32)]

class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTunion)]

def _sc(name):
    if isinstance(name, str):
        return SC.get(name)
    return None


def key_down(name):
    sc = _sc(name)
    if sc is None:
        vk = VK[name] if isinstance(name, str) else name
        inp = INPUT(type=INPUT_KEYBOARD, u=_INPUTunion(ki=KEYBDINPUT(vk, 0, 0, 0, None)))
        u32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        return
    ext = KEYEVENTF_EXTENDEDKEY if name in EXTENDED else 0
    inp = INPUT(type=INPUT_KEYBOARD, u=_INPUTunion(
        ki=KEYBDINPUT(0, sc, KEYEVENTF_SCANCODE | ext, 0, None)))
    u32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def key_up(name):
    sc = _sc(name)
    if sc is None:
        vk = VK[name] if isinstance(name, str) else name
        inp = INPUT(type=INPUT_KEYBOARD, u=_INPUTunion(ki=KEYBDINPUT(vk, 0, KEYEVENTF_KEYUP, 0, None)))
        u32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        return
    ext = KEYEVENTF_EXTENDEDKEY if name in EXTENDED else 0
    inp = INPUT(type=INPUT_KEYBOARD, u=_INPUTunion(
        ki=KEYBDINPUT(0, sc, KEYEVENTF_SCANCODE | ext | KEYEVENTF_KEYUP, 0, None)))
    u32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

def tap(name, ms=60, wait=0.15):
    key_down(name); time.sleep(ms / 1000.0); key_up(name); time.sleep(wait)

def hold(name, ms):
    key_down(name); time.sleep(ms / 1000.0); key_up(name)

# ---- process memory ----
PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
PROCESS_VM_OPERATION = 0x0008
PROCESS_QUERY_INFORMATION = 0x0400
MEM_COMMIT = 0x1000

class MEMORY_BASIC_INFORMATION64(ctypes.Structure):
    _fields_ = [("BaseAddress", ctypes.c_ulonglong), ("AllocationBase", ctypes.c_ulonglong),
                ("AllocationProtect", wintypes.DWORD), ("__alignment1", wintypes.DWORD),
                ("RegionSize", ctypes.c_ulonglong), ("State", wintypes.DWORD),
                ("Protect", wintypes.DWORD), ("Type", wintypes.DWORD), ("__alignment2", wintypes.DWORD)]

class Process:
    def __init__(self, pid):
        self.pid = pid
        self.h = k32.OpenProcess(PROCESS_VM_READ | PROCESS_VM_WRITE | PROCESS_VM_OPERATION | PROCESS_QUERY_INFORMATION, False, pid)
        if not self.h:
            raise OSError("OpenProcess failed: %d" % ctypes.get_last_error())

    def regions(self):
        out = []
        addr = 0
        mbi = MEMORY_BASIC_INFORMATION64()
        while addr < 0x7FFFFFFFFFFF:
            if k32.VirtualQueryEx(self.h, ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi)) == 0:
                break
            if mbi.State == MEM_COMMIT and (mbi.Protect & 0xFF) not in (0x01, 0x00) and mbi.RegionSize > 0:
                # readable but not NOACCESS or GUARD
                if not (mbi.Protect & 0x100):
                    out.append((mbi.BaseAddress, mbi.RegionSize, mbi.Protect))
            addr = mbi.BaseAddress + mbi.RegionSize
            if addr <= mbi.BaseAddress:
                break
        return out

    def read(self, addr, size):
        buf = ctypes.create_string_buffer(size)
        n = ctypes.c_size_t(0)
        ok = k32.ReadProcessMemory(self.h, ctypes.c_void_p(addr), buf, size, ctypes.byref(n))
        if not ok:
            return None
        return buf.raw[:n.value]

    def write(self, addr, data):
        n = ctypes.c_size_t(0)
        return bool(k32.WriteProcessMemory(self.h, ctypes.c_void_p(addr), data, len(data), ctypes.byref(n)))

    def u32(self, addr):
        b = self.read(addr, 4)
        return None if b is None else struct.unpack("<I", b)[0]

    def i32(self, addr):
        b = self.read(addr, 4)
        return None if b is None else struct.unpack("<i", b)[0]

    def u64(self, addr):
        b = self.read(addr, 8)
        return None if b is None else struct.unpack("<Q", b)[0]

    def module_base(self, name):
        import re
        mods = self.modules()
        for m in mods:
            if m[0].lower() == name.lower():
                return m
        return None

    def modules(self):
        class MODULEENTRY32W(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD), ("th32ModuleID", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                        ("GlblcntUsage", wintypes.DWORD), ("ProccntUsage", wintypes.DWORD),
                        ("modBaseAddr", ctypes.POINTER(ctypes.c_byte)), ("modBaseSize", wintypes.DWORD),
                        ("hModule", wt.HMODULE), ("szModule", wintypes.WCHAR * 256), ("szExePath", wintypes.WCHAR * 260)]
        TH32CS_SNAPMODULE = 0x8
        TH32CS_SNAPMODULE32 = 0x10
        snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, self.pid)
        me = MODULEENTRY32W(); me.dwSize = ctypes.sizeof(me)
        res = []
        if k32.Module32FirstW(snap, ctypes.byref(me)):
            while True:
                res.append((me.szModule, ctypes.cast(me.modBaseAddr, ctypes.c_void_p).value, me.modBaseSize))
                if not k32.Module32NextW(snap, ctypes.byref(me)):
                    break
        k32.CloseHandle(snap)
        return res


def activate(h, topmost=False):
    if topmost:
        u32.SetWindowPos(h, -1, 0, 0, 0, 0, 0x0001 | 0x0002)
    u32.SwitchToThisWindow(h, True)
    fg = u32.GetForegroundWindow()
    fgt = u32.GetWindowThreadProcessId(fg, None)
    cur = k32.GetCurrentThreadId()
    u32.AttachThreadInput(cur, fgt, True)
    u32.BringWindowToTop(h)
    u32.SetForegroundWindow(h)
    u32.SetFocus(h)
    u32.AttachThreadInput(cur, fgt, False)
    time.sleep(0.25)
    return u32.GetForegroundWindow() == h

def post_key(h, vk):
    u32.PostMessageW(h, 0x0100, vk, 0)
    time.sleep(0.05)
    u32.PostMessageW(h, 0x0101, vk, 0xC0000001)
