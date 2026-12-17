@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
rem r0.21/r0.24: clean old Rust + legacy Python AgentDash. ASCII-only + CRLF (do not remove).
rem Kill Rust watchdog first, then all Rust server processes.
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.Name -eq 'agentdash-rust.exe' }; foreach ($p in $ws) { if ($p.CommandLine -like '*--watchdog-loop*') { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue } }" >nul 2>&1
ping -n 2 127.0.0.1 >nul
taskkill /IM agentdash-rust.exe /F >nul 2>&1
rem r0.24: stop legacy Python AgentDash (watchdog first, then tray/server/mic_worker/zoomcam).
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.Name -match '^pythonw?\.exe$' -and $_.CommandLine -match 'agentdash' } | Sort-Object { if ($_.CommandLine -match 'watchdog') { 0 } else { 1 } }; foreach ($p in $ws) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1
ping -n 2 127.0.0.1 >nul
rem r0.24: move legacy Python autostart values out of HKCU Run (backup saved first).
powershell -NoProfile -ExecutionPolicy Bypass -Command "$k='HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'; $bk=Join-Path $env:LOCALAPPDATA 'AgentDashRust\legacy-run-backup.reg'; if (Test-Path $k) { $p=Get-ItemProperty -Path $k; $legacy=@($p.PSObject.Properties | Where-Object { $_.Name -notmatch '^PS' -and $_.Name -ne 'AgentDashRust' -and ([string]$_.Value) -match 'agentdash' }); if ($legacy.Count -gt 0) { New-Item -ItemType Directory -Force -Path (Split-Path $bk) | Out-Null; & reg.exe export 'HKCU\Software\Microsoft\Windows\CurrentVersion\Run' $bk /y | Out-Null; foreach ($x in $legacy) { Remove-ItemProperty -Path $k -Name $x.Name -ErrorAction SilentlyContinue } } }" >nul 2>&1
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
