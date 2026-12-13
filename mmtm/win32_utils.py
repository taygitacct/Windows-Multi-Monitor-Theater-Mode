"""Windows API helpers: DPI, AppUserModelID, mutex, DWM accent, icons, monitors, hotkeys, autostart."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
import struct
import sys
from typing import Callable, Dict, List, Optional, Tuple

import mss
from PySide6.QtCore import QAbstractNativeEventFilter, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap

from mmtm import APP_NAME, APP_USER_MODEL_ID, IS_WINDOWS

RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_REG_VALUE = "WindowsMultiMonitorTheaterMode"


# ---------------------------------------------------------------------------
# DPI, Taskbar Identity & Single-Instance Mutex
# ---------------------------------------------------------------------------

def enable_per_monitor_dpi_awareness() -> None:
    if not IS_WINDOWS:
        return
    try:
        user32 = ctypes.windll.user32
        if hasattr(user32, "SetProcessDpiAwarenessContext"):
            user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        else:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass


def set_windows_app_user_model_id() -> None:
    if not IS_WINDOWS:
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        pass


def acquire_single_instance_mutex() -> Tuple[Optional[int], bool]:
    if not IS_WINDOWS:
        return (None, False)
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        handle = kernel32.CreateMutexW(None, False, "Local\\MMTM_SingleInstance_Mutex_v1")
        ERROR_ALREADY_EXISTS = 183
        if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
            if handle:
                kernel32.CloseHandle(handle)
            return (None, True)
        return (handle, False)
    except Exception:
        return (None, False)


def release_single_instance_mutex(handle: Optional[int]) -> None:
    if IS_WINDOWS and handle:
        try:
            ctypes.windll.kernel32.CloseHandle(handle)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Auto-Start with Windows
# ---------------------------------------------------------------------------

def set_windows_autostart(enabled: bool) -> bool:
    if not IS_WINDOWS:
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                if getattr(sys, "frozen", False):
                    cmd = f'"{sys.executable}"'
                else:
                    script = Path(__file__).resolve().parent.parent / "mmtm.py"
                    py_exe = Path(sys.executable)
                    pyw = py_exe.with_name("pythonw.exe")
                    runner = pyw if pyw.exists() else py_exe
                    cmd = f'"{runner}" "{script}"'
                winreg.SetValueEx(key, RUN_REG_VALUE, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, RUN_REG_VALUE)
                except FileNotFoundError:
                    pass
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# DWM Accent Color & Window Titlebar
# ---------------------------------------------------------------------------

def get_windows_accent_color() -> Tuple[int, int, int]:
    default_rgb = (0, 120, 212)
    if not IS_WINDOWS:
        return default_rgb
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\DWM") as key:
            try:
                val, _ = winreg.QueryValueEx(key, "AccentColor")
                return (val & 0xFF, (val >> 8) & 0xFF, (val >> 16) & 0xFF)
            except FileNotFoundError:
                pass
            try:
                val, _ = winreg.QueryValueEx(key, "ColorizationColor")
                return ((val >> 16) & 0xFF, (val >> 8) & 0xFF, val & 0xFF)
            except FileNotFoundError:
                pass
    except Exception:
        pass
    try:
        color = wintypes.DWORD()
        opaque = wintypes.BOOL()
        if ctypes.windll.dwmapi.DwmGetColorizationColor(
            ctypes.byref(color), ctypes.byref(opaque)
        ) == 0:
            v = color.value
            return ((v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF)
    except Exception:
        pass
    return default_rgb


def apply_dwm_accent_titlebar(hwnd: int, rgb: Tuple[int, int, int], text_rgb: Tuple[int, int, int]) -> None:
    if not IS_WINDOWS or not hwnd:
        return
    try:
        dwmapi = ctypes.windll.dwmapi
        cap_ref = wintypes.DWORD(rgb[0] | (rgb[1] << 8) | (rgb[2] << 16))
        txt_ref = wintypes.DWORD(text_rgb[0] | (text_rgb[1] << 8) | (text_rgb[2] << 16))
        dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), 35, ctypes.byref(cap_ref), ctypes.sizeof(cap_ref))
        dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), 36, ctypes.byref(txt_ref), ctypes.sizeof(txt_ref))
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Icon Loading (PyInstaller _MEIPASS + Embedded PNG Extraction + WM_SETICON)
# ---------------------------------------------------------------------------

def find_ico_path() -> Optional[Path]:
    candidates: List[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "mmtm.ico")
    candidates.extend([
        Path(sys.executable).resolve().parent / "mmtm.ico",
        Path(__file__).resolve().parent.parent / "mmtm.ico",
        Path.cwd() / "mmtm.ico",
    ])
    for c in candidates:
        if c.is_file():
            return c
    return None


def apply_win32_window_icon(hwnd: int, ico_path: Optional[Path]) -> None:
    if not IS_WINDOWS or not hwnd or ico_path is None or not ico_path.is_file():
        return
    try:
        user32 = ctypes.windll.user32
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x00000010
        WM_SETICON = 0x0080
        ICON_SMALL, ICON_BIG = 0, 1
        GCLP_HICON, GCLP_HICONSM = -14, -34

        user32.LoadImageW.restype = wintypes.HANDLE
        user32.LoadImageW.argtypes = [
            wintypes.HINSTANCE,
            wintypes.LPCWSTR,
            wintypes.UINT,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        user32.SendMessageW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]

        sm_cx = user32.GetSystemMetrics(49) or 16
        sm_cy = user32.GetSystemMetrics(50) or 16
        bg_cx = user32.GetSystemMetrics(11) or 32
        bg_cy = user32.GetSystemMetrics(12) or 32

        h_small = user32.LoadImageW(None, str(ico_path), IMAGE_ICON, sm_cx, sm_cy, LR_LOADFROMFILE)
        h_big = user32.LoadImageW(None, str(ico_path), IMAGE_ICON, bg_cx, bg_cy, LR_LOADFROMFILE)

        set_class_ptr = getattr(user32, "SetClassLongPtrW", user32.SetClassLongW)
        set_class_ptr.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]

        if h_small:
            user32.SendMessageW(wintypes.HWND(hwnd), WM_SETICON, ICON_SMALL, h_small)
            set_class_ptr(wintypes.HWND(hwnd), GCLP_HICONSM, h_small)
        if h_big:
            user32.SendMessageW(wintypes.HWND(hwnd), WM_SETICON, ICON_BIG, h_big)
            set_class_ptr(wintypes.HWND(hwnd), GCLP_HICON, h_big)
    except Exception:
        pass


def load_app_icon(accent_rgb: Tuple[int, int, int]) -> QIcon:
    ico_path = find_ico_path()
    if ico_path is not None:
        try:
            data = ico_path.read_bytes()
            if len(data) >= 6:
                _, typ, count = struct.unpack_from("<HHH", data, 0)
                if typ == 1 and count > 0:
                    icon = QIcon()
                    for i in range(count):
                        off = 6 + i * 16
                        if off + 16 > len(data):
                            break
                        _, _, _, _, _, _, size, offset = struct.unpack_from("<BBBBHHII", data, off)
                        chunk = data[offset:offset + size]
                        if chunk.startswith(b"\x89PNG"):
                            pix = QPixmap()
                            if pix.loadFromData(chunk, "PNG") and not pix.isNull():
                                icon.addPixmap(pix)
                    if icon.availableSizes():
                        return icon
        except Exception:
            pass
        icon = QIcon(str(ico_path))
        if not icon.isNull() and icon.availableSizes():
            return icon

    pix = QPixmap(64, 64)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setBrush(QColor(*accent_rgb))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(4, 10, 56, 44, 10, 10)
    p.setBrush(QColor(20, 24, 34))
    p.drawRoundedRect(12, 18, 40, 28, 5, 5)
    p.end()
    return QIcon(pix)


def set_window_topmost(hwnd: int, x: int, y: int, width: int, height: int) -> None:
    if not IS_WINDOWS or not hwnd:
        return
    try:
        ctypes.windll.user32.SetWindowPos(
            wintypes.HWND(hwnd),
            wintypes.HWND(-1),
            x,
            y,
            width,
            height,
            0x0010 | 0x0040,  # SWP_NOACTIVATE | SWP_SHOWWINDOW
        )
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Monitor Enumeration
# ---------------------------------------------------------------------------

@dataclass
class MonitorInfo:
    device_name: str
    short_device: str
    friendly_name: str
    x: int
    y: int
    width: int
    height: int
    refresh_hz: int
    is_primary: bool

    @property
    def display_label(self) -> str:
        primary_tag = " (Primary)" if self.is_primary else ""
        hz_tag = f" @ {self.refresh_hz} Hz" if self.refresh_hz > 0 else ""
        if self.friendly_name and self.friendly_name != self.short_device:
            return f"{self.short_device}{primary_tag} — {self.friendly_name}  [{self.width} × {self.height}{hz_tag}]"
        return f"{self.short_device}{primary_tag}  [{self.width} × {self.height}{hz_tag}]"


def _get_friendly_monitor_names() -> Dict[str, str]:
    names: Dict[str, str] = {}
    if not IS_WINDOWS:
        return names
    try:
        user32 = ctypes.windll.user32
        QDC_ONLY_ACTIVE_PATHS = 0x00000002

        class LUID(ctypes.Structure):
            _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]

        class PATH_SRC(ctypes.Structure):
            _fields_ = [("adapterId", LUID), ("id", wintypes.UINT), ("modeInfoIdx", wintypes.UINT), ("statusFlags", wintypes.UINT)]

        class RATIONAL(ctypes.Structure):
            _fields_ = [("Numerator", wintypes.UINT), ("Denominator", wintypes.UINT)]

        class PATH_TGT(ctypes.Structure):
            _fields_ = [
                ("adapterId", LUID), ("id", wintypes.UINT), ("modeInfoIdx", wintypes.UINT),
                ("outputTechnology", wintypes.UINT), ("rotation", wintypes.UINT), ("scaling", wintypes.UINT),
                ("refreshRate", RATIONAL), ("scanLineOrdering", wintypes.UINT),
                ("targetAvailable", wintypes.BOOL), ("statusFlags", wintypes.UINT),
            ]

        class PATH_INFO(ctypes.Structure):
            _fields_ = [("sourceInfo", PATH_SRC), ("targetInfo", PATH_TGT), ("flags", wintypes.UINT)]

        class MODE_INFO(ctypes.Structure):
            _fields_ = [("_raw", ctypes.c_byte * 64)]

        class HDR(ctypes.Structure):
            _fields_ = [("type", wintypes.UINT), ("size", wintypes.UINT), ("adapterId", LUID), ("id", wintypes.UINT)]

        class SRC_NAME(ctypes.Structure):
            _fields_ = [("header", HDR), ("viewGdiDeviceName", wintypes.WCHAR * 32)]

        class TGT_NAME(ctypes.Structure):
            _fields_ = [
                ("header", HDR), ("flags", wintypes.UINT), ("outputTechnology", wintypes.UINT),
                ("edidManufactureId", wintypes.USHORT), ("edidProductCodeId", wintypes.USHORT),
                ("connectorInstance", wintypes.UINT), ("monitorFriendlyDeviceName", wintypes.WCHAR * 64),
                ("monitorDevicePath", wintypes.WCHAR * 128),
            ]

        n_paths = wintypes.UINT()
        n_modes = wintypes.UINT()
        if user32.GetDisplayConfigBufferSizes(QDC_ONLY_ACTIVE_PATHS, ctypes.byref(n_paths), ctypes.byref(n_modes)) != 0:
            return names
        paths = (PATH_INFO * n_paths.value)()
        modes = (MODE_INFO * n_modes.value)()
        if user32.QueryDisplayConfig(QDC_ONLY_ACTIVE_PATHS, ctypes.byref(n_paths), paths, ctypes.byref(n_modes), modes, None) != 0:
            return names

        for i in range(n_paths.value):
            p = paths[i]
            src = SRC_NAME()
            src.header.type, src.header.size = 1, ctypes.sizeof(SRC_NAME)
            src.header.adapterId, src.header.id = p.sourceInfo.adapterId, p.sourceInfo.id
            tgt = TGT_NAME()
            tgt.header.type, tgt.header.size = 2, ctypes.sizeof(TGT_NAME)
            tgt.header.adapterId, tgt.header.id = p.targetInfo.adapterId, p.targetInfo.id
            if (
                user32.DisplayConfigGetDeviceInfo(ctypes.byref(src)) == 0
                and user32.DisplayConfigGetDeviceInfo(ctypes.byref(tgt)) == 0
            ):
                gdi = src.viewGdiDeviceName.strip()
                friendly = tgt.monitorFriendlyDeviceName.strip()
                if gdi and friendly:
                    names[gdi] = friendly
    except Exception:
        pass
    return names


def enumerate_monitors() -> List[MonitorInfo]:
    if not IS_WINDOWS:
        results: List[MonitorInfo] = []
        with mss.mss() as sct:
            for idx, m in enumerate(sct.monitors[1:], start=1):
                results.append(
                    MonitorInfo(
                        device_name=f"\\\\.\\DISPLAY{idx}",
                        short_device=f"DISPLAY{idx}",
                        friendly_name="Display",
                        x=m["left"], y=m["top"], width=m["width"], height=m["height"],
                        refresh_hz=60, is_primary=(idx == 1),
                    )
                )
        return results

    user32 = ctypes.windll.user32
    friendly_map = _get_friendly_monitor_names()

    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32),
        ]

    class DISPLAY_DEVICEW(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD), ("DeviceName", wintypes.WCHAR * 32),
            ("DeviceString", wintypes.WCHAR * 128), ("StateFlags", wintypes.DWORD),
            ("DeviceID", wintypes.WCHAR * 128), ("DeviceKey", wintypes.WCHAR * 128),
        ]

    class DEVMODEW(ctypes.Structure):
        _fields_ = [
            ("dmDeviceName", wintypes.WCHAR * 32), ("dmSpecVersion", wintypes.WORD),
            ("dmDriverVersion", wintypes.WORD), ("dmSize", wintypes.WORD),
            ("dmDriverExtra", wintypes.WORD), ("dmFields", wintypes.DWORD),
            ("dmPositionX", wintypes.LONG), ("dmPositionY", wintypes.LONG),
            ("dmDisplayOrientation", wintypes.DWORD), ("dmDisplayFixedOutput", wintypes.DWORD),
            ("dmColor", ctypes.c_short), ("dmDuplex", ctypes.c_short),
            ("dmYResolution", ctypes.c_short), ("dmTTOption", ctypes.c_short),
            ("dmCollate", ctypes.c_short), ("dmFormName", wintypes.WCHAR * 32),
            ("dmLogPixels", wintypes.WORD), ("dmBitsPerPel", wintypes.DWORD),
            ("dmPelsWidth", wintypes.DWORD), ("dmPelsHeight", wintypes.DWORD),
            ("dmDisplayFlags", wintypes.DWORD), ("dmDisplayFrequency", wintypes.DWORD),
            ("dmICMMethod", wintypes.DWORD), ("dmICMIntent", wintypes.DWORD),
            ("dmMediaType", wintypes.DWORD), ("dmDitherType", wintypes.DWORD),
            ("dmReserved1", wintypes.DWORD), ("dmReserved2", wintypes.DWORD),
            ("dmPanningWidth", wintypes.DWORD), ("dmPanningHeight", wintypes.DWORD),
        ]

    results: List[MonitorInfo] = []
    MONITORENUMPROC = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM
    )

    def _callback(hmonitor, hdc, lprect, lparam):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if not user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
            return True
        dev = info.szDevice
        rc = info.rcMonitor
        w, h, hz = rc.right - rc.left, rc.bottom - rc.top, 0
        dm = DEVMODEW()
        dm.dmSize = ctypes.sizeof(DEVMODEW)
        if user32.EnumDisplaySettingsW(dev, -1, ctypes.byref(dm)):
            w = int(dm.dmPelsWidth) or w
            h = int(dm.dmPelsHeight) or h
            hz = int(dm.dmDisplayFrequency)
        friendly = friendly_map.get(dev, "")
        if not friendly:
            dd = DISPLAY_DEVICEW()
            dd.cb = ctypes.sizeof(DISPLAY_DEVICEW)
            if user32.EnumDisplayDevicesW(dev, 0, ctypes.byref(dd), 0):
                friendly = dd.DeviceString.strip()
        results.append(
            MonitorInfo(
                device_name=dev,
                short_device=dev.replace("\\\\.\\", ""),
                friendly_name=friendly or "Monitor",
                x=int(rc.left), y=int(rc.top), width=w, height=h,
                refresh_hz=hz, is_primary=bool(info.dwFlags & 1),
            )
        )
        return True

    user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(_callback), 0)
    results.sort(key=lambda m: (not m.is_primary, m.device_name))
    return results


# ---------------------------------------------------------------------------
# Global Hotkeys (Ctrl+Alt+T, Ctrl+Alt+M, Ctrl+Alt+Right)
# ---------------------------------------------------------------------------

class GlobalHotkeyManager(QAbstractNativeEventFilter):
    """Registers and dispatches Windows global hotkeys via RegisterHotKey."""

    HOTKEY_TOGGLE = 1001
    HOTKEY_CYCLE_MODE = 1002
    HOTKEY_CYCLE_PATTERN = 1003

    def __init__(self, on_hotkey: Callable[[int], None]) -> None:
        super().__init__()
        self._on_hotkey = on_hotkey
        self._hwnd: Optional[int] = None
        self._registered: List[int] = []

    def register(self, hwnd: int) -> None:
        if not IS_WINDOWS or not hwnd:
            return
        self.unregister()
        self._hwnd = hwnd
        user32 = ctypes.windll.user32
        MOD_ALT = 0x0001
        MOD_CONTROL = 0x0002
        MOD_NOREPEAT = 0x4000
        mods = MOD_CONTROL | MOD_ALT | MOD_NOREPEAT
        bindings = [
            (self.HOTKEY_TOGGLE, mods, 0x54),        # T
            (self.HOTKEY_CYCLE_MODE, mods, 0x4D),    # M
            (self.HOTKEY_CYCLE_PATTERN, mods, 0x27), # Right Arrow
        ]
        for hk_id, mod, vk in bindings:
            if user32.RegisterHotKey(wintypes.HWND(hwnd), hk_id, mod, vk):
                self._registered.append(hk_id)

    def unregister(self) -> None:
        if not IS_WINDOWS or not self._hwnd:
            return
        user32 = ctypes.windll.user32
        for hk_id in self._registered:
            try:
                user32.UnregisterHotKey(wintypes.HWND(self._hwnd), hk_id)
            except Exception:
                pass
        self._registered.clear()

    def nativeEventFilter(self, eventType, message):
        if not IS_WINDOWS or eventType not in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            return False, 0
        try:
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x0312:  # WM_HOTKEY
                hk_id = int(msg.wParam)
                if hk_id in self._registered:
                    self._on_hotkey(hk_id)
                    return True, 0
        except Exception:
            pass
        return False, 0
