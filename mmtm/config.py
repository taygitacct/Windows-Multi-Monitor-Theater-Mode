"""Configuration, presets, constants, and JSON persistence for MMTM."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
from typing import Dict, List, Optional

from mmtm import APP_SHORT_NAME

MODES = [
    "Theater Mode (Screen)",
    "Music Mode (Audio)",
    "VU Meter Mode (Audio)",
]

THEATER_STYLES = [
    "Ambient Edge Wash",
    "Soft Radial Glow",
    "Solid Diffused",
]

ORIENTATIONS = [
    "Normal",
    "Left of Main",
    "Right of Main",
    "Top",
    "Bottom",
]

MUSIC_PATTERNS = [
    "Random Bright Pulse",
    "Rainbow Wave",
    "Color Rain",
    "Solid Color Pulse",
    "Aurora Drift",
    "Beat Strobe Burst",
    "Plasma / Liquid Lava",
    "Kaleidoscope / Geometric Pulse",
    "Nebula / Starfield",
    "Ripple Waves",
    "Fireflies",
    "Floating Embers",
    "Fractal Blossom",
    "Sierpinski Echo",
    "Spiral Vortex",
    "Hypnotic Pinwheel Spiral",
    "Double Helix Spiral",
    "Logarithmic Ribbon Spiral",
    "Concentric Twist Tunnel",
    "Square Vortex Spiral",
]

VU_STYLES = [
    "Segmented LED Bars",
    "Smooth Gradient Ribbon",
    "Center-Out Dual Bar",
    "Circular / Arc Meter",
    "VU Color Rain",
    "Hypnotic Pinwheel Spiral",
    "Double Helix Spiral",
    "Logarithmic Ribbon Spiral",
    "Concentric Twist Tunnel",
    "Square Vortex Spiral",
]

VU_ORIENTATIONS = [
    "Vertical",
    "Horizontal",
    "Mirrored Outward",
]

VU_GRADIENTS = [
    "Classic (Green→Yellow→Red)",
    "Neon Synthwave",
    "Ice Blue→White",
    "Monochrome Accent",
    "Match Theater Color",
]

SPIRAL_PALETTES = [
    "Classic B&W",
    "Rainbow",
    "Neon Synthwave",
    "Pastels",
    "Watercolor",
    "Fire & Ember",
    "Ocean Abyss",
    "Aurora Borealis",
    "Sunset Vapor",
    "Match Theater Color",
]

SPIRAL_STYLES = {
    "Hypnotic Pinwheel Spiral",
    "Double Helix Spiral",
    "Logarithmic Ribbon Spiral",
    "Concentric Twist Tunnel",
    "Square Vortex Spiral",
}

DEFAULT_SLIDER_VALUES = {
    "center_sample_percent": 40,
    "sample_fps": 30,
    "smoothing": 70,
    "overlay_opacity": 96,
    "brightness": 85,
    "saturation": 120,
    "music_sensitivity": 150,
    "vu_bar_count": 16,
    "vu_bar_gap": 4,
    "vu_peak_hold_ms": 600,
    "vu_decay": 65,
    "vu_noise_gate": 4,
    "spiral_speed": 100,
}

DEFAULT_PRESETS: Dict[str, dict] = {
    "Movies": {
        "mode": "Theater Mode (Screen)",
        "diffusion_style": "Ambient Edge Wash",
        "center_sample_percent": 40,
        "sample_fps": 24,
        "smoothing": 78,
        "overlay_opacity": 96,
        "brightness": 78,
        "saturation": 115,
        "letterbox_crop": True,
        "multi_zone_sampling": True,
        "night_warm_filter": False,
    },
    "Gaming": {
        "mode": "Theater Mode (Screen)",
        "diffusion_style": "Soft Radial Glow",
        "center_sample_percent": 45,
        "sample_fps": 45,
        "smoothing": 45,
        "overlay_opacity": 95,
        "brightness": 90,
        "saturation": 135,
        "letterbox_crop": False,
        "multi_zone_sampling": True,
        "night_warm_filter": False,
    },
    "Late Night": {
        "mode": "Theater Mode (Screen)",
        "diffusion_style": "Soft Radial Glow",
        "center_sample_percent": 50,
        "sample_fps": 15,
        "smoothing": 88,
        "overlay_opacity": 92,
        "brightness": 45,
        "saturation": 95,
        "letterbox_crop": True,
        "multi_zone_sampling": False,
        "night_warm_filter": True,
    },
    "Party": {
        "mode": "Music Mode (Audio)",
        "music_pattern": "Rainbow Wave",
        "sample_fps": 45,
        "smoothing": 40,
        "overlay_opacity": 96,
        "brightness": 100,
        "saturation": 155,
        "music_sensitivity": 180,
    },
}


def get_mmtm_data_dir() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
    mmtm_dir = base / APP_SHORT_NAME
    mmtm_dir.mkdir(parents=True, exist_ok=True)
    return mmtm_dir


def get_settings_path() -> Path:
    return get_mmtm_data_dir() / "settings.json"


@dataclass
class MMTMSettings:
    theater_monitor: Optional[str] = None
    diffused_monitors: List[str] = field(default_factory=list)
    monitor_orientations: Dict[str, str] = field(default_factory=dict)
    monitor_brightness: Dict[str, int] = field(default_factory=dict)  # % override (20..120)
    monitor_opacity: Dict[str, int] = field(default_factory=dict)     # % override (30..100)

    mode: str = "Theater Mode (Screen)"

    # Sampling & global appearance sliders
    sample_fps: int = DEFAULT_SLIDER_VALUES["sample_fps"]
    center_sample_percent: int = DEFAULT_SLIDER_VALUES["center_sample_percent"]
    smoothing: int = DEFAULT_SLIDER_VALUES["smoothing"]
    overlay_opacity: int = DEFAULT_SLIDER_VALUES["overlay_opacity"]
    brightness: int = DEFAULT_SLIDER_VALUES["brightness"]
    saturation: int = DEFAULT_SLIDER_VALUES["saturation"]

    # Theater mode options (all toggleable)
    diffusion_style: str = "Ambient Edge Wash"
    mirror_outward: bool = True
    letterbox_crop: bool = False
    multi_zone_sampling: bool = False
    night_warm_filter: bool = False

    # Music mode options
    music_pattern: str = "Random Bright Pulse"
    music_sensitivity: int = DEFAULT_SLIDER_VALUES["music_sensitivity"]
    music_solid_color: str = "#00B4FF"
    music_theater_bg: bool = True
    spiral_palette: str = "Classic B&W"
    spiral_speed: int = DEFAULT_SLIDER_VALUES["spiral_speed"]

    # VU Meter mode options
    vu_style: str = "Segmented LED Bars"
    vu_orientation: str = "Vertical"
    vu_gradient: str = "Classic (Green→Yellow→Red)"
    vu_bar_count: int = DEFAULT_SLIDER_VALUES["vu_bar_count"]
    vu_bar_gap: int = DEFAULT_SLIDER_VALUES["vu_bar_gap"]
    vu_peak_hold_ms: int = DEFAULT_SLIDER_VALUES["vu_peak_hold_ms"]
    vu_decay: int = DEFAULT_SLIDER_VALUES["vu_decay"]
    vu_noise_gate: int = DEFAULT_SLIDER_VALUES["vu_noise_gate"]
    vu_mirror_stereo: bool = True
    vu_dark_backing: bool = True

    # General app behavior
    hide_cursor_on_diffused: bool = False
    auto_minimize: bool = False
    minimize_to_tray: bool = True
    auto_start_windows: bool = False

    # User-saved presets
    custom_presets: Dict[str, dict] = field(default_factory=dict)

    @classmethod
    def load(cls) -> "MMTMSettings":
        path = get_settings_path()
        if not path.exists():
            return cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            valid_fields = set(cls.__dataclass_fields__.keys())
            filtered = {k: v for k, v in raw.items() if k in valid_fields}
            return cls(**filtered)
        except Exception:
            return cls()

    def save(self) -> None:
        path = get_settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        tmp_path.replace(path)

    def all_presets(self) -> Dict[str, dict]:
        merged = dict(DEFAULT_PRESETS)
        merged.update(self.custom_presets)
        return merged

    def export_preset_dict(self) -> dict:
        keys = [
            "mode",
            "diffusion_style",
            "mirror_outward",
            "letterbox_crop",
            "multi_zone_sampling",
            "night_warm_filter",
            "music_pattern",
            "music_sensitivity",
            "music_solid_color",
            "music_theater_bg",
            "spiral_palette",
            "spiral_speed",
            "vu_style",
            "vu_orientation",
            "vu_gradient",
            "vu_bar_count",
            "vu_bar_gap",
            "vu_peak_hold_ms",
            "vu_decay",
            "vu_noise_gate",
            "vu_mirror_stereo",
            "vu_dark_backing",
            "center_sample_percent",
            "sample_fps",
            "smoothing",
            "overlay_opacity",
            "brightness",
            "saturation",
        ]
        return {k: getattr(self, k) for k in keys}
