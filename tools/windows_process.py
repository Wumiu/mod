"""Read-only Windows process access, with explicit pointer-width WinAPI signatures."""
import ctypes
from ctypes import wintypes as wt
import os

if __package__:
    from .fusion_runtime import Region
else:
    from fusion_runtime import Region


class MemoryInformation(ctypes.Structure):
    _fields_ = [('BaseAddress', ctypes.c_uint64), ('AllocationBase', ctypes.c_uint64),
                ('AllocationProtect', ctypes.c_uint32), ('PartitionId', ctypes.c_uint16),
                ('_alignment', ctypes.c_uint16), ('RegionSize', ctypes.c_uint64),
                ('State', ctypes.c_uint32), ('Protect', ctypes.c_uint32),
                ('Type', ctypes.c_uint32), ('_padding', ctypes.c_uint32)]


class ModuleEntry(ctypes.Structure):
    _fields_ = [('dwSize', wt.DWORD), ('th32ModuleID', wt.DWORD),
                ('th32ProcessID', wt.DWORD), ('GlblcntUsage', wt.DWORD),
                ('ProccntUsage', wt.DWORD), ('modBaseAddr', ctypes.c_void_p),
                ('modBaseSize', wt.DWORD), ('hModule', wt.HMODULE),
                ('szModule', wt.WCHAR * 256), ('szExePath', wt.WCHAR * 260)]


