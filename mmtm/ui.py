"""Main window, monitor rows, preset manager, system tray, and single-instance dialog for MMTM."""

from __future__ import annotations

import sys
import time
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QThread, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QAction, QColor, QIcon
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
    QInputDialog,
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

from mmtm import APP_NAME, APP_SHORT_NAME, APP_VERSION
from mmtm.config import (
    DEFAULT_PRESETS,
    DEFAULT_SLIDER_VALUES,
    MODES,
    MUSIC_PATTERNS,
    ORIENTATIONS,
    SPIRAL_PALETTES,
    SPIRAL_STYLES,
    THEATER_STYLES,
    VU_GRADIENTS,
    VU_ORIENTATIONS,
    VU_STYLES,
    MMTMSettings,
    get_settings_path,
)
from mmtm.overlays import CornerToggleWidget, DiffusedOverlayWindow
from mmtm.win32_utils import (
    GlobalHotkeyManager,
    MonitorInfo,
    acquire_single_instance_mutex,
    apply_dwm_accent_titlebar,
    apply_win32_window_icon,
    enable_per_monitor_dpi_awareness,
    enumerate_monitors,
    find_ico_path,
    get_windows_accent_color,
    load_app_icon,
    release_single_instance_mutex,
    set_windows_app_user_model_id,
    set_windows_autostart,
)
from mmtm.workers import ColorSamplerWorker, MusicAudioWorker


def _contrast_text(rgb: Tuple[int, int, int]) -> Tuple[str, Tuple[int, int, int]]:
    lum = (0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]) / 255.0
    return ("#111111", (17, 17, 17)) if lum > 0.58 else ("#FFFFFF", (255, 255, 255))


class AlreadyRunningDialog(QDialog):
    """Widened, word-wrapped single-instance notice that auto-closes after 10 seconds."""

    def __init__(self, accent_rgb: Tuple[int, int, int], app_icon: QIcon) -> None:
        super().__init__()
        self._remaining = 10
        self.accent_rgb = accent_rgb
        text_hex, text_rgb = _contrast_text(accent_rgb)
        self._text_rgb = text_rgb

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon)
        self.setMinimumSize(540, 160)

        accent = QColor(*accent_rgb)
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


class MonitorRowWidget(QFrame):
    """Single monitor row with Theater/Diffused checkboxes, outward orientation, and per-monitor overrides."""

    theater_toggled = Signal(str, bool)
    diffused_toggled = Signal(str, bool)
    override_changed = Signal(str)

    def __init__(self, monitor: MonitorInfo, settings: MMTMSettings, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.monitor = monitor
        self.setObjectName("MonitorRow")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 8, 12, 8)
        outer.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(10)
        info_col = QVBoxLayout()
        info_col.setSpacing(1)
        title_lbl = QLabel(monitor.display_label)
        title_lbl.setObjectName("MonitorTitle")
        title_lbl.setWordWrap(True)
        sub_lbl = QLabel(f"Device: {monitor.device_name}  •  Pos: ({monitor.x}, {monitor.y})")
        sub_lbl.setObjectName("MonitorSub")
        info_col.addWidget(title_lbl)
        info_col.addWidget(sub_lbl)

        self.theater_cb = QCheckBox("Theater")
        self.diffused_cb = QCheckBox("Diffused")
        self.theater_cb.toggled.connect(lambda c: self.theater_toggled.emit(monitor.device_name, c))
        self.diffused_cb.toggled.connect(lambda c: self.diffused_toggled.emit(monitor.device_name, c))

        top.addLayout(info_col, stretch=1)
        top.addWidget(self.theater_cb)
        top.addWidget(self.diffused_cb)
        outer.addLayout(top)

        # Second compact row: orientation + per-monitor brightness & opacity overrides
        bot = QHBoxLayout()
        bot.setSpacing(8)
        self.orient_combo = QComboBox()
        self.orient_combo.addItems(ORIENTATIONS)
        o_idx = self.orient_combo.findText(settings.monitor_orientations.get(monitor.device_name, "Normal"))
        if o_idx >= 0:
            self.orient_combo.setCurrentIndex(o_idx)
        self.orient_combo.setToolTip("Position relative to the Main/Theater monitor for outward mirroring")
        self.orient_combo.currentTextChanged.connect(lambda _: self.override_changed.emit(monitor.device_name))

        self.bri_slider = QSlider(Qt.Horizontal)
        self.bri_slider.setRange(20, 120)
        self.bri_slider.setValue(settings.monitor_brightness.get(monitor.device_name, 100))
        self.bri_lbl = QLabel(f"Bri {self.bri_slider.value()}%")
        self.bri_lbl.setMinimumWidth(56)
        self.bri_slider.valueChanged.connect(self._on_bri)

        self.op_slider = QSlider(Qt.Horizontal)
        self.op_slider.setRange(30, 100)
        self.op_slider.setValue(settings.monitor_opacity.get(monitor.device_name, settings.overlay_opacity))
        self.op_lbl = QLabel(f"Opa {self.op_slider.value()}%")
        self.op_lbl.setMinimumWidth(58)
        self.op_slider.valueChanged.connect(self._on_op)

        bot.addWidget(QLabel("Pos:"))
        bot.addWidget(self.orient_combo)
        bot.addWidget(self.bri_lbl)
        bot.addWidget(self.bri_slider, stretch=1)
        bot.addWidget(self.op_lbl)
        bot.addWidget(self.op_slider, stretch=1)
        outer.addLayout(bot)

    def _on_bri(self, val: int) -> None:
        self.bri_lbl.setText(f"Bri {val}%")
        self.override_changed.emit(self.monitor.device_name)

    def _on_op(self, val: int) -> None:
        self.op_lbl.setText(f"Opa {val}%")
        self.override_changed.emit(self.monitor.device_name)


