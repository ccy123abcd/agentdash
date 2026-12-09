@echo off
chcp 65001 >nul
setlocal EnableExtensions

REM ============================================================================
REM  AgentDash 端口保留修复（v1.50）
REM
REM  症状：8865/8866/8868/8869 被 Windows 划进 Hyper-V/WSL 的保留端口段，
REM        bind 报 WinError 10013，看板起不来、手机连不上。
REM  根因：本机动态端口范围被设成 1024-15000，保留段 8806-9405 正好吞掉
REM        AgentDash 的四个端口。（同机 adb 的 5037 也被 4990-5089 吞过，
REM        那次靠改端口绕开；8865 被手机 APK 写死，只能从系统侧解决。）
REM  修复：把动态端口范围恢复 Windows 默认 49152-65535，
REM        再重启 winnat 让保留段立即重算 —— 不用重启电脑。
REM
REM  运行：直接双击本文件，弹 UAC 点"是"即可。
REM ============================================================================

REM --- 0. 自动提权（双击即可，不用右键） ---
net session >nul 2>&1
if errorlevel 1 (
    echo 正在请求管理员权限，请在弹出的窗口点"是"...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

echo.
echo ============================================================
echo   AgentDash 端口保留修复
echo ============================================================
echo.

echo [1/5] 管理员权限 OK
echo.

echo [2/5] 修复前的动态端口范围：
netsh int ipv4 show dynamicport tcp
echo.
echo       修复前的保留段（8865 在里面就是要修）：
netsh int ipv4 show excludedportrange protocol=tcp

echo.
echo [3/5] 把动态端口范围恢复为默认 49152-65535 ...
netsh int ipv4 set dynamicport tcp start=49152 num=16384
if errorlevel 1 (
    echo [错误] 修改失败，请把上面的输出发给维护者。
    echo.
    pause
    exit /b 1
)

echo.
echo [4/5] 重启 winnat 让保留段立即重算（约 5-10 秒，网络会闪一下）...
net stop winnat /y >nul 2>&1
net start winnat >nul 2>&1

echo.
echo [5/5] 修复后的保留段（8865 不在任何段内 = 成功）：
netsh int ipv4 show excludedportrange protocol=tcp

echo.
echo ============================================================
echo   验证 8865 能否绑定...
powershell -NoProfile -Command "try { $l=[System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Any,8865); $l.Start(); $l.Stop(); Write-Host '  8865 可以绑定了 - 修复成功' -ForegroundColor Green } catch { Write-Host ('  8865 仍被占用: ' + $_.Exception.Message) -ForegroundColor Yellow; Write-Host '  请重启电脑后再试一次' }"
echo ============================================================
echo.
echo 如果显示"修复成功"：
echo   回到桌面双击「启动托盘v2.bat」，看板就会起来，手机也能连上。
echo 如果仍失败：
echo   重启一次电脑（保留段是开机分配的，重启必重算），然后直接启动托盘即可。
echo.
pause
