#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""构建 AgentDash Rust 正式版 Setup 安装器（Inno Setup 6）。

用法：
  runtime/python/python.exe rust/tools/build_setup.py [--version r0.28] [--zip path]

流程：
  1. 读 rust/VERSION（或 --version），找到 rust/dist/AgentDash-Rust-<ver>.zip；
  2. 解压到 installer/staged-rust-<ver>/（zip 自带顶层 AgentDash-Rust-<ver>/）；
  3. 生成 installer/AgentDash-Rust-Setup-<ver>.iss；
  4. 调 ISCC.exe 编译出 installer/output/AgentDash-Rust-Setup-<ver>.exe。

安装器行为：装到 %LOCALAPPDATA%\\AgentDashRust\\AgentDash-Rust，创建桌面/开始菜单
「AgentDash 灵枢」快捷方式（图标 dashboard/agent.ico），可选开机自启（默认不勾），
升级前只停安装目录下的 agentdash-rust.exe，不碰用户其它进程。
"""
import argparse
import os
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RUST = os.path.join(ROOT, "rust")
INSTALLER = os.path.join(ROOT, "installer")
ISCC = r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"

ISS_TEMPLATE = r'''; AgentDash 灵枢 Rust 版安装器（自动生成，请勿手改）
; 由 rust/tools/build_setup.py 生成；源包 rust/dist/AgentDash-Rust-{#MyAppVersion}.zip
#define MyAppName "AgentDash"
#define MyAppNameZh "AgentDash 灵枢"
#define MyAppVersion "__VERSION__"
#define MyAppPublisher "AgentDash"
#define MyAppURL "https://aivaultpro.com/agentdash.html"
#define MyExeName "AgentDash-Rust-Setup-__VERSION__"
#define SourceDir "staged-rust-__VERSION__"

[Setup]
AppId={{A3F5B2C1-7D4E-4A9B-8C6D-2E1F0A9B7C3D}
AppName={#MyAppNameZh}
AppVersion={#MyAppVersion}
AppVerName={#MyAppNameZh} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
; r0.45：每次安装都显示「选择安装位置」页，让用户自己选盘符/目录，不再默认塞 C 盘。
; DisableDirPage=no 强制出页；保留 UsePreviousAppDir 默认值，升级时预填上次目录但仍可读改。
; 就地更新走 {app} 变量，会跟随用户选的目录；防火墙规则按端口不按路径，不受影响。
DefaultDirName={localappdata}\AgentDashRust\AgentDash-Rust
DisableDirPage=no
DefaultGroupName={#MyAppNameZh}
UninstallDisplayIcon={app}\dashboard\agent.ico
UninstallDisplayName={#MyAppNameZh} {#MyAppVersion}
OutputDir=output
OutputBaseFilename={#MyExeName}
SetupIconFile=..\dashboard\agent.ico
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
DisableProgramGroupPage=yes
LicenseFile=EULA.txt
; Rust 版安装到用户目录，不需要管理员权限；驱动安装由首启 install_deps.bat 按需 UAC。
PrivilegesRequired=lowest
DirExistsWarning=no
AllowNoIcons=yes
CloseApplications=no
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "autostart"; Description: "Run AgentDash at Windows startup / 开机自启 AgentDash"; GroupDescription: "Options / 选项"; Flags: unchecked

[Files]
; r0.36：运行态文件（本机 token / 配对 / Pro 授权）覆盖安装时必须保留，绝不被包内空模板覆盖。
; 主通配符先用 Excludes 排除它们，再单独用 onlyifdoesntexist 安装（首次装上有模板，升级不覆盖）。
Source: "{#SourceDir}\AgentDash-Rust-{#MyAppVersion}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "dashboard\apps.json,dashboard\license_state.json,dashboard\license_state.json.bak,dashboard\device_id.json,dashboard\usage.jsonl,dashboard\usage.state.json"
Source: "{#SourceDir}\AgentDash-Rust-{#MyAppVersion}\dashboard\apps.json"; DestDir: "{app}\dashboard"; Flags: onlyifdoesntexist
Source: "EULA.txt"; DestDir: "{app}"; DestName: "EULA.txt"; Flags: ignoreversion

[Icons]
; r0.30：无窗口启动（wscript 运行 start-hidden.vbs），不再弹黑色命令行窗口。
Name: "{group}\{#MyAppNameZh}"; Filename: "{sys}\wscript.exe"; Parameters: """{app}\start-hidden.vbs"""; WorkingDir: "{app}"; IconFilename: "{app}\dashboard\agent.ico"
Name: "{group}\Uninstall {#MyAppNameZh}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppNameZh}"; Filename: "{sys}\wscript.exe"; Parameters: """{app}\start-hidden.vbs"""; WorkingDir: "{app}"; IconFilename: "{app}\dashboard\agent.ico"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "AgentDashRust"; ValueData: """{sys}\wscript.exe"" ""{app}\start-hidden.vbs"""; Tasks: autostart; Flags: uninsdeletevalue

[Run]
; r0.42：安装时预置 AgentDash 端口放行规则（TCP 18865/8868/8869 + UDP 8866），
; 脚本先读现有规则，缺了才弹一次 UAC；用户取消不阻塞后续启动。
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\tools\ensure_firewall.ps1"""; StatusMsg: "Configuring Windows Firewall..."; Flags: runhidden
Filename: "{sys}\wscript.exe"; Parameters: """{app}\start-hidden.vbs"""; WorkingDir: "{app}"; Description: "Launch AgentDash / 启动 AgentDash"; Flags: nowait postinstall skipifsilent runasoriginaluser

