"""Pattern and visualization renderers for Theater, Music (15 patterns), and VU Meter modes."""

from __future__ import annotations

import colorsys
import math
import random
from typing import List, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
)


def hsv_qcolor(hue: float, sat: float, val: float, alpha: int = 255) -> QColor:
    r, g, b = colorsys.hsv_to_rgb(
        hue % 1.0,
        max(0.0, min(1.0, sat)),
        max(0.0, min(1.0, val)),
    )
    return QColor(int(r * 255), int(g * 255), int(b * 255), max(0, min(255, alpha)))


def vu_rating_color(fraction: float, gradient_name: str, theater_color: QColor, level: float = 1.0) -> QColor:
    """Return a color for a normalized bar position (0.0 .. 1.0) based on VU gradient preset."""
    f = max(0.0, min(1.0, fraction))
    if gradient_name == "Neon Synthwave":
        if f < 0.5:
            return hsv_qcolor(0.52 + f * 0.56, 0.95, 0.95)
        return hsv_qcolor(0.80 + (f - 0.5) * 0.24, 0.95, 1.0)
    if gradient_name == "Ice Blue→White":
        return hsv_qcolor(0.56 - f * 0.05, max(0.05, 0.92 - f * 0.85), 0.72 + f * 0.28)
    if gradient_name == "Monochrome Accent":
        return hsv_qcolor(0.58, 0.78, 0.35 + f * 0.65)
    if gradient_name == "Match Theater Color":
        h, s, v, _ = theater_color.getHsvF()
        return hsv_qcolor(max(0.0, h), max(0.35, s), max(0.28, min(1.0, 0.4 + 0.6 * f)))
    # Classic (Green -> Yellow -> Red)
    if f < 0.62:
        return hsv_qcolor(0.34 - (f / 0.62) * 0.18, 0.95, 0.88)
    if f < 0.84:
        return hsv_qcolor(0.16 - ((f - 0.62) / 0.22) * 0.11, 0.98, 0.98)
    return hsv_qcolor(0.02, 0.98, 1.0)


# ---------------------------------------------------------------------------
# Lightweight Particle / Rain States
# ---------------------------------------------------------------------------

class RainDrop:
    __slots__ = ("x_frac", "y_frac", "speed", "length", "hue", "rating")

    def __init__(self) -> None:
        self.reset(random_y=True)

    def reset(self, random_y: bool = False) -> None:
        self.x_frac = random.uniform(0.03, 0.97)
        self.y_frac = random.uniform(-0.3, 1.0) if random_y else random.uniform(-0.35, -0.05)
        self.speed = random.uniform(0.012, 0.030)
        self.length = random.uniform(0.16, 0.38)
        self.hue = random.random()
        self.rating = random.uniform(0.1, 1.0)


class Particle:
    __slots__ = ("x", "y", "vx", "vy", "size", "phase", "hue")

    def __init__(self) -> None:
        self.reset(random_pos=True)

    def reset(self, random_pos: bool = False) -> None:
        self.x = random.uniform(0.02, 0.98)
        self.y = random.uniform(0.02, 0.98) if random_pos else random.uniform(0.95, 1.12)
        self.vx = random.uniform(-0.0025, 0.0025)
        self.vy = random.uniform(-0.008, -0.002)
        self.size = random.uniform(0.008, 0.028)
        self.phase = random.uniform(0.0, math.tau)
        self.hue = random.random()


# ---------------------------------------------------------------------------
# Theater Mode Renderer (Supports Outward Mirroring >[diff]-[Main]-[diff]<)
# ---------------------------------------------------------------------------

def paint_theater(
    painter: QPainter,
    rect: QRectF,
    style: str,
    primary_color: QColor,
    edge_color: QColor,
    orientation: str,
    mirror_outward: bool,
) -> None:
    w, h = rect.width(), rect.height()
    if style == "Solid Diffused":
        painter.fillRect(rect, primary_color)
        return

    if not mirror_outward or orientation == "Normal":
        if style == "Ambient Edge Wash":
            grad = QLinearGradient(0, 0, w, h)
            grad.setColorAt(0.0, edge_color.lighter(126))
            grad.setColorAt(0.5, primary_color)
            grad.setColorAt(1.0, primary_color.darker(160))
            painter.fillRect(rect, grad)
            return
        bg = primary_color.darker(185)
        painter.fillRect(rect, bg)
        rad = QRadialGradient(QPointF(w * 0.5, h * 0.5), max(w, h) * 0.72)
        rad.setColorAt(0.0, edge_color.lighter(118))
        rad.setColorAt(0.55, primary_color)
        rad.setColorAt(1.0, bg)
        painter.fillRect(rect, rad)
        return

    # Outward-cast mirroring relative to Main monitor
    if orientation == "Left of Main":
        start, end = QPointF(w, h * 0.5), QPointF(0, h * 0.5)
    elif orientation == "Right of Main":
        start, end = QPointF(0, h * 0.5), QPointF(w, h * 0.5)
    elif orientation == "Top":
        start, end = QPointF(w * 0.5, h), QPointF(w * 0.5, 0)
    else:  # Bottom
        start, end = QPointF(w * 0.5, 0), QPointF(w * 0.5, h)

    if style == "Ambient Edge Wash":
        grad = QLinearGradient(start, end)
        grad.setColorAt(0.0, edge_color.lighter(132))
        grad.setColorAt(0.42, primary_color)
        grad.setColorAt(1.0, primary_color.darker(180))
        painter.fillRect(rect, grad)
    else:
        bg = primary_color.darker(200)
        painter.fillRect(rect, bg)
        rad = QRadialGradient(start, max(w, h) * 1.15)
        rad.setColorAt(0.0, edge_color.lighter(128))
        rad.setColorAt(0.45, primary_color)
        rad.setColorAt(1.0, bg)
        painter.fillRect(rect, rad)




