@echo off
chcp 65001 >nul
setlocal EnableExtensions

REM ============================================================================
REM  AgentDash 端口保留修复（v1.50）
REM
REM  症状：8865/8866/8868/8869 被 Windows 划进 Hyper-V/WSL 的保留端口段，
REM        bind 报 WinError 10013，看板起不来、手机连不上。
REM  根因：本机动态端口范围被设成 1024-15000（MaxUserPort=15000），
REM        保留段 8806-9405 正好吞掉 AgentDash 的四个端口。
REM  修复：把动态端口范围恢复 Windows 默认 49152-65535，
REM        保留段随之搬走，8865 永久可用。
REM
REM  运行：右键本文件 → 以管理员身份运行。需要重启电脑才彻底生效。
REM ============================================================================

echo.
echo ============================================================
echo   AgentDash 端口保留修复
echo ============================================================
echo.

REM --- 1. 管理员权限检查 ---
net session >nul 2>&1
if errorlevel 1 (
    echo [错误] 没有管理员权限。
    echo 请右键本文件，选择"以管理员身份运行"。
    echo.
    pause
    exit /b 1
)
echo [1/4] 管理员权限确认 OK

REM --- 2. 显示当前状态 ---
echo.
echo [2/4] 当前动态端口范围（TCP）：
netsh int ipv4 show dynamicport tcp
echo.
echo       当前保留段（关注是否覆盖 8865-8869）：
netsh int ipv4 show excludedportrange protocol=tcp

REM --- 3. 改回 Windows 默认动态端口范围 ---
echo.
echo [3/4] 正在把动态端口范围恢复为默认 49152-65535 ...
netsh int ipv4 set dynamicport tcp start=49152 num=16384
if errorlevel 1 (
    echo [错误] 修改失败。请把上面的输出发给维护者。
    echo.
    pause
    exit /b 1
)

REM --- 4. 显示修复后状态 ---
echo.
echo [4/4] 修复后动态端口范围（TCP）：
netsh int ipv4 show dynamicport tcp
echo.
echo       修复后保留段（8865 不在任何段内即成功）：
netsh int ipv4 show excludedportrange protocol=tcp

echo.
echo ============================================================
echo   完成。
echo.
echo   重要：端口保留是系统启动时分配的，请【重启电脑】后才会
echo         重新分配，8865 才会真正释放。重启后 AgentDash 会
echo         自动恢复，不用改任何代码，也不用重装 APK。
echo.
echo   验证（重启后）：
echo     netstat -ano ^| findstr :8865
echo     应看到 0.0.0.0:8865 LISTENING
echo ============================================================
echo.
pause
