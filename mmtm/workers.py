"""Background workers for screen sampling (Theater/Background) and Core Audio metering (Music/VU)."""

from __future__ import annotations

import colorsys
from ctypes import POINTER, c_float, cast
import math
import threading
import time
from typing import Dict, Tuple

import mss
import numpy as np
from PySide6.QtCore import QThread, Signal

from mmtm import IS_WINDOWS
from mmtm.config import MMTMSettings
from mmtm.win32_utils import MonitorInfo

RGB = Tuple[int, int, int]


def adjust_rgb_color(
    r: float,
    g: float,
    b: float,
    saturation_pct: int,
    brightness_pct: int,
    night_warm: bool = False,
) -> RGB:
    """Apply HSV saturation/brightness scaling and optional warm night-tint filter."""
    if night_warm:
        r *= 1.08
        g *= 0.92
        b *= 0.68
    h, s, v = colorsys.rgb_to_hsv(
        max(0.0, min(1.0, r / 255.0)),
        max(0.0, min(1.0, g / 255.0)),
        max(0.0, min(1.0, b / 255.0)),
    )
    s = min(1.0, max(0.0, s * (saturation_pct / 100.0)))
    v = min(1.0, max(0.0, v * (brightness_pct / 100.0)))
    nr, ng, nb = colorsys.hsv_to_rgb(h, s, v)
    return (
        int(max(0, min(255, round(nr * 255)))),
        int(max(0, min(255, round(ng * 255)))),
        int(max(0, min(255, round(nb * 255)))),
    )


def _mean_rgb_from_slice(arr: np.ndarray) -> Tuple[float, float, float]:
    if arr.size == 0:
        return (18.0, 22.0, 32.0)
    mean_bgr = arr.mean(axis=(0, 1))
    return (float(mean_bgr[2]), float(mean_bgr[1]), float(mean_bgr[0]))


def _crop_letterbox(frame: np.ndarray) -> np.ndarray:
    """Trim dark horizontal/vertical black bars when watching 21:9/4:3 content."""
    h, w = frame.shape[:2]
    if h < 16 or w < 16:
        return frame
    # Quick luma approximation per row/col using coarse stride
    row_luma = frame[:, ::4, :3].mean(axis=(1, 2))
    active_rows = np.where(row_luma > 16.0)[0]
    if active_rows.size >= h * 0.35:
        y0, y1 = int(active_rows[0]), int(active_rows[-1]) + 1
        frame = frame[y0:y1, :]

    col_luma = frame[::4, :, :3].mean(axis=(0, 2))
    active_cols = np.where(col_luma > 16.0)[0]
    if active_cols.size >= w * 0.35:
        x0, x1 = int(active_cols[0]), int(active_cols[-1]) + 1
        frame = frame[:, x0:x1]
    return frame