# ---------------------------------------------------------------------------
# Animated Spiral Renderers (Shared by Music Mode & VU Meter Mode)
# ---------------------------------------------------------------------------

def _lerp_color(c1: QColor, c2: QColor, t: float, alpha: int = 255) -> QColor:
    f = max(0.0, min(1.0, t))
    return QColor(
        int(c1.red() + (c2.red() - c1.red()) * f),
        int(c1.green() + (c2.green() - c1.green()) * f),
        int(c1.blue() + (c2.blue() - c1.blue()) * f),
        max(0, min(255, alpha)),
    )


_PALETTE_STOPS_CACHE: dict = {}
_SPIRAL_PIXMAP_CACHE: dict = {}


def _palette_stops(palette_name: str, theater_color: QColor) -> List[QColor]:
    safe_tc = theater_color if theater_color.isValid() else QColor(40, 140, 255)
    key = palette_name if palette_name != "Match Theater Color" else (
        palette_name, safe_tc.red() // 12, safe_tc.green() // 12, safe_tc.blue() // 12
    )
    cached = _PALETTE_STOPS_CACHE.get(key)
    if cached is not None:
        return cached
    stops = _compute_palette_stops(palette_name, safe_tc)
    if len(_PALETTE_STOPS_CACHE) > 48:
        _PALETTE_STOPS_CACHE.clear()
    _PALETTE_STOPS_CACHE[key] = stops
    return stops


def _compute_palette_stops(palette_name: str, theater_color: QColor) -> List[QColor]:
    safe_tc = theater_color if theater_color.isValid() else QColor(40, 140, 255)
    if palette_name == "Rainbow":
        return [hsv_qcolor(i / 6.0, 0.94, 0.98) for i in range(6)]
    if palette_name == "Neon Synthwave":
        return [
            QColor(0, 245, 255),
            QColor(110, 60, 255),
            QColor(255, 0, 180),
            QColor(255, 110, 0),
        ]
    if palette_name == "Pastels":
        return [
            QColor(255, 186, 210),
            QColor(255, 224, 178),
            QColor(186, 242, 216),
            QColor(184, 216, 255),
            QColor(216, 192, 255),
        ]
    if palette_name == "Watercolor":
        return [
            QColor(84, 178, 192, 215),
            QColor(232, 152, 168, 210),
            QColor(242, 206, 134, 210),
            QColor(138, 156, 224, 215),
            QColor(126, 202, 172, 210),
        ]
    if palette_name == "Fire & Ember":
        return [
            QColor(255, 238, 110),
            QColor(255, 140, 24),
            QColor(220, 38, 28),
            QColor(95, 14, 18),
        ]
    if palette_name == "Ocean Abyss":
        return [
            QColor(130, 255, 245),
            QColor(26, 170, 230),
            QColor(18, 72, 165),
            QColor(8, 22, 62),
        ]
    if palette_name == "Aurora Borealis":
        return [
            QColor(46, 255, 175),
            QColor(24, 210, 235),
            QColor(150, 90, 255),
            QColor(16, 48, 74),
        ]
    if palette_name == "Sunset Vapor":
        return [
            QColor(255, 208, 118),
            QColor(255, 112, 128),
            QColor(210, 62, 178),
            QColor(68, 32, 112),
        ]
    if palette_name == "Match Theater Color":
        return [
            safe_tc.lighter(155),
            safe_tc.lighter(115),
            safe_tc,
            safe_tc.darker(200),
        ]
    # Classic B&W
    return [QColor(248, 248, 250), QColor(12, 12, 14)]


def spiral_palette_color(
    t: float,
    palette_name: str,
    theater_color: QColor,
    hue_shift: float = 0.0,
    brightness: float = 1.0,
    alpha: int = 255,
) -> QColor:
    stops = _palette_stops(palette_name, theater_color)
    if palette_name == "Classic B&W":
        col = stops[0] if (int(round(t)) % 2 == 0) else stops[1]
        if col.red() > 128:
            v = int(max(180, min(255, 225 + 30 * brightness)))
            return QColor(v, v, v, alpha)
        return QColor(10, 10, 12, alpha)

    pos = (t + hue_shift) % 1.0
    scaled = pos * len(stops)
    idx0 = int(math.floor(scaled)) % len(stops)
    idx1 = (idx0 + 1) % len(stops)
    frac = scaled - math.floor(scaled)
    col = _lerp_color(stops[idx0], stops[idx1], frac, alpha)
    b = max(0.32, min(1.15, brightness))
    return QColor(
        int(max(0, min(255, col.red() * b))),
        int(max(0, min(255, col.green() * b))),
        int(max(0, min(255, col.blue() * b))),
        max(0, min(255, int(col.alpha() * (alpha / 255.0)))),
    )


def _spiral_bg_color(palette_name: str, theater_color: QColor, use_theater_bg: bool) -> QColor:
    if palette_name == "Classic B&W":
        return QColor(12, 12, 14)
    if palette_name == "Pastels":
        return QColor(42, 34, 52)
    if palette_name == "Watercolor":
        return QColor(244, 240, 234) if not use_theater_bg else theater_color.darker(150)
    if use_theater_bg and theater_color.isValid():
        return theater_color.darker(200)
    return QColor(8, 10, 18)


def _build_spiral_arm_polygon(
    cx: float,
    cy: float,
    r_inner: float,
    r_outer: float,
    base_angle: float,
    half_width_angle: float,
    twist_factor: float,
    steps: int = 24,
) -> QPolygonF:
    edge_a: List[QPointF] = []
    edge_b: List[QPointF] = []
    for i in range(steps + 1):
        u = i / steps
        # Exponential radial spacing keeps arms crisp near the center
        r = r_inner + (r_outer - r_inner) * (u ** 1.75)
        twist = twist_factor * math.log(1.0 + r * 0.045)
        ang_a = base_angle + twist - half_width_angle
        ang_b = base_angle + twist + half_width_angle
        edge_a.append(QPointF(cx + math.cos(ang_a) * r, cy + math.sin(ang_a) * r))
        edge_b.append(QPointF(cx + math.cos(ang_b) * r, cy + math.sin(ang_b) * r))
    return QPolygonF(edge_a + list(reversed(edge_b)))


