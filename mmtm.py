"""
Windows Multi-Monitor Theater Mode (MMTM)
=======================================
Focuses on a selected "Theater" monitor while casting a borderless fullscreen
overlay of diffused ambient colors—sampled from the center section of pixels
on the Theater monitor—onto selected "Diffused" monitors.

Settings are persisted in: %LOCALAPPDATA%\\MMTM\\settings.json
"""

from __future__ import annotations

import colorsys
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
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
    QComboBox,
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
APP_VERSION = "0.1.0"

IS_WINDOWS = sys.platform == "win32"

DEFAULT_SLIDER_VALUES = {
    "center_sample_percent": 40,
    "sample_fps": 20,
    "smoothing": 70,
    "overlay_opacity": 96,
    "brightness": 85,
    "saturation": 120,
}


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
    sample_fps: int = DEFAULT_SLIDER_VALUES["sample_fps"]
    center_sample_percent: int = DEFAULT_SLIDER_VALUES["center_sample_percent"]
    smoothing: int = DEFAULT_SLIDER_VALUES["smoothing"]              # 0 (instant) .. 95 (ultra-smooth)
    overlay_opacity: int = DEFAULT_SLIDER_VALUES["overlay_opacity"]  # 30 .. 100 (%)
    brightness: int = DEFAULT_SLIDER_VALUES["brightness"]            # 20 .. 100 (%)
    saturation: int = DEFAULT_SLIDER_VALUES["saturation"]            # 50 .. 200 (%)
    diffusion_style: str = "Ambient Edge Wash"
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
# Windows DPI Awareness, Accent Color & Monitor Enumeration
# ---------------------------------------------------------------------------

def enable_per_monitor_dpi_awareness() -> None:
    """Ensure physical pixel coordinates match Windows Display Settings 1:1."""
    if not IS_WINDOWS:
        return
    try:
        user32 = ctypes.windll.user32
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        if hasattr(user32, "SetProcessDpiAwarenessContext"):
            user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        else:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass


def get_windows_accent_color() -> Tuple[int, int, int]:
    """
    Read the current Microsoft Windows accent color (R, G, B).
    Checks HKCU\\Software\\Microsoft\\Windows\\DWM\\AccentColor first,
    then ColorizationColor, then DwmGetColorizationColor.
    """
    default_rgb = (0, 120, 212)  # Windows 11 default blue
    if not IS_WINDOWS:
        return default_rgb

    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\DWM",
        ) as key:
            try:
                # Stored as ABGR DWORD: 0xAABBGGRR
                val, _ = winreg.QueryValueEx(key, "AccentColor")
                r = val & 0xFF
                g = (val >> 8) & 0xFF
                b = (val >> 16) & 0xFF
                return (r, g, b)
            except FileNotFoundError:
                pass

            try:
                # Stored as ARGB DWORD: 0xAARRGGBB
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
    """Apply the Windows 11 DWM caption & text color to the main window titlebar."""
    if not IS_WINDOWS or not hwnd:
        return
    try:
        dwmapi = ctypes.windll.dwmapi
        DWMWA_CAPTION_COLOR = 35
        DWMWA_TEXT_COLOR = 36
        # COLORREF is 0x00BBGGRR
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


@dataclass
class MonitorInfo:
    device_name: str       # e.g. \\.\DISPLAY1
    short_device: str      # e.g. DISPLAY1
    friendly_name: str     # e.g. DELL U2723QE or Generic PnP Monitor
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
    """
    Query Windows DisplayConfig (CCD API) to map GDI device names (e.g. \\\\.\\DISPLAY1)
    to friendly EDID monitor names (e.g. 'LG ULTRAGEAR').
    """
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
        # Fallback using mss for non-Windows inspection/testing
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
# Center-Pixel Sampling & Color Processing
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
                    # BGRA uint8 buffer -> downsample with stride for ultra-fast averaging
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

                    # Exponential smoothing: higher smoothing -> slower, cinematic fade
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
# Borderless Fullscreen Diffused Overlay & Corner On-The-Fly Toggle
# ---------------------------------------------------------------------------

