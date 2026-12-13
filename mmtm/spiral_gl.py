"""GPU-accelerated GLSL fragment shader widget for MMTM spiral patterns.

Uses PySide6's built-in QOpenGLWidget + QOpenGLShaderProgram (zero extra pip
dependencies). If OpenGL initialization or shader compilation fails on a
system/driver, it silently reports unavailable and DiffusedOverlayWindow falls
back automatically to the cached QPixmap CPU renderer.
"""

from __future__ import annotations

from typing import List, Tuple

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor

try:
    from PySide6.QtOpenGL import (
        QOpenGLBuffer,
        QOpenGLShader,
        QOpenGLShaderProgram,
        QOpenGLVertexArrayObject,
    )
    from PySide6.QtOpenGLWidgets import QOpenGLWidget

    OPENGL_IMPORT_OK = True
except Exception:
    OPENGL_IMPORT_OK = False


SPIRAL_STYLE_INDEX = {
    "Hypnotic Pinwheel Spiral": 0,
    "Double Helix Spiral": 1,
    "Logarithmic Ribbon Spiral": 2,
    "Concentric Twist Tunnel": 3,
    "Square Vortex Spiral": 4,
}

SPIRAL_PALETTE_INDEX = {
    "Classic B&W": 0,
    "Rainbow": 1,
    "Neon Synthwave": 2,
    "Pastels": 3,
    "Watercolor": 4,
    "Fire & Ember": 5,
    "Ocean Abyss": 6,
    "Aurora Borealis": 7,
    "Sunset Vapor": 8,
    "Match Theater Color": 9,
}

_VERT_SRC = """
#version 150
const vec2 POS[4] = vec2[4](
    vec2(-1.0, -1.0),
    vec2( 1.0, -1.0),
    vec2(-1.0,  1.0),
    vec2( 1.0,  1.0)
);
out vec2 v_uv;
void main() {
    vec2 p = POS[gl_VertexID];
    v_uv = p;
    gl_Position = vec4(p, 0.0, 1.0);
}
"""

