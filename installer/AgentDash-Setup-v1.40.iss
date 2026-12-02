; AgentDash 灵枢 — 一键安装器 (Inno Setup 6)
; 用 ISCC 编译：ISCC.exe AgentDash-Setup-v1.40.iss
; 编译前先跑 runtime/python/python.exe installer/fetch_deps.py，
; 它会按固定版本 + 官方 SHA-256 下载 OBS 安装包到 deps/。
; SourceDir 默认是本脚本同级的 staged/ 目录；把 AgentDash-PC-v1.40.zip
; 解压出的 AgentDash-v1.40/ 整个放到 staged/ 下即可。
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
; v1.40：内置 OBS Studio 官方安装包，装 AgentDash 时静默装虚拟摄像头驱动，
;        不再弹 OBS 自己的安装窗口。OBS 已存在则跳过。VB-CABLE 因授权冲突不嵌入，
;        由用户在 AgentDash 里看到指引后自行安装。

#define MyAppName "AgentDash"
#define MyAppNameZh "AgentDash 灵枢"
#define MyAppVersion "1.40"
#define MyAppPublisher "AgentDash"
#define MyAppURL "https://aivaultpro.com/agentdash.html"
#define MyExeName "AgentDash-Setup-v1.40.exe"
#define MyEula "EULA.txt"
#define ObsInstaller "OBS-Studio-33.0.3-Windows-x64-Installer.exe"

#ifndef SourceDir
  #define SourceDir "staged"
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
OutputBaseFilename=AgentDash-Setup-v1.40
SetupIconFile=
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
DisableProgramGroupPage=yes
LicenseFile={#MyEula}
; v1.40：OBS 虚拟摄像头驱动安装需要管理员权限。只弹这一次 UAC，
; 子安装器继承 elevated token，不会再弹 OBS / VB-CABLE 的窗口。
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=
DirExistsWarning=no
AllowNoIcons=yes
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
; 整包内容（AgentDash-v1.40/ 下的所有文件）装到 {app} 根
Source: "{#SourceDir}\AgentDash-v1.40\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; v1.08：包内附一份 EULA，供用户日后查阅
Source: "{#MyEula}"; DestDir: "{app}"; DestName: "EULA.txt"; Flags: ignoreversion
; v1.40：OBS 官方安装包只解到临时目录，装完即删；不进 {app}，不随卸载残留。
; 由 fetch_deps.py 按官方 SHA-256 下载，不放进仓库。
Source: "deps\{#ObsInstaller}"; DestDir: "{tmp}"; Flags: deleteafterinstall

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\runtime\python\pythonw.exe"; Parameters: "dashboard\tray_v2.py"; WorkingDir: "{app}"; IconFilename: "{app}\dashboard\agent.ico"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\runtime\python\pythonw.exe"; Parameters: "dashboard\tray_v2.py"; WorkingDir: "{app}"; IconFilename: "{app}\dashboard\agent.ico"; Tasks: desktopicon

[Registry]
; 可选开机自启（默认不勾）。HKCU Run，值指向 pythonw + tray_v2.py，和现有自启三项同款。
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "AgentDash"; ValueData: """{app}\runtime\python\pythonw.exe"" ""{app}\dashboard\tray_v2.py"""; Tasks: autostart; Flags: uninsdeletevalue

[Run]
; v1.40：静默装 OBS 虚拟摄像头，不弹 OBS 自己的安装窗口。
; NSIS 安装包用 /S；hidewait 隐藏等待窗口；runascurrentuser 继承本安装器的管理员令牌。
; 已装 OBS（任意版本）就跳过，避免重复覆盖用户已有配置。
Filename: "{tmp}\{#ObsInstaller}"; Parameters: "/S"; Check: Not IsOBSInstalled; Flags: waituntilterminated runascurrentuser
; 装完不默认启动托盘，保持"傻瓜式但不打扰"；用户双击桌面图标即可。
; Filename: "{app}\runtime\python\pythonw.exe"; Parameters: "dashboard\tray_v2.py"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent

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