class DiffusedOverlayWindow(QWidget):
    """Borderless fullscreen overlay rendering diffused ambient color on a monitor."""

    def __init__(
        self,
        monitor: MonitorInfo,
        style: str = "Ambient Edge Wash",
        opacity_pct: int = 96,
        hide_cursor: bool = False,
    ) -> None:
        super().__init__(
            None,
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool,
        )
        self.monitor = monitor
        self._color = QColor(18, 22, 32)
        self._style = style
        self.effect_enabled = True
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
    ) -> None:
        self._style = style
        self.setWindowOpacity(max(0.2, min(1.0, opacity_pct / 100.0)))
        self.setCursor(Qt.BlankCursor if hide_cursor else Qt.ArrowCursor)
        self.update()

    @Slot(int, int, int)
    def set_diffused_color(self, r: int, g: int, b: int) -> None:
        self._color = QColor(r, g, b)
        if self.effect_enabled:
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, False)
        rect = self.rect()
        w, h = rect.width(), rect.height()

        if self._style == "Solid Diffused":
            painter.fillRect(rect, self._color)
            return

        if self._style == "Ambient Edge Wash":
            grad = QLinearGradient(0, 0, w, h)
            lighter = self._color.lighter(128)
            darker = self._color.darker(155)
            grad.setColorAt(0.0, lighter)
            grad.setColorAt(0.5, self._color)
            grad.setColorAt(1.0, darker)
            painter.fillRect(rect, grad)
            return

        # "Soft Radial Glow" — deep theater vignette with diffused center glow
        bg = self._color.darker(185)
        painter.fillRect(rect, bg)
        center = QPointF(w * 0.5, h * 0.5)
        radius = max(w, h) * 0.72
        rad = QRadialGradient(center, radius)
        rad.setColorAt(0.0, self._color.lighter(115))
        rad.setColorAt(0.55, self._color)
        rad.setColorAt(1.0, bg)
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
# Main Application Window (Styled in Live Windows Accent Color)
# ---------------------------------------------------------------------------

def _contrast_text_hex(rgb: Tuple[int, int, int]) -> Tuple[str, Tuple[int, int, int]]:
    luminance = (0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]) / 255.0
    if luminance > 0.58:
        return ("#111111", (17, 17, 17))
    return ("#FFFFFF", (255, 255, 255))


