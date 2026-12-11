"""
Windows Multi-Monitor Theater Mode (MMTM)
=======================================
Focuses on a selected "Theater" monitor while casting a borderless fullscreen
overlay of diffused ambient colors—sampled from the center section of pixels
on the Theater monitor, or pulsed reactively to system audio in Music Mode—
onto selected "Diffused" monitors.

Settings are persisted in: %LOCALAPPDATA%\\MMTM\\settings.json
"""

from __future__ import annotations

import colorsys
import ctypes
from ctypes import POINTER, cast, wintypes
import json
import math
import os
from pathlib import Path
import random
import struct
import sys
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional, Tuple

import mss
import numpy as np
from PySide6.QtCore import (
    QPointF,
    Qt,
    QThread,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

APP_NAME = "Windows Multi-Monitor Theater Mode"
APP_SHORT_NAME = "MMTM"
APP_USER_MODEL_ID = "MMTM.WindowsMultiMonitorTheaterMode.1"
APP_VERSION = "0.2.2"

IS_WINDOWS = sys.platform == "win32"

DEFAULT_SLIDER_VALUES = {
    "center_sample_percent": 40,
    "sample_fps": 20,
    "smoothing": 70,
    "overlay_opacity": 96,
    "brightness": 85,
    "saturation": 120,
    "music_sensitivity": 150,
}

MUSIC_PATTERNS = [
    "Random Bright Pulse",
    "Rainbow Wave",
    "Color Rain",
    "Solid Color Pulse",
    "Aurora Drift",
    "Beat Strobe Burst",
]


# ---------------------------------------------------------------------------
# Settings & Persistence (%LOCALAPPDATA%\MMTM\settings.json)
# ---------------------------------------------------------------------------

def get_mmtm_data_dir() -> Path:
    """Return %LOCALAPPDATA%\\MMTM (or equivalent fallback) and ensure it exists."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        base = Path(local_app_data)
    else:
        base = Path.home() / "AppData" / "Local"
    mmtm_dir = base / APP_SHORT_NAME
    mmtm_dir.mkdir(parents=True, exist_ok=True)
    return mmtm_dir


def get_settings_path() -> Path:
    return get_mmtm_data_dir() / "settings.json"


@dataclass
class MMTMSettings:
    theater_monitor: Optional[str] = None
    diffused_monitors: List[str] = field(default_factory=list)
    mode: str = "Theater Mode (Screen)"  # "Theater Mode (Screen)" | "Music Mode (Audio)"
    sample_fps: int = DEFAULT_SLIDER_VALUES["sample_fps"]
    center_sample_percent: int = DEFAULT_SLIDER_VALUES["center_sample_percent"]
    smoothing: int = DEFAULT_SLIDER_VALUES["smoothing"]              # 0 (instant) .. 95 (ultra-smooth)
    overlay_opacity: int = DEFAULT_SLIDER_VALUES["overlay_opacity"]  # 30 .. 100 (%)
    brightness: int = DEFAULT_SLIDER_VALUES["brightness"]            # 20 .. 100 (%)
    saturation: int = DEFAULT_SLIDER_VALUES["saturation"]            # 50 .. 200 (%)
    diffusion_style: str = "Ambient Edge Wash"
    music_pattern: str = "Random Bright Pulse"
    music_sensitivity: int = DEFAULT_SLIDER_VALUES["music_sensitivity"]  # 50 .. 300 (%)
    music_solid_color: str = "#00B4FF"
    hide_cursor_on_diffused: bool = False
    auto_minimize: bool = False
    minimize_to_tray: bool = True

    @classmethod
    def load(cls) -> "MMTMSettings":
        path = get_settings_path()
        if not path.exists():
            return cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            valid_fields = {f for f in cls.__dataclass_fields__}
            filtered = {k: v for k, v in raw.items() if k in valid_fields}
            return cls(**filtered)
        except Exception:
            return cls()

    def save(self) -> None:
        path = get_settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# Windows DPI Awareness, AppUserModelID, Single Instance, Accent & Monitors
# ---------------------------------------------------------------------------

def enable_per_monitor_dpi_awareness() -> None:
    """Ensure physical pixel coordinates match Windows Display Settings 1:1."""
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
    """Ensure Windows taskbar groups and displays our custom icon instead of python.exe."""
    if not IS_WINDOWS:
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        pass


def acquire_single_instance_mutex() -> Tuple[Optional[int], bool]:
    """
    Create a named Windows mutex to prevent multiple instances.
    Returns (mutex_handle, already_running).
    """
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


def get_windows_accent_color() -> Tuple[int, int, int]:
    """
    Read the current Microsoft Windows accent color (R, G, B).
    Checks HKCU\\Software\\Microsoft\\Windows\\DWM\\AccentColor first,
    then ColorizationColor, then DwmGetColorizationColor.
    """
    default_rgb = (0, 120, 212)
    if not IS_WINDOWS:
        return default_rgb

    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\DWM",
        ) as key:
            try:
                val, _ = winreg.QueryValueEx(key, "AccentColor")
                r = val & 0xFF
                g = (val >> 8) & 0xFF
                b = (val >> 16) & 0xFF
                return (r, g, b)
            except FileNotFoundError:
                pass

            try:
                val, _ = winreg.QueryValueEx(key, "ColorizationColor")
                r = (val >> 16) & 0xFF
                g = (val >> 8) & 0xFF
                b = val & 0xFF
                return (r, g, b)
            except FileNotFoundError:
                pass
    except Exception:
        pass

    try:
        dwmapi = ctypes.windll.dwmapi
        color = wintypes.DWORD()
        opaque = wintypes.BOOL()
        if dwmapi.DwmGetColorizationColor(ctypes.byref(color), ctypes.byref(opaque)) == 0:
            val = color.value
            return ((val >> 16) & 0xFF, (val >> 8) & 0xFF, val & 0xFF)
    except Exception:
        pass

    return default_rgb


def apply_dwm_accent_titlebar(hwnd: int, rgb: Tuple[int, int, int], text_rgb: Tuple[int, int, int]) -> None:
    """Apply the Windows 11 DWM caption & text color to a window titlebar."""
    if not IS_WINDOWS or not hwnd:
        return
    try:
        dwmapi = ctypes.windll.dwmapi
        DWMWA_CAPTION_COLOR = 35
        DWMWA_TEXT_COLOR = 36
        cap_ref = wintypes.DWORD(rgb[0] | (rgb[1] << 8) | (rgb[2] << 16))
        txt_ref = wintypes.DWORD(text_rgb[0] | (text_rgb[1] << 8) | (text_rgb[2] << 16))
        dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd),
            DWMWA_CAPTION_COLOR,
            ctypes.byref(cap_ref),
            ctypes.sizeof(cap_ref),
        )
        dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd),
            DWMWA_TEXT_COLOR,
            ctypes.byref(txt_ref),
            ctypes.sizeof(txt_ref),
        )
    except Exception:
        pass


def find_ico_path() -> Optional[Path]:
    """Locate mmtm.ico in PyInstaller _MEIPASS, next to mmtm.py, or in CWD."""
    candidates = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "mmtm.ico")
    candidates.extend([
        Path(sys.executable).resolve().parent / "mmtm.ico",
        Path(__file__).resolve().parent / "mmtm.ico",
        Path.cwd() / "mmtm.ico",
    ])
    for c in candidates:
        if c.is_file():
            return c
    return None


def apply_win32_window_icon(hwnd: int, ico_path: Optional[Path]) -> None:
    """Force Windows title bar and taskbar to use mmtm.ico via LoadImageW + WM_SETICON."""
    if not IS_WINDOWS or not hwnd or ico_path is None or not ico_path.is_file():
        return
    try:
        user32 = ctypes.windll.user32
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x00000010
        WM_SETICON = 0x0080
        ICON_SMALL = 0
        ICON_BIG = 1
        SM_CXICON = 11
        SM_CYICON = 12
        SM_CXSMICON = 49
        SM_CYSMICON = 50
        GCLP_HICON = -14
        GCLP_HICONSM = -34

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

        sm_cx = user32.GetSystemMetrics(SM_CXSMICON) or 16
        sm_cy = user32.GetSystemMetrics(SM_CYSMICON) or 16
        bg_cx = user32.GetSystemMetrics(SM_CXICON) or 32
        bg_cy = user32.GetSystemMetrics(SM_CYICON) or 32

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
    """
    Load mmtm.ico into a QIcon. Extracts embedded PNG frames directly so Qt
    renders crisp icons even if the qico imageformat plugin is unavailable.
    """
    ico_path = find_ico_path()
    if ico_path is not None:
        try:
            data = ico_path.read_bytes()
            if len(data) >= 6:
                _, typ, count = struct.unpack_from("<HHH", data, 0)
                if typ == 1 and count > 0:
                    icon = QIcon()
                    for i in range(count):
                        entry_off = 6 + i * 16
                        if entry_off + 16 > len(data):
                            break
                        _, _, _, _, _, _, size, offset = struct.unpack_from("<BBBBHHII", data, entry_off)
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
            return (
                f"{self.short_device}{primary_tag} — {self.friendly_name}  "
                f"[{self.width} × {self.height}{hz_tag}]"
            )
        return (
            f"{self.short_device}{primary_tag}  "
            f"[{self.width} × {self.height}{hz_tag}]"
        )


def _get_friendly_monitor_names() -> Dict[str, str]:
    """Query Windows DisplayConfig (CCD API) to map GDI device names to EDID monitor names."""
    names: Dict[str, str] = {}
    if not IS_WINDOWS:
        return names
    try:
        user32 = ctypes.windll.user32
        QDC_ONLY_ACTIVE_PATHS = 0x00000002
        DISPLAYCONFIG_DEVICE_INFO_GET_SOURCE_NAME = 1
        DISPLAYCONFIG_DEVICE_INFO_GET_TARGET_NAME = 2

        class LUID(ctypes.Structure):
            _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]

        class DISPLAYCONFIG_PATH_SOURCE_INFO(ctypes.Structure):
            _fields_ = [
                ("adapterId", LUID),
                ("id", wintypes.UINT),
                ("modeInfoIdx", wintypes.UINT),
                ("statusFlags", wintypes.UINT),
            ]

        class DISPLAYCONFIG_RATIONAL(ctypes.Structure):
            _fields_ = [("Numerator", wintypes.UINT), ("Denominator", wintypes.UINT)]

        class DISPLAYCONFIG_PATH_TARGET_INFO(ctypes.Structure):
            _fields_ = [
                ("adapterId", LUID),
                ("id", wintypes.UINT),
                ("modeInfoIdx", wintypes.UINT),
                ("outputTechnology", wintypes.UINT),
                ("rotation", wintypes.UINT),
                ("scaling", wintypes.UINT),
                ("refreshRate", DISPLAYCONFIG_RATIONAL),
                ("scanLineOrdering", wintypes.UINT),
                ("targetAvailable", wintypes.BOOL),
                ("statusFlags", wintypes.UINT),
            ]

        class DISPLAYCONFIG_PATH_INFO(ctypes.Structure):
            _fields_ = [
                ("sourceInfo", DISPLAYCONFIG_PATH_SOURCE_INFO),
                ("targetInfo", DISPLAYCONFIG_PATH_TARGET_INFO),
                ("flags", wintypes.UINT),
            ]

        class DISPLAYCONFIG_MODE_INFO(ctypes.Structure):
            _fields_ = [("_raw", ctypes.c_byte * 64)]

        class DISPLAYCONFIG_DEVICE_INFO_HEADER(ctypes.Structure):
            _fields_ = [
                ("type", wintypes.UINT),
                ("size", wintypes.UINT),
                ("adapterId", LUID),
                ("id", wintypes.UINT),
            ]

        class DISPLAYCONFIG_SOURCE_DEVICE_NAME(ctypes.Structure):
            _fields_ = [
                ("header", DISPLAYCONFIG_DEVICE_INFO_HEADER),
                ("viewGdiDeviceName", wintypes.WCHAR * 32),
            ]

        class DISPLAYCONFIG_TARGET_DEVICE_NAME(ctypes.Structure):
            _fields_ = [
                ("header", DISPLAYCONFIG_DEVICE_INFO_HEADER),
                ("flags", wintypes.UINT),
                ("outputTechnology", wintypes.UINT),
                ("edidManufactureId", wintypes.USHORT),
                ("edidProductCodeId", wintypes.USHORT),
                ("connectorInstance", wintypes.UINT),
                ("monitorFriendlyDeviceName", wintypes.WCHAR * 64),
                ("monitorDevicePath", wintypes.WCHAR * 128),
            ]

        num_paths = wintypes.UINT()
        num_modes = wintypes.UINT()
        if user32.GetDisplayConfigBufferSizes(
            QDC_ONLY_ACTIVE_PATHS, ctypes.byref(num_paths), ctypes.byref(num_modes)
        ) != 0:
            return names

        paths = (DISPLAYCONFIG_PATH_INFO * num_paths.value)()
        modes = (DISPLAYCONFIG_MODE_INFO * num_modes.value)()
        if user32.QueryDisplayConfig(
            QDC_ONLY_ACTIVE_PATHS,
            ctypes.byref(num_paths),
            paths,
            ctypes.byref(num_modes),
            modes,
            None,
        ) != 0:
            return names

        for i in range(num_paths.value):
            p = paths[i]
            src = DISPLAYCONFIG_SOURCE_DEVICE_NAME()
            src.header.type = DISPLAYCONFIG_DEVICE_INFO_GET_SOURCE_NAME
            src.header.size = ctypes.sizeof(DISPLAYCONFIG_SOURCE_DEVICE_NAME)
            src.header.adapterId = p.sourceInfo.adapterId
            src.header.id = p.sourceInfo.id

            tgt = DISPLAYCONFIG_TARGET_DEVICE_NAME()
            tgt.header.type = DISPLAYCONFIG_DEVICE_INFO_GET_TARGET_NAME
            tgt.header.size = ctypes.sizeof(DISPLAYCONFIG_TARGET_DEVICE_NAME)
            tgt.header.adapterId = p.targetInfo.adapterId
            tgt.header.id = p.targetInfo.id

            if (
                user32.DisplayConfigGetDeviceInfo(ctypes.byref(src)) == 0
                and user32.DisplayConfigGetDeviceInfo(ctypes.byref(tgt)) == 0
            ):
                gdi_name = src.viewGdiDeviceName.strip()
                friendly = tgt.monitorFriendlyDeviceName.strip()
                if gdi_name and friendly:
                    names[gdi_name] = friendly
    except Exception:
        pass
    return names


def enumerate_monitors() -> List[MonitorInfo]:
    """Enumerate all active Windows monitors with device name and current resolution."""
    if not IS_WINDOWS:
        monitors: List[MonitorInfo] = []
        with mss.mss() as sct:
            for idx, m in enumerate(sct.monitors[1:], start=1):
                monitors.append(
                    MonitorInfo(
                        device_name=f"\\\\.\\DISPLAY{idx}",
                        short_device=f"DISPLAY{idx}",
                        friendly_name="Display",
                        x=m["left"],
                        y=m["top"],
                        width=m["width"],
                        height=m["height"],
                        refresh_hz=60,
                        is_primary=(idx == 1),
                    )
                )
        return monitors

    user32 = ctypes.windll.user32
    friendly_map = _get_friendly_monitor_names()
    MONITORINFOF_PRIMARY = 0x00000001
    ENUM_CURRENT_SETTINGS = -1

    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
            ("szDevice", wintypes.WCHAR * 32),
        ]

    class DISPLAY_DEVICEW(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("DeviceName", wintypes.WCHAR * 32),
            ("DeviceString", wintypes.WCHAR * 128),
            ("StateFlags", wintypes.DWORD),
            ("DeviceID", wintypes.WCHAR * 128),
            ("DeviceKey", wintypes.WCHAR * 128),
        ]

    class DEVMODEW(ctypes.Structure):
        _fields_ = [
            ("dmDeviceName", wintypes.WCHAR * 32),
            ("dmSpecVersion", wintypes.WORD),
            ("dmDriverVersion", wintypes.WORD),
            ("dmSize", wintypes.WORD),
            ("dmDriverExtra", wintypes.WORD),
            ("dmFields", wintypes.DWORD),
            ("dmPositionX", wintypes.LONG),
            ("dmPositionY", wintypes.LONG),
            ("dmDisplayOrientation", wintypes.DWORD),
            ("dmDisplayFixedOutput", wintypes.DWORD),
            ("dmColor", ctypes.c_short),
            ("dmDuplex", ctypes.c_short),
            ("dmYResolution", ctypes.c_short),
            ("dmTTOption", ctypes.c_short),
            ("dmCollate", ctypes.c_short),
            ("dmFormName", wintypes.WCHAR * 32),
            ("dmLogPixels", wintypes.WORD),
            ("dmBitsPerPel", wintypes.DWORD),
            ("dmPelsWidth", wintypes.DWORD),
            ("dmPelsHeight", wintypes.DWORD),
            ("dmDisplayFlags", wintypes.DWORD),
            ("dmDisplayFrequency", wintypes.DWORD),
            ("dmICMMethod", wintypes.DWORD),
            ("dmICMIntent", wintypes.DWORD),
            ("dmMediaType", wintypes.DWORD),
            ("dmDitherType", wintypes.DWORD),
            ("dmReserved1", wintypes.DWORD),
            ("dmReserved2", wintypes.DWORD),
            ("dmPanningWidth", wintypes.DWORD),
            ("dmPanningHeight", wintypes.DWORD),
        ]

    results: List[MonitorInfo] = []
    MONITORENUMPROC = ctypes.WINFUNCTYPE(
        wintypes.BOOL,
        wintypes.HMONITOR,
        wintypes.HDC,
        ctypes.POINTER(wintypes.RECT),
        wintypes.LPARAM,
    )

    def _callback(hmonitor, hdc, lprect, lparam):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if not user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
            return True

        dev_name = info.szDevice
        short_name = dev_name.replace("\\\\.\\", "")
        rc = info.rcMonitor
        width = rc.right - rc.left
        height = rc.bottom - rc.top
        hz = 0

        dm = DEVMODEW()
        dm.dmSize = ctypes.sizeof(DEVMODEW)
        if user32.EnumDisplaySettingsW(dev_name, ENUM_CURRENT_SETTINGS, ctypes.byref(dm)):
            width = int(dm.dmPelsWidth) or width
            height = int(dm.dmPelsHeight) or height
            hz = int(dm.dmDisplayFrequency)

        friendly = friendly_map.get(dev_name, "")
        if not friendly:
            dd = DISPLAY_DEVICEW()
            dd.cb = ctypes.sizeof(DISPLAY_DEVICEW)
            if user32.EnumDisplayDevicesW(dev_name, 0, ctypes.byref(dd), 0):
                friendly = dd.DeviceString.strip()

        results.append(
            MonitorInfo(
                device_name=dev_name,
                short_device=short_name,
                friendly_name=friendly or "Monitor",
                x=int(rc.left),
                y=int(rc.top),
                width=width,
                height=height,
                refresh_hz=hz,
                is_primary=bool(info.dwFlags & MONITORINFOF_PRIMARY),
            )
        )
        return True

    cb = MONITORENUMPROC(_callback)
    user32.EnumDisplayMonitors(None, None, cb, 0)
    results.sort(key=lambda m: (not m.is_primary, m.device_name))
    return results


# ---------------------------------------------------------------------------
# Center-Pixel Sampling & Color Processing (Theater Mode)
# ---------------------------------------------------------------------------

def compute_center_sample_region(monitor: MonitorInfo, center_percent: int) -> Dict[str, int]:
    """Compute the centered capture rectangle on the theater monitor."""
    pct = max(10, min(90, center_percent)) / 100.0
    w = max(16, int(monitor.width * pct))
    h = max(16, int(monitor.height * pct))
    left = monitor.x + (monitor.width - w) // 2
    top = monitor.y + (monitor.height - h) // 2
    return {"left": left, "top": top, "width": w, "height": h}


def adjust_rgb_color(
    r: float,
    g: float,
    b: float,
    saturation_pct: int,
    brightness_pct: int,
) -> Tuple[int, int, int]:
    """Apply saturation boost and brightness scaling to an RGB triplet."""
    h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    s = min(1.0, max(0.0, s * (saturation_pct / 100.0)))
    v = min(1.0, max(0.0, v * (brightness_pct / 100.0)))
    nr, ng, nb = colorsys.hsv_to_rgb(h, s, v)
    return (
        int(max(0, min(255, round(nr * 255)))),
        int(max(0, min(255, round(ng * 255)))),
        int(max(0, min(255, round(nb * 255)))),
    )


class ColorSamplerWorker(QThread):
    """
    Background thread that samples the center section of pixels on the Theater
    monitor via mss, averages & smooths the color, and emits RGB updates.
    """

    color_sampled = Signal(int, int, int)
    error_occurred = Signal(str)

    def __init__(self, theater_monitor: MonitorInfo, settings: MMTMSettings) -> None:
        super().__init__()
        self._monitor = theater_monitor
        self._lock = threading.Lock()
        self._running = True
        self._fps = settings.sample_fps
        self._center_pct = settings.center_sample_percent
        self._smoothing = settings.smoothing
        self._brightness = settings.brightness
        self._saturation = settings.saturation
        self._current_rgb = [18.0, 22.0, 32.0]

    def update_live_settings(self, settings: MMTMSettings) -> None:
        with self._lock:
            self._fps = settings.sample_fps
            self._center_pct = settings.center_sample_percent
            self._smoothing = settings.smoothing
            self._brightness = settings.brightness
            self._saturation = settings.saturation

    def stop_sampling(self) -> None:
        self._running = False

    def run(self) -> None:
        try:
            with mss.mss() as sct:
                while self._running:
                    t_start = time.perf_counter()
                    with self._lock:
                        fps = max(1, min(60, self._fps))
                        center_pct = self._center_pct
                        smoothing = self._smoothing
                        brightness = self._brightness
                        saturation = self._saturation

                    region = compute_center_sample_region(self._monitor, center_pct)
                    shot = sct.grab(region)
                    arr = np.frombuffer(shot.bgra, dtype=np.uint8).reshape(
                        shot.height, shot.width, 4
                    )
                    step = max(1, min(shot.width, shot.height) // 48)
                    sampled = arr[::step, ::step, :3]
                    mean_bgr = sampled.mean(axis=(0, 1))
                    target_r, target_g, target_b = (
                        float(mean_bgr[2]),
                        float(mean_bgr[1]),
                        float(mean_bgr[0]),
                    )

                    alpha = max(0.05, 1.0 - (smoothing / 100.0))
                    self._current_rgb[0] += (target_r - self._current_rgb[0]) * alpha
                    self._current_rgb[1] += (target_g - self._current_rgb[1]) * alpha
                    self._current_rgb[2] += (target_b - self._current_rgb[2]) * alpha

                    out_r, out_g, out_b = adjust_rgb_color(
                        self._current_rgb[0],
                        self._current_rgb[1],
                        self._current_rgb[2],
                        saturation,
                        brightness,
                    )
                    self.color_sampled.emit(out_r, out_g, out_b)

                    elapsed = time.perf_counter() - t_start
                    sleep_time = (1.0 / fps) - elapsed
                    if sleep_time > 0:
                        time.sleep(sleep_time)
        except Exception as exc:
            self.error_occurred.emit(str(exc))


# ---------------------------------------------------------------------------
# Windows Core Audio Peak Metering (Music Mode)
# ---------------------------------------------------------------------------

class MusicAudioWorker(QThread):
    """
    Background thread that reads live Windows system audio peak levels via
    Core Audio (pycaw IAudioMeterInformation) and emits smoothed intensity (0..1)
    and beat-transient flags at ~40 FPS.
    """

    audio_sampled = Signal(float, bool)
    error_occurred = Signal(str)

    def __init__(self, settings: MMTMSettings) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self._running = True
        self._sensitivity = settings.music_sensitivity
        self._smoothing = settings.smoothing
        self._brightness = settings.brightness

    def update_live_settings(self, settings: MMTMSettings) -> None:
        with self._lock:
            self._sensitivity = settings.music_sensitivity
            self._smoothing = settings.smoothing
            self._brightness = settings.brightness

    def stop_sampling(self) -> None:
        self._running = False

    def run(self) -> None:
        if not IS_WINDOWS:
            # Non-Windows gentle demo pulse for syntax/UI verification
            t = 0.0
            while self._running:
                level = 0.5 + 0.45 * math.sin(t)
                self.audio_sampled.emit(level, math.sin(t) > 0.92)
                t += 0.25
                time.sleep(0.03)
            return

        co_initialized = False
        try:
            from comtypes import CLSCTX_ALL, CoInitialize, CoUninitialize
            from pycaw.pycaw import AudioUtilities, IAudioMeterInformation

            CoInitialize()
            co_initialized = True

            devices = AudioUtilities.GetSpeakers()
            target = getattr(devices, "_dev", devices)
            interface = target.Activate(IAudioMeterInformation._iid_, CLSCTX_ALL, None)
            meter = cast(interface, POINTER(IAudioMeterInformation))

            smoothed_level = 0.0
            avg_level = 0.05
            last_beat_time = 0.0

            while self._running:
                t_start = time.perf_counter()
                with self._lock:
                    sens = self._sensitivity / 100.0
                    smoothing = self._smoothing
                    bright_scale = max(0.2, self._brightness / 100.0)

                raw_peak = float(meter.GetPeakValue())
                scaled = min(1.0, max(0.0, raw_peak * sens))

                # Responsive attack, configurable decay
                if scaled > smoothed_level:
                    smoothed_level += (scaled - smoothed_level) * 0.65
                else:
                    decay = max(0.08, 1.0 - (smoothing / 105.0))
                    smoothed_level += (scaled - smoothed_level) * decay

                # Beat / transient detection
                is_beat = False
                if scaled > max(0.14, avg_level * 1.42) and (t_start - last_beat_time) > 0.16:
                    is_beat = True
                    last_beat_time = t_start
                avg_level = avg_level * 0.92 + scaled * 0.08

                final_intensity = min(1.0, max(0.04, smoothed_level * bright_scale))
                self.audio_sampled.emit(final_intensity, is_beat)

                elapsed = time.perf_counter() - t_start
                sleep_time = (1.0 / 40.0) - elapsed
                if sleep_time > 0:
                    time.sleep(sleep_time)

        except ImportError:
            self.error_occurred.emit(
                "Music Mode requires 'pycaw' and 'comtypes'.\n"
                "Please run: pip install -r requirements.txt"
            )
        except Exception as exc:
            self.error_occurred.emit(f"Audio metering error: {exc}")
        finally:
            if co_initialized:
                try:
                    from comtypes import CoUninitialize
                    CoUninitialize()
                except Exception:
                    pass


# ---------------------------------------------------------------------------
# Borderless Fullscreen Diffused Overlay & Corner On-The-Fly Toggle
# ---------------------------------------------------------------------------

class _RainDrop:
    __slots__ = ("x_frac", "y_frac", "speed", "length", "hue")

    def __init__(self) -> None:
        self.reset(random_y=True)

    def reset(self, random_y: bool = False) -> None:
        self.x_frac = random.uniform(0.03, 0.97)
        self.y_frac = random.uniform(-0.3, 1.0) if random_y else random.uniform(-0.35, -0.05)
        self.speed = random.uniform(0.012, 0.032)
        self.length = random.uniform(0.18, 0.42)
        self.hue = random.random()


class DiffusedOverlayWindow(QWidget):
    """
    Borderless fullscreen overlay rendering diffused ambient color (Theater Mode)
    or audio-reactive pulsing patterns (Music Mode) on a monitor.
    """

    def __init__(
        self,
        monitor: MonitorInfo,
        style: str = "Ambient Edge Wash",
        opacity_pct: int = 96,
        hide_cursor: bool = False,
        mode: str = "Theater Mode (Screen)",
        music_pattern: str = "Random Bright Pulse",
        music_solid_color: str = "#00B4FF",
    ) -> None:
        super().__init__(
            None,
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool,
        )
        self.monitor = monitor
        self._color = QColor(18, 22, 32)
        self._style = style
        self._mode = mode
        self._music_pattern = music_pattern
        self._music_solid_color = QColor(music_solid_color)
        self.effect_enabled = True

        # Music animation state
        self._music_level = 0.25
        self._hue = random.random()
        self._secondary_hue = (self._hue + 0.35) % 1.0
        self._beat_flash = 0.0
        self._rain_drops = [_RainDrop() for _ in range(18)]

        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setWindowTitle(f"{APP_SHORT_NAME} Overlay - {monitor.short_device}")
        self.setWindowOpacity(max(0.2, min(1.0, opacity_pct / 100.0)))
        if hide_cursor:
            self.setCursor(Qt.BlankCursor)

        self.setGeometry(monitor.x, monitor.y, monitor.width, monitor.height)

    def show_on_monitor(self) -> None:
        self.show()
        if IS_WINDOWS:
            try:
                user32 = ctypes.windll.user32
                HWND_TOPMOST = -1
                SWP_NOACTIVATE = 0x0010
                SWP_SHOWWINDOW = 0x0040
                user32.SetWindowPos(
                    wintypes.HWND(int(self.winId())),
                    wintypes.HWND(HWND_TOPMOST),
                    self.monitor.x,
                    self.monitor.y,
                    self.monitor.width,
                    self.monitor.height,
                    SWP_NOACTIVATE | SWP_SHOWWINDOW,
                )
            except Exception:
                pass

    def set_effect_enabled(self, enabled: bool) -> None:
        self.effect_enabled = enabled
        if enabled:
            self.show_on_monitor()
        else:
            self.hide()

    def update_appearance(
        self,
        style: str,
        opacity_pct: int,
        hide_cursor: bool,
        mode: str,
        music_pattern: str,
        music_solid_color: str,
    ) -> None:
        self._style = style
        self._mode = mode
        self._music_pattern = music_pattern
        self._music_solid_color = QColor(music_solid_color)
        self.setWindowOpacity(max(0.2, min(1.0, opacity_pct / 100.0)))
        self.setCursor(Qt.BlankCursor if hide_cursor else Qt.ArrowCursor)
        self.update()

    @Slot(int, int, int)
    def set_diffused_color(self, r: int, g: int, b: int) -> None:
        self._color = QColor(r, g, b)
        if self.effect_enabled:
            self.update()

    @Slot(float, bool)
    def set_music_frame(self, level: float, is_beat: bool) -> None:
        self._music_level = level
        if is_beat:
            self._beat_flash = 1.0
            if self._music_pattern in ("Random Bright Pulse", "Beat Strobe Burst"):
                self._hue = (self._hue + random.uniform(0.18, 0.65)) % 1.0
                self._secondary_hue = (self._hue + random.uniform(0.2, 0.5)) % 1.0
        else:
            self._beat_flash = max(0.0, self._beat_flash - 0.12)

        if self._music_pattern == "Rainbow Wave":
            self._hue = (self._hue + 0.004 + level * 0.018) % 1.0
            self._secondary_hue = (self._hue + 0.33) % 1.0
        elif self._music_pattern == "Aurora Drift":
            self._hue = (self._hue + 0.002 + level * 0.008) % 1.0
            self._secondary_hue = (self._hue + 0.22) % 1.0
        elif self._music_pattern == "Color Rain":
            speed_boost = 0.6 + level * 2.6
            for drop in self._rain_drops:
                drop.y_frac += drop.speed * speed_boost
                if drop.y_frac - drop.length > 1.05:
                    drop.reset(random_y=False)
                    if is_beat:
                        drop.hue = (self._hue + random.uniform(-0.15, 0.15)) % 1.0

        if self.effect_enabled:
            self.update()

    def _hsv_qcolor(self, hue: float, sat: float, val: float) -> QColor:
        r, g, b = colorsys.hsv_to_rgb(hue % 1.0, max(0.0, min(1.0, sat)), max(0.0, min(1.0, val)))
        return QColor(int(r * 255), int(g * 255), int(b * 255))

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, False)
        rect = self.rect()
        w, h = rect.width(), rect.height()

        if self._mode == "Music Mode (Audio)":
            self._paint_music_mode(painter, rect, w, h)
            return

        # Theater Mode (Screen Sampling)
        if self._style == "Solid Diffused":
            painter.fillRect(rect, self._color)
            return

        if self._style == "Ambient Edge Wash":
            grad = QLinearGradient(0, 0, w, h)
            grad.setColorAt(0.0, self._color.lighter(128))
            grad.setColorAt(0.5, self._color)
            grad.setColorAt(1.0, self._color.darker(155))
            painter.fillRect(rect, grad)
            return

        bg = self._color.darker(185)
        painter.fillRect(rect, bg)
        rad = QRadialGradient(QPointF(w * 0.5, h * 0.5), max(w, h) * 0.72)
        rad.setColorAt(0.0, self._color.lighter(115))
        rad.setColorAt(0.55, self._color)
        rad.setColorAt(1.0, bg)
        painter.fillRect(rect, rad)

    def _paint_music_mode(self, painter: QPainter, rect, w: int, h: int) -> None:
        lvl = self._music_level
        pat = self._music_pattern

        if pat == "Solid Color Pulse":
            base = self._music_solid_color
            h_c, s_c, v_c, _ = base.getHsvF()
            pulse_v = max(0.06, min(1.0, v_c * (0.12 + 0.88 * lvl)))
            col = self._hsv_qcolor(max(0.0, h_c), s_c, pulse_v)
            bg = col.darker(220)
            rad = QRadialGradient(QPointF(w * 0.5, h * 0.5), max(w, h) * (0.45 + 0.4 * lvl))
            rad.setColorAt(0.0, col.lighter(120))
            rad.setColorAt(0.6, col)
            rad.setColorAt(1.0, bg)
            painter.fillRect(rect, rad)
            return

        if pat == "Rainbow Wave":
            v = max(0.10, min(1.0, 0.18 + 0.82 * lvl))
            grad = QLinearGradient(0, 0, w, h)
            grad.setColorAt(0.0, self._hsv_qcolor(self._hue, 0.95, v))
            grad.setColorAt(0.5, self._hsv_qcolor((self._hue + 0.25) % 1.0, 0.95, v))
            grad.setColorAt(1.0, self._hsv_qcolor((self._hue + 0.5) % 1.0, 0.95, v * 0.85))
            painter.fillRect(rect, grad)
            return

        if pat == "Color Rain":
            bg_v = 0.04 + 0.12 * lvl
            painter.fillRect(rect, self._hsv_qcolor(self._hue, 0.65, bg_v))
            col_w = max(40, int(w * 0.09))
            for drop in self._rain_drops:
                x = int(drop.x_frac * w) - col_w // 2
                y_head = int(drop.y_frac * h)
                y_tail = int((drop.y_frac - drop.length) * h)
                grad = QLinearGradient(x, y_tail, x, y_head)
                head_col = self._hsv_qcolor(drop.hue, 0.95, min(1.0, 0.35 + 0.65 * lvl))
                tail_col = QColor(head_col.red(), head_col.green(), head_col.blue(), 0)
                grad.setColorAt(0.0, tail_col)
                grad.setColorAt(0.75, head_col)
                grad.setColorAt(1.0, head_col.lighter(135))
                painter.fillRect(x, y_tail, col_w, max(10, y_head - y_tail), grad)
            return

        if pat == "Aurora Drift":
            v = max(0.10, min(1.0, 0.16 + 0.84 * lvl))
            grad = QLinearGradient(0, h, w, 0)
            grad.setColorAt(0.0, self._hsv_qcolor(self._hue, 0.88, v * 0.55))
            grad.setColorAt(0.45, self._hsv_qcolor(self._secondary_hue, 0.92, v))
            grad.setColorAt(1.0, self._hsv_qcolor((self._hue + 0.55) % 1.0, 0.85, v * 0.7))
            painter.fillRect(rect, grad)
            return

        if pat == "Beat Strobe Burst":
            v = max(0.03, min(1.0, 0.06 + 0.94 * max(lvl, self._beat_flash)))
            col = self._hsv_qcolor(self._hue, 0.98, v)
            painter.fillRect(rect, col)
            return

        # Default: "Random Bright Pulse"
        v = max(0.08, min(1.0, 0.14 + 0.86 * lvl))
        c1 = self._hsv_qcolor(self._hue, 0.95, v)
        c2 = self._hsv_qcolor(self._secondary_hue, 0.90, v * 0.65)
        rad = QRadialGradient(QPointF(w * 0.5, h * 0.5), max(w, h) * (0.45 + 0.45 * lvl))
        rad.setColorAt(0.0, c1.lighter(120))
        rad.setColorAt(0.55, c1)
        rad.setColorAt(1.0, c2.darker(150))
        painter.fillRect(rect, rad)


class CornerToggleWidget(QWidget):
    """
    Small floating toggle placed in the lower-right corner of a Diffused monitor
    so the user can enable or disable that monitor's diffused effect on the fly.
    """

    effect_toggled = Signal(bool)

    def __init__(self, monitor: MonitorInfo, accent_rgb: Tuple[int, int, int]) -> None:
        super().__init__(
            None,
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool,
        )
        self.monitor = monitor
        self.accent_rgb = accent_rgb
        self._enabled = True

        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setCursor(Qt.PointingHandCursor)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.btn = QPushButton("● Diffused: ON")
        self.btn.setFixedSize(118, 30)
        self.btn.setToolTip(f"Toggle diffused overlay on {monitor.short_device}")
        self.btn.clicked.connect(self._on_clicked)
        layout.addWidget(self.btn)

        self._w = 118
        self._h = 30
        self._margin = 16
        self._apply_style()

    def _on_clicked(self) -> None:
        self._enabled = not self._enabled
        self._apply_style()
        self.effect_toggled.emit(self._enabled)

    def _apply_style(self) -> None:
        r, g, b = self.accent_rgb
        if self._enabled:
            self.btn.setText("● Diffused: ON")
            self.btn.setStyleSheet(
                f"""
                QPushButton {{
                    background-color: rgba(16, 20, 28, 185);
                    color: #FFFFFF;
                    border: 1px solid rgba({r}, {g}, {b}, 220);
                    border-radius: 15px;
                    font-family: "Segoe UI", sans-serif;
                    font-size: 8.5pt;
                    font-weight: 600;
                    padding: 0 10px;
                }}
                QPushButton:hover {{
                    background-color: rgba({r}, {g}, {b}, 220);
                }}
                """
            )
        else:
            self.btn.setText("○ Diffused: OFF")
            self.btn.setStyleSheet(
                """
                QPushButton {
                    background-color: rgba(20, 22, 28, 175);
                    color: #B0B8C8;
                    border: 1px solid rgba(255, 255, 255, 90);
                    border-radius: 15px;
                    font-family: "Segoe UI", sans-serif;
                    font-size: 8.5pt;
                    font-weight: 600;
                    padding: 0 10px;
                }
                QPushButton:hover {
                    background-color: rgba(50, 56, 68, 220);
                    color: #FFFFFF;
                }
                """
            )

    def show_in_corner(self) -> None:
        x = self.monitor.x + self.monitor.width - self._w - self._margin
        y = self.monitor.y + self.monitor.height - self._h - self._margin
        self.setGeometry(x, y, self._w, self._h)
        self.show()
        self.raise_()
        if IS_WINDOWS:
            try:
                user32 = ctypes.windll.user32
                HWND_TOPMOST = -1
                SWP_NOACTIVATE = 0x0010
                SWP_SHOWWINDOW = 0x0040
                user32.SetWindowPos(
                    wintypes.HWND(int(self.winId())),
                    wintypes.HWND(HWND_TOPMOST),
                    x,
                    y,
                    self._w,
                    self._h,
                    SWP_NOACTIVATE | SWP_SHOWWINDOW,
                )
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Already-Running Single-Instance Notice Dialog (10s Auto-Close)
# ---------------------------------------------------------------------------

class AlreadyRunningDialog(QDialog):
    """Notifies the user that MMTM is already running and auto-closes in 10 seconds."""

    def __init__(self, accent_rgb: Tuple[int, int, int], app_icon: QIcon) -> None:
        super().__init__()
        self._remaining = 10
        self.accent_rgb = accent_rgb
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon)
        self.setMinimumSize(540, 160)

        r, g, b = accent_rgb
        accent = QColor(r, g, b)
        text_hex, text_rgb = _contrast_text_hex(accent_rgb)
        self.setStyleSheet(
            f"""
            QDialog {{
                background-color: {accent.darker(210).name()};
                color: #F4F6FA;
                font-family: "Segoe UI", sans-serif;
                font-size: 10pt;
            }}
            QPushButton {{
                background-color: {accent.name()};
                color: {text_hex};
                border: 1px solid {accent.lighter(125).name()};
                border-radius: 6px;
                padding: 6px 18px;
                font-weight: 600;
            }}
            QPushButton:hover {{
                background-color: {accent.lighter(125).name()};
            }}
            """
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)

        msg = QLabel(f"{APP_NAME} is already running.")
        msg.setWordWrap(True)
        msg.setStyleSheet("font-size: 11pt; font-weight: 600; color: #FFFFFF;")
        self.countdown_lbl = QLabel(f"This window will close automatically in {self._remaining} seconds.")
        self.countdown_lbl.setStyleSheet("color: #CBD5E1; font-size: 9pt;")

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)

        layout.addWidget(msg)
        layout.addWidget(self.countdown_lbl)
        layout.addStretch()
        layout.addLayout(btn_row)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(1000)

        self._text_rgb = text_rgb

    def showEvent(self, event) -> None:
        super().showEvent(event)
        apply_dwm_accent_titlebar(int(self.winId()), self.accent_rgb, self._text_rgb)
        apply_win32_window_icon(int(self.winId()), find_ico_path())

    def _tick(self) -> None:
        self._remaining -= 1
        if self._remaining <= 0:
            self._timer.stop()
            self.accept()
        else:
            self.countdown_lbl.setText(
                f"This window will close automatically in {self._remaining} seconds."
            )


# ---------------------------------------------------------------------------
# Main Application Window (Styled in Live Windows Accent Color)
# ---------------------------------------------------------------------------

def _contrast_text_hex(rgb: Tuple[int, int, int]) -> Tuple[str, Tuple[int, int, int]]:
    luminance = (0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]) / 255.0
    if luminance > 0.58:
        return ("#111111", (17, 17, 17))
    return ("#FFFFFF", (255, 255, 255))


class MonitorRowWidget(QFrame):
    """Single monitor row with device + resolution label and Theater / Diffused checkboxes."""

    theater_toggled = Signal(str, bool)
    diffused_toggled = Signal(str, bool)

    def __init__(self, monitor: MonitorInfo, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.monitor = monitor
        self.setObjectName("MonitorRow")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(12)

        info_col = QVBoxLayout()
        info_col.setSpacing(2)
        self.title_label = QLabel(monitor.display_label)
        self.title_label.setObjectName("MonitorTitle")
        self.title_label.setWordWrap(True)
        sub_label = QLabel(
            f"Device: {monitor.device_name}  •  Position: ({monitor.x}, {monitor.y})"
        )
        sub_label.setObjectName("MonitorSub")
        info_col.addWidget(self.title_label)
        info_col.addWidget(sub_label)

        self.theater_cb = QCheckBox("Theater")
        self.theater_cb.setToolTip("Use this monitor as the focused Theater screen")
        self.diffused_cb = QCheckBox("Diffused")
        self.diffused_cb.setToolTip("Cast diffused ambient color overlay onto this monitor")

        self.theater_cb.toggled.connect(
            lambda checked: self.theater_toggled.emit(self.monitor.device_name, checked)
        )
        self.diffused_cb.toggled.connect(
            lambda checked: self.diffused_toggled.emit(self.monitor.device_name, checked)
        )

        layout.addLayout(info_col, stretch=1)
        layout.addWidget(self.theater_cb)
        layout.addWidget(self.diffused_cb)


class MMTMMainWindow(QMainWindow):
    """Main control window for Windows Multi-Monitor Theater Mode."""

    def __init__(self, app_icon: QIcon) -> None:
        super().__init__()
        self.settings = MMTMSettings.load()
        self.monitors: List[MonitorInfo] = []
        self.monitor_rows: Dict[str, MonitorRowWidget] = {}
        self.overlay_pairs: List[Tuple[DiffusedOverlayWindow, CornerToggleWidget]] = []
        self.sampler: Optional[ColorSamplerWorker] = None
        self.music_worker: Optional[MusicAudioWorker] = None
        self.is_running = False

        self.accent_rgb = get_windows_accent_color()
        self.text_hex, self.text_rgb = _contrast_text_hex(self.accent_rgb)
        self.app_icon = app_icon

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(self.app_icon)
        self.setMinimumSize(720, 680)
        self._build_ui()
        self._build_tray()
        self._apply_windows_accent_theme()
        self._update_mode_ui()
        self.refresh_monitors()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        apply_dwm_accent_titlebar(int(self.winId()), self.accent_rgb, self.text_rgb)
        apply_win32_window_icon(int(self.winId()), find_ico_path())

    def closeEvent(self, event) -> None:
        self._stop_theater_mode()
        self._save_settings()
        if hasattr(self, "tray_icon"):
            self.tray_icon.hide()
        super().closeEvent(event)

    def changeEvent(self, event) -> None:
        if (
            event.type() == event.Type.WindowStateChange
            and self.isMinimized()
            and self.settings.minimize_to_tray
            and hasattr(self, "tray_icon")
        ):
            self.hide()
        super().changeEvent(event)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("MainSurface")
        self.setCentralWidget(central)

        root = QVBoxLayout(central)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        # Header
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_lbl = QLabel(APP_NAME)
        title_lbl.setObjectName("AppTitle")
        subtitle_lbl = QLabel(f"Settings stored in {get_settings_path()}")
        subtitle_lbl.setObjectName("AppSubtitle")
        title_col.addWidget(title_lbl)
        title_col.addWidget(subtitle_lbl)
        root.addLayout(title_col)

        # Monitor Selection Group
        mon_group = QGroupBox("Monitor Selection (Theater Focus vs. Diffused Overlay)")
        mon_layout = QVBoxLayout(mon_group)
        mon_layout.setSpacing(8)

        mon_toolbar = QHBoxLayout()
        hint_lbl = QLabel(
            "Select one Theater monitor (center pixels sampled) and one or more Diffused monitors."
        )
        hint_lbl.setWordWrap(True)
        refresh_btn = QPushButton("Refresh Monitors")
        refresh_btn.clicked.connect(self.refresh_monitors)
        mon_toolbar.addWidget(hint_lbl, stretch=1)
        mon_toolbar.addWidget(refresh_btn)
        mon_layout.addLayout(mon_toolbar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        self.mon_list_container = QWidget()
        self.mon_list_layout = QVBoxLayout(self.mon_list_container)
        self.mon_list_layout.setContentsMargins(0, 0, 0, 0)
        self.mon_list_layout.setSpacing(6)
        self.mon_list_layout.addStretch()
        scroll.setWidget(self.mon_list_container)
        mon_layout.addWidget(scroll, stretch=1)
        root.addWidget(mon_group, stretch=1)

        # Diffusion, Mode & Sampling Options Group
        opt_group = QGroupBox("Mode, Diffusion & Sampling Options")
        grid = QGridLayout(opt_group)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)

        # Row 0: Mode Selector
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["Theater Mode (Screen)", "Music Mode (Audio)"])
        m_idx = self.mode_combo.findText(self.settings.mode)
        if m_idx >= 0:
            self.mode_combo.setCurrentIndex(m_idx)
        self.mode_combo.currentTextChanged.connect(self._on_mode_changed)
        grid.addWidget(QLabel("Active Mode"), 0, 0)
        grid.addWidget(self.mode_combo, 0, 1, 1, 2)

        # Sliders
        self.center_slider, self.center_val = self._make_slider(
            10, 80, self.settings.center_sample_percent, "%"
        )
        self.fps_slider, self.fps_val = self._make_slider(
            5, 60, self.settings.sample_fps, " FPS"
        )
        self.smooth_slider, self.smooth_val = self._make_slider(
            0, 95, self.settings.smoothing, "%"
        )
        self.opacity_slider, self.opacity_val = self._make_slider(
            30, 100, self.settings.overlay_opacity, "%"
        )
        self.bright_slider, self.bright_val = self._make_slider(
            20, 100, self.settings.brightness, "%"
        )
        self.sat_slider, self.sat_val = self._make_slider(
            50, 200, self.settings.saturation, "%"
        )
        self.music_sens_slider, self.music_sens_val = self._make_slider(
            50, 300, self.settings.music_sensitivity, "%"
        )

        self.center_lbl = QLabel("Center Sample Area")
        self.fps_lbl = QLabel("Sample Rate")
        self.music_sens_lbl = QLabel("Music Sensitivity")

        rows = [
            (self.center_lbl, self.center_slider, self.center_val),
            (self.fps_lbl, self.fps_slider, self.fps_val),
            (QLabel("Color Smoothing"), self.smooth_slider, self.smooth_val),
            (QLabel("Overlay Opacity"), self.opacity_slider, self.opacity_val),
            (QLabel("Overlay Brightness"), self.bright_slider, self.bright_val),
            (QLabel("Color Saturation"), self.sat_slider, self.sat_val),
            (self.music_sens_lbl, self.music_sens_slider, self.music_sens_val),
        ]
        for idx, (label, slider, val_lbl) in enumerate(rows, start=1):
            grid.addWidget(label, idx, 0)
            grid.addWidget(slider, idx, 1)
            grid.addWidget(val_lbl, idx, 2)
            slider.valueChanged.connect(self._on_option_changed)

        # Style / Music Pattern & Restore Defaults Row
        style_row_idx = len(rows) + 1
        self.style_label = QLabel("Diffusion Style")
        self.style_combo = QComboBox()
        self.style_combo.addItems(["Ambient Edge Wash", "Soft Radial Glow", "Solid Diffused"])
        idx = self.style_combo.findText(self.settings.diffusion_style)
        if idx >= 0:
            self.style_combo.setCurrentIndex(idx)
        self.style_combo.currentTextChanged.connect(self._on_option_changed)

        self.music_pattern_combo = QComboBox()
        self.music_pattern_combo.addItems(MUSIC_PATTERNS)
        p_idx = self.music_pattern_combo.findText(self.settings.music_pattern)
        if p_idx >= 0:
            self.music_pattern_combo.setCurrentIndex(p_idx)
        self.music_pattern_combo.currentTextChanged.connect(self._on_option_changed)

        self.solid_color_btn = QPushButton("Color")
        self.solid_color_btn.setFixedWidth(68)
        self.solid_color_btn.clicked.connect(self._pick_music_solid_color)

        self.restore_defaults_btn = QPushButton("Restore Defaults")
        self.restore_defaults_btn.setToolTip("Reset all sliders back to their original default values")
        self.restore_defaults_btn.clicked.connect(self.restore_slider_defaults)

        style_row = QHBoxLayout()
        style_row.setSpacing(8)
        style_row.addWidget(self.style_combo, stretch=1)
        style_row.addWidget(self.music_pattern_combo, stretch=1)
        style_row.addWidget(self.solid_color_btn)
        style_row.addWidget(self.restore_defaults_btn)

        grid.addWidget(self.style_label, style_row_idx, 0)
        grid.addLayout(style_row, style_row_idx, 1, 1, 2)

        toggles_row = QHBoxLayout()
        self.auto_min_cb = QCheckBox("Auto-minimize on Start")
        self.auto_min_cb.setChecked(self.settings.auto_minimize)
        self.hide_cursor_cb = QCheckBox("Hide cursor on diffused monitors")
        self.hide_cursor_cb.setChecked(self.settings.hide_cursor_on_diffused)
        self.tray_cb = QCheckBox("Minimize to system tray")
        self.tray_cb.setChecked(self.settings.minimize_to_tray)

        for cb in (self.auto_min_cb, self.hide_cursor_cb, self.tray_cb):
            cb.toggled.connect(self._on_option_changed)
            toggles_row.addWidget(cb)

        grid.addLayout(toggles_row, style_row_idx + 1, 0, 1, 3)
        root.addWidget(opt_group)

        # Start / Stop & Status Bar
        controls = QHBoxLayout()
        controls.setSpacing(10)

        self.status_label = QLabel("Status: Idle")
        self.status_label.setObjectName("StatusLabel")

        self.start_btn = QPushButton("Start Theater Mode")
        self.start_btn.setObjectName("StartButton")
        self.start_btn.setMinimumHeight(42)
        self.start_btn.clicked.connect(self.start_theater_mode)

        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setObjectName("StopButton")
        self.stop_btn.setMinimumHeight(42)
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop_theater_mode)

        controls.addWidget(self.status_label, stretch=1)
        controls.addWidget(self.start_btn)
        controls.addWidget(self.stop_btn)
        root.addLayout(controls)

    def _make_slider(self, mn: int, mx: int, val: int, suffix: str) -> Tuple[QSlider, QLabel]:
        slider = QSlider(Qt.Horizontal)
        slider.setRange(mn, mx)
        slider.setValue(val)
        lbl = QLabel(f"{val}{suffix}")
        lbl.setMinimumWidth(52)
        lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        slider.valueChanged.connect(lambda v, l=lbl, s=suffix: l.setText(f"{v}{s}"))
        return slider, lbl

    def _build_tray(self) -> None:
        self.tray_icon = QSystemTrayIcon(self.app_icon, self)
        self.tray_icon.setToolTip(APP_NAME)
        menu = QMenu()
        self.tray_start_act = QAction("Start", self)
        self.tray_stop_act = QAction("Stop", self)
        self.tray_stop_act.setEnabled(False)
        show_act = QAction("Show Window", self)
        quit_act = QAction("Exit", self)

        self.tray_start_act.triggered.connect(self.start_theater_mode)
        self.tray_stop_act.triggered.connect(self.stop_theater_mode)
        show_act.triggered.connect(self._restore_window)
        quit_act.triggered.connect(self.close)

        menu.addAction(self.tray_start_act)
        menu.addAction(self.tray_stop_act)
        menu.addSeparator()
        menu.addAction(show_act)
        menu.addAction(quit_act)
        self.tray_icon.setContextMenu(menu)
        self.tray_icon.activated.connect(
            lambda reason: self._restore_window()
            if reason == QSystemTrayIcon.DoubleClick
            else None
        )
        self.tray_icon.show()

    def _apply_windows_accent_theme(self) -> None:
        r, g, b = self.accent_rgb
        accent = QColor(r, g, b)
        accent_dark = accent.darker(145).name()
        accent_darker = accent.darker(210).name()
        accent_light = accent.lighter(125).name()
        accent_hex = accent.name()

        self.setStyleSheet(
            f"""
            QWidget#MainSurface {{
                background-color: {accent_darker};
                color: #F4F6FA;
                font-family: "Segoe UI", sans-serif;
                font-size: 10pt;
            }}
            QLabel#AppTitle {{
                font-size: 15pt;
                font-weight: 700;
                color: #FFFFFF;
            }}
            QLabel#AppSubtitle {{
                font-size: 8.5pt;
                color: #D2DCEB;
            }}
            QGroupBox {{
                background-color: rgba(12, 16, 24, 150);
                border: 1px solid {accent_hex};
                border-radius: 8px;
                margin-top: 10px;
                padding: 12px 10px 10px 10px;
                font-weight: 600;
                color: #FFFFFF;
            }}
            QGroupBox::title {{
                subcontrol-origin: margin;
                left: 12px;
                padding: 0 6px;
                color: {accent_light};
            }}
            QFrame#MonitorRow {{
                background-color: rgba(255, 255, 255, 18);
                border: 1px solid rgba(255, 255, 255, 35);
                border-radius: 6px;
            }}
            QLabel#MonitorTitle {{
                font-weight: 600;
                color: #FFFFFF;
            }}
            QLabel#MonitorSub {{
                font-size: 8.5pt;
                color: #CBD5E1;
            }}
            QCheckBox {{
                spacing: 6px;
                color: #F4F6FA;
            }}
            QCheckBox::indicator {{
                width: 17px;
                height: 17px;
                border-radius: 4px;
                border: 1px solid {accent_light};
                background-color: rgba(0, 0, 0, 90);
            }}
            QCheckBox::indicator:checked {{
                background-color: {accent_hex};
                border: 1px solid #FFFFFF;
            }}
            QPushButton {{
                background-color: {accent_dark};
                color: {self.text_hex};
                border: 1px solid {accent_light};
                border-radius: 6px;
                padding: 6px 14px;
                font-weight: 600;
            }}
            QPushButton:hover {{
                background-color: {accent_hex};
            }}
            QPushButton:disabled {{
                background-color: rgba(255, 255, 255, 25);
                color: rgba(255, 255, 255, 90);
                border-color: rgba(255, 255, 255, 30);
            }}
            QPushButton#StartButton {{
                background-color: {accent_hex};
                color: {self.text_hex};
                font-size: 10.5pt;
            }}
            QPushButton#StartButton:hover {{
                background-color: {accent_light};
            }}
            QComboBox {{
                background-color: rgba(0, 0, 0, 110);
                color: #FFFFFF;
                border: 1px solid {accent_hex};
                border-radius: 5px;
                padding: 4px 8px;
            }}
            QSlider::groove:horizontal {{
                height: 6px;
                background: rgba(255, 255, 255, 45);
                border-radius: 3px;
            }}
            QSlider::handle:horizontal {{
                background: {accent_light};
                width: 16px;
                margin: -5px 0;
                border-radius: 8px;
            }}
            QSlider::sub-page:horizontal {{
                background: {accent_hex};
                border-radius: 3px;
            }}
            """
        )

    def _update_mode_ui(self) -> None:
        is_music = self.mode_combo.currentText() == "Music Mode (Audio)"
        self.style_combo.setVisible(not is_music)
        self.music_pattern_combo.setVisible(is_music)
        self.solid_color_btn.setVisible(
            is_music and self.music_pattern_combo.currentText() == "Solid Color Pulse"
        )
        self.style_label.setText("Music Pattern" if is_music else "Diffusion Style")

        self.center_lbl.setEnabled(not is_music)
        self.center_slider.setEnabled(not is_music)
        self.center_val.setEnabled(not is_music)
        self.fps_lbl.setEnabled(not is_music)
        self.fps_slider.setEnabled(not is_music)
        self.fps_val.setEnabled(not is_music)

        self.music_sens_lbl.setEnabled(is_music)
        self.music_sens_slider.setEnabled(is_music)
        self.music_sens_val.setEnabled(is_music)

        if not self.is_running:
            self.start_btn.setText("Start Music Mode" if is_music else "Start Theater Mode")

    # ------------------------------------------------------------------
    # Monitor Selection & Settings Sync
    # ------------------------------------------------------------------

    def refresh_monitors(self) -> None:
        for row in self.monitor_rows.values():
            row.setParent(None)
            row.deleteLater()
        self.monitor_rows.clear()

        self.monitors = enumerate_monitors()

        while self.mon_list_layout.count():
            item = self.mon_list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        known_devices = {m.device_name for m in self.monitors}
        if self.settings.theater_monitor not in known_devices and self.monitors:
            primary = next((m for m in self.monitors if m.is_primary), self.monitors[0])
            self.settings.theater_monitor = primary.device_name
            if not self.settings.diffused_monitors:
                self.settings.diffused_monitors = [
                    m.device_name for m in self.monitors if m.device_name != primary.device_name
                ]

        for m in self.monitors:
            row = MonitorRowWidget(m)
            row.theater_cb.blockSignals(True)
            row.diffused_cb.blockSignals(True)
            row.theater_cb.setChecked(m.device_name == self.settings.theater_monitor)
            row.diffused_cb.setChecked(
                m.device_name in self.settings.diffused_monitors
                and m.device_name != self.settings.theater_monitor
            )
            row.theater_cb.blockSignals(False)
            row.diffused_cb.blockSignals(False)

            row.theater_toggled.connect(self._on_theater_toggled)
            row.diffused_toggled.connect(self._on_diffused_toggled)

            self.monitor_rows[m.device_name] = row
            self.mon_list_layout.addWidget(row)

        self.mon_list_layout.addStretch()

    @Slot()
    def restore_slider_defaults(self) -> None:
        """Reset only the diffusion & sampling sliders back to original defaults."""
        slider_map = [
            (self.center_slider, DEFAULT_SLIDER_VALUES["center_sample_percent"]),
            (self.fps_slider, DEFAULT_SLIDER_VALUES["sample_fps"]),
            (self.smooth_slider, DEFAULT_SLIDER_VALUES["smoothing"]),
            (self.opacity_slider, DEFAULT_SLIDER_VALUES["overlay_opacity"]),
            (self.bright_slider, DEFAULT_SLIDER_VALUES["brightness"]),
            (self.sat_slider, DEFAULT_SLIDER_VALUES["saturation"]),
            (self.music_sens_slider, DEFAULT_SLIDER_VALUES["music_sensitivity"]),
        ]
        for slider, val in slider_map:
            slider.blockSignals(True)
            slider.setValue(val)
            slider.blockSignals(False)

        self.center_val.setText(f"{DEFAULT_SLIDER_VALUES['center_sample_percent']}%")
        self.fps_val.setText(f"{DEFAULT_SLIDER_VALUES['sample_fps']} FPS")
        self.smooth_val.setText(f"{DEFAULT_SLIDER_VALUES['smoothing']}%")
        self.opacity_val.setText(f"{DEFAULT_SLIDER_VALUES['overlay_opacity']}%")
        self.bright_val.setText(f"{DEFAULT_SLIDER_VALUES['brightness']}%")
        self.sat_val.setText(f"{DEFAULT_SLIDER_VALUES['saturation']}%")
        self.music_sens_val.setText(f"{DEFAULT_SLIDER_VALUES['music_sensitivity']}%")
        self._on_option_changed()

    @Slot()
    def _pick_music_solid_color(self) -> None:
        color = QColorDialog.getColor(
            QColor(self.settings.music_solid_color),
            self,
            "Select Music Pulse Solid Color",
        )
        if color.isValid():
            self.settings.music_solid_color = color.name()
            self._on_option_changed()

    @Slot(str)
    def _on_mode_changed(self, _text: str) -> None:
        self._on_option_changed()
        self._update_mode_ui()
        if self.is_running:
            self._stop_theater_mode()
            self.start_theater_mode()

    @Slot(str, bool)
    def _on_theater_toggled(self, device_name: str, checked: bool) -> None:
        if checked:
            self.settings.theater_monitor = device_name
            for dev, row in self.monitor_rows.items():
                if dev != device_name:
                    row.theater_cb.blockSignals(True)
                    row.theater_cb.setChecked(False)
                    row.theater_cb.blockSignals(False)
                else:
                    row.diffused_cb.blockSignals(True)
                    row.diffused_cb.setChecked(False)
                    row.diffused_cb.blockSignals(False)
        else:
            if self.settings.theater_monitor == device_name:
                self.settings.theater_monitor = None
        self._sync_diffused_list_from_ui()
        self._save_settings()

    @Slot(str, bool)
    def _on_diffused_toggled(self, device_name: str, checked: bool) -> None:
        if checked and self.settings.theater_monitor == device_name:
            row = self.monitor_rows[device_name]
            row.theater_cb.blockSignals(True)
            row.theater_cb.setChecked(False)
            row.theater_cb.blockSignals(False)
            self.settings.theater_monitor = None
        self._sync_diffused_list_from_ui()
        self._save_settings()

    def _sync_diffused_list_from_ui(self) -> None:
        self.settings.diffused_monitors = [
            dev for dev, row in self.monitor_rows.items() if row.diffused_cb.isChecked()
        ]

    def _on_option_changed(self) -> None:
        self.settings.mode = self.mode_combo.currentText()
        self.settings.center_sample_percent = self.center_slider.value()
        self.settings.sample_fps = self.fps_slider.value()
        self.settings.smoothing = self.smooth_slider.value()
        self.settings.overlay_opacity = self.opacity_slider.value()
        self.settings.brightness = self.bright_slider.value()
        self.settings.saturation = self.sat_slider.value()
        self.settings.music_sensitivity = self.music_sens_slider.value()
        self.settings.diffusion_style = self.style_combo.currentText()
        self.settings.music_pattern = self.music_pattern_combo.currentText()
        self.settings.auto_minimize = self.auto_min_cb.isChecked()
        self.settings.hide_cursor_on_diffused = self.hide_cursor_cb.isChecked()
        self.settings.minimize_to_tray = self.tray_cb.isChecked()
        self._update_mode_ui()
        self._save_settings()

        if self.sampler is not None:
            self.sampler.update_live_settings(self.settings)
        if self.music_worker is not None:
            self.music_worker.update_live_settings(self.settings)
        for ov, _ in self.overlay_pairs:
            ov.update_appearance(
                self.settings.diffusion_style,
                self.settings.overlay_opacity,
                self.settings.hide_cursor_on_diffused,
                self.settings.mode,
                self.settings.music_pattern,
                self.settings.music_solid_color,
            )

    def _save_settings(self) -> None:
        try:
            self.settings.save()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Start / Stop Theater & Music Mode
    # ------------------------------------------------------------------

    @Slot()
    def start_theater_mode(self) -> None:
        if self.is_running:
            return

        is_music = self.settings.mode == "Music Mode (Audio)"
        theater = next(
            (m for m in self.monitors if m.device_name == self.settings.theater_monitor),
            None,
        )
        diffused = [
            m for m in self.monitors
            if m.device_name in self.settings.diffused_monitors
            and (is_music or m.device_name != self.settings.theater_monitor)
        ]

        if not is_music and theater is None:
            QMessageBox.warning(
                self,
                APP_NAME,
                "Please select a Theater monitor before starting.",
            )
            return
        if not diffused:
            QMessageBox.warning(
                self,
                APP_NAME,
                "Please select at least one Diffused monitor before starting.",
            )
            return

        self._save_settings()
        self.overlay_pairs.clear()
        for m in diffused:
            ov = DiffusedOverlayWindow(
                monitor=m,
                style=self.settings.diffusion_style,
                opacity_pct=self.settings.overlay_opacity,
                hide_cursor=self.settings.hide_cursor_on_diffused,
                mode=self.settings.mode,
                music_pattern=self.settings.music_pattern,
                music_solid_color=self.settings.music_solid_color,
            )
            toggle = CornerToggleWidget(monitor=m, accent_rgb=self.accent_rgb)
            toggle.effect_toggled.connect(
                lambda enabled, overlay=ov, tgl=toggle: self._on_corner_toggle(overlay, tgl, enabled)
            )

            ov.show_on_monitor()
            toggle.show_in_corner()
            self.overlay_pairs.append((ov, toggle))

        if is_music:
            self.music_worker = MusicAudioWorker(self.settings)
            self.music_worker.audio_sampled.connect(self._on_music_sampled)
            self.music_worker.error_occurred.connect(self._on_sampler_error)
            self.music_worker.start()
            self.status_label.setText(
                f"Status: Music Mode ({self.settings.music_pattern}) | Diffused: {len(diffused)}"
            )
        else:
            self.sampler = ColorSamplerWorker(theater, self.settings)
            self.sampler.color_sampled.connect(self._on_color_sampled)
            self.sampler.error_occurred.connect(self._on_sampler_error)
            self.sampler.start()
            self.status_label.setText(
                f"Status: Theater Active — {theater.short_device} | Diffused: {len(diffused)}"
            )

        self.is_running = True
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.tray_start_act.setEnabled(False)
        self.tray_stop_act.setEnabled(True)

        if self.settings.auto_minimize:
            self.showMinimized()

    def _on_corner_toggle(
        self,
        overlay: DiffusedOverlayWindow,
        toggle: CornerToggleWidget,
        enabled: bool,
    ) -> None:
        overlay.set_effect_enabled(enabled)
        if enabled:
            toggle.show_in_corner()

    @Slot()
    def stop_theater_mode(self) -> None:
        self._stop_theater_mode()
        self._restore_window()

    def _stop_theater_mode(self) -> None:
        if self.sampler is not None:
            self.sampler.stop_sampling()
            self.sampler.wait(1500)
            self.sampler = None

        if self.music_worker is not None:
            self.music_worker.stop_sampling()
            self.music_worker.wait(1500)
            self.music_worker = None

        for ov, toggle in self.overlay_pairs:
            toggle.close()
            toggle.deleteLater()
            ov.close()
            ov.deleteLater()
        self.overlay_pairs.clear()

        self.is_running = False
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.tray_start_act.setEnabled(True)
        self.tray_stop_act.setEnabled(False)
        self.status_label.setText("Status: Idle")

    @Slot(int, int, int)
    def _on_color_sampled(self, r: int, g: int, b: int) -> None:
        for ov, _ in self.overlay_pairs:
            ov.set_diffused_color(r, g, b)

    @Slot(float, bool)
    def _on_music_sampled(self, level: float, is_beat: bool) -> None:
        for ov, _ in self.overlay_pairs:
            ov.set_music_frame(level, is_beat)

    @Slot(str)
    def _on_sampler_error(self, message: str) -> None:
        self.stop_theater_mode()
        QMessageBox.critical(self, APP_NAME, message)

    def _restore_window(self) -> None:
        self.showNormal()
        self.activateWindow()
        self.raise_()


def main() -> int:
    enable_per_monitor_dpi_awareness()
    set_windows_app_user_model_id()

    mutex_handle, already_running = acquire_single_instance_mutex()

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_SHORT_NAME)
    app.setQuitOnLastWindowClosed(True)

    accent_rgb = get_windows_accent_color()
    app_icon = load_app_icon(accent_rgb)
    app.setWindowIcon(app_icon)

    if already_running:
        dlg = AlreadyRunningDialog(accent_rgb, app_icon)
        dlg.exec()
        return 0

    try:
        window = MMTMMainWindow(app_icon)
        window.show()
        return app.exec()
    finally:
        release_single_instance_mutex(mutex_handle)


if __name__ == "__main__":
    sys.exit(main())