class WindowsProcess:
    def __init__(self, pid):
        if os.name != 'nt':
            raise OSError('Live capture requires Windows; offline evidence comparison works on Linux.')
        if ctypes.sizeof(ctypes.c_void_p) != 8:
            raise OSError('Use 64-bit Python to inspect the 32-bit game safely.')
        self.pid = pid
        self.api = ctypes.WinDLL('kernel32', use_last_error=True)
        signatures = {
            'OpenProcess': ([wt.DWORD, wt.BOOL, wt.DWORD], wt.HANDLE),
            'CloseHandle': ([wt.HANDLE], wt.BOOL),
            'ReadProcessMemory': ([wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)], wt.BOOL),
            'VirtualQueryEx': ([wt.HANDLE, ctypes.c_void_p, ctypes.POINTER(MemoryInformation), ctypes.c_size_t], ctypes.c_size_t),
            'GetProcessTimes': ([wt.HANDLE, ctypes.POINTER(wt.FILETIME), ctypes.POINTER(wt.FILETIME), ctypes.POINTER(wt.FILETIME), ctypes.POINTER(wt.FILETIME)], wt.BOOL),
            'QueryFullProcessImageNameW': ([wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)], wt.BOOL),
            'IsWow64Process': ([wt.HANDLE, ctypes.POINTER(wt.BOOL)], wt.BOOL),
            'GetExitCodeProcess': ([wt.HANDLE, ctypes.POINTER(wt.DWORD)], wt.BOOL),
            'CreateToolhelp32Snapshot': ([wt.DWORD, wt.DWORD], wt.HANDLE),
            'Module32FirstW': ([wt.HANDLE, ctypes.POINTER(ModuleEntry)], wt.BOOL),
            'Module32NextW': ([wt.HANDLE, ctypes.POINTER(ModuleEntry)], wt.BOOL),
        }
        for name, (arguments, result) in signatures.items():
            function = getattr(self.api, name)
            function.argtypes, function.restype = arguments, result
        # No PROCESS_VM_WRITE, PROCESS_VM_OPERATION, hooks or input injection.
        self.handle = self.api.OpenProcess(0x0010 | 0x0400, False, pid)
        if not self.handle:
            err = ctypes.get_last_error()
            if err == 87:
                raise ProcessLookupError(
                    '游戏进程 PID %s 已关闭或无效（WinError 87），请确认游戏窗口仍在运行。' % (pid,)
                )
            raise ctypes.WinError(err)
        try:
            if hasattr(self.api, 'IsWow64Process2'):
                function = self.api.IsWow64Process2
                function.argtypes = [wt.HANDLE, ctypes.POINTER(ctypes.c_uint16), ctypes.POINTER(ctypes.c_uint16)]
                function.restype = wt.BOOL
                machine, native = ctypes.c_uint16(), ctypes.c_uint16()
                if not function(self.handle, ctypes.byref(machine), ctypes.byref(native)):
                    raise ctypes.WinError(ctypes.get_last_error())
                is_x86 = machine.value == 0x014C  # IMAGE_FILE_MACHINE_I386
            else:
                wow = wt.BOOL()
                if not self.api.IsWow64Process(self.handle, ctypes.byref(wow)):
                    raise ctypes.WinError(ctypes.get_last_error())
                is_x86 = bool(wow.value)
            if not is_x86:
                raise OSError('This layout targets a 32-bit Windows game, not a 64-bit process.')
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        if self.handle:
            if not self.api.CloseHandle(self.handle):
                raise ctypes.WinError(ctypes.get_last_error())
            self.handle = None

    def is_running(self):
        code = wt.DWORD()
        if not self.api.GetExitCodeProcess(self.handle, ctypes.byref(code)):
            raise ctypes.WinError(ctypes.get_last_error())
        return code.value == 259  # STILL_ACTIVE

    def metadata(self):
        start, end, kernel, user = (wt.FILETIME() for _ in range(4))
        if not self.api.GetProcessTimes(self.handle, ctypes.byref(start), ctypes.byref(end), ctypes.byref(kernel), ctypes.byref(user)):
            raise ctypes.WinError(ctypes.get_last_error())
        name = ctypes.create_unicode_buffer(32768)
        length = wt.DWORD(len(name))
        if not self.api.QueryFullProcessImageNameW(self.handle, 0, name, ctypes.byref(length)):
            raise ctypes.WinError(ctypes.get_last_error())
        return {'pid': self.pid, 'process_started_100ns': start.dwLowDateTime | (start.dwHighDateTime << 32),
                'image_path': name.value, 'target_bits': 32, 'reader_bits': 64,
                'modules': self.modules()}

    def modules(self):
        invalid = ctypes.c_void_p(-1).value
        handle = invalid
        for _ in range(3):
            handle = self.api.CreateToolhelp32Snapshot(0x08 | 0x10, self.pid)
            if handle != invalid:
                break
            if ctypes.get_last_error() != 24:  # ERROR_BAD_LENGTH may be transient.
                raise ctypes.WinError(ctypes.get_last_error())
        if handle == invalid:
            raise ctypes.WinError(ctypes.get_last_error())
        modules = []
        try:
            entry = ModuleEntry()
            entry.dwSize = ctypes.sizeof(entry)
            found = self.api.Module32FirstW(handle, ctypes.byref(entry))
            while found:
                modules.append({'name': entry.szModule, 'path': entry.szExePath,
                                'base': entry.modBaseAddr, 'size': entry.modBaseSize})
                found = self.api.Module32NextW(handle, ctypes.byref(entry))
            if ctypes.get_last_error() != 18:  # ERROR_NO_MORE_FILES
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            if not self.api.CloseHandle(handle):
                raise ctypes.WinError(ctypes.get_last_error())
        return modules

    def read(self, address, size):
        if size < 0 or size > 8 * 1024 * 1024 or not (0 <= address <= address + size <= 0x100000000):
            raise ValueError('read exceeds 32-bit target or bounded read size')
        if size == 0:
            return b''
        output = ctypes.create_string_buffer(size)
        count = ctypes.c_size_t()
        ok = self.api.ReadProcessMemory(self.handle, ctypes.c_void_p(address), output, size, ctypes.byref(count))
        return output.raw if ok and count.value == size else None

    def regions(self):
        address = 0
        while address < 0x100000000:
            info = MemoryInformation()
            result = self.api.VirtualQueryEx(self.handle, ctypes.c_void_p(address), ctypes.byref(info), ctypes.sizeof(info))
            if result != ctypes.sizeof(info):
                # Windows reports ERROR_INVALID_PARAMETER above the target's user
                # address ceiling (which may be below 4GiB for a non-LAA x86 game).
                if result == 0 and ctypes.get_last_error() == 87 and address >= 0x7FFF0000:
                    break
                raise ctypes.WinError(ctypes.get_last_error())
            end = int(info.BaseAddress + info.RegionSize)
            if end <= address:
                raise OSError('VirtualQueryEx returned a non-advancing memory region')
            if info.State == 0x1000 and not info.Protect & 0x100 and info.Protect & 0xFF in (0x02, 0x04, 0x08, 0x20, 0x40, 0x80):
                yield Region(int(info.BaseAddress), min(end, 0x100000000) - int(info.BaseAddress), int(info.Protect))
            address = end