def _make_tray_icon(rgb: Tuple[int, int, int]) -> QIcon:
    pix = QPixmap(64, 64)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setBrush(QColor(*rgb))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(4, 10, 56, 44, 10, 10)
    p.setBrush(QColor(20, 24, 34))
    p.drawRoundedRect(12, 18, 40, 28, 5, 5)
    p.end()
    return QIcon(pix)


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

    def __init__(self) -> None:
        super().__init__()
        self.settings = MMTMSettings.load()
        self.monitors: List[MonitorInfo] = []
        self.monitor_rows: Dict[str, MonitorRowWidget] = {}
        self.overlay_pairs: List[Tuple[DiffusedOverlayWindow, CornerToggleWidget]] = []
        self.sampler: Optional[ColorSamplerWorker] = None
        self.is_running = False

        self.accent_rgb = get_windows_accent_color()
        self.text_hex, self.text_rgb = _contrast_text_hex(self.accent_rgb)

        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(700, 620)
        self._build_ui()
        self._build_tray()
        self._apply_windows_accent_theme()
        self.refresh_monitors()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        apply_dwm_accent_titlebar(int(self.winId()), self.accent_rgb, self.text_rgb)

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

        # Diffusion & Sampling Options Group
        opt_group = QGroupBox("Diffusion & Sampling Options")
        grid = QGridLayout(opt_group)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)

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

        rows = [
            ("Center Sample Area", self.center_slider, self.center_val),
            ("Sample Rate", self.fps_slider, self.fps_val),
            ("Color Smoothing", self.smooth_slider, self.smooth_val),
            ("Overlay Opacity", self.opacity_slider, self.opacity_val),
            ("Overlay Brightness", self.bright_slider, self.bright_val),
            ("Color Saturation", self.sat_slider, self.sat_val),
        ]
        for idx, (label, slider, val_lbl) in enumerate(rows):
            grid.addWidget(QLabel(label), idx, 0)
            grid.addWidget(slider, idx, 1)
            grid.addWidget(val_lbl, idx, 2)
            slider.valueChanged.connect(self._on_option_changed)

        # Style & Restore Defaults Row
        self.style_combo = QComboBox()
        self.style_combo.addItems(["Ambient Edge Wash", "Soft Radial Glow", "Solid Diffused"])
        idx = self.style_combo.findText(self.settings.diffusion_style)
        if idx >= 0:
            self.style_combo.setCurrentIndex(idx)
        self.style_combo.currentTextChanged.connect(self._on_option_changed)

        self.restore_defaults_btn = QPushButton("Restore Defaults")
        self.restore_defaults_btn.setToolTip("Reset all sliders back to their original default values")
        self.restore_defaults_btn.clicked.connect(self.restore_slider_defaults)

        style_row = QHBoxLayout()
        style_row.setSpacing(10)
        style_row.addWidget(self.style_combo, stretch=1)
        style_row.addWidget(self.restore_defaults_btn)

        grid.addWidget(QLabel("Diffusion Style"), len(rows), 0)
        grid.addLayout(style_row, len(rows), 1, 1, 2)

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

        grid.addLayout(toggles_row, len(rows) + 1, 0, 1, 3)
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

        self.stop_btn = QPushButton("Stop Theater Mode")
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
        self.tray_icon = QSystemTrayIcon(_make_tray_icon(self.accent_rgb), self)
        self.tray_icon.setToolTip(APP_NAME)
        menu = QMenu()
        self.tray_start_act = QAction("Start Theater Mode", self)
        self.tray_stop_act = QAction("Stop Theater Mode", self)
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

    # ------------------------------------------------------------------
    # Monitor Selection & Settings Sync
    # ------------------------------------------------------------------

    def refresh_monitors(self) -> None:
        for row in self.monitor_rows.values():
            row.setParent(None)
            row.deleteLater()
        self.monitor_rows.clear()

        self.monitors = enumerate_monitors()

        # Remove trailing stretch before re-adding
        while self.mon_list_layout.count():
            item = self.mon_list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        # Default selection if no saved theater monitor matches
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
        self._on_option_changed()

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
        self.settings.center_sample_percent = self.center_slider.value()
        self.settings.sample_fps = self.fps_slider.value()
        self.settings.smoothing = self.smooth_slider.value()
        self.settings.overlay_opacity = self.opacity_slider.value()
        self.settings.brightness = self.bright_slider.value()
        self.settings.saturation = self.sat_slider.value()
        self.settings.diffusion_style = self.style_combo.currentText()
        self.settings.auto_minimize = self.auto_min_cb.isChecked()
        self.settings.hide_cursor_on_diffused = self.hide_cursor_cb.isChecked()
        self.settings.minimize_to_tray = self.tray_cb.isChecked()
        self._save_settings()

        if self.sampler is not None:
            self.sampler.update_live_settings(self.settings)
        for ov, _ in self.overlay_pairs:
            ov.update_appearance(
                self.settings.diffusion_style,
                self.settings.overlay_opacity,
                self.settings.hide_cursor_on_diffused,
            )

    def _save_settings(self) -> None:
        try:
            self.settings.save()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Start / Stop Theater Mode
    # ------------------------------------------------------------------

    @Slot()
    def start_theater_mode(self) -> None:
        if self.is_running:
            return

        theater = next(
            (m for m in self.monitors if m.device_name == self.settings.theater_monitor),
            None,
        )
        diffused = [
            m for m in self.monitors
            if m.device_name in self.settings.diffused_monitors
            and m.device_name != self.settings.theater_monitor
        ]

        if theater is None:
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
            )
            toggle = CornerToggleWidget(monitor=m, accent_rgb=self.accent_rgb)
            toggle.effect_toggled.connect(
                lambda enabled, overlay=ov, tgl=toggle: self._on_corner_toggle(overlay, tgl, enabled)
            )

            ov.show_on_monitor()
            toggle.show_in_corner()
            self.overlay_pairs.append((ov, toggle))

        self.sampler = ColorSamplerWorker(theater, self.settings)
        self.sampler.color_sampled.connect(self._on_color_sampled)
        self.sampler.error_occurred.connect(self._on_sampler_error)
        self.sampler.start()

        self.is_running = True
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.tray_start_act.setEnabled(False)
        self.tray_stop_act.setEnabled(True)
        self.status_label.setText(
            f"Status: Active — Theater: {theater.short_device} | Diffused: {len(diffused)}"
        )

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

    @Slot(str)
    def _on_sampler_error(self, message: str) -> None:
        self.stop_theater_mode()
        QMessageBox.critical(self, APP_NAME, f"Screen sampling error:\n{message}")

    def _restore_window(self) -> None:
        self.showNormal()
        self.activateWindow()
        self.raise_()


def main() -> int:
    enable_per_monitor_dpi_awareness()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_SHORT_NAME)
    app.setQuitOnLastWindowClosed(True)

    window = MMTMMainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