class MMTMMainWindow(QMainWindow):
    """Main control window for MMTM v0.3.0."""

    def __init__(self, app_icon: QIcon) -> None:
        super().__init__()
        self.settings = MMTMSettings.load()
        self.monitors: List[MonitorInfo] = []
        self.monitor_rows: Dict[str, MonitorRowWidget] = {}
        self.overlay_pairs: List[Tuple[DiffusedOverlayWindow, CornerToggleWidget]] = []
        self.sampler: Optional[ColorSamplerWorker] = None
        self.music_worker: Optional[MusicAudioWorker] = None
        self._retired_threads: List[QThread] = []
        self._mode_switch_pending = False
        self.is_running = False
        self._quitting = False
        self._last_tick = time.perf_counter()

        self.accent_rgb = get_windows_accent_color()
        self.text_hex, self.text_rgb = _contrast_text(self.accent_rgb)
        self.app_icon = app_icon

        # Debounced settings save timer (fixes slider-drag crash/lag)
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(300)
        self._save_timer.timeout.connect(self._flush_settings)

        # Shared centralized render clock for all overlays
        self._render_timer = QTimer(self)
        self._render_timer.timeout.connect(self._on_render_tick)

        # Global hotkeys
        self._hotkeys = GlobalHotkeyManager(self._on_global_hotkey)

        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")
        self.setWindowIcon(self.app_icon)
        self.setMinimumSize(780, 740)

        self._build_ui()
        self._build_tray()
        self._apply_windows_accent_theme()
        self._update_mode_ui()
        self.refresh_monitors()

        # Hot-plug display listeners
        app = QApplication.instance()
        if app is not None:
            app.screenAdded.connect(lambda _: self.refresh_monitors())
            app.screenRemoved.connect(lambda _: self.refresh_monitors())
            app.installNativeEventFilter(self._hotkeys)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        hwnd = int(self.winId())
        apply_dwm_accent_titlebar(hwnd, self.accent_rgb, self.text_rgb)
        apply_win32_window_icon(hwnd, find_ico_path())
        self._hotkeys.register(hwnd)

    def closeEvent(self, event) -> None:
        self._save_timer.stop()
        self._hotkeys.unregister()
        self._stop_theater_mode()
        for thread in list(self._retired_threads):
            thread.wait()
            if not thread.isRunning():
                self._retired_threads.remove(thread)
        self._flush_settings()
        if hasattr(self, "tray_icon"):
            self.tray_icon.hide()
            self.tray_icon.deleteLater()
        app = QApplication.instance()
        if app is not None:
            app.removeNativeEventFilter(self._hotkeys)
            app.quit()
        event.accept()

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
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # Header + Presets bar
        header = QHBoxLayout()
        t_col = QVBoxLayout()
        t_col.setSpacing(1)
        title_lbl = QLabel(APP_NAME)
        title_lbl.setObjectName("AppTitle")
        sub_lbl = QLabel(f"v{APP_VERSION}  •  Hotkeys: Ctrl+Alt+T (Toggle) | Ctrl+Alt+M (Mode) | Ctrl+Alt+→ (Pattern)")
        sub_lbl.setObjectName("AppSubtitle")
        t_col.addWidget(title_lbl)
        t_col.addWidget(sub_lbl)
        header.addLayout(t_col, stretch=1)

        self.preset_combo = QComboBox()
        self.preset_combo.setMinimumWidth(140)
        self._reload_preset_combo()
        load_p_btn = QPushButton("Load")
        load_p_btn.clicked.connect(self._load_selected_preset)
        save_p_btn = QPushButton("Save Preset")
        save_p_btn.clicked.connect(self._save_custom_preset)
        del_p_btn = QPushButton("Delete")
        del_p_btn.clicked.connect(self._delete_custom_preset)
        header.addWidget(self.preset_combo)
        header.addWidget(load_p_btn)
        header.addWidget(save_p_btn)
        header.addWidget(del_p_btn)
        root.addLayout(header)

        # Monitor Selection Group
        mon_group = QGroupBox("Monitor Selection, Outward Position & Per-Monitor Overrides")
        mon_layout = QVBoxLayout(mon_group)
        mon_layout.setSpacing(6)

        mon_bar = QHBoxLayout()
        mon_bar.addWidget(
            QLabel("Select one Theater monitor and one or more Diffused monitors (auto-refreshes on display changes)."),
            stretch=1,
        )
        refresh_btn = QPushButton("Refresh Monitors")
        refresh_btn.clicked.connect(self.refresh_monitors)
        mon_bar.addWidget(refresh_btn)
        mon_layout.addLayout(mon_bar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setMinimumHeight(150)
        self.mon_list_container = QWidget()
        self.mon_list_layout = QVBoxLayout(self.mon_list_container)
        self.mon_list_layout.setContentsMargins(0, 0, 0, 0)
        self.mon_list_layout.setSpacing(6)
        self.mon_list_layout.addStretch()
        scroll.setWidget(self.mon_list_container)
        mon_layout.addWidget(scroll, stretch=1)
        root.addWidget(mon_group, stretch=1)

        # Options Group
        opt_group = QGroupBox("Mode, Diffusion, Music & VU Meter Options")
        grid = QGridLayout(opt_group)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)

        # Row 0: Mode Selector + Pattern/Style Selector
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(MODES)
        self._set_combo_text(self.mode_combo, self.settings.mode)
        self.mode_combo.currentTextChanged.connect(self._on_mode_changed)

        self.style_combo = QComboBox()
        self.style_combo.addItems(THEATER_STYLES)
        self._set_combo_text(self.style_combo, self.settings.diffusion_style)
        self.style_combo.currentTextChanged.connect(self._on_option_changed)

        self.music_pattern_combo = QComboBox()
        self.music_pattern_combo.addItems(MUSIC_PATTERNS)
        self.music_pattern_combo.setMaxVisibleItems(len(MUSIC_PATTERNS))
        self._set_combo_text(self.music_pattern_combo, self.settings.music_pattern)
        self.music_pattern_combo.currentTextChanged.connect(self._on_option_changed)

        self.solid_color_btn = QPushButton("Color")
        self.solid_color_btn.setFixedWidth(64)
        self.solid_color_btn.clicked.connect(self._pick_music_solid_color)

        self.vu_style_combo = QComboBox()
        self.vu_style_combo.addItems(VU_STYLES)
        self.vu_style_combo.setMaxVisibleItems(len(VU_STYLES))
        self._set_combo_text(self.vu_style_combo, self.settings.vu_style)
        self.vu_style_combo.currentTextChanged.connect(self._on_option_changed)

        self.spiral_palette_label = QLabel("Spiral Colors:")
        self.spiral_palette_combo = QComboBox()
        self.spiral_palette_combo.addItems(SPIRAL_PALETTES)
        self.spiral_palette_combo.setMaxVisibleItems(len(SPIRAL_PALETTES))
        self._set_combo_text(self.spiral_palette_combo, self.settings.spiral_palette)
        self.spiral_palette_combo.currentTextChanged.connect(self._on_option_changed)

        self.spiral_speed_label = QLabel("Speed:")
        self.spiral_speed_slider, self.spiral_speed_val = self._make_slider(0, 300, self.settings.spiral_speed, "%")
        self.spiral_speed_slider.setMinimumWidth(90)
        self.spiral_speed_slider.valueChanged.connect(self._on_option_changed)

        self.vu_orient_combo = QComboBox()
        self.vu_orient_combo.addItems(VU_ORIENTATIONS)
        self._set_combo_text(self.vu_orient_combo, self.settings.vu_orientation)
        self.vu_orient_combo.currentTextChanged.connect(self._on_option_changed)

        self.vu_grad_combo = QComboBox()
        self.vu_grad_combo.addItems(VU_GRADIENTS)
        self._set_combo_text(self.vu_grad_combo, self.settings.vu_gradient)
        self._set_combo_text(self.spiral_palette_combo, self.settings.spiral_palette)
        self.vu_grad_combo.currentTextChanged.connect(self._on_option_changed)

        self.restore_defaults_btn = QPushButton("Restore Defaults")
        self.restore_defaults_btn.setToolTip("Reset sliders only back to original default values")
        self.restore_defaults_btn.clicked.connect(self.restore_slider_defaults)

        mode_row = QHBoxLayout()
        mode_row.addWidget(self.mode_combo, stretch=1)
        mode_row.addWidget(self.style_combo, stretch=1)
        mode_row.addWidget(self.music_pattern_combo, stretch=1)
        mode_row.addWidget(self.solid_color_btn)
        mode_row.addWidget(self.vu_style_combo, stretch=1)
        mode_row.addWidget(self.spiral_palette_label)
        mode_row.addWidget(self.spiral_palette_combo, stretch=1)
        mode_row.addWidget(self.spiral_speed_label)
        mode_row.addWidget(self.spiral_speed_slider)
        mode_row.addWidget(self.spiral_speed_val)
        mode_row.addWidget(self.restore_defaults_btn)
        grid.addWidget(QLabel("Active Mode / Style"), 0, 0)
        grid.addLayout(mode_row, 0, 1, 1, 5)

        # VU dropdowns row
        self.vu_opts_row_widget = QWidget()
        vu_row = QHBoxLayout(self.vu_opts_row_widget)
        vu_row.setContentsMargins(0, 0, 0, 0)
        vu_row.addWidget(QLabel("VU Orientation:"))
        vu_row.addWidget(self.vu_orient_combo, stretch=1)
        vu_row.addWidget(QLabel("VU Gradient:"))
        vu_row.addWidget(self.vu_grad_combo, stretch=1)
        grid.addWidget(self.vu_opts_row_widget, 1, 0, 1, 6)

        # Sliders in a clean 2-column grid
        self.center_slider, self.center_val = self._make_slider(10, 80, self.settings.center_sample_percent, "%")
        self.fps_slider, self.fps_val = self._make_slider(5, 60, self.settings.sample_fps, " FPS")
        self.smooth_slider, self.smooth_val = self._make_slider(0, 95, self.settings.smoothing, "%")
        self.opacity_slider, self.opacity_val = self._make_slider(30, 100, self.settings.overlay_opacity, "%")
        self.bright_slider, self.bright_val = self._make_slider(20, 100, self.settings.brightness, "%")
        self.sat_slider, self.sat_val = self._make_slider(50, 200, self.settings.saturation, "%")
        self.music_sens_slider, self.music_sens_val = self._make_slider(50, 300, self.settings.music_sensitivity, "%")
        self.vu_bars_slider, self.vu_bars_val = self._make_slider(6, 40, self.settings.vu_bar_count, "")
        self.vu_gap_slider, self.vu_gap_val = self._make_slider(1, 14, self.settings.vu_bar_gap, " px")
        self.vu_hold_slider, self.vu_hold_val = self._make_slider(100, 1500, self.settings.vu_peak_hold_ms, " ms")
        self.vu_decay_slider, self.vu_decay_val = self._make_slider(10, 95, self.settings.vu_decay, "%")
        self.vu_gate_slider, self.vu_gate_val = self._make_slider(0, 25, self.settings.vu_noise_gate, "%")

        left_sliders = [
            ("Center Sample", self.center_slider, self.center_val),
            ("Render / FPS", self.fps_slider, self.fps_val),
            ("Color Smoothing", self.smooth_slider, self.smooth_val),
            ("Overlay Opacity", self.opacity_slider, self.opacity_val),
            ("Brightness", self.bright_slider, self.bright_val),
            ("Saturation", self.sat_slider, self.sat_val),
        ]
        right_sliders = [
            ("Audio Sensitivity", self.music_sens_slider, self.music_sens_val),
            ("VU Bar Count", self.vu_bars_slider, self.vu_bars_val),
            ("VU Bar Gap", self.vu_gap_slider, self.vu_gap_val),
            ("VU Peak Hold", self.vu_hold_slider, self.vu_hold_val),
            ("VU Decay", self.vu_decay_slider, self.vu_decay_val),
            ("Noise Gate", self.vu_gate_slider, self.vu_gate_val),
        ]
        for i, (lbl, sld, val) in enumerate(left_sliders, start=2):
            grid.addWidget(QLabel(lbl), i, 0)
            grid.addWidget(sld, i, 1)
            grid.addWidget(val, i, 2)
            sld.valueChanged.connect(self._on_option_changed)
        for i, (lbl, sld, val) in enumerate(right_sliders, start=2):
            grid.addWidget(QLabel(lbl), i, 3)
            grid.addWidget(sld, i, 4)
            grid.addWidget(val, i, 5)
            sld.valueChanged.connect(self._on_option_changed)

        # Toggle Checkboxes (Row 8: Theater/Music/VU toggles, Row 9: General toggles)
        self.mirror_cb = QCheckBox("Mirror Outward (>[diff]-[Main]-[diff]<)")
        self.mirror_cb.setChecked(self.settings.mirror_outward)
        self.letterbox_cb = QCheckBox("Letterbox Auto-Crop")
        self.letterbox_cb.setChecked(self.settings.letterbox_crop)
        self.multizone_cb = QCheckBox("5-Point Multi-Zone (Favor Center)")
        self.multizone_cb.setChecked(self.settings.multi_zone_sampling)
        self.warm_cb = QCheckBox("Night / Warm Tint")
        self.warm_cb.setChecked(self.settings.night_warm_filter)

        t1 = QHBoxLayout()
        for cb in (self.mirror_cb, self.letterbox_cb, self.multizone_cb, self.warm_cb):
            cb.toggled.connect(self._on_option_changed)
            t1.addWidget(cb)
        grid.addLayout(t1, 8, 0, 1, 6)

        self.music_bg_cb = QCheckBox("Center-Diffused Bg (Music)")
        self.music_bg_cb.setChecked(self.settings.music_theater_bg)
        self.vu_stereo_cb = QCheckBox("Stereo L/R (VU)")
        self.vu_stereo_cb.setChecked(self.settings.vu_mirror_stereo)
        self.vu_dark_cb = QCheckBox("Dark Backing (VU)")
        self.vu_dark_cb.setChecked(self.settings.vu_dark_backing)
        self.auto_min_cb = QCheckBox("Auto-minimize")
        self.auto_min_cb.setChecked(self.settings.auto_minimize)
        self.hide_cursor_cb = QCheckBox("Hide cursor")
        self.hide_cursor_cb.setChecked(self.settings.hide_cursor_on_diffused)
        self.tray_cb = QCheckBox("Minimize to tray")
        self.tray_cb.setChecked(self.settings.minimize_to_tray)
        self.autostart_cb = QCheckBox("Start w/ Windows")
        self.autostart_cb.setChecked(self.settings.auto_start_windows)
        self.autostart_cb.toggled.connect(self._on_autostart_toggled)

        t2 = QHBoxLayout()
        for cb in (
            self.music_bg_cb, self.vu_stereo_cb, self.vu_dark_cb,
            self.auto_min_cb, self.hide_cursor_cb, self.tray_cb, self.autostart_cb,
        ):
            if cb is not self.autostart_cb:
                cb.toggled.connect(self._on_option_changed)
            t2.addWidget(cb)
        grid.addLayout(t2, 9, 0, 1, 6)

        root.addWidget(opt_group)

        # Start / Stop & Status Bar
        controls = QHBoxLayout()
        self.status_label = QLabel("Status: Idle")
        self.status_label.setObjectName("StatusLabel")

        self.start_btn = QPushButton("Start")
        self.start_btn.setObjectName("StartButton")
        self.start_btn.setMinimumHeight(40)
        self.start_btn.setMinimumWidth(160)
        self.start_btn.clicked.connect(self.start_active_mode)

        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setMinimumHeight(40)
        self.stop_btn.setMinimumWidth(110)
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop_and_restore)

        controls.addWidget(self.status_label, stretch=1)
        controls.addWidget(self.start_btn)
        controls.addWidget(self.stop_btn)
        root.addLayout(controls)

    def _set_combo_text(self, combo: QComboBox, text: str) -> None:
        idx = combo.findText(text)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    def _make_slider(self, mn: int, mx: int, val: int, suffix: str) -> Tuple[QSlider, QLabel]:
        sld = QSlider(Qt.Horizontal)
        sld.setRange(mn, mx)
        sld.setValue(val)
        lbl = QLabel(f"{val}{suffix}")
        lbl.setMinimumWidth(50)
        lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        sld.valueChanged.connect(lambda v, l=lbl, s=suffix: l.setText(f"{v}{s}"))
        return sld, lbl

    def _build_tray(self) -> None:
        self.tray_icon = QSystemTrayIcon(self.app_icon, self)
        self.tray_icon.setToolTip(APP_NAME)
        menu = QMenu()
        self.tray_start_act = QAction("Start", self)
        self.tray_stop_act = QAction("Stop", self)
        self.tray_stop_act.setEnabled(False)
        show_act = QAction("Show Window", self)
        quit_act = QAction("Exit", self)

        self.tray_start_act.triggered.connect(self.start_active_mode)
        # Silent Stop from tray: does NOT open/restore the main window
        self.tray_stop_act.triggered.connect(self._stop_theater_mode)
        show_act.triggered.connect(self._restore_window)
        quit_act.triggered.connect(self._quit_app)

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
        accent = QColor(*self.accent_rgb)
        ad, add, al, ah = (
            accent.darker(145).name(),
            accent.darker(210).name(),
            accent.lighter(125).name(),
            accent.name(),
        )
        self.setStyleSheet(
            f"""
            QWidget#MainSurface {{
                background-color: {add};
                color: #F4F6FA;
                font-family: "Segoe UI", sans-serif;
                font-size: 9.5pt;
            }}
            QLabel#AppTitle {{ font-size: 14pt; font-weight: 700; color: #FFFFFF; }}
            QLabel#AppSubtitle {{ font-size: 8.2pt; color: #D2DCEB; }}
            QGroupBox {{
                background-color: rgba(12, 16, 24, 150);
                border: 1px solid {ah};
                border-radius: 8px;
                margin-top: 8px;
                padding: 10px 8px 8px 8px;
                font-weight: 600;
                color: #FFFFFF;
            }}
            QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 5px; color: {al}; }}
            QFrame#MonitorRow {{
                background-color: rgba(255, 255, 255, 18);
                border: 1px solid rgba(255, 255, 255, 32);
                border-radius: 6px;
            }}
            QLabel#MonitorTitle {{ font-weight: 600; color: #FFFFFF; }}
            QLabel#MonitorSub {{ font-size: 8pt; color: #CBD5E1; }}
            QCheckBox {{ spacing: 5px; color: #F4F6FA; }}
            QCheckBox::indicator {{
                width: 15px; height: 15px; border-radius: 4px;
                border: 1px solid {al}; background-color: rgba(0, 0, 0, 90);
            }}
            QCheckBox::indicator:checked {{ background-color: {ah}; border: 1px solid #FFFFFF; }}
            QPushButton {{
                background-color: {ad}; color: {self.text_hex};
                border: 1px solid {al}; border-radius: 6px; padding: 5px 12px; font-weight: 600;
            }}
            QPushButton:hover {{ background-color: {ah}; }}
            QPushButton:disabled {{
                background-color: rgba(255, 255, 255, 25); color: rgba(255, 255, 255, 90);
                border-color: rgba(255, 255, 255, 30);
            }}
            QPushButton#StartButton {{ background-color: {ah}; color: {self.text_hex}; font-size: 10.5pt; }}
            QPushButton#StartButton:hover {{ background-color: {al}; }}
            QComboBox {{
                background-color: rgba(0, 0, 0, 110); color: #FFFFFF;
                border: 1px solid {ah}; border-radius: 5px; padding: 3px 6px;
            }}
            QSlider::groove:horizontal {{ height: 6px; background: rgba(255, 255, 255, 45); border-radius: 3px; }}
            QSlider::handle:horizontal {{ background: {al}; width: 14px; margin: -4px 0; border-radius: 7px; }}
            QSlider::sub-page:horizontal {{ background: {ah}; border-radius: 3px; }}
            """
        )

    def _update_mode_ui(self) -> None:
        mode = self.mode_combo.currentText()
        is_theater = mode == "Theater Mode (Screen)"
        is_music = mode == "Music Mode (Audio)"
        is_vu = mode == "VU Meter Mode (Audio)"

        self.style_combo.setVisible(is_theater)
        self.music_pattern_combo.setVisible(is_music)
        self.solid_color_btn.setVisible(
            is_music and self.music_pattern_combo.currentText() == "Solid Color Pulse"
        )
        self.vu_style_combo.setVisible(is_vu)
        is_spiral = (
            (is_music and self.music_pattern_combo.currentText() in SPIRAL_STYLES)
            or (is_vu and self.vu_style_combo.currentText() in SPIRAL_STYLES)
        )
        self.spiral_palette_label.setVisible(is_spiral)
        self.spiral_palette_combo.setVisible(is_spiral)
        self.spiral_speed_label.setVisible(is_spiral)
        self.spiral_speed_slider.setVisible(is_spiral)
        self.spiral_speed_val.setVisible(is_spiral)
        self.vu_opts_row_widget.setVisible(is_vu and not is_spiral)

        if not self.is_running:
            self.start_btn.setText(
                "Start Music Mode" if is_music else ("Start VU Mode" if is_vu else "Start Theater Mode")
            )

    # ------------------------------------------------------------------
    # Presets
    # ------------------------------------------------------------------

    def _reload_preset_combo(self) -> None:
        self.preset_combo.clear()
        self.preset_combo.addItems(list(self.settings.all_presets().keys()))

    @Slot()
    def _load_selected_preset(self) -> None:
        name = self.preset_combo.currentText()
        data = self.settings.all_presets().get(name)
        if not data:
            return
        for k, v in data.items():
            if hasattr(self.settings, k):
                setattr(self.settings, k, v)
        self._sync_ui_from_settings()
        self._on_option_changed()

    @Slot()
    def _save_custom_preset(self) -> None:
        name, ok = QInputDialog.getText(self, APP_NAME, "Preset name:")
        if not ok or not name.strip():
            return
        clean = name.strip()
        self.settings.custom_presets[clean] = self.settings.export_preset_dict()
        self._reload_preset_combo()
        self._set_combo_text(self.preset_combo, clean)
        self._schedule_save()

    @Slot()
    def _delete_custom_preset(self) -> None:
        name = self.preset_combo.currentText()
        if name in DEFAULT_PRESETS:
            QMessageBox.information(self, APP_NAME, "Built-in presets cannot be deleted.")
            return
        if name in self.settings.custom_presets:
            del self.settings.custom_presets[name]
            self._reload_preset_combo()
            self._schedule_save()

    def _sync_ui_from_settings(self) -> None:
        self.blockSignals(True)
        self._set_combo_text(self.mode_combo, self.settings.mode)
        self._set_combo_text(self.style_combo, self.settings.diffusion_style)
        self._set_combo_text(self.music_pattern_combo, self.settings.music_pattern)
        self._set_combo_text(self.vu_style_combo, self.settings.vu_style)
        self._set_combo_text(self.vu_orient_combo, self.settings.vu_orientation)
        self._set_combo_text(self.vu_grad_combo, self.settings.vu_gradient)

        for sld, val in [
            (self.center_slider, self.settings.center_sample_percent),
            (self.fps_slider, self.settings.sample_fps),
            (self.smooth_slider, self.settings.smoothing),
            (self.opacity_slider, self.settings.overlay_opacity),
            (self.bright_slider, self.settings.brightness),
            (self.sat_slider, self.settings.saturation),
            (self.music_sens_slider, self.settings.music_sensitivity),
            (self.vu_bars_slider, self.settings.vu_bar_count),
            (self.vu_gap_slider, self.settings.vu_bar_gap),
            (self.vu_hold_slider, self.settings.vu_peak_hold_ms),
            (self.vu_decay_slider, self.settings.vu_decay),
            (self.vu_gate_slider, self.settings.vu_noise_gate),
            (self.spiral_speed_slider, self.settings.spiral_speed),
        ]:
            sld.blockSignals(True)
            sld.setValue(val)
            sld.blockSignals(False)

        self.mirror_cb.setChecked(self.settings.mirror_outward)
        self.letterbox_cb.setChecked(self.settings.letterbox_crop)
        self.multizone_cb.setChecked(self.settings.multi_zone_sampling)
        self.warm_cb.setChecked(self.settings.night_warm_filter)
        self.music_bg_cb.setChecked(self.settings.music_theater_bg)
        self.vu_stereo_cb.setChecked(self.settings.vu_mirror_stereo)
        self.vu_dark_cb.setChecked(self.settings.vu_dark_backing)
        self.blockSignals(False)
        self._update_mode_ui()

    # ------------------------------------------------------------------
    # Monitors & Options Sync (Debounced Disk Save!)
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

        known = {m.device_name for m in self.monitors}
        if self.settings.theater_monitor not in known and self.monitors:
            primary = next((m for m in self.monitors if m.is_primary), self.monitors[0])
            self.settings.theater_monitor = primary.device_name
            if not self.settings.diffused_monitors:
                self.settings.diffused_monitors = [
                    m.device_name for m in self.monitors if m.device_name != primary.device_name
                ]

        for m in self.monitors:
            row = MonitorRowWidget(m, self.settings)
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
            row.override_changed.connect(self._on_monitor_override_changed)
            self.monitor_rows[m.device_name] = row
            self.mon_list_layout.addWidget(row)
        self.mon_list_layout.addStretch()

    @Slot(str)
    def _on_monitor_override_changed(self, device_name: str) -> None:
        row = self.monitor_rows.get(device_name)
        if not row:
            return
        self.settings.monitor_orientations[device_name] = row.orient_combo.currentText()
        self.settings.monitor_brightness[device_name] = row.bri_slider.value()
        self.settings.monitor_opacity[device_name] = row.op_slider.value()
        self._schedule_save()
        for ov, _ in self.overlay_pairs:
            if ov.monitor.device_name == device_name:
                ov.update_live_settings(self.settings)

    @Slot()
    def restore_slider_defaults(self) -> None:
        pairs = [
            (self.center_slider, self.center_val, "center_sample_percent", "%"),
            (self.fps_slider, self.fps_val, "sample_fps", " FPS"),
            (self.smooth_slider, self.smooth_val, "smoothing", "%"),
            (self.opacity_slider, self.opacity_val, "overlay_opacity", "%"),
            (self.bright_slider, self.bright_val, "brightness", "%"),
            (self.sat_slider, self.sat_val, "saturation", "%"),
            (self.music_sens_slider, self.music_sens_val, "music_sensitivity", "%"),
            (self.vu_bars_slider, self.vu_bars_val, "vu_bar_count", ""),
            (self.vu_gap_slider, self.vu_gap_val, "vu_bar_gap", " px"),
            (self.vu_hold_slider, self.vu_hold_val, "vu_peak_hold_ms", " ms"),
            (self.vu_decay_slider, self.vu_decay_val, "vu_decay", "%"),
            (self.vu_gate_slider, self.vu_gate_val, "vu_noise_gate", "%"),
            (self.spiral_speed_slider, self.spiral_speed_val, "spiral_speed", "%"),
        ]
        for sld, lbl, key, sfx in pairs:
            v = DEFAULT_SLIDER_VALUES[key]
            sld.blockSignals(True)
            sld.setValue(v)
            sld.blockSignals(False)
            lbl.setText(f"{v}{sfx}")
        self._on_option_changed()

    @Slot()
    def _pick_music_solid_color(self) -> None:
        col = QColorDialog.getColor(QColor(self.settings.music_solid_color), self, "Select Music Pulse Color")
        if col.isValid():
            self.settings.music_solid_color = col.name()
            self._on_option_changed()

    @Slot(str)
    def _on_mode_changed(self, _text: str) -> None:
        self._on_option_changed()
        self._update_mode_ui()
        if self.is_running and not self._mode_switch_pending:
            self._mode_switch_pending = True
            QTimer.singleShot(0, self._restart_active_mode)

    @Slot()
    def _restart_active_mode(self) -> None:
        self._mode_switch_pending = False
        if self._quitting or not self.is_running:
            return
        self._stop_theater_mode()
        self.start_active_mode()

    @Slot(bool)
    def _on_autostart_toggled(self, checked: bool) -> None:
        self.settings.auto_start_windows = checked
        set_windows_autostart(checked)
        self._schedule_save()

    @Slot(str, bool)
    def _on_theater_toggled(self, dev: str, checked: bool) -> None:
        if checked:
            self.settings.theater_monitor = dev
            for d, row in self.monitor_rows.items():
                if d != dev:
                    row.theater_cb.blockSignals(True)
                    row.theater_cb.setChecked(False)
                    row.theater_cb.blockSignals(False)
                else:
                    row.diffused_cb.blockSignals(True)
                    row.diffused_cb.setChecked(False)
                    row.diffused_cb.blockSignals(False)
        elif self.settings.theater_monitor == dev:
            self.settings.theater_monitor = None
        self.settings.diffused_monitors = [d for d, r in self.monitor_rows.items() if r.diffused_cb.isChecked()]
        self._schedule_save()

    @Slot(str, bool)
    def _on_diffused_toggled(self, dev: str, checked: bool) -> None:
        if checked and self.settings.theater_monitor == dev:
            r = self.monitor_rows[dev]
            r.theater_cb.blockSignals(True)
            r.theater_cb.setChecked(False)
            r.theater_cb.blockSignals(False)
            self.settings.theater_monitor = None
        self.settings.diffused_monitors = [d for d, r in self.monitor_rows.items() if r.diffused_cb.isChecked()]
        self._schedule_save()

    def _on_option_changed(self) -> None:
        self.settings.mode = self.mode_combo.currentText()
        self.settings.center_sample_percent = self.center_slider.value()
        self.settings.sample_fps = self.fps_slider.value()
        self.settings.smoothing = self.smooth_slider.value()
        self.settings.overlay_opacity = self.opacity_slider.value()
        self.settings.brightness = self.bright_slider.value()
        self.settings.saturation = self.sat_slider.value()
        self.settings.music_sensitivity = self.music_sens_slider.value()
        self.settings.vu_bar_count = self.vu_bars_slider.value()
        self.settings.vu_bar_gap = self.vu_gap_slider.value()
        self.settings.vu_peak_hold_ms = self.vu_hold_slider.value()
        self.settings.vu_decay = self.vu_decay_slider.value()
        self.settings.vu_noise_gate = self.vu_gate_slider.value()
        self.settings.diffusion_style = self.style_combo.currentText()
        self.settings.music_pattern = self.music_pattern_combo.currentText()
        self.settings.vu_style = self.vu_style_combo.currentText()
        self.settings.vu_orientation = self.vu_orient_combo.currentText()
        self.settings.vu_gradient = self.vu_grad_combo.currentText()
        self.settings.spiral_palette = self.spiral_palette_combo.currentText()
        self.settings.spiral_speed = self.spiral_speed_slider.value()
        self.settings.mirror_outward = self.mirror_cb.isChecked()
        self.settings.letterbox_crop = self.letterbox_cb.isChecked()
        self.settings.multi_zone_sampling = self.multizone_cb.isChecked()
        self.settings.night_warm_filter = self.warm_cb.isChecked()
        self.settings.music_theater_bg = self.music_bg_cb.isChecked()
        self.settings.vu_mirror_stereo = self.vu_stereo_cb.isChecked()
        self.settings.vu_dark_backing = self.vu_dark_cb.isChecked()
        self.settings.auto_minimize = self.auto_min_cb.isChecked()
        self.settings.hide_cursor_on_diffused = self.hide_cursor_cb.isChecked()
        self.settings.minimize_to_tray = self.tray_cb.isChecked()

        self._update_mode_ui()
        self._schedule_save()

        if self._render_timer.isActive():
            self._render_timer.setInterval(max(16, int(1000 / max(5, self.settings.sample_fps))))
        if self.sampler is not None:
            self.sampler.update_live_settings(self.settings)
        if self.music_worker is not None:
            self.music_worker.update_live_settings(self.settings)
        for ov, _ in self.overlay_pairs:
            ov.update_live_settings(self.settings)

    def _schedule_save(self) -> None:
        self._save_timer.start()

    @Slot()
    def _flush_settings(self) -> None:
        try:
            self.settings.save()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Hotkeys
    # ------------------------------------------------------------------

    def _on_global_hotkey(self, hk_id: int) -> None:
        if hk_id == GlobalHotkeyManager.HOTKEY_TOGGLE:
            if self.is_running:
                self._stop_theater_mode()
            else:
                self.start_active_mode()
        elif hk_id == GlobalHotkeyManager.HOTKEY_CYCLE_MODE:
            nxt = (self.mode_combo.currentIndex() + 1) % self.mode_combo.count()
            self.mode_combo.setCurrentIndex(nxt)
        elif hk_id == GlobalHotkeyManager.HOTKEY_CYCLE_PATTERN:
            mode = self.mode_combo.currentText()
            combo = (
                self.music_pattern_combo
                if mode == "Music Mode (Audio)"
                else (self.vu_style_combo if mode == "VU Meter Mode (Audio)" else self.style_combo)
            )
            combo.setCurrentIndex((combo.currentIndex() + 1) % combo.count())

    # ------------------------------------------------------------------
    # Start / Stop & Shared Render Clock
    # ------------------------------------------------------------------

    @Slot()
    def start_active_mode(self) -> None:
        if self.is_running:
            return
        mode = self.settings.mode
        is_theater = mode == "Theater Mode (Screen)"
        is_audio = not is_theater
        needs_bg_sampler = is_theater or (
            mode == "Music Mode (Audio)" and self.settings.music_theater_bg
        ) or mode == "VU Meter Mode (Audio)"

        theater = next((m for m in self.monitors if m.device_name == self.settings.theater_monitor), None)
        diffused = [
            m for m in self.monitors
            if m.device_name in self.settings.diffused_monitors
            and (is_audio or m.device_name != self.settings.theater_monitor)
        ]

        if is_theater and theater is None:
            QMessageBox.warning(self, APP_NAME, "Please select a Theater monitor before starting.")
            return
        if not diffused:
            QMessageBox.warning(self, APP_NAME, "Please select at least one Diffused monitor before starting.")
            return

        self._flush_settings()
        self.overlay_pairs.clear()
        for m in diffused:
            ov = DiffusedOverlayWindow(m, self.settings)
            tgl = CornerToggleWidget(m, self.accent_rgb)
            tgl.effect_toggled.connect(
                lambda enabled, overlay=ov, t=tgl: self._on_corner_toggle(overlay, t, enabled)
            )
            ov.show_on_monitor()
            tgl.show_in_corner()
            self.overlay_pairs.append((ov, tgl))

        if needs_bg_sampler and theater is not None:
            self.sampler = ColorSamplerWorker(theater, self.settings)
            self.sampler.set_light_mode(is_audio)
            self.sampler.colors_sampled.connect(self._on_colors_sampled)
            self.sampler.error_occurred.connect(self._on_worker_error)
            self.sampler.start()

        if is_audio:
            self.music_worker = MusicAudioWorker(self.settings)
            self.music_worker.audio_sampled.connect(self._on_audio_sampled)
            self.music_worker.error_occurred.connect(self._on_worker_error)
            self.music_worker.start()

        self._last_tick = time.perf_counter()
        self._render_timer.setInterval(max(16, int(1000 / max(5, self.settings.sample_fps))))
        self._render_timer.start()

        self.is_running = True
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.tray_start_act.setEnabled(False)
        self.tray_stop_act.setEnabled(True)
        self.status_label.setText(f"Status: Active — {mode} | Diffused: {len(diffused)}")

        if self.settings.auto_minimize:
            self.showMinimized()

    def _on_retired_thread_finished(self, thread_obj: QThread) -> None:
        if thread_obj in self._retired_threads:
            self._retired_threads.remove(thread_obj)

    def _on_corner_toggle(self, overlay: DiffusedOverlayWindow, toggle: CornerToggleWidget, enabled: bool) -> None:
        overlay.set_effect_enabled(enabled)
        if enabled:
            toggle.show_in_corner()

    @Slot()
    def stop_and_restore(self) -> None:
        self._stop_theater_mode()
        self._restore_window()

    @Slot()
    def _stop_theater_mode(self) -> None:
        self._render_timer.stop()

        if self.sampler is not None:
            w = self.sampler
            self.sampler = None
            try:
                w.colors_sampled.disconnect(self._on_colors_sampled)
                w.error_occurred.disconnect(self._on_worker_error)
            except Exception:
                pass
            w.stop_sampling()
            if not w.wait(2000):
                self._retired_threads.append(w)
                w.finished.connect(lambda t=w: self._on_retired_thread_finished(t))

        if self.music_worker is not None:
            w = self.music_worker
            self.music_worker = None
            try:
                w.audio_sampled.disconnect(self._on_audio_sampled)
                w.error_occurred.disconnect(self._on_worker_error)
            except Exception:
                pass
            w.stop_sampling()
            if not w.wait(2000):
                self._retired_threads.append(w)
                w.finished.connect(lambda t=w: self._on_retired_thread_finished(t))

        for ov, tgl in self.overlay_pairs:
            tgl.close()
            tgl.deleteLater()
            ov.close()
            ov.deleteLater()
        self.overlay_pairs.clear()

        self.is_running = False
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.tray_start_act.setEnabled(True)
        self.tray_stop_act.setEnabled(False)
        self.status_label.setText("Status: Idle")

    @Slot()
    def _on_render_tick(self) -> None:
        now = time.perf_counter()
        dt = min(0.1, max(0.001, now - self._last_tick))
        self._last_tick = now
        for ov, _ in self.overlay_pairs:
            ov.step_animation(dt)

    @Slot(object)
    def _on_colors_sampled(self, payload: dict) -> None:
        for ov, _ in self.overlay_pairs:
            ov.ingest_colors(payload)

    @Slot(float, float, float, bool)
    def _on_audio_sampled(self, mono: float, left: float, right: float, is_beat: bool) -> None:
        for ov, _ in self.overlay_pairs:
            ov.ingest_audio(mono, left, right, is_beat)

    @Slot(str)
    def _on_worker_error(self, message: str) -> None:
        self._stop_theater_mode()
        QMessageBox.critical(self, APP_NAME, message)

    def _restore_window(self) -> None:
        self.showNormal()
        self.activateWindow()
        self.raise_()

    def _quit_app(self) -> None:
        self._quitting = True
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()


def main() -> int:
    enable_per_monitor_dpi_awareness()
    set_windows_app_user_model_id()

    mutex_handle, already_running = acquire_single_instance_mutex()

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_SHORT_NAME)
    app.setQuitOnLastWindowClosed(False)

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
