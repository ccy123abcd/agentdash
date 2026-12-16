@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
rem r0.21: clean old Rust processes before upgrade. ASCII-only + CRLF (do not remove).
rem Kill watchdog first, then all server processes, then wait for ports to free.
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.Name -eq 'agentdash-rust.exe' }; foreach ($p in $ws) { if ($p.CommandLine -like '*--watchdog-loop*') { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue } }" >nul 2>&1
ping -n 2 127.0.0.1 >nul
taskkill /IM agentdash-rust.exe /F >nul 2>&1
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
