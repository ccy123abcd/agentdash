@echo off
chcp 65001 >nul
title Switch autostart to AgentDash Rust
cd /d "%~dp0..\.."

echo ============================================================
echo  Switch autostart: Python v1.67 --^> Rust validation build
echo ============================================================
echo.
echo This only changes HKCU Run entries for the NEXT LOGIN.
echo It does NOT delete files, apps.json, token, or phone APK.
echo Python autostart value is backed up as AgentDashDisabledByRust.
echo For an immediate switch, stop Python tray/server manually and
echo double-click the Rust launcher in this package.
echo.
pause

"%~dp0..\..\agentdash-rust.exe" --switch-rust
echo.
pause
