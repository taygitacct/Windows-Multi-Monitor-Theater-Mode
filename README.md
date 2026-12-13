# Windows Multi-Monitor Theater Mode (MMTM)

A lightweight Windows desktop utility that keeps your focus on a single **Theater** monitor while casting borderless, always-on-top diffused ambient color overlays and audio-reactive visualizations onto your surrounding **Diffused** monitors.

**Current Version:** `v0.3.0`  
**Author:** Gemini

---

## Features

### Theater Mode (Screen)
- **Diffusion Styles:** Ambient Edge Wash (default), Soft Radial Glow, and Solid Diffused
- **Outward-Cast Mirroring:** Casts light outward from your main screen across multi-monitor setups (`>[diff]-[Main]-[diff]<`) with per-monitor orientation (`Normal`, `Left of Main`, `Right of Main`, `Top`, `Bottom`)
- **All-Toggleable Sampling Options:**
  - **Letterbox Auto-Crop** — trims black bars on 21:9 and 4:3 content
  - **5-Point Multi-Zone Sampling** — blends the 4 corners while heavily favoring the center selection
  - **Night / Warm Tint Filter** — softens blue light for late-night viewing
- **Per-Monitor Overrides:** Independent brightness and opacity sliders for each diffused monitor

### Music Mode (Audio)
20 audio-reactive visualizations powered by live Windows Core Audio metering (`pycaw` / `comtypes`), with an optional live center-diffused Theater monitor background:
- **Classic & Ambient:** Random Bright Pulse, Rainbow Wave, Color Rain, Solid Color Pulse (with color picker), Aurora Drift, Beat Strobe Burst
- **Abstract:** Plasma / Liquid Lava, Kaleidoscope / Geometric Pulse, Nebula / Starfield, Ripple Waves
- **Volume-Reactive Particles:** Fireflies, Floating Embers
- **Fractals & Vortex:** Fractal Blossom, Sierpinski Echo, Spiral Vortex
- **Animated Spirals (GPU-Accelerated):** Hypnotic Pinwheel Spiral, Double Helix Spiral, Logarithmic Ribbon Spiral, Concentric Twist Tunnel, Square Vortex Spiral

### VU Meter Mode (Audio)
Live stereo L/R audio metering rendered over your live center-diffused Theater background (with optional dark backing):
- **Styles:** Segmented LED Bars, Smooth Gradient Ribbon, Center-Out Dual Bar, Circular / Arc Meter, VU Color Rain, plus all 5 GPU-accelerated Animated Spirals
- **Orientations:** Vertical, Horizontal, Mirrored Outward
- **Gradients:** Classic (Green→Yellow→Red), Neon Synthwave, Ice Blue→White, Monochrome Accent, Match Theater Color
- **Controls:** Bar count, bar gap, peak hold duration, decay speed, stereo L/R toggle, and noise gate

### Shared Spiral Color Palettes & Hybrid GPU Rendering
Automatically available whenever any spiral pattern or style is selected:
- **10 Palettes:** Classic B&W, Rainbow, Neon Synthwave, Pastels, Watercolor, Fire & Ember, Ocean Abyss, Aurora Borealis, Sunset Vapor, and Match Theater Color
- **Hybrid GPU/CPU Engine:** Uses a built-in `QOpenGLWidget` + GLSL fragment shader (`mmtm/spiral_gl.py`) for near-zero CPU usage at 4K 60 FPS with live twist, zoom, and smooth anti-aliasing. If OpenGL is unavailable or fails to initialize, it automatically falls back to a cached `QPixmap` rotator (`mmtm/patterns.py`) with zero crashes.

### Workflow & System Integration
- **Presets:** Built-in *Movies*, *Gaming*, *Late Night*, and *Party* presets, plus Save / Delete for custom presets
- **Global Hotkeys:**
  - `Ctrl+Alt+T` — Toggle active mode on/off
  - `Ctrl+Alt+M` — Cycle active mode (Theater / Music / VU)
  - `Ctrl+Alt+Right` — Cycle pattern or style within the current mode
- **System Tray & Single Instance:** Silent tray **Stop** (does not reopen the main window), single-instance Windows mutex, custom `mmtm.ico` title bar / taskbar / tray icon, and automatic display hot-plug refresh
- **Windows Startup:** Optional *Start w/ Windows* registry toggle
- **Settings Persistence:** Saved atomically to `%LOCALAPPDATA%\MMTM\settings.json`

---

## Project Structure

```text
MMTM/
├── mmtm.py              # Thin launcher entry point
├── mmtm/
│   ├── __init__.py      # App metadata & version (0.3.0)
│   ├── config.py        # Settings dataclass, presets, constants, JSON persistence
│   ├── win32_utils.py   # DPI, mutex, registry autostart, DWM accent, icons, hotkeys, monitors
│   ├── workers.py       # Screen sampler & Core Audio metering threads
│   ├── spiral_gl.py     # GPU GLSL fragment shader widget for spiral patterns
│   ├── patterns.py      # Theater, Music (20), VU (10), and cached QPixmap spiral fallback
│   ├── overlays.py      # Borderless overlay window & floating corner toggle pill
│   └── ui.py            # Main window, monitor rows, presets, system tray, dialogs
├── mmtm.ico
├── requirements.txt
├── start_mmtm.cmd
├── CHANGELOG.md
└── README.md
```

---

## Requirements & Installation

- Windows 10 / 11
- Python 3.10+

```powershell
pip install -r requirements.txt
python .\mmtm.py
```

### Dependencies (`requirements.txt`)
- `PySide6>=6.6.0` (includes `QtOpenGL` & `QtOpenGLWidgets` — no extra GPU packages required)
- `mss>=9.0.1`
- `numpy>=1.26.0`
- `pycaw>=20230407`
- `comtypes>=1.2.0`

---

## Building a Standalone `.exe`

Package the modular project into a single-file Windows executable with PyInstaller:

```powershell
pyinstaller --noconfirm --onefile --windowed --icon=mmtm.ico --add-data "mmtm.ico;." --name "MMTM" mmtm.py
```

---

## Default Settings

- **Auto-minimize on Start:** Off
- **Hide cursor on diffused monitors:** Off
- **Minimize to system tray:** On
- **Default Theater style:** Ambient Edge Wash
- **Restore Defaults button:** Resets sliders only without clearing monitor selections or toggles

---

## Credits

Created by **Gemini**.
