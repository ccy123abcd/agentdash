@echo off
chcp 65001 >nul
title Switch autostart back to AgentDash Python
cd /d "%~dp0..\.."

echo ============================================================
echo  Switch autostart: Rust --^> Python v1.67
echo ============================================================
echo.
echo This only changes HKCU Run entries for the NEXT LOGIN.
echo It restores AgentDash from AgentDashDisabledByRust and removes
echo the AgentDashRust autostart value. No files are deleted.
echo For an immediate switch, close the Rust tray and start Python
echo tray v2 manually.
echo.
pause

"%~dp0..\..\agentdash-rust.exe" --switch-python
echo.
pause