class ColorSamplerWorker(QThread):
    """
    Captures the Theater monitor via mss and emits smoothed colors:
    - center_rgb: main center selection
    - left_rgb, right_rgb: edge colors for outward mirroring (>[diff]-[Main]-[diff]<)
    - top_rgb, bottom_rgb: top/bottom edge colors
    Uses threading.Event for instant, leak-free shutdown.
    """

    colors_sampled = Signal(object)  # dict of {"center": RGB, "left": RGB, "right": RGB, "top": RGB, "bottom": RGB}
    error_occurred = Signal(str)

    def __init__(self, theater_monitor: MonitorInfo, settings: MMTMSettings) -> None:
        super().__init__()
        self._monitor = theater_monitor
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._fps = settings.sample_fps
        self._center_pct = settings.center_sample_percent
        self._smoothing = settings.smoothing
        self._brightness = settings.brightness
        self._saturation = settings.saturation
        self._letterbox = settings.letterbox_crop
        self._multi_zone = settings.multi_zone_sampling
        self._night_warm = settings.night_warm_filter
        self._light_mode = False  # Lighter FPS when used as Music/VU background

        self._cur: Dict[str, list] = {
            "center": [18.0, 22.0, 32.0],
            "left": [18.0, 22.0, 32.0],
            "right": [18.0, 22.0, 32.0],
            "top": [18.0, 22.0, 32.0],
            "bottom": [18.0, 22.0, 32.0],
        }

    def set_light_mode(self, light: bool) -> None:
        with self._lock:
            self._light_mode = light

    def update_live_settings(self, settings: MMTMSettings) -> None:
        with self._lock:
            self._fps = settings.sample_fps
            self._center_pct = settings.center_sample_percent
            self._smoothing = settings.smoothing
            self._brightness = settings.brightness
            self._saturation = settings.saturation
            self._letterbox = settings.letterbox_crop
            self._multi_zone = settings.multi_zone_sampling
            self._night_warm = settings.night_warm_filter

    def stop_sampling(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        try:
            with mss.mss() as sct:
                mon = {
                    "left": self._monitor.x,
                    "top": self._monitor.y,
                    "width": self._monitor.width,
                    "height": self._monitor.height,
                }
                while not self._stop_event.is_set():
                    t_start = time.perf_counter()
                    with self._lock:
                        fps = 12 if self._light_mode else max(1, min(60, self._fps))
                        center_pct = max(10, min(90, self._center_pct)) / 100.0
                        smoothing = self._smoothing
                        brightness = self._brightness
                        saturation = self._saturation
                        letterbox = self._letterbox
                        multi_zone = self._multi_zone
                        night_warm = self._night_warm

                    shot = sct.grab(mon)
                    arr = np.frombuffer(shot.bgra, dtype=np.uint8).reshape(
                        shot.height, shot.width, 4
                    )
                    # Coarse stride downsample first so letterbox/zone math is blazing fast
                    ds = max(1, min(shot.width, shot.height) // 72)
                    frame = arr[::ds, ::ds, :3]
                    if letterbox:
                        frame = _crop_letterbox(frame)

                    fh, fw = frame.shape[:2]
                    cw = max(2, int(fw * center_pct))
                    ch = max(2, int(fh * center_pct))
                    cx0 = (fw - cw) // 2
                    cy0 = (fh - ch) // 2
                    center_raw = _mean_rgb_from_slice(frame[cy0:cy0 + ch, cx0:cx0 + cw])

                    # Edge strips for outward mirroring (>[diff]-[Main]-[diff]<)
                    ew = max(2, int(fw * 0.22))
                    eh = max(2, int(fh * 0.22))
                    left_raw = _mean_rgb_from_slice(frame[:, :ew])
                    right_raw = _mean_rgb_from_slice(frame[:, fw - ew:])
                    top_raw = _mean_rgb_from_slice(frame[:eh, :])
                    bottom_raw = _mean_rgb_from_slice(frame[fh - eh:, :])

                    # 5-point perimeter sampling (4 corners + center), heavily favoring center (60% weight)
                    if multi_zone:
                        kw, kh = max(2, int(fw * 0.2)), max(2, int(fh * 0.2))
                        tl = _mean_rgb_from_slice(frame[:kh, :kw])
                        tr = _mean_rgb_from_slice(frame[:kh, fw - kw:])
                        bl = _mean_rgb_from_slice(frame[fh - kh:, :kw])
                        br = _mean_rgb_from_slice(frame[fh - kh:, fw - kw:])
                        center_raw = (
                            center_raw[0] * 0.60 + (tl[0] + tr[0] + bl[0] + br[0]) * 0.10,
                            center_raw[1] * 0.60 + (tl[1] + tr[1] + bl[1] + br[1]) * 0.10,
                            center_raw[2] * 0.60 + (tl[2] + tr[2] + bl[2] + br[2]) * 0.10,
                        )
                        left_raw = (
                            center_raw[0] * 0.45 + (tl[0] + bl[0]) * 0.275,
                            center_raw[1] * 0.45 + (tl[1] + bl[1]) * 0.275,
                            center_raw[2] * 0.45 + (tl[2] + bl[2]) * 0.275,
                        )
                        right_raw = (
                            center_raw[0] * 0.45 + (tr[0] + br[0]) * 0.275,
                            center_raw[1] * 0.45 + (tr[1] + br[1]) * 0.275,
                            center_raw[2] * 0.45 + (tr[2] + br[2]) * 0.275,
                        )
                        top_raw = (
                            center_raw[0] * 0.45 + (tl[0] + tr[0]) * 0.275,
                            center_raw[1] * 0.45 + (tl[1] + tr[1]) * 0.275,
                            center_raw[2] * 0.45 + (tl[2] + tr[2]) * 0.275,
                        )
                        bottom_raw = (
                            center_raw[0] * 0.45 + (bl[0] + br[0]) * 0.275,
                            center_raw[1] * 0.45 + (bl[1] + br[1]) * 0.275,
                            center_raw[2] * 0.45 + (bl[2] + br[2]) * 0.275,
                        )

                    alpha = max(0.05, 1.0 - (smoothing / 100.0))
                    targets = {
                        "center": center_raw,
                        "left": left_raw,
                        "right": right_raw,
                        "top": top_raw,
                        "bottom": bottom_raw,
                    }
                    payload: Dict[str, RGB] = {}
                    for k, (tr_v, tg_v, tb_v) in targets.items():
                        cur = self._cur[k]
                        cur[0] += (tr_v - cur[0]) * alpha
                        cur[1] += (tg_v - cur[1]) * alpha
                        cur[2] += (tb_v - cur[2]) * alpha
                        payload[k] = adjust_rgb_color(
                            cur[0], cur[1], cur[2], saturation, brightness, night_warm
                        )

                    self.colors_sampled.emit(payload)

                    elapsed = time.perf_counter() - t_start
                    wait_s = (1.0 / fps) - elapsed
                    if wait_s > 0:
                        self._stop_event.wait(wait_s)
        except Exception as exc:
            if not self._stop_event.is_set():
                self.error_occurred.emit(str(exc))


class MusicAudioWorker(QThread):
    """
    Reads live Windows master & stereo channel peak levels via Core Audio
    (pycaw IAudioMeterInformation). Strictly scopes COM initialization inside
    the worker thread and uses threading.Event for instant shutdown.
    """

    audio_sampled = Signal(float, float, float, bool)  # mono, left, right, is_beat
    error_occurred = Signal(str)

    def __init__(self, settings: MMTMSettings) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._sensitivity = settings.music_sensitivity
        self._smoothing = settings.smoothing
        self._noise_gate = settings.vu_noise_gate
        self._decay = settings.vu_decay
        self._stereo_unsupported = False

    def update_live_settings(self, settings: MMTMSettings) -> None:
        with self._lock:
            self._sensitivity = settings.music_sensitivity
            self._smoothing = settings.smoothing
            self._noise_gate = settings.vu_noise_gate
            self._decay = settings.vu_decay

    def stop_sampling(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        if not IS_WINDOWS:
            t = 0.0
            while not self._stop_event.is_set():
                l_val = 0.48 + 0.42 * math.sin(t)
                r_val = 0.48 + 0.42 * math.sin(t + 0.6)
                m_val = (l_val + r_val) * 0.5
                self.audio_sampled.emit(m_val, l_val, r_val, math.sin(t) > 0.92)
                t += 0.22
                self._stop_event.wait(0.03)
            return

        co_initialized = False
        meter = None
        try:
            import comtypes
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioMeterInformation

            comtypes.CoInitialize()
            co_initialized = True

            devices = AudioUtilities.GetSpeakers()
            target = getattr(devices, "_dev", devices)
            interface = target.Activate(IAudioMeterInformation._iid_, CLSCTX_ALL, None)
            meter = cast(interface, POINTER(IAudioMeterInformation))

            sm_l = sm_r = 0.0
            avg_level = 0.05
            last_beat = 0.0

            while not self._stop_event.is_set():
                t_start = time.perf_counter()
                with self._lock:
                    sens = self._sensitivity / 100.0
                    gate = self._noise_gate / 100.0
                    decay_factor = max(0.06, 1.0 - (self._decay / 105.0))

                raw_mono = float(meter.GetPeakValue())
                if not math.isfinite(raw_mono):
                    raw_mono = 0.0
                raw_mono = max(0.0, min(1.0, raw_mono))
                raw_l, raw_r = raw_mono, raw_mono
                if not getattr(self, "_stereo_unsupported", False):
                    try:
                        ch_count = int(meter.GetMeteringChannelCount())
                        if ch_count >= 2:
                            buf = (c_float * ch_count)()
                            res = meter.GetChannelsPeakValues(ch_count, buf)
                            if isinstance(res, (tuple, list)) and len(res) >= 2:
                                cand_l, cand_r = float(res[0]), float(res[1])
                            else:
                                cand_l, cand_r = float(buf[0]), float(buf[1])
                            if math.isfinite(cand_l) and math.isfinite(cand_r):
                                raw_l = max(0.0, min(1.0, cand_l))
                                raw_r = max(0.0, min(1.0, cand_r))
                    except Exception:
                        # Fall back permanently to stable GetPeakValue() if driver/pycaw
                        # rejects per-channel metering to avoid repeated COM errors.
                        self._stereo_unsupported = True

                # Noise gate
                raw_l = 0.0 if raw_l < gate else min(1.0, raw_l * sens)
                raw_r = 0.0 if raw_r < gate else min(1.0, raw_r * sens)

                # Fast attack, configurable decay
                sm_l += (raw_l - sm_l) * (0.72 if raw_l > sm_l else decay_factor)
                sm_r += (raw_r - sm_r) * (0.72 if raw_r > sm_r else decay_factor)
                mono = max(sm_l, sm_r)

                is_beat = False
                if mono > max(0.14, avg_level * 1.40) and (t_start - last_beat) > 0.16:
                    is_beat = True
                    last_beat = t_start
                avg_level = avg_level * 0.92 + mono * 0.08

                self.audio_sampled.emit(
                    max(0.0, min(1.0, mono)),
                    max(0.0, min(1.0, sm_l)),
                    max(0.0, min(1.0, sm_r)),
                    is_beat,
                )

                elapsed = time.perf_counter() - t_start
                wait_s = (1.0 / 45.0) - elapsed
                if wait_s > 0:
                    self._stop_event.wait(wait_s)

        except ImportError:
            if not self._stop_event.is_set():
                self.error_occurred.emit(
                    "Audio modes require 'pycaw' and 'comtypes'.\n"
                    "Please run: pip install -r requirements.txt"
                )
        except Exception as exc:
            if not self._stop_event.is_set():
                self.error_occurred.emit(f"Audio metering error: {exc}")
        finally:
            meter = None
            if co_initialized:
                try:
                    import comtypes
                    comtypes.CoUninitialize()
                except Exception:
                    pass
