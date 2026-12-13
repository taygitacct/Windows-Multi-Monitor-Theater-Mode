"""Borderless fullscreen diffused overlay window and floating lower-corner toggle pill."""

from __future__ import annotations

import random
import time
from typing import Dict, Tuple

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget

from mmtm import APP_SHORT_NAME
from mmtm.config import SPIRAL_STYLES, MMTMSettings
from mmtm.patterns import Particle, RainDrop, paint_music, paint_theater, paint_vu_meter
from mmtm.spiral_gl import OPENGL_IMPORT_OK, SpiralGLWidget
from mmtm.win32_utils import MonitorInfo, set_window_topmost

RGB = Tuple[int, int, int]


class DiffusedOverlayWindow(QWidget):
    """Frameless, always-on-top overlay rendered on a shared central QTimer clock."""

    def __init__(self, monitor: MonitorInfo, settings: MMTMSettings) -> None:
        super().__init__(
            None,
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool,
        )
        self.monitor = monitor
        self.effect_enabled = True
        self._dirty = True

        # Color state
        self._center_color = QColor(18, 22, 32)
        self._edge_color = QColor(18, 22, 32)

        # Animation state
        self._music_lvl = 0.2
        self._left_lvl = 0.2
        self._right_lvl = 0.2
        self._peak_l = 0.0
        self._peak_r = 0.0
        self._peak_l_time = 0.0
        self._peak_r_time = 0.0
        self._beat_flash = 0.0
        self._hue = random.random()
        self._secondary_hue = (self._hue + 0.35) % 1.0
        self._time_phase = 0.0
        self._rain_drops = [RainDrop() for _ in range(20)]
        self._particles = [Particle() for _ in range(32)]

        # Optional GPU OpenGL shader child widget for spiral patterns (auto CPU fallback)
        self._spiral_gl = SpiralGLWidget(self) if (OPENGL_IMPORT_OK and SpiralGLWidget is not None) else None
        if self._spiral_gl is not None:
            self._spiral_gl.hide()

        # Cached settings snapshot
        self._apply_settings_cache(settings)

        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setWindowTitle(f"{APP_SHORT_NAME} Overlay - {monitor.short_device}")
        self.setGeometry(monitor.x, monitor.y, monitor.width, monitor.height)
        if self._spiral_gl is not None:
            self._spiral_gl.setGeometry(0, 0, monitor.width, monitor.height)

    def _apply_settings_cache(self, settings: MMTMSettings) -> None:
        self._mode = settings.mode
        self._style = settings.diffusion_style
        self._mirror_outward = settings.mirror_outward
        self._orientation = settings.monitor_orientations.get(self.monitor.device_name, "Normal")
        self._music_pattern = settings.music_pattern
        self._music_solid_color = QColor(settings.music_solid_color)
        self._music_theater_bg = settings.music_theater_bg
        self._spiral_palette = settings.spiral_palette
        self._spiral_speed = max(0.0, settings.spiral_speed / 100.0)
        self._vu_style = settings.vu_style
        self._vu_orientation = settings.vu_orientation
        self._vu_gradient = settings.vu_gradient
        self._vu_bar_count = settings.vu_bar_count
        self._vu_bar_gap = settings.vu_bar_gap
        self._vu_peak_hold_s = settings.vu_peak_hold_ms / 1000.0
        self._vu_mirror_stereo = settings.vu_mirror_stereo
        self._vu_dark_backing = settings.vu_dark_backing
        self._bright_scale = settings.monitor_brightness.get(self.monitor.device_name, 100) / 100.0

        opacity_pct = settings.monitor_opacity.get(self.monitor.device_name, settings.overlay_opacity)
        target_opacity = max(0.2, min(1.0, opacity_pct / 100.0))
        if abs(self.windowOpacity() - target_opacity) > 0.005:
            self.setWindowOpacity(target_opacity)

        desired_cursor = Qt.BlankCursor if settings.hide_cursor_on_diffused else Qt.ArrowCursor
        if self.cursor().shape() != desired_cursor:
            self.setCursor(desired_cursor)
        if self._spiral_gl is not None and self._spiral_gl.cursor().shape() != desired_cursor:
            self._spiral_gl.setCursor(desired_cursor)
        self._sync_gl_visibility()

    def _is_spiral_active(self) -> bool:
        return (
            (self._mode == "Music Mode (Audio)" and self._music_pattern in SPIRAL_STYLES)
            or (self._mode == "VU Meter Mode (Audio)" and self._vu_style in SPIRAL_STYLES)
        )

    def _sync_gl_visibility(self) -> None:
        if self._spiral_gl is None:
            return
        use_gl = self.effect_enabled and self._is_spiral_active() and self._spiral_gl.gl_available
        if use_gl:
            if not self._spiral_gl.isVisible():
                self._spiral_gl.setGeometry(0, 0, self.width(), self.height())
                self._spiral_gl.show()
        elif self._spiral_gl.isVisible():
            self._spiral_gl.hide()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._spiral_gl is not None:
            self._spiral_gl.setGeometry(0, 0, self.width(), self.height())

    def update_live_settings(self, settings: MMTMSettings) -> None:
        self._apply_settings_cache(settings)
        self._dirty = True

    def show_on_monitor(self) -> None:
        self.show()
        set_window_topmost(
            int(self.winId()),
            self.monitor.x,
            self.monitor.y,
            self.monitor.width,
            self.monitor.height,
        )

    def set_effect_enabled(self, enabled: bool) -> None:
        self.effect_enabled = enabled
        if enabled:
            self.show_on_monitor()
            self._dirty = True
        else:
            self.hide()

    def _scaled_qcolor(self, rgb: RGB) -> QColor:
        s = self._bright_scale
        return QColor(
            int(max(0, min(255, rgb[0] * s))),
            int(max(0, min(255, rgb[1] * s))),
            int(max(0, min(255, rgb[2] * s))),
        )

    def ingest_colors(self, payload: Dict[str, RGB]) -> None:
        self._center_color = self._scaled_qcolor(payload.get("center", (18, 22, 32)))
        orient = self._orientation
        if orient == "Left of Main":
            self._edge_color = self._scaled_qcolor(payload.get("left", payload["center"]))
        elif orient == "Right of Main":
            self._edge_color = self._scaled_qcolor(payload.get("right", payload["center"]))
        elif orient == "Top":
            self._edge_color = self._scaled_qcolor(payload.get("top", payload["center"]))
        elif orient == "Bottom":
            self._edge_color = self._scaled_qcolor(payload.get("bottom", payload["center"]))
        else:
            self._edge_color = self._center_color
        self._dirty = True

    def ingest_audio(self, mono: float, left: float, right: float, is_beat: bool) -> None:
        now = time.perf_counter()
        self._music_lvl = mono
        self._left_lvl = left
        self._right_lvl = right

        if left >= self._peak_l:
            self._peak_l = left
            self._peak_l_time = now
        elif now - self._peak_l_time > self._vu_peak_hold_s:
            self._peak_l = max(0.0, self._peak_l - 0.025)

        if right >= self._peak_r:
            self._peak_r = right
            self._peak_r_time = now
        elif now - self._peak_r_time > self._vu_peak_hold_s:
            self._peak_r = max(0.0, self._peak_r - 0.025)

        if is_beat:
            self._beat_flash = 1.0
            if self._music_pattern in ("Random Bright Pulse", "Beat Strobe Burst"):
                self._hue = (self._hue + random.uniform(0.18, 0.65)) % 1.0
                self._secondary_hue = (self._hue + random.uniform(0.2, 0.5)) % 1.0
        else:
            self._beat_flash = max(0.0, self._beat_flash - 0.12)

        self._dirty = True

    def step_animation(self, dt: float) -> None:
        if not self.effect_enabled:
            return
        lvl = self._music_lvl
        speed_mul = self._spiral_speed if self._is_spiral_active() else 1.0
        self._time_phase += dt * (1.2 + lvl * 2.2) * speed_mul

        if self._mode == "Music Mode (Audio)":
            if self._music_pattern == "Rainbow Wave":
                self._hue = (self._hue + (0.08 + lvl * 0.42) * dt) % 1.0
                self._secondary_hue = (self._hue + 0.33) % 1.0
            elif self._music_pattern == "Aurora Drift":
                self._hue = (self._hue + (0.04 + lvl * 0.22) * dt) % 1.0
                self._secondary_hue = (self._hue + 0.22) % 1.0
            elif self._music_pattern == "Color Rain":
                speed_boost = 0.6 + lvl * 2.5
                for drop in self._rain_drops:
                    drop.y_frac += drop.speed * speed_boost * (dt * 40.0)
                    if drop.y_frac - drop.length > 1.05:
                        drop.reset(random_y=False)
            elif self._music_pattern in ("Fireflies", "Floating Embers", "Nebula / Starfield"):
                boost = 0.6 + lvl * 2.1
                for p in self._particles:
                    p.x = (p.x + p.vx * boost * (dt * 40.0)) % 1.0
                    p.y += p.vy * boost * (dt * 40.0)
                    if p.y < -0.1:
                        p.reset(random_pos=False)
            self._dirty = True
        elif self._mode == "VU Meter Mode (Audio)" and self._vu_style in (
            "Hypnotic Pinwheel Spiral",
            "Double Helix Spiral",
            "Logarithmic Ribbon Spiral",
            "Concentric Twist Tunnel",
            "Square Vortex Spiral",
        ):
            self._dirty = True
        elif self._mode == "VU Meter Mode (Audio)" and self._vu_style == "VU Color Rain":
            speed_boost = 0.7 + lvl * 2.6
            for drop in self._rain_drops:
                drop.y_frac += drop.speed * speed_boost * (dt * 40.0)
                if drop.y_frac - drop.length > 1.05:
                    drop.reset(random_y=False)
                    drop.rating = min(1.0, max(0.08, lvl + random.uniform(-0.2, 0.25)))
            self._dirty = True

        if self._dirty:
            self._dirty = False
            if self._spiral_gl is not None and self._is_spiral_active() and self._spiral_gl.gl_available:
                style_name = self._music_pattern if self._mode == "Music Mode (Audio)" else self._vu_style
                use_bg = self._music_theater_bg if self._mode == "Music Mode (Audio)" else (not self._vu_dark_backing)
                self._spiral_gl.set_state(
                    style_name, self._spiral_palette, self._music_lvl,
                    self._time_phase, self._center_color, use_bg,
                )
                if not self._spiral_gl.isVisible():
                    self._spiral_gl.show()
                self._spiral_gl.update()
            else:
                if self._spiral_gl is not None and self._spiral_gl.isVisible():
                    self._spiral_gl.hide()
                self.update()

    def paintEvent(self, event) -> None:
        if self.width() <= 0 or self.height() <= 0:
            return
        painter = QPainter(self)
        if not painter.isActive():
            return
        rect = QRectF(self.rect())
        if self._mode == "Music Mode (Audio)":
            paint_music(
                painter, rect, self._music_pattern, self._music_lvl, self._beat_flash,
                self._hue, self._secondary_hue, self._time_phase, self._music_solid_color,
                self._center_color, self._music_theater_bg, self._rain_drops,
                self._particles, self._orientation, self._spiral_palette,
            )
        elif self._mode == "VU Meter Mode (Audio)":
            paint_vu_meter(
                painter, rect, self._vu_style, self._vu_orientation, self._vu_gradient,
                self._vu_bar_count, self._vu_bar_gap, self._vu_mirror_stereo,
                self._vu_dark_backing, self._left_lvl, self._right_lvl,
                self._peak_l, self._peak_r, self._center_color,
                self._rain_drops, self._orientation, self._spiral_palette, self._time_phase,
            )
        else:
            paint_theater(
                painter, rect, self._style, self._center_color, self._edge_color,
                self._orientation, self._mirror_outward,
            )


class CornerToggleWidget(QWidget):
    """Floating lower-right corner toggle pill to enable/disable a Diffused monitor on the fly."""

    effect_toggled = Signal(bool)

    def __init__(self, monitor: MonitorInfo, accent_rgb: RGB) -> None:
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

        self._w, self._h, self._margin = 118, 30, 16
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
        set_window_topmost(int(self.winId()), x, y, self._w, self._h)
