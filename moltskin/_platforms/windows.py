"""Windows host adapter: Win32 process, window and singleton-lock operations.

The implementation uses only the Python standard library (`ctypes` against
`kernel32`, `user32`, `ntdll` and `psapi`) so a portable install needs no
platform-specific binary extension.

Two Windows behaviours differ from the POSIX adapter and are handled here:

* Chromium does not create the ``SingletonLock`` symlink used on macOS/Linux.
  It opens ``<user-data-dir>/lockfile`` and keeps it open, so the directory is
  owned while that file cannot be opened exclusively.
* Browser processes cannot be asked to exit with a signal. ``send_stop`` posts
  ``WM_CLOSE`` to the browser's top-level windows, which lets Chromium flush
  Cookies and LocalStorage before exiting.
"""

from __future__ import annotations

import ctypes
import os
import re
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

from .base import PlatformAdapter

# --- Win32 constants -------------------------------------------------------
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_TERMINATE = 0x0001
STILL_ACTIVE = 259
ERROR_SHARING_VIOLATION = 32
WM_CLOSE = 0x0010
SW_RESTORE = 9
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
HWND_TOP = 0
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
OPEN_EXISTING = 3
FILE_ATTRIBUTE_NORMAL = 0x80
TH32CS_SNAPPROCESS = 0x00000002
STATUS_INFO_LENGTH_MISMATCH = 0xC0000004
STATUS_BUFFER_TOO_SMALL = 0xC0000023
PROCESS_COMMAND_LINE_INFORMATION = 60

_USER_DATA_DIR = re.compile(
    r'(?:"--user-data-dir=([^"]+)"|--user-data-dir=(?:"([^"]*)"|(\S+)))'
)
_HELPER_SWITCH = " --type="

if sys.platform == "win32":  # pragma: no cover - Windows-only ctypes plumbing
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
else:  # Keep the module importable for tests and documentation builds.
    WNDENUMPROC = None


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


_kernel32 = None
_user32 = None
_ntdll = None


def _kernel32_lib():
    global _kernel32
    if _kernel32 is None:
        _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        _kernel32.OpenProcess.restype = wintypes.HANDLE
        _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        _kernel32.CloseHandle.restype = wintypes.BOOL
        _kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        _kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        _kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
        ]
        _kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        _kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        _kernel32.TerminateProcess.restype = wintypes.BOOL
        _kernel32.CreateFileW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
        ]
        _kernel32.CreateFileW.restype = wintypes.HANDLE
        _kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        _kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        _kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        _kernel32.Process32FirstW.restype = wintypes.BOOL
        _kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        _kernel32.Process32NextW.restype = wintypes.BOOL
        _kernel32.GetCurrentThreadId.restype = wintypes.DWORD
        _kernel32.GetCurrentThreadId.argtypes = []
    return _kernel32


def _user32_lib():
    global _user32
    if _user32 is None:
        _user32 = ctypes.WinDLL("user32", use_last_error=True)
        _user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
        _user32.EnumWindows.restype = wintypes.BOOL
        _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        _user32.IsWindowVisible.argtypes = [wintypes.HWND]
        _user32.IsWindowVisible.restype = wintypes.BOOL
        _user32.IsIconic.argtypes = [wintypes.HWND]
        _user32.IsIconic.restype = wintypes.BOOL
        _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        _user32.ShowWindow.restype = wintypes.BOOL
        _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        _user32.GetWindowRect.restype = wintypes.BOOL
        _user32.SetWindowPos.argtypes = [
            wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, wintypes.UINT,
        ]
        _user32.SetWindowPos.restype = wintypes.BOOL
        _user32.BringWindowToTop.argtypes = [wintypes.HWND]
        _user32.BringWindowToTop.restype = wintypes.BOOL
        _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        _user32.SetForegroundWindow.restype = wintypes.BOOL
        _user32.GetForegroundWindow.argtypes = []
        _user32.GetForegroundWindow.restype = wintypes.HWND
        _user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
        _user32.AttachThreadInput.restype = wintypes.BOOL
        _user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        _user32.PostMessageW.restype = wintypes.BOOL
        _user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]
        _user32.keybd_event.restype = None
    return _user32


