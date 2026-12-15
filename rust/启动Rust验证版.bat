@echo off
chcp 65001 >nul
title AgentDash Rust 验证版 r0.01
cd /d "%~dp0"

echo ============================================
echo   AgentDash Rust 验证版 r0.01
echo   端口 18865（Python 正式版 8865 不受影响）
echo ============================================
echo.
echo 正在启动，请保持此窗口打开...
echo 浏览器会自动打开 http://127.0.0.1:18865
echo 关闭此窗口 = 停止 Rust 服务
echo.

start "" "http://127.0.0.1:18865"
"%~dp0target\release\agentdash-rust.exe"

echo.
echo Rust 服务已停止。
pause
