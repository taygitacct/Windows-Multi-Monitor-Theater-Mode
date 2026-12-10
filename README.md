# Windows Multi-Monitor Theater Mode (MMTM)

**Author:** Gemini  
**Version:** 0.1.0  

**Windows Multi-Monitor Theater Mode (MMTM)** is a Windows desktop utility that turns a multi-monitor setup into a focused theater experience. It samples the center section of pixels on your chosen **Theater** monitor in real time and casts a smooth, borderless fullscreen overlay of diffused ambient colors onto your selected **Diffused** monitors.

## Features

- **Monitor Role Selection**: Lists every active Windows display with its Windows device name (`DISPLAY1`, `DISPLAY2`, etc.), EDID monitor model name, and current resolution/refresh rate, with **Theater** and **Diffused** checkboxes for each monitor.
- **Borderless Fullscreen Diffused Overlays**: Covers selected Diffused monitors pixel-for-pixel using per-monitor DPI awareness and native `SetWindowPos` positioning.
- **On-the-Fly Corner Toggle**: Displays a compact **Diffused: ON / OFF** pill toggle in the lower-right corner of each Diffused monitor so you can disable or re-enable an individual monitor's overlay at any time without stopping Theater Mode.
- **Customizable Diffusion & Sampling**:
  - **Center Sample Area** (`10%–80%`, default `40%`), **Sample Rate** (`5–60 FPS`, default `20 FPS`), and **Color Smoothing** (`0%–95%`, default `70%`)
  - **Overlay Opacity** (`30%–100%`, default `96%`), **Overlay Brightness** (`20%–100%`, default `85%`), and **Color Saturation** (`50%–200%`, default `120%`)
  - **Restore Defaults**: One-click button to reset all sliders back to their original values without altering monitor selections or checkboxes
  - **Diffusion Styles**: *Ambient Edge Wash* (default), *Soft Radial Glow*, and *Solid Diffused*
- **Windows Accent Color Theme**: Reads your active Microsoft Windows accent color from DWM/Registry and styles the main application window and Windows 11 title bar to match.
- **System Tray & Window Controls**: Includes **Start Theater Mode** and **Stop Theater Mode** controls, **Minimize to system tray** (enabled by default), and optional **Auto-minimize on Start** and **Hide cursor on diffused monitors** toggles.
- **Persistent Settings**: Automatically saves and restores all monitor selections, slider values, and options in `%LOCALAPPDATA%\MMTM\settings.json`.

## Installation

1. Install **Python 3.10+** on Windows.
2. Install the required packages:

   ```powershell
   pip install -r requirements.txt
   ```

## Usage

- **Silent Launch (Recommended)**: Save `start_mmtm_cmd.txt` as `start_mmtm.cmd` in the same folder as `mmtm.py` and double-click it to launch the application silently via `pythonw.exe` with no console window.
- **Command Line**:

  ```powershell
  python .\mmtm.py
  ```

## Project Files

- `mmtm.py` — Main application source code
- `requirements.txt` — Python dependencies (`PySide6`, `mss`, `numpy`)
- `start_mmtm.cmd` — Silent Windows launcher script
- `README.md` — Project documentation