def _ntdll_lib():
    global _ntdll
    if _ntdll is None:
        _ntdll = ctypes.WinDLL("ntdll")
        _ntdll.NtQueryInformationProcess.argtypes = [
            wintypes.HANDLE, wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG,
            ctypes.POINTER(wintypes.ULONG),
        ]
        _ntdll.NtQueryInformationProcess.restype = ctypes.c_uint32
    return _ntdll


# --- Pure helpers (testable on any host) ------------------------------------
def user_data_dir_argument(command_line: str) -> str | None:
    """Return the ``--user-data-dir`` value from a Windows command line."""
    match = _USER_DATA_DIR.search(command_line or "")
    if match is None:
        return None
    value = next((g for g in match.groups() if g is not None), "")
    return value.strip().strip('"') or None


def normalized_path(path: str | os.PathLike[str]) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(os.fspath(path))))


def command_belongs_to_profile(command_line: str, profile_dir: Path) -> bool:
    """True when the command line opens exactly this profile directory.

    Browser helper processes (renderer, GPU, network) repeat the switch, so a
    ``--type=`` command never belongs to the browser window that owns it.
    """
    if not command_line or _HELPER_SWITCH in command_line:
        return False
    value = user_data_dir_argument(command_line)
    if value is None:
        return False
    return normalized_path(value) == normalized_path(profile_dir)


def _window_area(user32, hwnd: int) -> int:
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return 0
    return max(0, rect.right - rect.left) * max(0, rect.bottom - rect.top)


# --- Window control ---------------------------------------------------------
def process_window_handles(pid: int) -> list[int]:
    """Every top-level window handle owned by ``pid`` (visible or hidden)."""
    if sys.platform != "win32" or not isinstance(pid, int) or pid <= 0:
        return []
    user32 = _user32_lib()
    handles: list[int] = []

    def _collect(hwnd, _lparam):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid:
            handles.append(int(hwnd))
        return True

    callback = WNDENUMPROC(_collect)
    user32.EnumWindows(callback, 0)
    return handles


def visible_windows(pid: int) -> list[int]:
    user32 = _user32_lib()
    return [hwnd for hwnd in process_window_handles(pid) if user32.IsWindowVisible(hwnd)]


def foreground_pid() -> int:
    if sys.platform != "win32":
        return 0
    user32 = _user32_lib()
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return 0
    owner = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
    return int(owner.value)


def _force_foreground(hwnd: int) -> bool:
    user32 = _user32_lib()
    kernel32 = _kernel32_lib()
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    current = kernel32.GetCurrentThreadId()
    foreground = user32.GetForegroundWindow()
    target_thread = user32.GetWindowThreadProcessId(hwnd, None)
    foreground_thread = user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
    attached: list[int] = []
    for thread_id in {target_thread, foreground_thread}:
        if thread_id and thread_id != current:
            if user32.AttachThreadInput(current, thread_id, True):
                attached.append(thread_id)
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetWindowPos(
            hwnd, HWND_TOP, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW
        )
        user32.SetForegroundWindow(hwnd)
    finally:
        for thread_id in attached:
            user32.AttachThreadInput(current, thread_id, False)
    if user32.GetForegroundWindow() != hwnd:
        # Windows refuses SetForegroundWindow while the shell holds the
        # foreground lock. A synthetic ALT press releases it for one call.
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, 2, 0)  # KEYEVENTF_KEYUP
        user32.SetForegroundWindow(hwnd)
    return user32.GetForegroundWindow() == hwnd


