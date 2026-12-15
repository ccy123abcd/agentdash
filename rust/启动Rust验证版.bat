@echo off
chcp 65001 >nul
cd /d "%~dp0"
for /f "usebackq delims=" %%v in ("%~dp0VERSION") do set VER=%%v
title AgentDash Rust %VER%

echo ============================================
echo   AgentDash Rust %VER%
echo   HTTP 18865 / cam 18868 / mic 18869
echo   Python production 8865 is untouched.
echo ============================================
echo.
set AGENTDASH_RUST_TRAY=1
echo Tray icon and watchdog are enabled.
echo Close this window to stop the Rust validation server.
echo.

start "" "http://127.0.0.1:18865"
"%~dp0target\release\agentdash-rust.exe"

echo.
echo Rust service stopped.
pause
