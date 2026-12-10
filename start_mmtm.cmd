@echo off
setlocal
cd /d "%~dp0"

if exist "%~dp0.venv\Scripts\pythonw.exe" (
    start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0mmtm.py"
    exit /b 0
)

if exist "%~dp0venv\Scripts\pythonw.exe" (
    start "" "%~dp0venv\Scripts\pythonw.exe" "%~dp0mmtm.py"
    exit /b 0
)

where pythonw >nul 2>&1
if %errorlevel%==0 (
    start "" pythonw "%~dp0mmtm.py"
    exit /b 0
)

for /f "delims=" %%P in ('where python 2^>nul') do (
    set "PY_EXE=%%P"
    goto :found_py
)

:found_py
if defined PY_EXE (
    for %%D in ("%PY_EXE%") do set "PYW_EXE=%%~dpDpythonw.exe"
    if exist "%PYW_EXE%" (
        start "" "%PYW_EXE%" "%~dp0mmtm.py"
        exit /b 0
    )
)

echo Could not find pythonw.exe. Please ensure Python is installed and on your PATH.
pause
exit /b 1