def bring_process_to_front(pid: int, timeout: float = 0.0) -> bool:
    """Raise the process main window, waiting up to ``timeout`` for it to exist."""
    if sys.platform != "win32" or not isinstance(pid, int) or pid <= 0:
        return False
    user32 = _user32_lib()
    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        handles = visible_windows(pid)
        if handles:
            main = max(handles, key=lambda hwnd: _window_area(user32, hwnd))
            return _force_foreground(main)
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.1)


def bring_process_windows_to_front(pids: list[int]) -> None:
    """Arrange/raise helper used after a multi-window tile operation."""
    if sys.platform != "win32":
        return
    for pid in dict.fromkeys(int(p) for p in pids if int(p) > 0):
        try:
            bring_process_to_front(pid)
        except OSError:
            continue


def set_process_window_bounds(
    pid: int,
    left: int,
    top: int,
    width: int,
    height: int,
) -> dict[str, int] | None:
    """Move and resize the primary visible top-level window of ``pid`` on Windows."""
    if sys.platform != "win32" or not isinstance(pid, int) or pid <= 0:
        return None
    user32 = _user32_lib()
    handles = visible_windows(pid)
    if not handles:
        return None
    main = max(handles, key=lambda hwnd: _window_area(user32, hwnd))
    user32.ShowWindow(main, SW_RESTORE)
    ok = user32.SetWindowPos(
        main,
        HWND_TOP,
        int(left),
        int(top),
        int(width),
        int(height),
        SWP_NOZORDER | SWP_NOACTIVATE,
    )
    if not ok:
        return None
    rect = wintypes.RECT()
    if user32.GetWindowRect(main, ctypes.byref(rect)):
        return {
            "left": int(rect.left),
            "top": int(rect.top),
            "width": max(1, int(rect.right - rect.left)),
            "height": max(1, int(rect.bottom - rect.top)),
        }
    return {"left": int(left), "top": int(top), "width": int(width), "height": int(height)}