[UninstallDelete]
Type: filesandordirs; Name: "{app}\logs"
Type: files; Name: "{app}\dashboard\apps.json"
Type: files; Name: "{app}\dashboard\license_state.json"
Type: files; Name: "{app}\dashboard\license_state.json.bak"
Type: filesandordirs; Name: "{app}\dashboard\__pycache__"
Type: filesandordirs; Name: "{app}\zoomcam\__pycache__"

[Code]
function StopOldAgentDash(): Boolean;
var
  Script, Ps1, Args, AppDir: String;
  Code: Integer;
begin
  Result := True;
  AppDir := ExpandConstant('{app}');
  if not DirExists(AppDir) then
    Exit;

  Script :=
    'param([string]$Root)' + #13#10 +
    '$ErrorActionPreference = ''SilentlyContinue'';' + #13#10 +
    '$r = $Root.TrimEnd([char]92).ToLower() + [char]92' + #13#10 +
    'function Get-T { Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.ToLower().StartsWith($r) } }' + #13#10 +
    'foreach ($p in (Get-T | Where-Object { $_.CommandLine -match ''watchdog'' })) { Stop-Process -Id $p.ProcessId -Force }' + #13#10 +
    'Start-Sleep -Milliseconds 400' + #13#10 +
    'foreach ($p in (Get-T)) { Stop-Process -Id $p.ProcessId -Force }' + #13#10 +
    'for ($i = 0; $i -lt 24; $i++) {' + #13#10 +
    '  Start-Sleep -Milliseconds 250' + #13#10 +
    '  if (-not (Get-T)) { break }' + #13#10 +
    '  foreach ($p in (Get-T)) { Stop-Process -Id $p.ProcessId -Force }' + #13#10 +
    '}' + #13#10 +
    'if (Get-T) { exit 1 }' + #13#10 +
    'exit 0' + #13#10;

  Ps1 := ExpandConstant('{tmp}\agentdash_stop_old.ps1');
  if not SaveStringToFile(Ps1, Script, False) then
    Exit;

  Args := '-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File "' +
          Ps1 + '" "' + AppDir + '"';
  if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), Args, '',
              SW_HIDE, ewWaitUntilTerminated, Code) then
    Exit;
  Result := (Code = 0);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if not StopOldAgentDash() then
    Result := 'AgentDash 旧版进程没能自动停掉，请先从托盘退出 AgentDash 再继续安装。';
end;
'''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default="")
    ap.add_argument("--zip", default="")
    args = ap.parse_args()
    version = args.version.strip() or open(os.path.join(RUST, "VERSION"), encoding="utf-8").read().strip()
    zip_path = args.zip or os.path.join(RUST, "dist", "AgentDash-Rust-%s.zip" % version)
    if not os.path.isfile(zip_path):
        raise SystemExit("zip missing: " + zip_path)
    if not os.path.isfile(ISCC):
        raise SystemExit("ISCC not found: " + ISCC)

    staged = os.path.join(INSTALLER, "staged-rust-%s" % version)
    if os.path.isdir(staged):
        shutil.rmtree(staged)
    os.makedirs(staged)
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(staged)
    src_root = os.path.join(staged, "AgentDash-Rust-%s" % version)
    if not os.path.isfile(os.path.join(src_root, "agentdash-rust.exe")):
        raise SystemExit("staged package incomplete: " + src_root)

    iss_path = os.path.join(INSTALLER, "AgentDash-Rust-Setup-%s.iss" % version)
    text = ISS_TEMPLATE.replace("__VERSION__", version)
    with open(iss_path, "w", encoding="utf-8-sig", newline="\r\n") as f:
        f.write(text)

    out_dir = os.path.join(INSTALLER, "output")
    os.makedirs(out_dir, exist_ok=True)
    p = subprocess.run([ISCC, iss_path], cwd=INSTALLER, capture_output=True, text=True, timeout=900)
    tail = "\n".join((p.stdout + p.stderr).strip().splitlines()[-12:])
    print(tail)
    if p.returncode != 0:
        raise SystemExit("ISCC failed rc=%d" % p.returncode)
    out_exe = os.path.join(out_dir, "AgentDash-Rust-Setup-%s.exe" % version)
    if not os.path.isfile(out_exe):
        raise SystemExit("setup exe missing: " + out_exe)
    print("SETUP=%s" % out_exe)
    print("SETUP_BYTES=%d" % os.path.getsize(out_exe))


if __name__ == "__main__":
    main()
