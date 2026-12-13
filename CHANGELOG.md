# Changelog

All notable changes to **Windows Multi-Monitor Theater Mode (MMTM)** are documented in this file.

## [0.3.0] — 2026-12-13

### Architecture & Performance
- **Modular Package Refactor:** Transitioned from the single-file `mmtm.py` layout to a thin launcher (`mmtm.py`) + modular `mmtm/` package (`config.py`, `win32_utils.py`, `workers.py`, `spiral_gl.py`, `patterns.py`, `overlays.py`, `ui.py`) while remaining compatible with PyInstaller `--onefile` builds.
- **Shared Render Clock:** Consolidated overlay animation onto a centralized `QTimer` for smoother frame pacing across multiple diffused displays.
- **Hybrid GPU Spiral Engine (`mmtm/spiral_gl.py` + `mmtm/patterns.py`):**
  - Added a `QOpenGLWidget` + GLSL fragment shader (built into `PySide6.QtOpenGLWidgets`, zero extra dependencies) that renders all 5 spiral styles and 10 palettes in a single GPU quad pass with live twist, zoom, and `smoothstep` anti-aliasing.
  - Added automatic fallback to a cached `640×640` `QPixmap` rotator (`_SPIRAL_PIXMAP_CACHE`) and cached palette stop lookup (`_PALETTE_STOPS_CACHE`) if OpenGL is unavailable or fails to initialize.

### Added
- **Theater Mode Enhancements (all toggleable):**
  - Outward-cast mirroring (`>[diff]-[Main]-[diff]<`) with per-monitor orientation (`Normal`, `Left of Main`, `Right of Main`, `Top`, `Bottom`).
  - Letterbox / black-bar auto-crop for 21:9 and 4:3 content.
  - 5-point multi-zone sampling (4 corners + center, heavily favoring center).
  - Night / warm tint filter.
- **Music Mode Expansion (20 total patterns):**
  - Live center-diffused Theater background toggle (used beneath Color Rain and abstract visualizations).
  - Abstract patterns: *Plasma / Liquid Lava*, *Kaleidoscope / Geometric Pulse*, *Nebula / Starfield*, *Ripple Waves*.
  - Volume-reactive particle patterns: *Fireflies*, *Floating Embers*.
  - Recursive fractal patterns: *Fractal Blossom*, *Sierpinski Echo*, *Spiral Vortex*.
- **VU Meter Mode (Audio):**
  - Full live audio metering rendered over the center-diffused Theater background with optional dark backing.
  - Orientations: *Vertical*, *Horizontal*, *Mirrored Outward*.
  - Styles: *Segmented LED Bars*, *Smooth Gradient Ribbon*, *Center-Out Dual Bar*, *Circular / Arc Meter*, *VU Color Rain*.
  - Gradient presets: *Classic (Green→Yellow→Red)*, *Neon Synthwave*, *Ice Blue→White*, *Monochrome Accent*, *Match Theater Color*.
  - Controls for bar count, bar gap, peak hold (ms), decay speed, stereo L/R mirroring, and noise gate.
- **Animated Spirals & Color Palettes (Music & VU Modes):**
  - Added 5 audio-reactive spiral types to both Music and VU modes: *Hypnotic Pinwheel Spiral*, *Double Helix Spiral*, *Logarithmic Ribbon Spiral*, *Concentric Twist Tunnel*, and *Square Vortex Spiral*.
  - Added shared **Spiral Colors** selector with 10 palettes: *Classic B&W*, *Rainbow*, *Neon Synthwave*, *Pastels*, *Watercolor*, *Fire & Ember*, *Ocean Abyss*, *Aurora Borealis*, *Sunset Vapor*, and *Match Theater Color*.
- **Main Program Features:**
  - Global hotkeys: `Ctrl+Alt+T` (toggle active mode), `Ctrl+Alt+M` (cycle mode), `Ctrl+Alt+Right` (cycle pattern/style).
  - Built-in presets (*Movies*, *Gaming*, *Late Night*, *Party*) plus custom Save / Delete.
  - Per-monitor brightness and opacity overrides.
  - Automatic display hot-plug refresh (`screenAdded` / `screenRemoved`).
  - *Start w/ Windows* registry toggle.
  - Atomic `.tmp` JSON settings persistence to `%LOCALAPPDATA%\MMTM\settings.json`.

### Fixed
- **High CPU Usage in Spiral Patterns:** Offloaded spiral rendering to the GPU via GLSL shaders with a fast cached `QPixmap` CPU fallback instead of recomputing and software-rasterizing hundreds of vector vertices every frame.
- **Slider Drag Crash:** Debounced settings writes with a 300 ms `QTimer` to prevent crashes and lag when dragging sliders rapidly.
- **Clean Exit & Memory Leaks:** Switched worker shutdown to `threading.Event.wait()`, strictly scoped COM teardown inside `MusicAudioWorker`, added `QApplication.quit()` on tray Exit, and ensured Windows mutex cleanup.
- **Silent System Tray Stop:** Selecting **Stop** from the system tray now stops overlays cleanly without restoring or opening the main window.
- **Missing `Signal` Import:** Added missing `Signal` import from `PySide6.QtCore` in `mmtm/ui.py`.
- **Hidden Dropdown Items:** Added `setMaxVisibleItems(...)` on the Music pattern, VU style, and Spiral palette combo boxes so all options display immediately without scrolling past Qt's default 10-item limit.
- **Theater → VU Mode Switch Crash:**
  - Passed an explicit `(ctypes.c_float * ch_count)()` buffer to `IAudioMeterInformation.GetChannelsPeakValues` with `math.isfinite` validation and permanent fallback to `GetPeakValue()` if a driver rejects stereo metering.
  - Deferred active-mode restarts via `QTimer.singleShot(0, ...)` with re-entrancy guards so threads and overlays aren't torn down synchronously inside `QComboBox.currentTextChanged`.
  - Disconnected worker signals before stopping and retained any timed-out `QThread` in `_retired_threads` until `finished` fires.
  - Added zero-size and color-validity guards in `paintEvent` and `paint_vu_meter`.

## [0.2.2] — Earlier Release
- Single-file `mmtm.py` release prior to the modular `v0.3.0` split.
- Custom `mmtm.ico` title bar, taskbar, and system tray icon fixes via direct PNG-frame extraction and Win32 `LoadImageW` / `WM_SETICON` / `SetClassLongPtrW`.
- Widened, word-wrapped 10-second auto-closing *Already Running* single-instance dialog.