def _query_command_line(pid: int) -> str | None:
    """Read the PEB command line through ``NtQueryInformationProcess`` (fast)."""
    ntdll = _ntdll_lib()
    kernel32 = _kernel32_lib()
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        size = 0x2000
        for _ in range(4):
            buffer = ctypes.create_string_buffer(size)
            returned = wintypes.ULONG()
            status = int(
                ntdll.NtQueryInformationProcess(
                    handle, PROCESS_COMMAND_LINE_INFORMATION, buffer, size, ctypes.byref(returned)
                )
            ) & 0xFFFFFFFF
            if status in (STATUS_INFO_LENGTH_MISMATCH, STATUS_BUFFER_TOO_SMALL):
                size = max(int(returned.value), size // 2) * 2
                continue
            if status != 0:
                return None
            length = ctypes.c_ushort.from_buffer(buffer, 0).value
            pointer = ctypes.c_void_p.from_buffer(buffer, ctypes.sizeof(ctypes.c_void_p)).value
            if not pointer or not length:
                return None
            offset = pointer - ctypes.addressof(buffer)
            if offset < 0 or offset + length > size:
                return None
            return buffer.raw[offset:offset + length].decode("utf-16-le", "replace")
        return None
    finally:
        kernel32.CloseHandle(handle)


def _powershell_command_line(pid: int) -> str | None:
    """Fallback for hosts where the PEB query is unavailable."""
    script = f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').CommandLine"
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=8,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    command = result.stdout.strip() if result.returncode == 0 else ""
    return command or None


class WindowsPlatform(PlatformAdapter):
    family = "windows"
    supports_chromium = True
    unsupported_chromium_message = ""

    def host_os_label(self) -> str:
        if sys.platform == "win32":
            try:
                return f"Windows {sys.getwindowsversion().major} (build {sys.getwindowsversion().build})"
            except AttributeError:  # pragma: no cover - non-Windows import
                pass
        return "Windows"

    def host_arch(self) -> str:
        return os.environ.get("PROCESSOR_ARCHITECTURE", "AMD64").lower()

    def default_chromium_binary(self) -> Path:
        configured = os.environ.get("MOLTSKIN_CHROMIUM_BINARY")
        if configured:
            return Path(configured).expanduser()
        _here = Path(__file__).resolve()
        root = _here.parents[2] if _here.parent.name == '_platforms' else _here.parents[1]
        local_app_data = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        installed = local_app_data / "Moltskin" / "Chromium" / "chrome.exe"
        candidates = [
            root / "Browser" / "chrome.exe",
            root / "Chromium" / "chrome.exe",
            root / "Application" / "chrome.exe",
            root / "chrome.exe",
        ]
        if getattr(sys, "frozen", False):
            candidates.insert(0, Path(sys.executable).resolve().parent / "Chromium" / "chrome.exe")
        for candidate in candidates:
            if candidate.is_file():
                return candidate
        return installed

    def resolve_chromium_binary(self, path: Path) -> Path:
        if path.is_dir():
            return path / "chrome.exe"
        return path

    def chromium_build_files(self, binary: Path) -> tuple[Path, ...]:
        dll = binary.with_name("chrome.dll")
        if dll.is_file():
            return (binary, dll)
        return (binary, *sorted(binary.parent.glob("[0-9]*/chrome.dll")))

    def chromium_catalog_glob(self) -> str:
        return "*/chrome.exe"

    def pid_alive(self, pid: int | None) -> bool:
        if sys.platform != "win32" or not isinstance(pid, int) or not 0 < pid <= 2**31 - 1:
            return False
        kernel32 = _kernel32_lib()
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)

    def process_command(self, pid: int) -> str | None:
        if sys.platform != "win32" or not isinstance(pid, int) or pid <= 0:
            return None
        return _query_command_line(pid) or _powershell_command_line(pid)

    def process_list(self) -> list[tuple[int, str]]:
        if sys.platform != "win32":
            return []
        kernel32 = _kernel32_lib()
        snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        invalid = wintypes.HANDLE(-1).value
        if not snapshot or int(snapshot) == invalid:
            raise OSError("无法枚举本机进程")
        pids: list[int] = []
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(entry)
            if not kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
                raise OSError("无法枚举本机进程")
            while True:
                if entry.th32ProcessID > 0:
                    pids.append(int(entry.th32ProcessID))
                if not kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                    break
        finally:
            kernel32.CloseHandle(snapshot)
        rows: list[tuple[int, str]] = []
        for pid in pids:
            command = _query_command_line(pid)
            if command:
                rows.append((pid, command))
        return rows

    def process_image_path(self, pid: int) -> str | None:
        if sys.platform != "win32" or not isinstance(pid, int) or not 0 < pid <= 2**31 - 1:
            return None
        kernel32 = _kernel32_lib()
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return None
        try:
            buffer = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(len(buffer))
            if not kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                return None
            return buffer.value or None
        finally:
            kernel32.CloseHandle(handle)

    def process_executable(self, pid: int) -> str | None:
        image_path = self.process_image_path(pid)
        if not image_path:
            return None
        return Path(image_path).name or None

    def pids_under_directory(
        self,
        root_dir: Path | str,
        *,
        exclude_pids: set[int] | None = None,
    ) -> list[int]:
        """Return active PIDs whose executable image path resides under ``root_dir``."""
        if sys.platform != "win32":
            return []
        prefix = normalized_path(root_dir).rstrip("\\/") + os.sep
        excluded = set(exclude_pids or ())
        kernel32 = _kernel32_lib()
        snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        invalid = wintypes.HANDLE(-1).value
        if not snapshot or int(snapshot) == invalid:
            return []
        pids: list[int] = []
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(entry)
            if not kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
                return []
            while True:
                pid = int(entry.th32ProcessID)
                if pid > 0 and pid not in excluded:
                    pids.append(pid)
                if not kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                    break
        finally:
            kernel32.CloseHandle(snapshot)
        matched: list[int] = []
        for pid in pids:
            img = self.process_image_path(pid)
            if img and normalized_path(img).startswith(prefix):
                matched.append(pid)
        return matched

    def process_start_kwargs(self) -> dict:
        return {"creationflags": 0x00000200}  # CREATE_NEW_PROCESS_GROUP

    def send_stop(self, pid: int, engine: str) -> None:
        """Ask Chromium to exit through its window procedure.

        Posting ``WM_CLOSE`` lets the browser run its normal shutdown path, so
        Cookies, LocalStorage and session state reach SQLite before exit. A
        headless browser has no window to close, so it is terminated directly;
        ``launcher.stop`` still prefers this method over ``send_kill``.
        """
        if sys.platform != "win32" or not isinstance(pid, int) or pid <= 0:
            return
        handles = visible_windows(pid)
        if not handles:
            self.send_kill(pid)
            return
        user32 = _user32_lib()
        for hwnd in handles:
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)

    def send_kill(self, pid: int) -> None:
        if sys.platform != "win32" or not isinstance(pid, int) or pid <= 0:
            return
        # Always attempt process-tree termination first so Chromium GPU/NetworkService/Renderer
        # child processes do not survive and keep Cookies/LocalStorage handles locked.
        try:
            res = subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=8,
                check=False,
            )
            if res.returncode == 0:
                return
        except (OSError, subprocess.SubprocessError):
            pass
        kernel32 = _kernel32_lib()
        handle = kernel32.OpenProcess(PROCESS_TERMINATE, False, pid)
        if handle:
            try:
                kernel32.TerminateProcess(handle, 1)
            finally:
                kernel32.CloseHandle(handle)

    def launch_environment(self, timezone: str) -> dict[str, str] | None:
        if not timezone:
            return None
        return {**os.environ, "TZ": timezone}

    def disposable_keychain_args(self) -> list[str]:
        return []

    def owns_lock(self, profile_dir: Path, pid: int) -> bool:
        if not isinstance(pid, int) or not self.pid_alive(pid):
            return False
        if not self.chromium_owns_directory(profile_dir):
            return False
        return self.matches_process(profile_dir, pid)

    def matches_process(self, profile_dir: Path, pid: int) -> bool:
        command = self.process_command(pid)
        if command is None:
            return False
        return command_belongs_to_profile(command, profile_dir)

    def chromium_owns_directory(self, user_data: Path) -> bool:
        """Detect the exclusive ``lockfile`` Chromium holds on Windows."""
        if sys.platform != "win32":
            return False
        lockfile = Path(user_data) / "lockfile"
        if not lockfile.is_file():
            return False
        kernel32 = _kernel32_lib()
        handle = kernel32.CreateFileW(
            str(lockfile),
            GENERIC_READ | GENERIC_WRITE,
            0,  # No sharing: any live owner makes this call fail.
            None,
            OPEN_EXISTING,
            FILE_ATTRIBUTE_NORMAL,
            None,
        )
        invalid = wintypes.HANDLE(-1).value
        if not handle or int(handle) == invalid:
            return ctypes.get_last_error() == ERROR_SHARING_VIOLATION
        kernel32.CloseHandle(handle)
        # Opened exclusively: the file is a stale leftover from a crash.
        return False

    def find_profile_process(self, profile_dir: Path) -> int | None:
        """PID of the browser window that owns ``profile_dir`` (no ``--type=``)."""
        try:
            processes = self.process_list()
        except OSError:
            return None
        candidates = [
            pid for pid, command in processes if command_belongs_to_profile(command, profile_dir)
        ]
        return min(candidates) if candidates else None


def find_process_for_user_data(profile_dir: Path) -> int | None:
    """Module-level helper for the window manager and panel launcher."""
    return WindowsPlatform().find_profile_process(Path(profile_dir))
