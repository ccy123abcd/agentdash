; AgentDash 灵枢 — 一键安装器 (Inno Setup 6)
; 用 ISCC 编译：ISCC.exe AgentDash-Setup-v1.61.iss
; 编译前先跑 runtime/python/python.exe installer/fetch_deps.py，
; 它会按固定版本 + 官方 SHA-256 下载 OBS 安装包和 VB-CABLE 官方原版驱动包到 deps/。
; SourceDir 默认是本脚本同级的 staged-v161/ 目录；把 AgentDash-PC-v1.61.zip
; 解压出的 AgentDash-v1.61/ 整个放到 staged-v161/ 下即可。
;
; 红线：默认装 %LOCALAPPDATA%\AgentDash（无空格/中文）；桌面+开始菜单+卸载；
; 快捷方式直指 pythonw.exe + dashboard\tray_v2.py，不经过 bat、不弹黑窗；
; 不默认开自启（给一个可选勾选框，默认不勾）；不打包任何 token/密钥。
;
; v1.08：新增 EULA 同意页（必须点 I accept 才能装）+ 包内附 EULA.txt。
; v1.09：兑换码系统（包内只有签名哈希清单+公钥，绝无明文码/私钥）。
; v1.10：机型自适应 / 协议版本门控 / APK 自更新；真实 token 不进包。
; v1.15：AI 审批弹窗 + AI 额度面板（用户自填 key）+ 硬件详情卡。
; v1.16~v1.20：hosts 并发崩溃修复 / 设置页分组 / i18n 热加载兜底 / keys 页双语 / 打包隐私审计。
; v1.40：内置 OBS Studio 官方安装包，装 AgentDash 时静默装虚拟摄像头驱动。
; v1.42：用户决定直接静默装 VB-CABLE（官网 licensing 页面允许 AS IS 嵌入 +
;        silent install 并署名；包内 readme 更严格，风险已由用户明确接受）。
;        官方驱动包不改不拆，只在临时目录解压后用 Win32 消息隐藏窗口并点 Install Driver。
; v1.47：只改版本号；安装逻辑相对 v1.43 一行未动。
; v1.61：升级不再弹「关闭应用程序」框。安装前先停掉**旧版 AgentDash 自己的**进程
;        （{app} 目录下的 pythonw/python/adb，先停看门狗再停其余），
;        CloseApplications=no 让 Inno 的 Restart Manager 提示彻底不出现；
;        装完直接把新版托盘拉起来（原用户身份，不带管理员令牌）。

#define MyAppName "AgentDash"
#define MyAppNameZh "AgentDash 灵枢"
#define MyAppVersion "1.61"
#define MyAppPublisher "AgentDash"
#define MyAppURL "https://aivaultpro.com/agentdash.html"
#define MyExeName "AgentDash-Setup-v1.61.exe"
#define MyEula "EULA.txt"
#define ObsInstaller "OBS-Studio-33.0.3-Windows-x64-Installer.exe"
#define VbCableZip "VBCABLE_Driver_Pack46.zip"

#ifndef SourceDir
  ; v1.61 最终包：ZIP 自带顶层 AgentDash-v1.61/，必须解压到 staged-v161/ 根目录，
  ; 让 SourceDir\AgentDash-v1.61\ 直接包含 dashboard/runtime 等，避免多嵌一层。
  #define SourceDir "staged-v161"
#endif

