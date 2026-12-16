@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
rem r0.20: 升级前干净清理旧进程，避免 watchdog 抢回端口导致 10048。
rem 顺序：先杀 --watchdog-loop（它会每10s探活拉起 server），再杀其余 server，最后循环确认端口释放。
rem 不含任何本机绝对路径，可随包分发。

rem 1) 先结束 watchdog：按命令行匹配 --watchdog-loop，只杀这类进程
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ws = Get-CimInstance Win32_Process -Filter \"name='agentdash-rust.exe'\" -ErrorAction SilentlyContinue; ^
   foreach ($p in $ws) { if ($p.CommandLine -like '*--watchdog-loop*') { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue } }" >nul 2>&1

rem 2) 短暂等待，让 watchdog 彻底退出，避免它又拉起 server
ping -n 2 127.0.0.1 >nul

rem 3) 结束剩下的全部 agentdash-rust.exe（server 等）
taskkill /IM agentdash-rust.exe /F >nul 2>&1

rem 4) 循环确认端口释放，最多约 5 秒；独立包默认 cam/mic 是 18868/18869，
rem    本机测试 launcher 覆盖成 8868/8869，两边都查；UDP 8866 也一起查。
set /a TRY=0
:checkport
set FREE=1
for %%P in (18865 8868 8869 18868 18869) do (
  netstat -ano -p tcp | findstr /c:"LISTENING" | findstr /c:":%%P " >nul 2>&1 && set FREE=0
)
netstat -ano -p udp | findstr /c:":8866 " >nul 2>&1 && set FREE=0
if "!FREE!"=="1" goto done
set /a TRY+=1
if %TRY% GEQ 10 goto done
ping -n 1 127.0.0.1 >nul
goto checkport
:done
exit /b 0
