@echo off
rem ============================================================
rem  AGENT Dashboard - tray v2 launcher (pure Win32 tray)
rem  ASCII only on purpose: cmd.exe reads .bat in the OEM
rem  codepage (936 here), so non-ASCII bytes would be garbled.
rem ============================================================
cd /d "%~dp0"

if not exist "runtime\python\pythonw.exe" (
    echo [ERROR] runtime\python\pythonw.exe not found
    pause
    exit /b 1
)
if not exist "dashboard\tray_v2.py" (
    echo [ERROR] dashboard\tray_v2.py not found
    pause
    exit /b 1
)

start "" "runtime\python\pythonw.exe" "dashboard\tray_v2.py"
exit /b 0