def _get_cached_spiral_pixmap(
    spiral_style: str,
    palette_name: str,
    theater_color: QColor,
    use_theater_bg: bool,
) -> QPixmap:
    safe_tc = theater_color if theater_color.isValid() else QColor(40, 140, 255)
    tc_key = (
        (safe_tc.red() // 16, safe_tc.green() // 16, safe_tc.blue() // 16)
        if palette_name == "Match Theater Color" or use_theater_bg
        else None
    )
    key = (spiral_style, palette_name, tc_key, bool(use_theater_bg))
    pix = _SPIRAL_PIXMAP_CACHE.get(key)
    if pix is not None:
        return pix

    # Pre-render once into a 640x640 offscreen square pixmap for fast CPU rotation
    size = 640
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    _paint_spiral_vector(p, QRectF(0, 0, size, size), spiral_style, palette_name, 0.55, 0.0, safe_tc, use_theater_bg)
    p.end()

    if len(_SPIRAL_PIXMAP_CACHE) > 20:
        _SPIRAL_PIXMAP_CACHE.clear()
    _SPIRAL_PIXMAP_CACHE[key] = pix
    return pix


def paint_spiral(
    painter: QPainter,
    rect: QRectF,
    spiral_style: str,
    palette_name: str,
    lvl: float,
    time_phase: float,
    theater_color: QColor,
    use_theater_bg: bool,
) -> None:
    """Fast CPU fallback: draws a cached QPixmap spiral rotated & scaled per frame."""
    w, h = rect.width(), rect.height()
    if w <= 1.0 or h <= 1.0:
        return
    safe_tc = theater_color if theater_color.isValid() else QColor(40, 140, 255)
    bg = _spiral_bg_color(palette_name, safe_tc, use_theater_bg)
    painter.fillRect(rect, bg)

    pix = _get_cached_spiral_pixmap(spiral_style, palette_name, safe_tc, use_theater_bg)
    diag = math.hypot(w, h) * (1.06 + 0.14 * max(0.0, min(1.0, lvl)))
    angle_deg = (time_phase * (38.0 + 48.0 * max(0.0, min(1.0, lvl)))) % 360.0

    painter.save()
    painter.translate(w * 0.5, h * 0.5)
    painter.rotate(angle_deg)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    half = diag * 0.5
    painter.drawPixmap(QRectF(-half, -half, diag, diag), pix, QRectF(0, 0, pix.width(), pix.height()))
    painter.restore()


def _paint_spiral_vector(
    painter: QPainter,
    rect: QRectF,
    spiral_style: str,
    palette_name: str,
    lvl: float,
    time_phase: float,
    theater_color: QColor,
    use_theater_bg: bool,
) -> None:
    w, h = rect.width(), rect.height()
    if w <= 1.0 or h <= 1.0:
        return
    cx, cy = w * 0.5, h * 0.5
    max_r = math.hypot(cx, cy) * 1.12
    safe_tc = theater_color if theater_color.isValid() else QColor(40, 140, 255)

    bg = _spiral_bg_color(palette_name, safe_tc, use_theater_bg)
    painter.fillRect(rect, bg)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setPen(Qt.NoPen)

    bright = 0.58 + 0.52 * max(0.0, min(1.0, lvl))
    hue_shift = (time_phase * 0.06) % 1.0
    is_watercolor = palette_name == "Watercolor"

    if spiral_style == "Hypnotic Pinwheel Spiral":
        # Classic alternating banded logarithmic spiral (matches attached reference)
        arms = 12
        twist = 3.15 + 0.35 * math.sin(time_phase * 0.45) + 0.45 * lvl
        spin = time_phase * (0.95 + lvl * 1.1)
        band_half = (math.pi / arms) * (1.02 if not is_watercolor else 1.25)
        for i in range(arms * 2):
            ang = spin + i * (math.pi / arms)
            if palette_name == "Classic B&W":
                col = QColor(246, 246, 248) if (i % 2 == 0) else QColor(12, 12, 14)
            else:
                alpha = 185 if is_watercolor else 255
                col = spiral_palette_color(i / (arms * 2), palette_name, safe_tc, hue_shift, bright, alpha)
            poly = _build_spiral_arm_polygon(cx, cy, 2.0, max_r, ang, band_half, twist, steps=26)
            painter.setBrush(col)
            painter.drawPolygon(poly)
        # Clean center eye
        eye_r = max(4.0, min(w, h) * (0.012 + 0.008 * lvl))
        painter.setBrush(QColor(255, 255, 255) if palette_name == "Classic B&W" else spiral_palette_color(0.0, palette_name, safe_tc, hue_shift, 1.15))
        painter.drawEllipse(QPointF(cx, cy), eye_r, eye_r)
        return

    if spiral_style == "Double Helix Spiral":
        # Two counter-rotating interleaved spirals creating a mesmerizing weave
        for layer, direction in enumerate((1.0, -1.0)):
            arms = 8
            twist = direction * (2.6 + 0.55 * lvl)
            spin = direction * time_phase * (0.85 + lvl * 0.9) + layer * 0.35
            band_half = (math.pi / arms) * (0.42 if layer == 1 else 0.56)
            alpha = 175 if layer == 1 else (200 if is_watercolor else 235)
            for i in range(arms):
                ang = spin + i * (math.tau / arms)
                if palette_name == "Classic B&W":
                    col = QColor(245, 245, 248, 220) if layer == 0 else QColor(20, 20, 24, 210)
                else:
                    col = spiral_palette_color(
                        i / arms + layer * 0.5, palette_name, safe_tc, hue_shift, bright, alpha
                    )
                poly = _build_spiral_arm_polygon(cx, cy, 4.0, max_r, ang, band_half, twist, steps=22)
                painter.setBrush(col)
                painter.drawPolygon(poly)
        return

    if spiral_style == "Logarithmic Ribbon Spiral":
        # Silky thick glowing ribbons sweeping outward with volume-reactive width
        arms = 10
        twist = 3.8 + 0.65 * math.sin(time_phase * 0.35)
        spin = time_phase * (0.7 + lvl * 1.0)
        for i in range(arms):
            ang = spin + i * (math.tau / arms)
            base_col = spiral_palette_color(
                i / arms, palette_name, safe_tc, hue_shift, bright, 175 if is_watercolor else 225
            )
            if palette_name == "Classic B&W":
                base_col = QColor(244, 244, 246) if i % 2 == 0 else QColor(90, 92, 102)
            # Soft wide outer glow pass
            glow_col = QColor(base_col.red(), base_col.green(), base_col.blue(), 80)
            pen_w = max(8.0, min(w, h) * (0.018 + 0.024 * lvl))
            painter.setBrush(Qt.NoBrush)
            for pass_mul, p_col in ((2.0, glow_col), (0.9, base_col)):
                pen = QPen(p_col, pen_w * pass_mul, Qt.SolidLine, Qt.RoundCap)
                painter.setPen(pen)
                pts: List[QPointF] = []
                for s in range(28):
                    u = s / 27.0
                    r = 4.0 + max_r * (u ** 1.6)
                    a = ang + twist * math.log(1.0 + r * 0.04)
                    pts.append(QPointF(cx + math.cos(a) * r, cy + math.sin(a) * r))
                painter.drawPolyline(QPolygonF(pts))
        return

    if spiral_style == "Concentric Twist Tunnel":
        # Depth-layered segmented rings rushing outward like a 3D spiral tunnel
        rings = 14
        segs = 10
        painter.setBrush(Qt.NoBrush)
        for r_idx in range(rings, 0, -1):
            frac = ((r_idx / rings) + time_phase * (0.22 + 0.25 * lvl)) % 1.0
            rad = max(6.0, (frac ** 1.85) * max_r)
            arc_rect = QRectF(cx - rad, cy - rad, rad * 2.0, rad * 2.0)
            thickness = max(4.0, rad * (0.14 + 0.08 * lvl))
            rot_deg = (frac * 240.0 + time_phase * 42.0) % 360.0
            for s in range(segs):
                if palette_name == "Classic B&W":
                    col = QColor(245, 245, 248) if (s + r_idx) % 2 == 0 else QColor(14, 14, 16)
                else:
                    alpha = int((0.25 + 0.75 * frac) * (185 if is_watercolor else 245))
                    col = spiral_palette_color(
                        s / segs + frac * 0.45, palette_name, safe_tc, hue_shift, bright * (0.45 + 0.65 * frac), alpha
                    )
                pen = QPen(col, thickness, Qt.SolidLine, Qt.FlatCap)
                painter.setPen(pen)
                start_ang = int((rot_deg + s * (360.0 / segs)) * 16)
                span_ang = int((360.0 / segs) * 0.88 * 16)
                painter.drawArc(arc_rect, start_ang, span_ang)
        return

    # Square Vortex Spiral: nested rotating twisted squares cascading inward
    layers = 24
    painter.setBrush(Qt.NoBrush)
    for i in range(layers, 0, -1):
        u = ((i / layers) + time_phase * (0.12 + 0.16 * lvl)) % 1.0
        half_sz = max(6.0, (u ** 1.65) * max_r * 0.92)
        rot = time_phase * 0.65 + (1.0 - u) * (2.6 + lvl * 0.9)
        pts = []
        for k in range(4):
            a = rot + k * (math.pi * 0.5)
            pts.append(QPointF(cx + math.cos(a) * half_sz, cy + math.sin(a) * half_sz))
        if palette_name == "Classic B&W":
            col = QColor(246, 246, 248) if (i % 2 == 0) else QColor(14, 14, 16)
            painter.setBrush(col)
            painter.setPen(QPen(QColor(255, 255, 255, 40), 1.5))
        else:
            alpha = 155 if is_watercolor else 235
            col = spiral_palette_color(u, palette_name, safe_tc, hue_shift, bright * (0.4 + 0.7 * u), alpha)
            painter.setBrush(QColor(col.red(), col.green(), col.blue(), 45 if is_watercolor else 110))
            painter.setPen(QPen(col, max(2.5, half_sz * 0.045)))
        painter.drawPolygon(QPolygonF(pts))


# ---------------------------------------------------------------------------
# Music Mode Renderers (15 Patterns incl. Center-Diffused Bg & Fractals)
# ---------------------------------------------------------------------------

def _draw_fractal_branch(
    painter: QPainter,
    x: float,
    y: float,
    length: float,
    angle: float,
    depth: int,
    hue: float,
    lvl: float,
    spread: float,
) -> None:
    if depth <= 0 or length < 8:
        return
    nx = x + math.cos(angle) * length
    ny = y + math.sin(angle) * length
    pen = QPen(hsv_qcolor(hue + depth * 0.08, 0.92, min(1.0, 0.35 + 0.65 * lvl), int(90 + 135 * lvl)))
    pen.setWidthF(max(1.2, depth * 1.4))
    painter.setPen(pen)
    painter.drawLine(QPointF(x, y), QPointF(nx, ny))
    _draw_fractal_branch(painter, nx, ny, length * 0.68, angle - spread, depth - 1, hue + 0.04, lvl, spread)
    _draw_fractal_branch(painter, nx, ny, length * 0.68, angle + spread, depth - 1, hue - 0.04, lvl, spread)


def _draw_sierpinski(
    painter: QPainter,
    p1: QPointF,
    p2: QPointF,
    p3: QPointF,
    depth: int,
    hue: float,
    lvl: float,
) -> None:
    if depth <= 0:
        poly = QPolygonF([p1, p2, p3])
        painter.setBrush(hsv_qcolor(hue, 0.92, min(1.0, 0.25 + 0.75 * lvl), int(40 + 140 * lvl)))
        painter.setPen(QPen(hsv_qcolor(hue + 0.1, 0.95, 1.0, int(90 + 150 * lvl)), 1.4))
        painter.drawPolygon(poly)
        return
    m12 = QPointF((p1.x() + p2.x()) * 0.5, (p1.y() + p2.y()) * 0.5)
    m23 = QPointF((p2.x() + p3.x()) * 0.5, (p2.y() + p3.y()) * 0.5)
    m31 = QPointF((p3.x() + p1.x()) * 0.5, (p3.y() + p1.y()) * 0.5)
    _draw_sierpinski(painter, p1, m12, m31, depth - 1, hue, lvl)
    _draw_sierpinski(painter, m12, p2, m23, depth - 1, hue + 0.11, lvl)
    _draw_sierpinski(painter, m31, m23, p3, depth - 1, hue + 0.22, lvl)


def paint_music(
    painter: QPainter,
    rect: QRectF,
    pattern: str,
    lvl: float,
    beat_flash: float,
    hue: float,
    secondary_hue: float,
    time_phase: float,
    solid_color: QColor,
    theater_bg_color: QColor,
    use_theater_bg: bool,
    rain_drops: List[RainDrop],
    particles: List[Particle],
    orientation: str,
    spiral_palette: str = "Classic B&W",
) -> None:
    w, h = rect.width(), rect.height()
    cx, cy = w * 0.5, h * 0.5

    if pattern == "Solid Color Pulse":
        hc, sc, vc, _ = solid_color.getHsvF()
        pulse_v = max(0.06, min(1.0, vc * (0.12 + 0.88 * lvl)))
        col = hsv_qcolor(max(0.0, hc), sc, pulse_v)
        rad = QRadialGradient(QPointF(cx, cy), max(w, h) * (0.45 + 0.4 * lvl))
        rad.setColorAt(0.0, col.lighter(120))
        rad.setColorAt(0.6, col)
        rad.setColorAt(1.0, col.darker(220))
        painter.fillRect(rect, rad)
        return

    if pattern == "Rainbow Wave":
        v = max(0.10, min(1.0, 0.18 + 0.82 * lvl))
        grad = QLinearGradient(0, 0, w, h)
        grad.setColorAt(0.0, hsv_qcolor(hue, 0.95, v))
        grad.setColorAt(0.5, hsv_qcolor(hue + 0.25, 0.95, v))
        grad.setColorAt(1.0, hsv_qcolor(hue + 0.5, 0.95, v * 0.85))
        painter.fillRect(rect, grad)
        return

    if pattern == "Color Rain":
        if use_theater_bg:
            bg = theater_bg_color.darker(135)
        else:
            bg = hsv_qcolor(hue, 0.65, 0.04 + 0.12 * lvl)
        painter.fillRect(rect, bg)
        col_w = max(36, int(w * 0.085))
        for drop in rain_drops:
            x = drop.x_frac * w - col_w * 0.5
            y_head = drop.y_frac * h
            y_tail = (drop.y_frac - drop.length) * h
            grad = QLinearGradient(x, y_tail, x, y_head)
            head_col = hsv_qcolor(drop.hue, 0.95, min(1.0, 0.35 + 0.65 * lvl))
            tail_col = QColor(head_col.red(), head_col.green(), head_col.blue(), 0)
            grad.setColorAt(0.0, tail_col)
            grad.setColorAt(0.75, head_col)
            grad.setColorAt(1.0, head_col.lighter(135))
            painter.fillRect(QRectF(x, y_tail, col_w, max(10.0, y_head - y_tail)), grad)
        return

    if pattern == "Aurora Drift":
        v = max(0.10, min(1.0, 0.16 + 0.84 * lvl))
        grad = QLinearGradient(0, h, w, 0)
        grad.setColorAt(0.0, hsv_qcolor(hue, 0.88, v * 0.55))
        grad.setColorAt(0.45, hsv_qcolor(secondary_hue, 0.92, v))
        grad.setColorAt(1.0, hsv_qcolor(hue + 0.55, 0.85, v * 0.7))
        painter.fillRect(rect, grad)
        return

    if pattern == "Beat Strobe Burst":
        v = max(0.03, min(1.0, 0.06 + 0.94 * max(lvl, beat_flash)))
        painter.fillRect(rect, hsv_qcolor(hue, 0.98, v))
        return

    if pattern == "Plasma / Liquid Lava":
        bg = theater_bg_color.darker(150) if use_theater_bg else hsv_qcolor(hue, 0.7, 0.08)
        painter.fillRect(rect, bg)
        for i in range(4):
            bx = cx + math.sin(time_phase * (0.7 + i * 0.25) + i * 1.9) * w * 0.36
            by = cy + math.cos(time_phase * (0.6 + i * 0.2) + i * 1.3) * h * 0.34
            rad_sz = max(w, h) * (0.28 + 0.22 * lvl + 0.06 * math.sin(time_phase + i))
            blob = QRadialGradient(QPointF(bx, by), rad_sz)
            col = hsv_qcolor(hue + i * 0.19, 0.92, min(1.0, 0.35 + 0.65 * lvl), 185)
            blob.setColorAt(0.0, col)
            blob.setColorAt(1.0, QColor(col.red(), col.green(), col.blue(), 0))
            painter.fillRect(rect, blob)
        return

    if pattern == "Kaleidoscope / Geometric Pulse":
        bg = theater_bg_color.darker(180) if use_theater_bg else QColor(8, 10, 18)
        painter.fillRect(rect, bg)
        painter.setRenderHint(QPainter.Antialiasing, True)
        max_r = min(w, h) * (0.48 + 0.22 * lvl)
        for ring in range(4, 0, -1):
            r = max_r * (ring / 4.0)
            sides = 6 + (ring % 2) * 2
            rot = time_phase * (0.4 if ring % 2 == 0 else -0.3)
            pts = [
                QPointF(cx + math.cos(rot + k * math.tau / sides) * r,
                        cy + math.sin(rot + k * math.tau / sides) * r)
                for k in range(sides)
            ]
            col = hsv_qcolor(hue + ring * 0.16, 0.92, min(1.0, 0.28 + 0.72 * lvl), 130)
            painter.setBrush(col)
            painter.setPen(QPen(col.lighter(140), 2.0))
            painter.drawPolygon(QPolygonF(pts))
        return

    if pattern == "Nebula / Starfield":
        bg = theater_bg_color.darker(210) if use_theater_bg else QColor(5, 7, 16)
        painter.fillRect(rect, bg)
        neb = QRadialGradient(QPointF(cx, cy), max(w, h) * 0.75)
        neb.setColorAt(0.0, hsv_qcolor(hue, 0.85, 0.2 + 0.55 * lvl, 140))
        neb.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.fillRect(rect, neb)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        for p in particles:
            dx, dy = p.x - 0.5, p.y - 0.5
            px = cx + dx * w * (1.0 + lvl * 0.35)
            py = cy + dy * h * (1.0 + lvl * 0.35)
            sz = max(2.0, p.size * min(w, h) * (0.45 + 0.9 * lvl))
            col = hsv_qcolor(p.hue, 0.55, min(1.0, 0.4 + 0.6 * lvl), 220)
            painter.setBrush(col)
            painter.drawEllipse(QPointF(px, py), sz * 0.5, sz * 0.5)
        return

    if pattern == "Ripple Waves":
        bg = theater_bg_color.darker(160) if use_theater_bg else hsv_qcolor(hue, 0.75, 0.08)
        painter.fillRect(rect, bg)
        painter.setRenderHint(QPainter.Antialiasing, True)
        if orientation == "Left of Main":
            ox, oy = w, cy
        elif orientation == "Right of Main":
            ox, oy = 0.0, cy
        else:
            ox, oy = cx, cy
        max_r = max(w, h) * 1.1
        for i in range(6):
            frac = ((time_phase * 0.22) + i / 6.0) % 1.0
            r = frac * max_r
            alpha = int((1.0 - frac) * (80 + 170 * lvl))
            pen = QPen(hsv_qcolor(hue + frac * 0.25, 0.92, min(1.0, 0.35 + 0.65 * lvl), alpha))
            pen.setWidthF(max(4.0, 26.0 * (0.35 + lvl)))
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(QPointF(ox, oy), r, r)
        return

    if pattern == "Fireflies":
        bg = theater_bg_color.darker(200) if use_theater_bg else QColor(6, 12, 16)
        painter.fillRect(rect, bg)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        for p in particles:
            twinkle = 0.55 + 0.45 * math.sin(time_phase * 2.5 + p.phase)
            bright = min(1.0, (0.20 + 0.80 * lvl) * twinkle)
            r = max(10.0, p.size * min(w, h) * (1.2 + 1.4 * lvl))
            pt = QPointF(p.x * w, p.y * h)
            glow = QRadialGradient(pt, r)
            glow.setColorAt(0.0, hsv_qcolor(0.14 + (p.hue % 0.12), 0.72, bright, 240))
            glow.setColorAt(0.35, hsv_qcolor(0.16, 0.88, bright * 0.85, 135))
            glow.setColorAt(1.0, QColor(0, 0, 0, 0))
            painter.setBrush(glow)
            painter.drawEllipse(pt, r, r)
        return

    if pattern == "Floating Embers":
        bg = theater_bg_color.darker(200) if use_theater_bg else QColor(14, 6, 4)
        painter.fillRect(rect, bg)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        for p in particles:
            bright = min(1.0, 0.25 + 0.75 * lvl)
            r = max(8.0, p.size * min(w, h) * (1.0 + 1.3 * lvl))
            pt = QPointF(p.x * w, p.y * h)
            glow = QRadialGradient(pt, r)
            e_hue = 0.02 + (p.hue % 0.08)
            glow.setColorAt(0.0, hsv_qcolor(e_hue + 0.06, 0.45, 1.0, int(235 * bright)))
            glow.setColorAt(0.4, hsv_qcolor(e_hue, 0.96, bright, 160))
            glow.setColorAt(1.0, QColor(0, 0, 0, 0))
            painter.setBrush(glow)
            painter.drawEllipse(pt, r, r)
        return

    if pattern == "Fractal Blossom":
        bg = theater_bg_color.darker(210) if use_theater_bg else QColor(8, 8, 16)
        painter.fillRect(rect, bg)
        painter.setRenderHint(QPainter.Antialiasing, True)
        spread = 0.35 + 0.38 * lvl + 0.08 * math.sin(time_phase * 0.7)
        base_len = min(w, h) * (0.14 + 0.12 * lvl)
        petals = 6
        for k in range(petals):
            ang = time_phase * 0.2 + k * (math.tau / petals)
            _draw_fractal_branch(painter, cx, cy, base_len, ang, 4, hue + k * 0.12, lvl, spread)
        return

    if pattern == "Sierpinski Echo":
        bg = theater_bg_color.darker(215) if use_theater_bg else QColor(8, 6, 18)
        painter.fillRect(rect, bg)
        painter.setRenderHint(QPainter.Antialiasing, True)
        size = min(w, h) * (0.42 + 0.22 * lvl)
        rot = time_phase * 0.22
        pts = [
            QPointF(cx + math.cos(rot - math.pi * 0.5 + k * math.tau / 3.0) * size,
                    cy + math.sin(rot - math.pi * 0.5 + k * math.tau / 3.0) * size)
            for k in range(3)
        ]
        _draw_sierpinski(painter, pts[0], pts[1], pts[2], 3, hue, lvl)
        return

    if pattern in (
        "Hypnotic Pinwheel Spiral",
        "Double Helix Spiral",
        "Logarithmic Ribbon Spiral",
        "Concentric Twist Tunnel",
        "Square Vortex Spiral",
    ):
        paint_spiral(painter, rect, pattern, spiral_palette, lvl, time_phase, theater_bg_color, use_theater_bg)
        return

    if pattern == "Spiral Vortex":
        bg = theater_bg_color.darker(215) if use_theater_bg else QColor(6, 6, 14)
        painter.fillRect(rect, bg)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        golden = 2.399963229728653
        max_r = min(w, h) * 0.52
        count = 110
        for i in range(count):
            t = i / count
            ang = i * golden + time_phase * (0.45 + lvl * 0.8)
            r = math.sqrt(t) * max_r * (0.72 + 0.35 * lvl)
            px = cx + math.cos(ang) * r
            py = cy + math.sin(ang) * r
            sz = (4.0 + 18.0 * t) * (0.45 + 0.75 * lvl)
            col = hsv_qcolor(hue + t * 0.65, 0.92, min(1.0, 0.3 + 0.7 * lvl), 205)
            painter.setBrush(col)
            painter.drawEllipse(QPointF(px, py), sz * 0.5, sz * 0.5)
        return

    # Default: Random Bright Pulse
    v = max(0.08, min(1.0, 0.14 + 0.86 * lvl))
    c1 = hsv_qcolor(hue, 0.95, v)
    c2 = hsv_qcolor(secondary_hue, 0.90, v * 0.65)
    rad = QRadialGradient(QPointF(cx, cy), max(w, h) * (0.45 + 0.45 * lvl))
    rad.setColorAt(0.0, c1.lighter(120))
    rad.setColorAt(0.55, c1)
    rad.setColorAt(1.0, c2.darker(150))
    painter.fillRect(rect, rad)


# ---------------------------------------------------------------------------
# VU Meter Mode Renderer (Over Live Center-Diffused Background)
# ---------------------------------------------------------------------------

def paint_vu_meter(
    painter: QPainter,
    rect: QRectF,
    style: str,
    orientation: str,
    gradient_name: str,
    bar_count: int,
    bar_gap: int,
    mirror_stereo: bool,
    dark_backing: bool,
    left_lvl: float,
    right_lvl: float,
    peak_l: float,
    peak_r: float,
    theater_color: QColor,
    rain_drops: List[RainDrop],
    monitor_orientation: str,
    spiral_palette: str = "Classic B&W",
    time_phase: float = 0.0,
) -> None:
    w, h = rect.width(), rect.height()
    if w <= 1.0 or h <= 1.0:
        return
    safe_tc = theater_color if theater_color.isValid() else QColor(18, 22, 32)
    bg = safe_tc.darker(190 if dark_backing else 120)
    painter.fillRect(rect, bg)
    painter.setRenderHint(QPainter.Antialiasing, True)

    bar_count = max(4, min(48, bar_count))
    gap = max(1, min(16, bar_gap))
    mono = max(left_lvl, right_lvl)

    if style in (
        "Hypnotic Pinwheel Spiral",
        "Double Helix Spiral",
        "Logarithmic Ribbon Spiral",
        "Concentric Twist Tunnel",
        "Square Vortex Spiral",
    ):
        paint_spiral(painter, rect, style, spiral_palette, mono, time_phase, safe_tc, not dark_backing)
        return

    if style == "VU Color Rain":
        col_w = max(24, int(w / max(8, bar_count)))
        for drop in rain_drops:
            x = drop.x_frac * w - col_w * 0.5
            y_head = drop.y_frac * h
            y_tail = (drop.y_frac - drop.length) * h
            rating = min(1.0, max(0.0, drop.rating * 0.45 + mono * 0.65))
            head_col = vu_rating_color(rating, gradient_name, safe_tc, mono)
            tail_col = QColor(head_col.red(), head_col.green(), head_col.blue(), 0)
            grad = QLinearGradient(x, y_tail, x, y_head)
            grad.setColorAt(0.0, tail_col)
            grad.setColorAt(0.78, head_col)
            grad.setColorAt(1.0, head_col.lighter(135))
            painter.fillRect(QRectF(x, y_tail, col_w, max(10.0, y_head - y_tail)), grad)
        return

    if style == "Circular / Arc Meter":
        cx, cy = w * 0.5, h * 0.5
        radius = min(w, h) * 0.34
        thickness = max(12.0, min(w, h) * 0.045)
        arc_rect = QRectF(cx - radius, cy - radius, radius * 2, radius * 2)
        bg_pen = QPen(QColor(255, 255, 255, 35), thickness, Qt.SolidLine, Qt.RoundCap)
        painter.setPen(bg_pen)
        painter.drawArc(arc_rect, 225 * 16, -270 * 16)

        segs = bar_count
        for i in range(segs):
            frac = (i + 1) / segs
            if frac > mono:
                break
            col = vu_rating_color(frac, gradient_name, safe_tc, mono)
            pen = QPen(col, thickness, Qt.SolidLine, Qt.FlatCap)
            painter.setPen(pen)
            start_ang = (225 - (i / segs) * 270) * 16
            span_ang = -(270 / segs) * 0.78 * 16
            painter.drawArc(arc_rect, int(start_ang), int(span_ang))
        return

    # Bar-based VU modes (Vertical, Horizontal, Mirrored Outward)
    pad_x, pad_y = w * 0.07, h * 0.09
    inner = QRectF(pad_x, pad_y, max(4.0, w - pad_x * 2), max(4.0, h - pad_y * 2))

    is_horiz = orientation == "Horizontal" or (
        orientation == "Mirrored Outward" and monitor_orientation in ("Left of Main", "Right of Main")
    )
    reverse_dir = (
        orientation == "Mirrored Outward" and monitor_orientation in ("Left of Main", "Top")
    )

    channels = [(left_lvl, peak_l), (right_lvl, peak_r)] if mirror_stereo else [(mono, max(peak_l, peak_r))]
    ch_count = len(channels)

    for c_idx, (lvl, pk) in enumerate(channels):
        if is_horiz:
            ch_h = (inner.height() - gap * (ch_count - 1)) / ch_count
            cy0 = inner.top() + c_idx * (ch_h + gap)
            ch_rect = QRectF(inner.left(), cy0, inner.width(), ch_h)
        else:
            ch_w = (inner.width() - gap * (ch_count - 1)) / ch_count
            cx0 = inner.left() + c_idx * (ch_w + gap)
            ch_rect = QRectF(cx0, inner.top(), ch_w, inner.height())

        if style == "Smooth Gradient Ribbon":
            if is_horiz:
                fill_w = ch_rect.width() * lvl
                x0 = ch_rect.right() - fill_w if reverse_dir else ch_rect.left()
                g = QLinearGradient(
                    ch_rect.right() if reverse_dir else ch_rect.left(), 0,
                    ch_rect.left() if reverse_dir else ch_rect.right(), 0,
                )
                g.setColorAt(0.0, vu_rating_color(0.0, gradient_name, theater_color))
                g.setColorAt(0.65, vu_rating_color(0.65, gradient_name, theater_color))
                g.setColorAt(1.0, vu_rating_color(1.0, gradient_name, theater_color))
                painter.fillRect(QRectF(x0, ch_rect.top(), fill_w, ch_rect.height()), g)
                pk_x = ch_rect.right() - ch_rect.width() * pk if reverse_dir else ch_rect.left() + ch_rect.width() * pk
                painter.fillRect(QRectF(pk_x - 3, ch_rect.top(), 6, ch_rect.height()), QColor(255, 255, 255, 230))
            else:
                fill_h = ch_rect.height() * lvl
                y0 = ch_rect.top() if reverse_dir else ch_rect.bottom() - fill_h
                g = QLinearGradient(
                    0, ch_rect.top() if reverse_dir else ch_rect.bottom(),
                    0, ch_rect.bottom() if reverse_dir else ch_rect.top(),
                )
                g.setColorAt(0.0, vu_rating_color(0.0, gradient_name, theater_color))
                g.setColorAt(0.65, vu_rating_color(0.65, gradient_name, theater_color))
                g.setColorAt(1.0, vu_rating_color(1.0, gradient_name, theater_color))
                painter.fillRect(QRectF(ch_rect.left(), y0, ch_rect.width(), fill_h), g)
                pk_y = ch_rect.top() + ch_rect.height() * pk if reverse_dir else ch_rect.bottom() - ch_rect.height() * pk
                painter.fillRect(QRectF(ch_rect.left(), pk_y - 3, ch_rect.width(), 6), QColor(255, 255, 255, 230))
            continue

        if style == "Center-Out Dual Bar":
            if is_horiz:
                mid = ch_rect.center().x()
                half = ch_rect.width() * 0.5 * lvl
                col = vu_rating_color(lvl, gradient_name, theater_color)
                painter.fillRect(QRectF(mid - half, ch_rect.top(), half * 2, ch_rect.height()), col)
                pk_off = ch_rect.width() * 0.5 * pk
                painter.fillRect(QRectF(mid - pk_off - 3, ch_rect.top(), 5, ch_rect.height()), Qt.white)
                painter.fillRect(QRectF(mid + pk_off - 2, ch_rect.top(), 5, ch_rect.height()), Qt.white)
            else:
                mid = ch_rect.center().y()
                half = ch_rect.height() * 0.5 * lvl
                col = vu_rating_color(lvl, gradient_name, theater_color)
                painter.fillRect(QRectF(ch_rect.left(), mid - half, ch_rect.width(), half * 2), col)
                pk_off = ch_rect.height() * 0.5 * pk
                painter.fillRect(QRectF(ch_rect.left(), mid - pk_off - 3, ch_rect.width(), 5), Qt.white)
                painter.fillRect(QRectF(ch_rect.left(), mid + pk_off - 2, ch_rect.width(), 5), Qt.white)
            continue

        # Default: Segmented LED Bars
        seg_step = (ch_rect.width() if is_horiz else ch_rect.height()) / bar_count
        seg_len = max(2.0, seg_step - gap)
        peak_idx = int(min(bar_count - 1, max(0, math.floor(pk * bar_count))))

        for i in range(bar_count):
            frac = (i + 1) / bar_count
            lit = frac <= lvl + 0.001
            is_pk = pk > 0.03 and i == peak_idx
            if lit or is_pk:
                col = vu_rating_color(frac, gradient_name, theater_color)
                if is_pk and not lit:
                    col = col.lighter(135)
            else:
                col = QColor(255, 255, 255, 22)

            if is_horiz:
                sx = (ch_rect.right() - (i + 1) * seg_step + gap * 0.5) if reverse_dir else (ch_rect.left() + i * seg_step + gap * 0.5)
                seg_rect = QRectF(sx, ch_rect.top(), seg_len, ch_rect.height())
            else:
                sy = (ch_rect.top() + i * seg_step + gap * 0.5) if reverse_dir else (ch_rect.bottom() - (i + 1) * seg_step + gap * 0.5)
                seg_rect = QRectF(ch_rect.left(), sy, ch_rect.width(), seg_len)

            painter.setBrush(QBrush(col))
            painter.setPen(Qt.NoPen)
            painter.drawRoundedRect(seg_rect, 4.0, 4.0)