[Setup]
AppId={{B7E1C4A2-9D63-4F80-A1C5-6E2F3D8B7401}
AppName={#MyAppNameZh}
AppVersion={#MyAppVersion}
AppVerName={#MyAppNameZh} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={localappdata}\AgentDash
DefaultGroupName={#MyAppNameZh}
UninstallDisplayIcon={app}\runtime\python\pythonw.exe
UninstallDisplayName={#MyAppNameZh} {#MyAppVersion}
OutputDir=output
OutputBaseFilename=AgentDash-Setup-v1.61
SetupIconFile=
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
DisableProgramGroupPage=yes
LicenseFile={#MyEula}
; v1.40：OBS 虚拟摄像头驱动和 VB-CABLE 驱动安装都需要管理员权限。
; 只弹这一次 UAC，子安装器继承 elevated token，不会再弹 OBS / VB-CABLE 的窗口。
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=
DirExistsWarning=no
AllowNoIcons=yes
; v1.61：关掉 Inno 自带的 Restart Manager 处理。
; 默认开启时，文件被占用会弹「以下应用程序正在使用需要更新的文件，建议关闭」
; —— 就是用户看不懂、不敢点的那个框。现在改由 PrepareToInstall 里的
; StopOldAgentDash 主动停进程（只停 {app} 目录下的），停完文件就不占用，
; 不需要 Inno 再问，所以这里整块关掉。
CloseApplications=no
RestartApplications=no
; 静默安装（实测用）：ISCC 出的 exe 支持 /VERYSILENT /NORESTART
; 注意：静默安装跳过 EULA 页，但 /VERYSILENT 本身就是"安装者已代为接受"的显式动作。

[Languages]
; 此 Inno 6.7.4 安装包未附带中文语言包，安装向导用英文；
; 产品本身仍是中英双语（见包内 README.txt / 使用说明.txt / EULA.txt）。
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "autostart"; Description: "Run AgentDash at Windows startup / 开机自启 AgentDash"; GroupDescription: "Options / 选项"; Flags: unchecked

[Files]
; 整包内容（AgentDash-v1.61/ 下的所有文件）装到 {app} 根
Source: "{#SourceDir}\AgentDash-v1.61\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; v1.08：包内附一份 EULA，供用户日后查阅
Source: "{#MyEula}"; DestDir: "{app}"; DestName: "EULA.txt"; Flags: ignoreversion
; v1.40：OBS 官方安装包只解到临时目录，装完即删；不进 {app}，不随卸载残留。
Source: "deps\{#ObsInstaller}"; DestDir: "{tmp}"; Flags: deleteafterinstall
; v1.42：VB-CABLE 官方原版驱动包只解到临时目录，由 install_vbcable.py 处理。
Source: "deps\{#VbCableZip}"; DestDir: "{tmp}"; Flags: deleteafterinstall

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\runtime\python\pythonw.exe"; Parameters: "dashboard\tray_v2.py"; WorkingDir: "{app}"; IconFilename: "{app}\dashboard\agent.ico"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\runtime\python\pythonw.exe"; Parameters: "dashboard\tray_v2.py"; WorkingDir: "{app}"; IconFilename: "{app}\dashboard\agent.ico"; Tasks: desktopicon

[Registry]
; 可选开机自启（默认不勾）。HKCU Run，值指向 pythonw + tray_v2.py，和现有自启三项同款。
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "AgentDash"; ValueData: """{app}\runtime\python\pythonw.exe"" ""{app}\dashboard\tray_v2.py"""; Tasks: autostart; Flags: uninsdeletevalue

[Run]
; v1.40：静默装 OBS 虚拟摄像头，不弹 OBS 自己的安装窗口。
Filename: "{tmp}\{#ObsInstaller}"; Parameters: "/S"; Check: Not IsOBSInstalled; Flags: waituntilterminated runascurrentuser
; v1.42：静默装 VB-CABLE。helper 自己检测已装就跳过，避免重复安装。
; pythonw 无控制台；helper 用 Win32 消息把官方 Setup 的窗口隐藏并点 Install Driver。
Filename: "{app}\runtime\python\pythonw.exe"; Parameters: "dashboard\install_vbcable.py ""{tmp}\{#VbCableZip}"""; Flags: waituntilterminated runascurrentuser
; v1.61：装完直接把新版托盘拉起来，用户不用再去桌面双击。
; runasoriginaluser —— 托盘必须跑在**普通用户**身份下（HKCU 配置、托盘图标、看板
; 端口都在用户会话里），不能继承安装器的管理员令牌。
Filename: "{app}\runtime\python\pythonw.exe"; Parameters: "dashboard\tray_v2.py"; WorkingDir: "{app}"; Flags: nowait runasoriginaluser skipifdoesntexist

[Code]
function IsOBSInstalled: Boolean;
var
  Key: string;
begin
  Key := 'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\OBS Studio';
  Result := RegKeyExists(HKCU, Key) or RegKeyExists(HKLM, Key);
  if (not Result) and IsWin64 then
    Result := RegKeyExists(HKLM64, Key);
end;

(* v1.61：停掉旧版 AgentDash 自己的进程。
  用户 2026-12-03 的痛点：升级时 Inno 弹「请关闭 adb / Python」，用户看不懂、不敢关。
  根因是旧版托盘（pythonw + tray_v2.py）、看门狗、自带的 adb.exe 占着文件。

  红线：只停 AgentDash 自己的进程。判据用**可执行文件路径**（必须以安装目录 + 反斜杠
  开头），不用进程名 —— 用户机器上可能还有别的 pythonw.exe（别的工具）、
  别的 adb.exe（调其它安卓设备 / 别的开发工具），一个都不许碰。

  做法：写一个临时 .ps1，用 CIM 列进程、按路径前缀过滤，先停看门狗
  （否则它 1 分钟内把托盘重新拉起来、文件又锁上），再停其余，最后轮询确认全清空。
  注意：这里的块注释用圆括号星号那种写法，不能用花括号 —— 正文里的安装目录占位符
  会提前闭合花括号注释，编译器报 'BEGIN' expected（v1.61 第一次编译就栽在这）。 *)

function StopOldAgentDash(): Boolean;
var
  Script, Ps1, Args, AppDir: String;
  Code: Integer;
begin
  Result := True;
  AppDir := ExpandConstant('{app}');
  (* 全新安装：目录还不存在，没有任何东西可停 *)
  if not DirExists(AppDir) then
    Exit;

  Script :=
    'param([string]$Root)' + #13#10 +
    '$ErrorActionPreference = ''SilentlyContinue''' + #13#10 +
    '$r = $Root.TrimEnd([char]92).ToLower() + [char]92' + #13#10 +
    'function Get-T { Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.ToLower().StartsWith($r) } }' + #13#10 +
    '# 先停看门狗，否则它会马上把托盘重新拉起来' + #13#10 +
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
  begin
    Log('无法写入停止脚本，跳过自动停旧版');
    Exit;
  end;

  Args := '-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File "' +
          Ps1 + '" "' + AppDir + '"';
  if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), Args, '',
              SW_HIDE, ewWaitUntilTerminated, Code) then
  begin
    Log('PowerShell 启动失败，无法自动停旧版');
    Exit;
  end;
  Log('StopOldAgentDash 退出码 = ' + IntToStr(Code));
  Result := (Code = 0);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if not StopOldAgentDash() then
    Result := 'AgentDash 旧版进程没能自动停掉（可能被别的账户或安全软件占用）。' + #13#10 +
              '请先退出 AgentDash（托盘图标右键 → 退出），再点「下一步」继续安装。';
end;

[UninstallDelete]
; 卸载时清掉运行态产生的日志/缓存/状态，保证"卸载干净"
Type: filesandordirs; Name: "{app}\logs"
Type: filesandordirs; Name: "{app}\mic"
Type: filesandordirs; Name: "{app}\dashboard\icons\cache"
Type: files; Name: "{app}\dashboard\apps.json"
Type: files; Name: "{app}\dashboard\license_state.json"
Type: files; Name: "{app}\dashboard\license_state.json.bak"
Type: files; Name: "{app}\dashboard\device_id.json"
Type: files; Name: "{app}\dashboard\device_id.json.bak"
; v1.09：兑换码运行态（如有残留）也一并清掉；明文码从不进包。
Type: files; Name: "{app}\dashboard\voucher_payload.json"
; v1.10：APK 自更新下载缓存
Type: files; Name: "{localappdata}\AgentDash\cache\agent-dash-update.apk"
; 真机实测发现：托盘/看板首启会生成 __pycache__，不在这里清会留下残余目录。
Type: filesandordirs; Name: "{app}\dashboard\__pycache__"
Type: filesandordirs; Name: "{app}\zoomcam\__pycache__"