_FRAG_SRC = """
#version 150
in vec2 v_uv;
out vec4 fragColor;

uniform vec2  u_res;
uniform float u_time;
uniform float u_level;
uniform int   u_style;
uniform int   u_palette;
uniform vec3  u_theater;
uniform int   u_use_bg;

const float PI  = 3.14159265359;
const float TAU = 6.28318530718;

vec3 hsv2rgb(vec3 c) {
    vec3 p = abs(fract(c.xxx + vec3(0.0, 2.0/3.0, 1.0/3.0)) * 6.0 - 3.0);
    return c.z * mix(vec3(1.0), clamp(p - 1.0, 0.0, 1.0), c.y);
}

vec3 sample_palette(float t, float bright) {
    float p = fract(t);
    if (u_palette == 0) {
        // Classic B&W
        return vec3(0.96, 0.96, 0.97) * clamp(0.88 + 0.14 * bright, 0.0, 1.0);
    }
    if (u_palette == 1) {
        // Rainbow
        return hsv2rgb(vec3(p, 0.94, 0.98)) * bright;
    }
    if (u_palette == 2) {
        // Neon Synthwave
        vec3 c0 = vec3(0.00, 0.96, 1.00);
        vec3 c1 = vec3(0.43, 0.24, 1.00);
        vec3 c2 = vec3(1.00, 0.00, 0.71);
        vec3 c3 = vec3(1.00, 0.43, 0.00);
        float s = p * 4.0;
        vec3 col = (s < 1.0) ? mix(c0, c1, s)
                 : (s < 2.0) ? mix(c1, c2, s - 1.0)
                 : (s < 3.0) ? mix(c2, c3, s - 2.0)
                 : mix(c3, c0, s - 3.0);
        return col * bright;
    }
    if (u_palette == 3) {
        // Pastels
        vec3 c0 = vec3(1.00, 0.73, 0.82);
        vec3 c1 = vec3(1.00, 0.88, 0.70);
        vec3 c2 = vec3(0.73, 0.95, 0.85);
        vec3 c3 = vec3(0.72, 0.85, 1.00);
        vec3 c4 = vec3(0.85, 0.75, 1.00);
        float s = p * 5.0;
        vec3 col = (s < 1.0) ? mix(c0, c1, s)
                 : (s < 2.0) ? mix(c1, c2, s - 1.0)
                 : (s < 3.0) ? mix(c2, c3, s - 2.0)
                 : (s < 4.0) ? mix(c3, c4, s - 3.0)
                 : mix(c4, c0, s - 4.0);
        return col * bright;
    }
    if (u_palette == 4) {
        // Watercolor
        vec3 c0 = vec3(0.33, 0.70, 0.75);
        vec3 c1 = vec3(0.91, 0.60, 0.66);
        vec3 c2 = vec3(0.95, 0.81, 0.53);
        vec3 c3 = vec3(0.54, 0.61, 0.88);
        vec3 c4 = vec3(0.49, 0.79, 0.67);
        float s = p * 5.0;
        vec3 col = (s < 1.0) ? mix(c0, c1, s)
                 : (s < 2.0) ? mix(c1, c2, s - 1.0)
                 : (s < 3.0) ? mix(c2, c3, s - 2.0)
                 : (s < 4.0) ? mix(c3, c4, s - 3.0)
                 : mix(c4, c0, s - 4.0);
        return col * (0.78 + 0.25 * bright);
    }
    if (u_palette == 5) {
        // Fire & Ember
        vec3 c0 = vec3(1.00, 0.93, 0.43);
        vec3 c1 = vec3(1.00, 0.55, 0.09);
        vec3 c2 = vec3(0.86, 0.15, 0.11);
        vec3 c3 = vec3(0.37, 0.05, 0.07);
        float s = p * 4.0;
        vec3 col = (s < 1.0) ? mix(c0, c1, s)
                 : (s < 2.0) ? mix(c1, c2, s - 1.0)
                 : (s < 3.0) ? mix(c2, c3, s - 2.0)
                 : mix(c3, c0, s - 3.0);
        return col * bright;
    }
    if (u_palette == 6) {
        // Ocean Abyss
        vec3 c0 = vec3(0.51, 1.00, 0.96);
        vec3 c1 = vec3(0.10, 0.67, 0.90);
        vec3 c2 = vec3(0.07, 0.28, 0.65);
        vec3 c3 = vec3(0.03, 0.09, 0.24);
        float s = p * 4.0;
        vec3 col = (s < 1.0) ? mix(c0, c1, s)
                 : (s < 2.0) ? mix(c1, c2, s - 1.0)
                 : (s < 3.0) ? mix(c2, c3, s - 2.0)
                 : mix(c3, c0, s - 3.0);
        return col * bright;
    }
    if (u_palette == 7) {
        // Aurora Borealis
        vec3 c0 = vec3(0.18, 1.00, 0.69);
        vec3 c1 = vec3(0.09, 0.82, 0.92);
        vec3 c2 = vec3(0.59, 0.35, 1.00);
        vec3 c3 = vec3(0.06, 0.19, 0.29);
        float s = p * 4.0;
        vec3 col = (s < 1.0) ? mix(c0, c1, s)
                 : (s < 2.0) ? mix(c1, c2, s - 1.0)
                 : (s < 3.0) ? mix(c2, c3, s - 2.0)
                 : mix(c3, c0, s - 3.0);
        return col * bright;
    }
    if (u_palette == 8) {
        // Sunset Vapor
        vec3 c0 = vec3(1.00, 0.82, 0.46);
        vec3 c1 = vec3(1.00, 0.44, 0.50);
        vec3 c2 = vec3(0.82, 0.24, 0.70);
        vec3 c3 = vec3(0.27, 0.13, 0.44);
        float s = p * 4.0;
        vec3 col = (s < 1.0) ? mix(c0, c1, s)
                 : (s < 2.0) ? mix(c1, c2, s - 1.0)
                 : (s < 3.0) ? mix(c2, c3, s - 2.0)
                 : mix(c3, c0, s - 3.0);
        return col * bright;
    }
    // Match Theater Color
    vec3 base = max(u_theater, vec3(0.05));
    vec3 c0 = clamp(base * 1.45, 0.0, 1.0);
    vec3 c1 = clamp(base * 1.12, 0.0, 1.0);
    vec3 c2 = base;
    vec3 c3 = base * 0.35;
    float s = p * 4.0;
    vec3 col = (s < 1.0) ? mix(c0, c1, s)
             : (s < 2.0) ? mix(c1, c2, s - 1.0)
             : (s < 3.0) ? mix(c2, c3, s - 2.0)
             : mix(c3, c0, s - 3.0);
    return col * bright;
}

vec3 get_bg() {
    if (u_palette == 0) return vec3(0.045, 0.045, 0.052);
    if (u_palette == 3) return vec3(0.16, 0.13, 0.20);
    if (u_palette == 4) return (u_use_bg == 1) ? u_theater * 0.48 : vec3(0.95, 0.94, 0.92);
    if (u_use_bg == 1)  return u_theater * 0.32;
    return vec3(0.03, 0.04, 0.07);
}

void main() {
    float min_dim = max(1.0, min(u_res.x, u_res.y));
    vec2 uv = (gl_FragCoord.xy - 0.5 * u_res) / min_dim * 2.0;
    float r = length(uv);
    float ang = atan(uv.y, uv.x);
    float lvl = clamp(u_level, 0.0, 1.0);
    float bright = 0.60 + 0.55 * lvl;
    float hue_shift = fract(u_time * 0.06);
    vec3 bg = get_bg();
    vec3 out_col = bg;

    if (u_style == 0) {
        // Hypnotic Pinwheel Spiral (logarithmic alternating bands)
        float arms = 12.0;
        float twist = 3.15 + 0.35 * sin(u_time * 0.45) + 0.45 * lvl;
        float spin = u_time * (0.95 + lvl * 1.1);
        float phase = (ang - spin) * (arms / TAU) - twist * log(1.0 + r * 4.2);
        float w = 0.5 + 0.5 * sin(phase * PI * 2.0);
        float band = smoothstep(0.46, 0.54, w);
        if (u_palette == 0) {
            out_col = mix(vec3(0.045), vec3(0.97), band);
        } else {
            float arm_t = fract(phase * 0.16 + hue_shift);
            vec3 c_arm = sample_palette(arm_t, bright);
            if (u_palette == 4) {
                out_col = mix(bg, c_arm, 0.72 * band + 0.12);
            } else {
                out_col = mix(bg, c_arm, band);
            }
        }
        // Soft center eye
        float eye = smoothstep(0.045 + 0.02 * lvl, 0.0, r);
        out_col = mix(out_col, (u_palette == 0) ? vec3(1.0) : sample_palette(hue_shift, 1.15), eye);
    } else if (u_style == 1) {
        // Double Helix Spiral (two counter-rotating interleaved spirals)
        float arms = 8.0;
        float spin1 = u_time * (0.85 + lvl * 0.9);
        float p1 = (ang - spin1) * (arms / TAU) - (2.6 + 0.55 * lvl) * log(1.0 + r * 3.8);
        float p2 = (ang + spin1 + 0.35) * (arms / TAU) + (2.6 + 0.55 * lvl) * log(1.0 + r * 3.8);
        float b1 = smoothstep(0.36, 0.54, 0.5 + 0.5 * sin(p1 * TAU));
        float b2 = smoothstep(0.44, 0.62, 0.5 + 0.5 * sin(p2 * TAU));
        if (u_palette == 0) {
            out_col = mix(vec3(0.06), vec3(0.96), max(b1, b2 * 0.35));
            out_col = mix(out_col, vec3(0.14), b2 * (1.0 - b1 * 0.65));
        } else {
            vec3 c1 = sample_palette(p1 * 0.12 + hue_shift, bright);
            vec3 c2 = sample_palette(p2 * 0.12 + hue_shift + 0.5, bright);
            out_col = mix(bg, c1, b1 * 0.88);
            out_col = mix(out_col, c2, b2 * 0.68);
        }
    } else if (u_style == 2) {
        // Logarithmic Ribbon Spiral (silky glowing ribbons)
        float arms = 10.0;
        float twist = 3.8 + 0.65 * sin(u_time * 0.35);
        float spin = u_time * (0.7 + lvl * 1.0);
        float phase = (ang - spin) * (arms / TAU) - twist * log(1.0 + r * 3.5);
        float dist = abs(fract(phase) - 0.5);
        float width = 0.08 + 0.08 * lvl;
        float core = smoothstep(width, width * 0.18, dist);
        float glow = exp(-dist * (7.5 - 3.0 * lvl));
        if (u_palette == 0) {
            out_col = mix(vec3(0.05), vec3(0.97), clamp(core + glow * 0.35, 0.0, 1.0));
        } else {
            vec3 col = sample_palette(phase / arms + hue_shift, bright);
            out_col = mix(bg, col, clamp(core + glow * 0.55, 0.0, 1.0));
        }
    } else if (u_style == 3) {
        // Concentric Twist Tunnel (depth-layered segmented rings)
        float rings = 14.0;
        float segs = 10.0;
        float radial = pow(max(0.001, r), 0.54) * rings - u_time * (2.6 + 2.8 * lvl);
        float ring_id = floor(radial);
        float rf = fract(radial);
        float ring_mask = smoothstep(0.04, 0.16, rf) * smoothstep(0.96, 0.82, rf);
        float rot = ring_id * 0.42 + u_time * 0.72;
        float sf = fract((ang - rot) / TAU * segs);
        float seg_mask = smoothstep(0.05, 0.14, sf) * smoothstep(0.95, 0.86, sf);
        float mask = ring_mask * seg_mask;
        float depth = clamp(r * 0.85, 0.25, 1.0);
        if (u_palette == 0) {
            float checker = mod(ring_id + floor((ang - rot) / TAU * segs), 2.0);
            out_col = mix(vec3(0.05), vec3(0.96), mask * checker);
        } else {
            vec3 col = sample_palette(fract(floor((ang - rot) / TAU * segs) / segs + ring_id * 0.08 + hue_shift), bright * depth);
            out_col = mix(bg, col, mask * depth);
        }
    } else {
        // Square Vortex Spiral (nested rotating twisted squares)
        float min_d = 999.0;
        float best_u = 0.0;
        float best_i = 0.0;
        for (int i = 0; i < 16; ++i) {
            float u = fract((float(i) / 16.0) + u_time * (0.14 + 0.18 * lvl));
            float half_sz = max(0.02, pow(u, 1.65) * 1.95);
            float rot = u_time * 0.65 + (1.0 - u) * (2.6 + lvl * 0.9);
            float ca = cos(rot);
            float sa = sin(rot);
            vec2 q = vec2(ca * uv.x + sa * uv.y, -sa * uv.x + ca * uv.y);
            float sd = max(abs(q.x), abs(q.y)) - half_sz;
            float edge = abs(sd);
            if (edge < min_d) {
                min_d = edge;
                best_u = u;
                best_i = float(i);
            }
        }
        float stroke = smoothstep(0.045 + 0.02 * lvl, 0.012, min_d);
        if (u_palette == 0) {
            float alt = mod(best_i, 2.0);
            out_col = mix(vec3(0.05), vec3(0.96), max(stroke, alt * 0.25 * (1.0 - best_u)));
        } else {
            vec3 col = sample_palette(best_u + hue_shift, bright * (0.45 + 0.65 * best_u));
            out_col = mix(bg, col, stroke);
        }
    }

    fragColor = vec4(clamp(out_col, 0.0, 1.0), 1.0);
}
"""


