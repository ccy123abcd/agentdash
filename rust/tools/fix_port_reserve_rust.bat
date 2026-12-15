@echo off
chcp 65001 >nul
setlocal EnableExtensions

REM AgentDash Rust validation build - port reservation fix.
REM Applies to independent Rust ports 18865 / 18868 / 18869.
REM Python production ports 8865 / 8868 / 8869 are NOT touched by this script.
REM Launch from the Rust tray menu (runas); UAC prompt is expected.

net session >nul 2>&1
if errorlevel 1 (
    echo Requesting administrator privileges. Please click Yes in the UAC prompt...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

echo.
echo ============================================================
echo   AgentDash Rust - fix Windows reserved ports
echo ============================================================
echo.

echo [1/4] Dynamic port range before:
netsh int ipv4 show dynamicport tcp
echo.
echo [2/4] Reserved ranges before (18865 / 18868 / 18869 must not be inside):
netsh int ipv4 show excludedportrange protocol=tcp

echo.
echo [3/4] Restore Windows default dynamic range 49152-65535, then restart winnat...
netsh int ipv4 set dynamicport tcp start=49152 num=16384
if errorlevel 1 (
    echo [ERROR] Failed to change dynamic port range.
    pause
    exit /b 1
)
net stop winnat /y >nul 2>&1
net start winnat >nul 2>&1

echo.
echo [4/4] Reserved ranges after:
netsh int ipv4 show excludedportrange protocol=tcp
echo.
echo Done. Restart the Rust validation build and check ports 18865/18868/18869.
echo If still reserved, reboot once (reservations are recomputed at boot).
echo.
pause
