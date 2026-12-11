# Windows Multi-Monitor Theater Mode (MMTM)

**Author:** Gemini  
**Version:** 0.2.2  

**Windows Multi-Monitor Theater Mode (MMTM)** is a Windows desktop utility that turns a multi-monitor setup into a focused theater or music-reactive lighting experience. It samples the center section of pixels on your chosen **Theater** monitor—or pulses to live Windows audio in **Music Mode**—and casts a smooth, borderless fullscreen overlay onto your selected **Diffused** monitors.

## Features

- **Monitor Role Selection**: Lists every active Windows display with its Windows device name (`DISPLAY1`, `DISPLAY2`, etc.), EDID monitor model name, and current resolution/refresh rate, with **Theater** and **Diffused** checkboxes for each monitor.
- **Theater Mode (Screen Sampling)**: Samples the center section of pixels on the Theater monitor and smoothly diffuses ambient color across selected Diffused monitors using *Ambient Edge Wash*, *Soft Radial Glow*, or *Solid Diffused* styles.
- **Music Mode (Audio Reactive)**: Listens to live Windows master audio output via Core Audio (`pycaw`) and pulses diffused colors with volume changes and beat transients across six creative patterns:
  - *Random Bright Pulse*
  - *Rainbow Wave*
  - *Color Rain*
  - *Solid Color Pulse* (with custom color picker)
  - *Aurora Drift*
  - *Beat Strobe Burst*
- **On-the-Fly Corner Toggle**: Displays a compact **Diffused: ON / OFF** pill toggle in the lower-right corner of each Diffused monitor so you can disable or re-enable an individual monitor's overlay at any time without stopping.
- **Custom Taskbar & Title Bar Icon + Single-Instance Guard**: Uses `mmtm.ico` for the title bar, taskbar, and system tray (via `SetCurrentProcessExplicitAppUserModelID`), and detects if MMTM is already running with a 10-second auto-closing notice dialog.
- **Windows Accent Color Theme**: Reads your active Microsoft Windows accent color from DWM/Registry and styles the main window and Windows 11 title bar to match.
- **Persistent Settings**: Automatically saves and restores all selections, sliders, and options in `%LOCALAPPDATA%\MMTM\settings.json`, with a **Restore Defaults** button for sliders.

## Installation

1. Install **Python 3.10+** on Windows.
2. Install the required packages:

   ```powershell
   pip install -r requirements.txt
   ```

## Usage

- **Silent Launch (Recommended)**: Double-click `start_mmtm.cmd` in the same folder as `mmtm.py` and `mmtm.ico` to launch silently via `pythonw.exe` with no console window.
- **Command Line**:

  ```powershell
  python .\mmtm.py
  ```