if OPENGL_IMPORT_OK:

    class SpiralGLWidget(QOpenGLWidget):
        """Hardware-accelerated spiral renderer using a single fullscreen quad shader."""

        def __init__(self, parent=None) -> None:
            super().__init__(parent)
            self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            self.setAttribute(Qt.WA_ShowWithoutActivating, True)
            self.gl_available = True
            self._program: QOpenGLShaderProgram | None = None
            self._vao: QOpenGLVertexArrayObject | None = None
            self._init_attempted = False

            # Uniform state
            self._style_idx = 0
            self._palette_idx = 0
            self._level = 0.2
            self._time_phase = 0.0
            self._theater_rgb: Tuple[float, float, float] = (0.07, 0.09, 0.13)
            self._use_bg = 0

        def set_state(
            self,
            spiral_style: str,
            palette_name: str,
            level: float,
            time_phase: float,
            theater_color: QColor,
            use_theater_bg: bool,
        ) -> None:
            self._style_idx = SPIRAL_STYLE_INDEX.get(spiral_style, 0)
            self._palette_idx = SPIRAL_PALETTE_INDEX.get(palette_name, 0)
            self._level = max(0.0, min(1.0, float(level)))
            self._time_phase = float(time_phase)
            if theater_color.isValid():
                self._theater_rgb = (
                    theater_color.redF(),
                    theater_color.greenF(),
                    theater_color.blueF(),
                )
            self._use_bg = 1 if use_theater_bg else 0

        def initializeGL(self) -> None:
            self._init_attempted = True
            try:
                prog = QOpenGLShaderProgram(self)
                if not prog.addShaderFromSourceCode(QOpenGLShader.Vertex, _VERT_SRC):
                    raise RuntimeError(prog.log() or "Vertex shader compile failed")
                if not prog.addShaderFromSourceCode(QOpenGLShader.Fragment, _FRAG_SRC):
                    raise RuntimeError(prog.log() or "Fragment shader compile failed")
                if not prog.link():
                    raise RuntimeError(prog.log() or "Shader link failed")
                vao = QOpenGLVertexArrayObject(self)
                if not vao.create():
                    raise RuntimeError("Failed to create VAO")
                self._program = prog
                self._vao = vao
                self.gl_available = True
            except Exception:
                self._program = None
                self._vao = None
                self.gl_available = False

        def paintGL(self) -> None:
            if not self.gl_available or self._program is None or self._vao is None:
                return
            try:
                ctx = self.context()
                if ctx is None:
                    return
                funcs = ctx.functions()
                dpr = max(1.0, float(self.devicePixelRatioF()))
                w = max(1.0, self.width() * dpr)
                h = max(1.0, self.height() * dpr)

                funcs.glViewport(0, 0, int(w), int(h))
                self._program.bind()
                self._vao.bind()
                self._program.setUniformValue("u_res", w, h)
                self._program.setUniformValue("u_time", self._time_phase)
                self._program.setUniformValue("u_level", self._level)
                self._program.setUniformValue("u_style", self._style_idx)
                self._program.setUniformValue("u_palette", self._palette_idx)
                self._program.setUniformValue(
                    "u_theater",
                    self._theater_rgb[0],
                    self._theater_rgb[1],
                    self._theater_rgb[2],
                )
                self._program.setUniformValue("u_use_bg", self._use_bg)
                funcs.glDrawArrays(0x0005, 0, 4)  # GL_TRIANGLE_STRIP
                self._vao.release()
                self._program.release()
            except Exception:
                self.gl_available = False

else:
    SpiralGLWidget = None  # type: ignore[assignment,misc]
