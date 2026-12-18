@echo off
chcp 65001 >nul
setlocal
rem r0.25: create Desktop + Start Menu shortcuts with the AgentDash app icon.
rem r0.30: target hidden VBS launcher (no black console window); fallback to bat if VBS missing.
rem Only creates missing shortcuts; existing ones are left untouched.
set ROOT=%~dp0..\..
powershell -NoProfile -ExecutionPolicy Bypass -Command "$root=(Resolve-Path (Join-Path $env:ROOT '.')).Path; $lnkName='AgentDash '+[char]0x7075+[char]0x67A2+'.lnk'; $hidden=Join-Path $root 'start-hidden.vbs'; $target=Join-Path $root 'start-rust-test.bat'; if (-not (Test-Path $target)) { $target=Join-Path $root (([char]0x542f+[char]0x52a8)+'AgentDash.bat') }; if (Test-Path $hidden) { $args='"'+$hidden+'"'; $target=Join-Path $env:SystemRoot ('System32'+[char]92+'w'+'script.exe') } else { $args='' }; $icon=Join-Path $root 'dashboard\agent.ico'; $dir=$env:AGENTDASH_SHORTCUT_DIR; if ($dir) { $paths=@((Join-Path $dir $lnkName)) } else { $paths=@((Join-Path ([Environment]::GetFolderPath('Desktop')) $lnkName),(Join-Path ([Environment]::GetFolderPath('Programs')) $lnkName)) }; $ws=New-Object -ComObject WScript.Shell; foreach ($p in $paths) { if (-not (Test-Path $p)) { $s=$ws.CreateShortcut($p); $s.TargetPath=$target; $s.Arguments=$args; $s.WorkingDirectory=$root; $s.IconLocation=$icon+',0'; $s.Description='AgentDash'; $s.WindowStyle=1; $s.Save(); Write-Host ('Created shortcut: '+$p) } }"
endlocal
