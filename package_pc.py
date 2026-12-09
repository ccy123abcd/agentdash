# -*- coding: utf-8 -*-
"""v0.26：生成 PC 端绿色分发包（AgentDash-PC），只出副本，不改自用版运行态。

用法：runtime/python/python.exe package_pc.py

为什么是绿色包而不是单文件 exe：
  server / tray / watchdog / cam_bridge / mic_bridge 是多进程 Python 结构，
  彼此用 sys.executable + 相对路径互相拉起。PyInstaller 打成一个 exe 会把这条
  链路全部打断，反而更容易在别人电脑上连不上。绿色包保留自带 Python 运行时，
  解压即用、零额外配置，也便于排障。

隐私边界：自用版 dashboard/apps.json 含明文 token 和 9 个私人启动器，
绝不复制进分发包；这里另写一份干净默认配置。
"""
import datetime
import fnmatch
import json
import os
import re
import shutil
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(ROOT, "dist")
OUT = os.path.join(DIST, "AgentDash-PC")
# v0.34：版本号只写这一处，ZIP 名和包内 README 标题都从这里取，
# 避免出现「包名 v0.32、README 里写 v0.28」这种打脸情况。
# v0.36：连这一处手写也去掉 —— 直接从 git tag（发完版才有）推，
# 没 git 的环境退而求其次读 CHANGELOG 最后一节。手写常量必然会漂移。
def detect_version():
    import re
    import subprocess
    # v1.06：安装器是"单内交付、暂不发版"的版本，此时不能打 tag（tag=发版）。
    # 允许用环境变量显式指定打包版本，仅用于这种离线的单内交付；
    # 正常发版（release.py 打完 tag）时不设这个变量，仍以 git tag 为准。
    forced = os.environ.get("AGENTDASH_PACKAGE_VERSION", "").strip()
    if re.match(r"^v\d+\.\d+$", forced):
        return forced
    try:
        tag = subprocess.check_output(
            ["git", "describe", "--tags", "--abbrev=0"], cwd=ROOT,
            stderr=subprocess.DEVNULL).decode("utf-8", "ignore").strip()
        if re.match(r"^v\d+\.\d+[A-Z]?$", tag):
            return tag
    except Exception:
        pass
    try:
        with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as f:
            text = f.read()
        # v0.37 起 CHANGELOG 标题是「## v0.36 → v0.37 · 日期」，
        # 要取箭头**后面**的目标版本；旧格式「## v0.35 · 日期」也兼容。
        tags = re.findall(r"^## v\d+\.\d+[A-Z]?\s*→\s*(v\d+\.\d+[A-Z]?)", text, re.M)
        if not tags:
            tags = re.findall(r"^## (v\d+\.\d+[A-Z]?)\s", text, re.M)
        if tags:
            return tags[-1]
    except Exception:
        pass
    raise SystemExit("推不出版本号：先跑 tools/release.py 打 tag，或补齐 CHANGELOG.md")

VERSION = detect_version()
ZIP = os.path.join(DIST, "AgentDash-PC-%s.zip" % VERSION)

# v0.44：出厂配置里 token 必须是空的。PC 首次启动 server.py 会生成一枚
# 只属于这台电脑的随机 token 写回 apps.json；手机端连上后走 /api/pair
# 自动取一次。以前这里写死一枚固定值、APK 里内置同一枚，等于所有用户
# 共用一把公开可查的钥匙 —— 绝不要再把固定值写回来。
CLEAN_CFG = {
    "token": "",
    "folder": "",                 # 留空 → server.py 用当前用户的 Desktop 兜底
    "blocks": ["mem", "net", "top", "cpu", "gpu", "quad", "procs", "log"],
    "apps": [],                   # 不带任何自用版私人启动器
    "haptic": True,
    "mic_auto": True,
    "usb_tether": "auto",         # v1.12：手机网络共享三态，出厂默认自动
    "auto_update": False,         # v1.04：默认关，用户主动打开才自动下载
    "diag_enabled": False,        # v1.08：匿名诊断回传，opt-in 默认关
    "diag_endpoint": "https://aivaultpro.com/api/agentdash/diag",
    # v1.13：用户自填的查余额 API key，出厂必须是空的 —— 绝不能带任何人的 key
    "api_keys": {},
    "lang": "zh",
    "theme": "dark",
    "refresh_ms": 3000,
    "block_sizes": {
        "mem": [2, 1], "net": [2, 1], "cpu": [2, 1], "gpu": [2, 1],
        "temp": [1, 1], "phone": [1, 1], "disk": [1, 1], "quad": [2, 2],
        "procs": [2, 2], "top": [2, 2], "log": [2, 2],
    },
}

# 分发版自启脚本：路径全部基于脚本所在目录，不写死盘符。
TASK_PS1 = '''# 右键「以管理员身份运行」同目录的 install-watchdog-task.bat 一次即可。
# 注册系统级任务 AgentDashWatchdog：SYSTEM 账户、开机即运行、每 1 分钟巡检。
# 路径基于本脚本所在目录，整个文件夹挪到任何位置都不用改。
$ErrorActionPreference = "Stop"
try {
    $svc = New-Object -ComObject Schedule.Service
    $svc.Connect()
    $root = $svc.GetFolder("\\")

    $td = $svc.NewTask(0)
    $td.RegistrationInfo.Author = "AgentDash"
    $td.RegistrationInfo.Description = "AgentDash watchdog: boot + every 1 min, restart dashboard if down."

    $s = $td.Settings
    $s.Enabled = $true
    $s.StartWhenAvailable = $true
    $s.RunOnlyIfNetworkAvailable = $false
    $s.AllowStartIfOnBatteries = $true
    $s.DisallowStartIfOnBatteries = $false
    $s.StopIfGoingOnBatteries = $false
    $s.MultipleInstances = 2
    $s.ExecutionTimeLimit = "PT5M"
    $s.RestartCount = 3
    $s.RestartInterval = "PT1M"
    $s.Priority = 7
    $s.Hidden = $false
    $s.RunOnlyIfLoggedOn = $false

    $p = $td.Principals.Create()
    $p.Id = "Author"
    $p.UserId = "SYSTEM"
    $p.LogonType = 5
    $p.RunLevel = 1

    $py = Join-Path $PSScriptRoot "runtime\\python\\pythonw.exe"
    $wd = Join-Path $PSScriptRoot "dashboard"
    $wdg = Join-Path $wd "watchdog.py"
    $a = $td.Actions.Create(0)
    $a.Path = $py
    $a.Arguments = ('"' + $wdg + '" --once')
    $a.WorkingDirectory = $wd

    $t = $td.Triggers.Create(1)
    $t.Enabled = $true
    $t.StartBoundary = "2026-11-02T00:00:00"
    $t.Repetition.Interval = "PT1M"
    $t.Repetition.Duration = "PT0S"

    $root.RegisterTaskDefinition("AgentDashWatchdog", $td, 6, $null, $null, 5, $null)
    Write-Host "OK: AgentDashWatchdog registered (SYSTEM, boot + every 1 min)"
} catch {
    Write-Host "FAILED: $($_.Exception.Message)"
    Write-Host "Please run as Administrator."
}
'''

# v0.38：英文为主说明、中文为对照说明，两份内容各自完整（不再同文两名）。
# 产品名统一写作「AgentDash 灵枢」，不再用 AgentDash / 灵枢、AGENT 看板 等旧写法。
_README_EN_TMPL = """AgentDash 灵枢 — PC Package · User Guide  __VERSION__
===========================================================

AgentDash 灵枢 (Lingshu) is ONE product in TWO parts: a PC app and a
phone app. You need BOTH - installing only one of them does nothing.
The matching phone APK is already inside this package; there is no
second download.
  Product page (EN): https://aivaultpro.com/agentdash
  Product page (ZH): https://aivaultpro.com/zh/agentdash

------------------------------------------------------------
1. WHAT THIS IS
------------------------------------------------------------
A portable (green) package with its own Python runtime. No Python,
no dependencies, no adb/SDK install, no API keys, no account.
Extract to a permanent folder (avoid spaces / non-ASCII in the path),
then double-click 启动托盘.bat.

FREE / PRO
  Free: the full dashboard (status, AI events, usage, launcher,
        media controls, ...), forever.
  Pro:  one-time purchase, unlocks "phone as microphone", "phone as
        camera", voice read-out and the spirit pet.
  Fresh installs get a full 5-day trial. After it ends, mic/camera
  are locked; everything else keeps working.
  Buy & activate (no copy/paste):
    On the PC open the dashboard > Settings > Pro license
    (or tray right-click > Pro activation) > "Buy Pro · CA$4.99" >
    pay in the browser > click "Activate" on the success page >
    it jumps back and activates on this PC. Done.
    Paste an activation code / license string into the box instead
    if you received one manually.
  Activation needs the internet ONCE, then works offline forever.
  No account. Rebinding to another PC: up to 2 times per calendar month.
  The phone app has NO purchase screen and NO authorization logic.

------------------------------------------------------------
2. WHAT'S IN THE FOLDER
------------------------------------------------------------
  dashboard/                  Web UI + local server source
  runtime/python/             Bundled Python (psutil etc.)
  platform-tools/             Bundled adb.exe (auto-install APK, tether page)
  zoomcam/  mic/              Camera / microphone bridges
  AgentDash.apk               Matching phone app (same folder)
  README.txt                  THIS FILE - English, primary guide
  使用说明.txt                Chinese version of this guide
  VERSION                     Plain-text build version of this package
  CHANGELOG.txt               Upgrade steps + what changed in this build
  dashboard/README.txt        Placeholder only; read the two files above
  启动托盘.bat                Start tray + PC service
  install-watchdog-task.bat   Optional: auto-start at boot (admin, once)

------------------------------------------------------------
3. INSTALL (recommended order)
------------------------------------------------------------
  1) Extract the WHOLE folder, not individual files. You will get one
     AgentDash-__VERSION__/ folder - move that folder wherever you like.
  2) Double-click 启动托盘.bat to start the PC side.
  3) Connect the phone by USB and tap "Allow" on the USB debugging
     prompt. The PC side installs AgentDash.apk automatically (checks
     every 30s, reinstalls only when the APK has actually changed).
     Tray > "Install phone app (guide)" shows the install status and
     THIS PC's connection QR code / link (for a browser or iPhone).
  4) Open AgentDash on the phone. The dashboard appears in a few seconds.
  5) Optional: right-click install-watchdog-task.bat > Run as
     administrator, once. To remove it: taskschd.msc > Task Scheduler
     Library > delete AgentDashWatchdog.

  No USB cable for installing? Open http://127.0.0.1:8865/setup on the
  PC. That page offers the APK download, a URL the phone can open over
  the same WiFi, and a QR code.

------------------------------------------------------------
4. USB TETHERING & "RESTART SERVICE" - WHAT THEY REALLY DO
------------------------------------------------------------
The phone and the PC need one shared network. Two options, either one
works: USB tethering (RNDIS, preferred, wired, ~1 ms) or the same WiFi
(fallback). The phone app probes both and picks USB first.

Q: Do I have to turn on USB tethering by hand every time?
A: Normally NO, but with conditions. Android does not allow a normal
   app to switch tethering on. Our PC watchdog (watchdog.py --loop,
   started by the boot task above) checks every 15 seconds: if a USB
   device is online and rndis0 has no IP, it issues
   `adb shell svc usb setFunctions rndis` to switch it on for you.
   That works on many phones, but NOT all: some Android 12+ builds and
   vendor ROMs reject the command. It also needs USB debugging
   authorized and the adb daemon running. After unplugging the cable
   or rebooting the phone, Android turns tethering off again and the
   watchdog tries to bring it back on the next check.
   If your phone rejects it, do ONE of these:
     - Drag the "USB tethering" tile into Quick Settings once
       (Settings > search "USB tethering" > long-press the tile), then
       after plugging in just pull down the shade and tap it once.
     - Or skip tethering completely: keep phone + PC on the same WiFi.
       WiFi is a fully supported fallback.

Q: Tray > "Open USB Tethering Settings" did nothing. Is it broken?
A: That menu item only LAUNCHES the phone's tethering settings page
   via adb; it does NOT flip the switch for you. You still have to tap
   the switch on the phone. It also fails silently-ish when the adb
   daemon cannot start (a message box then explains it), when the cable
   is unplugged, or when USB debugging has not been authorized.
   v0.39+ pins the adb control port to 15037: Windows may reserve the
   default 5037 so the daemon cannot bind. Only the PC's internal adb
   port changes; 8865, the phone and your network are untouched. After
   upgrading in place, restart the tray + watchdog (or reboot the PC) so
   already-running processes pick up the new value.
   Fastest reliable fix: use the Quick Settings tile on the phone.

Q: Does "Restart Service" reconnect the phone?
A: "Restart Service" ONLY restarts the PC dashboard service on port
   8865. It does NOT enable USB tethering, does NOT restart adb and
   does NOT re-pair the phone. Use it when the dashboard itself is
   stuck / after changing apps.json; the service is back in ~2 seconds
   and the phone app reconnects by itself. If the problem is a missing
   USB network, restarting the service will not help.

------------------------------------------------------------
4b. POWER SAVING (phone battery) - since v0.49
------------------------------------------------------------
  The mic is by far the biggest drain (audio capture measured at 97%
  of the phone's power use). The phone app now records only when the
  PC actually wants audio:

  * PC online  -> records and holds a wake lock; screen off is fine.
  * PC offline (shut down / asleep / dashboard closed) -> automatic
    standby: recording stops, wake lock released, only one connection
    retry every 20 s. Practically no drain.
  * PC comes back (USB tether, WiFi reconnect, or the PC poking the
    phone) -> back to streaming within seconds.
  * v1.02: Android renumbers the USB tether subnet on every connect.
    The phone now re-discovers the PC by broadcast when it wakes up,
    returns to the foreground, or fails to connect a few times in
    standby - so a changed IP heals itself with no action from you.
  * The notification reads either "streaming to PC" or "standby -
    not recording", so you always know which state it is in.
  * To stop it completely: tap "Stop microphone" in the notification,
    or turn off "mic auto start" in the dashboard settings.

  Overnight, with the laptop unplugged and the phone not charging,
  the phone now barely loses any battery.

------------------------------------------------------------
4c. AI EVENTS - WHERE THEY COME FROM (since v1.01)
------------------------------------------------------------
The "AI events" panel is fed by whatever AI agents run on THIS PC.
Two sources are read automatically, read-only, no keys touched:
  HERMES        %LOCALAPPDATA%/hermes/state.db
  Claude Code   %USERPROFILE%/.claude/projects/**/*.jsonl
If neither exists, the panel now says so and shows how to connect
instead of staying blank.

Any other agent can push one line per finished task:
  curl -X POST http://127.0.0.1:8865/api/events \
    -H "X-Token: <token from dashboard/apps.json>" \
    -H "Content-Type: application/json" \
    -d '{"source":"MY_AGENT","kind":"done","text":"report ready"}'

  kinds: done / error / fallback / approval / need_input
  Only these five are spoken. The phone speaks a FIXED short
  sentence (never your original text), and only while the app is
  in the foreground. History is never replayed on reconnect.

BUYING PRO FROM EITHER SIDE (since v1.01)
  PC tray     right-click > "开通 Pro (CA$4.99)" opens the payment
              page directly (one step, was two before).
  Phone app   when Pro is locked, the mic panel shows a button
              "Unlock on PC". Tapping it opens the payment page in
              the PC browser. The phone has NO in-app purchase,
              NO activation box and NO license logic - by design.
  Activation always happens on the PC; the phone follows it.

------------------------------------------------------------
5. TROUBLESHOOTING
------------------------------------------------------------
  Phone app says "One more step: install the PC app": only the phone
    side is installed. The page shows a QR code and the product URL.
  "Searching for PC..." after both sides were installed: no shared
    network. Check the USB tethering switch on the phone, or that both
    devices are on the same WiFi. Wait ~1 minute after PC boot.
  PC cannot see the phone at all: install your phone maker's USB
    driver, and confirm "Allow USB debugging" was tapped.
  Tray icon red: right-click > Restart Service.
  Mic/camera dropped: the bridges reconnect automatically; if not,
    right-click > Restart Service, then reopen the phone app.

------------------------------------------------------------
6. CONFIG & PRIVACY
------------------------------------------------------------
All settings live in the phone dashboard's Settings page and are saved
to dashboard/apps.json. The apps.json in this package is a clean default:
no private shortcuts, empty launcher list, and an EMPTY token.

PER-PC TOKEN (v0.44):
  On first launch the PC generates its own random token and saves it to
  apps.json. No two PCs share one, and the APK no longer carries a fixed
  token. The phone app picks it up from the PC automatically over the LAN
  (GET /api/pair) on every connection - no manual pairing, no new port.
  For a browser or iPhone, open http://<PC-IP>:8865/setup on this PC (or
  use the tray's "Install phone app (guide)") and scan / copy THIS PC's
  link. The link contains your token - do not share it.
  If the package folder is read-only, the token is kept under
  %LOCALAPPDATA%/AgentDash/ so it stays the same after a reboot.

UPGRADING FROM v0.43 OR EARLIER:
  Install the PC package AND the new APK together. A phone still running
  an older APK cannot reach a v0.44+ PC. With USB connected the PC replaces
  the APK automatically; otherwise install AgentDash.apk manually.
  Saved browser links and old icons stop working - get the new link from
  /setup. Keep your old apps.json: it is migrated automatically.
Everything runs on your local network; no cloud account is required.

dashboard/README.txt is only a placeholder. The long self-use edition
README (six pages / "no APK needed") describes an older build and must
not be shipped; it is replaced in this package.

------------------------------------------------------------
7. PC HOME PAGE & SUPPORTED SYSTEMS
------------------------------------------------------------
Right-click the tray > "Open PC home" (or double-click the tray icon)
opens http://127.0.0.1:8865/desktop . It explains every tray menu
item in plain language and shows the service / connection / license
status, the package build, and when the running service was started.
The page only explains and links - actions still live in the tray menu.

SUPPORTED SYSTEMS (one package, no separate builds needed):
  Windows 10 / 11   Supported. Tested on Windows 10. On Windows 11
                    the tray icon may be hidden in the overflow area.
  Windows 8.1       May work, but untested and not promised.
  Windows 7         NOT supported. The bundled Python 3.13 does not
                    run there (upstream requires Windows 8.1 or newer;
                    Windows 7 would need Python 3.8, a different build).
  Android 7.0+      One APK (minSdk 24 / targetSdk 34). Android 12 is
                    tested. Other versions install, but automatic USB
                    tethering depends on the phone maker; switch it on
                    manually on the phone if it does not come on.

After upgrading over an older install, quit the tray and start it again
(or reboot). A running process never re-reads new code - the PC home
page shows the service start time so you can check this at a glance.

DESKTOP SHORTCUT (optional, v0.42):
  The package does NOT create one. If you make one yourself, these
  three fields must all be right:
    Target     <package>\\runtime\\python\\pythonw.exe
    Arguments  "<package>\\dashboard\\tray_v2.py"
    Start in   <package>
  An older shortcut named "AGENT 看板" pointed at
  dashboard\\tray.py (the obsolete tray). Fix its three fields as above
  before using it.

IPHONE HOME SCREEN ICON (v0.43):
  Safari can show the dashboard directly, but adding the DASHBOARD page
  itself to the iPhone Home Screen creates an icon that opens with no data.
  Use the dedicated guide page instead:
    1) Open the tokenized "/homescreen?k=<token>" link in Safari.
    2) On THAT page, tap Share > Add to Home Screen. Never add the
       dashboard page itself - it strips the token from the address bar.
    3) Tap the new icon. It opens the full-screen dashboard with live data.
  If a broken old icon is already on the Home Screen, delete it first.
  The guide page does not reference the web app manifest, so iOS keeps
  the tokenized address saved on the icon.
  iPhone can only VIEW the dashboard. Camera and microphone streaming
  require the Android app; there is no iOS capture client.

------------------------------------------------------------
8. CHECKING FOR AND INSTALLING UPDATES (v1.04)
------------------------------------------------------------
The tray menu shows the current version and update state:
update available / up to date / check unavailable. Click it to
download after confirmation. Settings has "Check for updates",
"Download & install" and an "Auto update" switch (OFF by default).
With the switch on, AgentDash checks and downloads in the background,
but the actual folder switch still asks you to confirm first. No
silent install: settings, launchers and Pro activation are copied to
the new version, and a failed upgrade rolls back automatically.
Offline, or before the website publishes a valid version file, the
notice simply stays hidden - nothing breaks, no error is shown.
Manual upgrade steps are still in CHANGELOG.txt in this folder.

------------------------------------------------------------
9. VERSION & UPGRADE NOTES
------------------------------------------------------------
  VERSION          Plain-text build version of this package.
  CHANGELOG.txt    What changed in this build, supported systems,
                   and the step-by-step manual upgrade guide.
One package contains everything: both guides, the PC app, the
APK and the start scripts. There is no second file to download.
"""

_README_ZH_TMPL = """AgentDash 灵枢  —  电脑端绿色分发包 · 使用说明  __VERSION__
================================================

【重要：两端都要装】
AgentDash 是「电脑端 + 手机端」一套两件，只装任意一件都用不了。
本包里已经附带了手机端 AgentDash.apk，不用另外去官网下载第二个文件。
官网下载页：https://aivaultpro.com/zh/agentdash
（英文页：https://aivaultpro.com/agentdash）

【这是什么】
自带 Python 运行时的绿色包，不用装 Python、不用装依赖、不用装 adb/SDK、
不用填任何 KEY。解压到任意目录（建议路径不含空格和中文），
双击「启动托盘.bat」即可。

【免费版 / Pro】
  免费：完整看板（状态页、AI 事件、用量、启动器、媒体控制等）永久可用。
  Pro：一次性买断，解锁「手机当麦克风」「手机当摄像头」，以及语音播报、灵宠。
  新装后有 5 天完整试用；试用结束后麦克风 / 摄像头会锁定，看板其它功能照常用。
  购买与激活（不用复制粘贴）：
    电脑上打开看板 → 设置 → Pro 授权（托盘右键「Pro 激活 / 授权状态」也能直接打开）
    → 点「购买 Pro · CA$4.99」→ 在浏览器里付款 → 付款成功页点「激活」
    → 自动跳回本机完成激活，看到「已激活 Pro」即可。
    也可以把拿到的激活码 / 授权串粘贴到输入框，点「激活」（人工码兜底走这条）。
    激活只需联网一次，之后永久离线可用，不注册账号。
  换电脑 / 重装系统：点「换绑到这台电脑」，每个自然月可换绑 2 次。
  手机端 APP 里没有任何购买入口，也不会弹购买提示。

【目录里有什么】
  dashboard/            看板网页 + 服务端源码
  runtime/python/       自带 Python（含 psutil 等依赖）
  platform-tools/       自带 adb.exe：自动装手机端 + 打开 USB 网络共享
  zoomcam/ mic/         摄像头 / 麦克风桥接
  AgentDash.apk         配套的手机端安装包（同一目录，可直接传到手机）
  README.txt            英文说明书（主说明，优先看这份）
  使用说明.txt          中文说明书（同样内容，中文对照）
  VERSION               本包版本号（纯文本）
  CHANGELOG.txt         升级步骤 + 本版改动说明
  dashboard/README.txt  仅占位提示，实际说明以上面两份为准
  启动托盘.bat           手动启动（托盘图标 + 看板服务）
  install-watchdog-task.bat   可选：注册开机自启 + 崩溃自动拉起（需管理员）

【推荐安装顺序】
  1) 解压整个文件夹到固定位置，别只拷贝单个文件。
     解压后会得到一个 AgentDash-__VERSION__/ 文件夹，整个挪走即可。
  2) 双击「启动托盘.bat」启动电脑端。
  3) 用 USB 线把手机连到电脑，手机上弹出「允许 USB 调试」时点允许。
     电脑端会自动把 AgentDash.apk 装进手机（每 30 秒巡检一次，
     APK 内容没变就不会重复装）。托盘右键 →「安装手机端（引导）」能看到
     安装状态，以及这台电脑专属的连接二维码 / 链接（浏览器、iPhone 用这个）。
  4) 在手机上打开 AgentDash，几秒后自动出现看板。
  5) 想开机自动运行：右键「install-watchdog-task.bat」→ 以管理员身份运行，一次即可。
     取消：taskschd.msc → 任务计划程序库 → 删除 AgentDashWatchdog。

【不想用 USB 自动安装？】
  打开 http://127.0.0.1:8865/setup （托盘菜单「安装手机端（引导）」），
  页面里有：本机 APK 下载按钮、同一 WiFi 下手机可直接打开的地址、官网二维码。
  手机和电脑在同一 WiFi 时，用手机浏览器打开页面里列出的地址也能装。

【AI 事件从哪来（v1.01 起）】
  「AI 事件」面板的数据来自**这台电脑上跑的 AI Agent**。下面两个来源会自动读取，
  只读、不碰 API KEY：
    HERMES        %LOCALAPPDATA%/hermes/state.db
    Claude Code   %USERPROFILE%/.claude/projects/**/*.jsonl
  两个都没有时，面板会明确告诉你「还没接入」并给出接入方法，不再只显示一片空白。

  其它 Agent 每个任务结束推一行就能接上：
    curl -X POST http://127.0.0.1:8865/api/events ^
      -H "X-Token: <dashboard/apps.json 里的 token>" ^
      -H "Content-Type: application/json" ^
      -d "{\"source\":\"MY_AGENT\",\"kind\":\"done\",\"text\":\"任务完成\"}"

  类型只有五种会被念：done / error / fallback / approval / need_input。
  手机念的是**固定短句**（绝不念你的原文），而且只在 APP 前台时念；
  重新连上不会补播历史。

【想开通 Pro，从哪进（v1.01 起）】
  电脑托盘    右键 →「开通 Pro（CA$4.99）」直接打开付款页（以前要先开设置页再点，两步）。
  手机 APP    Pro 未解锁时，麦克风那一栏会出现「在电脑上开通 · CA$4.99」按钮，
              点一下由**电脑浏览器**打开付款页。手机端没有内购、没有激活码输入框、
              没有授权判断——这是刻意设计，激活只在电脑端完成，手机跟着生效。

【连不上时】
  只装了手机端：APP 会显示「还差一步：安装电脑端」的引导页和官网二维码，
  不会只说「正在寻找电脑」让人误以为是网络坏了。
  两端都装好后临时断开：显示「正在寻找电脑」。等电脑开机后约 1 分钟，
  USB 网络共享会自动打开；也可以手动在手机设置里打开「USB 网络共享」。
  WiFi 与 USB 任一条通即可，APP 会自动找电脑。
  电脑识别不到手机时，多半是缺手机厂商的 USB 驱动，装一下即可。
  （上面说的「自动打开」有前提，见下一节，部分手机系统不接受，只能手动开。）

【USB 共享 / 重启服务 · 到底谁管什么】
  手机和电脑要有同一个网络：USB 网络共享（RNDIS，优先，走线约 1ms）
  或同一个 WiFi（兜底），任一条通就行，APP 会自己挑 USB。

  Q：我每次都要自己去手机打开 USB TETHERING 吗？
  A：设计上不用，但有条件。Android 不允许普通 App 直接打开 USB 共享，
     电脑端 watchdog.py --loop（装了上面第 5 步的开机自启才会常驻）
     每 15 秒检查一次：USB 设备在线且 rndis0 没 IP 时，用 adb 下发
     `svc usb setFunctions rndis` 帮你打开。前提是：
       ① USB 调试已授权且 adb 守护进程正常；
       ② 手机系统接受这条命令 —— 部分 Android 12+ / 厂商 ROM 会拒绝；
       ③ 拔线或手机重启后系统会把共享关掉，看门狗下一轮再试。
     不满足就得手动开一次。想一劳永逸，二选一：
       · 手机设置搜「USB 网络共享」→ 长按图标拖进快捷设置栏，
         以后插线下拉点一下即可（只需设置一次）；
       · 或者干脆不用 USB 共享，手机和电脑连同一个 WiFi 就行。

  Q：托盘右键「打开USB共享设置」怎么点了没用？
  A：这个菜单只是用 adb 把手机**跳到**「热点和网络共享」设置页，
     **不会替你打开开关**，跳过去还要在手机上点一下。
     adb 守护进程没起来 / 没插线 / 没授权 USB 调试时会失败并弹提示。
     注：v0.39 起 adb 控制端口固定为 15037（Windows 可能把默认的 5037
     预留掉，守护进程就绑不上）。只改电脑内部端口，8865 / 手机 / 网络都不动；
     覆盖升级后请重启托盘与看门狗（或重启电脑），已运行的进程不会重读该值。
     最稳的做法还是手机下拉快捷设置里的那个磁贴。

  Q：点「重启服务」能连上吗？
  A：「重启服务」只重启电脑端 8865 看板服务，**不管 USB 共享、
     不重启 adb、不重新配对手机**。服务卡住 / 改完 apps.json 时点它有用，
     约 2 秒回来，手机 APP 会自动重连。如果断在 USB 网络这一层，
     重启服务不会有任何帮助。

【省电：电脑不在线时自动待机（v0.49 起）】
  麦克风是最耗电的一块（实测音频采集占手机耗电 97%）。现在按「电脑要才录」跑：
  * 电脑在线 → 才开录音，同时持唤醒锁，锁屏 / 熄屏照样推流。
  * 电脑不在线（关机 / 休眠 / 关掉看板）→ 自动进待机：
    停止录音、放掉唤醒锁，只保留每 20 秒一次「试连」，基本不耗电。
  * 电脑回来（插 USB 共享 / WiFi 重连 / 电脑端主动唤起）→ 几秒内自动恢复。
  * v1.02：Android 每次开 USB 共享都会换一个网段。现在手机在点亮屏幕、
    回到前台、或待机连续几次连不上时，会自己广播重新找电脑，
    IP 变了也能自动接上，不用你去设置里开共享或重装 APP。
  * 通知栏分两态：「手机麦克风正在推给电脑」/「手机麦克风待机中 ·
    不录音不耗电」，一眼看出现在到底在不在录。
  * 想彻底停掉：点通知栏「停止麦克风」，或在看板设置页关掉「麦克风自动开启」。

  夜里笔记本断电休眠、手机不充电的场景，手机基本不掉电了。

【配置与隐私】
  所有设置在手机看板的「设置」页里改，保存后写入 dashboard/apps.json。
  本包内的 apps.json 是干净默认配置：不含任何私人快捷方式，启动器列表为空，
  token 也是空的。

  每台电脑独立凭证（v0.44）：
    首次启动电脑端时随机生成一枚只属于这台电脑的 token，写回 apps.json。
    不同电脑互不通用，APK 里也不再内置固定值。手机连上电脑后会自动通过
    局域网接口 /api/pair 取一次，不用手动配对、不新增端口（仍是 8865）。
    浏览器 / iPhone 要看：在电脑上打开 http://<电脑IP>:8865/setup，
    那一页有本机专属链接和二维码，扫码或复制即可（链接含凭证，别外传）。
    包若放在只读目录，凭证会存在 %LOCALAPPDATA%/AgentDash/，重启不变。

  从 v0.43 及更早升级（重要）：
    电脑端和手机 APK 要一起换。手机上留着旧版 APK 会连不上 v0.44+ 电脑端；
    插着 USB 时电脑端会自动覆盖安装，没插 USB 就手动装一次 AgentDash.apk。
    浏览器存过的旧链接、iPhone 桌面的旧图标都会失效，从 /setup 重新扫。
    旧的 apps.json 请保留，程序会自动把里面的旧凭证换成新的，不用手动删。

【其它】
  dashboard/README.txt 只是占位提示。自用版那份老文档讲的是「六个页面 /
  不用装 APK」，跟现在的产品不一致，不能发给别人，因此分发包里已替换掉。

【电脑端主界面与兼容范围】
  右键托盘 →「打开主界面（功能说明）」，或直接双击托盘图标，
  会打开 http://127.0.0.1:8865/desktop 。这个页面把托盘 12 个菜单项
  逐条用大白话讲清楚（干嘛用的、什么时候该点），并显示服务 / 连接 /
  授权状态、本包版本、本次进程启动时间。页面只做说明和跳转，
  真正要动手的操作仍在托盘右键菜单里。

  兼容范围（一个包通吃，不需要分版本）：
    Windows 10 / 11   支持，已在 Win10 实测。Win11 托盘图标可能被
                      折叠进溢出区，需要手动拖出来。
    Windows 8.1       纸面可运行，未实测，不承诺。
    Windows 7         不支持。随包 Python 3.13 在 Win7 上跑不起来
                      （官方要求 8.1 以上，Win7 得换 Python 3.8，
                      等于另一套构建）。
    Android 7.0 及以上 一个 APK（minSdk 24 / targetSdk 34），
                      Android 12 已实测；其余版本能装，但「自动开
                      USB 共享」看厂商实现，不保证，必要时手动开。

  覆盖升级旧版后，请退出托盘再启动一次（或重启电脑）。
  已运行的进程不会重读新代码 —— 主界面上「本次进程启动于」
  就是用来一眼确认这件事的。

  桌面快捷方式（可选，v0.42）：
  安装包不会自动创建。若要自己建，下面三项必须都填对：
    目标      <包目录>\\runtime\\python\\pythonw.exe
    参数      "<包目录>\\dashboard\\tray_v2.py"
    起始位置  <包目录>
  旧名「AGENT 看板」的快捷方式原先指向
  dashboard\\tray.py（旧托盘），请按上面三项改过来再用，
  否则点开会起错程序。

  iPhone 主屏幕图标（v0.43）：
  Safari 直接看看板没问题，但把「看板页」添加到主屏幕，
  图标打开会没有数据。请用专用引导页：
    1) 在 Safari 打开带 token 的 /homescreen?k=<token> 链接；
    2) 就在那一页点「分享 → 添加到主屏幕」，别从看板页添加
       （看板页会抹掉地址栏的 token）；
    3) 点新图标，会自动进入全屏看板，数据正常。
  桌面上有打不开的旧图标，先长按删掉。引导页不引用站点清单，
  iOS 才会把带凭证的地址存进图标。
  iPhone 目前只能看看板；摄像头/麦克风推流要 Android 端 App，
  iOS 没有采集端。

【检查更新：只提示，不自动更新】
  官网发布新版本时，电脑端主界面会显示一条提示和一个「去官网下载」
  按钮。**就只有提示**，AgentDash 不会自动更新：
    · 不会在后台下载、安装任何东西；
    · 不会替换文件、不会停服务、不会重启进程；
    · 不会改动你的设置、启动器和 Pro 授权。
  升不升级、什么时候升，完全由你自己决定。详细升级步骤在本目录
  的 CHANGELOG.txt 里。
  断网、或官网还没发布版本清单时，这条提示会安静地不显示，
  不报错、也不影响任何功能。

【一个包就够了】
  两份说明书（中/英）、VERSION、CHANGELOG.txt、电脑端程序、
  AgentDash.apk 和启动脚本全都在这一个 zip 里，解压后即可看到，
  不需要再去下载第二个说明文件。
"""

# v0.41：包内自带「版本与升级说明」，让一个 zip 真的含全部信息。
# 用户拍板「不做自动更新、只提示跳官网」，这份文件把边界写死给用户看，
# 免得用户以为下载了什么、或者覆盖升级时把配置和授权冲掉。
_CHANGELOG_TXT_TMPL = """AgentDash 灵枢  —  版本与升级说明  __VERSION__  (__DATE__)
============================================================

[EN] -------------------------------------------------------
This package is self-contained. README.txt (English, primary
guide), 使用说明.txt (Chinese guide), AgentDash.apk, the PC app
and all start scripts are already here. No separate downloads.

HOW TO UPGRADE FROM AN OLDER VERSION
  From v1.04 you can use the tray / Settings "Download & install"
  button instead. The steps below remain the manual fallback.
  1) Download the newest package from
     https://aivaultpro.com/agentdash.html
  2) Extract the WHOLE folder to a permanent location.
  3) Quit the running tray (right-click > Quit).
  4) Double-click 启动托盘.bat in the new folder.
  If you replace an existing folder by hand, keep
  dashboard/apps.json (settings & launchers) and the license
  state files. Otherwise your configuration and Pro activation
  would be lost.

v0.44 - UPGRADE NOTE (READ THIS ONE FIRST)
  Every PC now generates its OWN random token on first launch.
  Because the old shared token is gone, an older APK build and any
  link or home-screen icon saved on the phone will stop working.
    1) Install the new PC package AND the new AgentDash.apk together.
       With the phone plugged in by USB, the PC replaces the APK
       automatically (it now compares APK content, not file size).
       Without USB, open AgentDash.apk from this folder on the phone,
       or open the PC's /setup page and scan the new QR code.
    2) Keep dashboard/apps.json when copying over an old folder.
       An old factory token in it is migrated to a fresh random one
       automatically - do NOT delete that file, it also holds your
       settings and launchers.
    3) Re-scan the QR code or copy the new link from /setup. Old
       bookmarks cannot be reused, and every PC has a different link.
    4) No new ports and no firewall changes: still TCP 8865 + UDP 8866.
  If the install folder is read-only (e.g. C:\\Program Files),
  the token is kept under %LOCALAPPDATA%\\AgentDash\\ instead, so it
  stays the same after a reboot.

CHECKING FOR AND INSTALLING UPDATES (v1.04)
  PC 托盘右键会显示当前版本与更新状态：有更新可用 / 已是最新版本 /
  暂无法检查更新。点一下并确认后才会下载；设置页也有「检查更新」
  「下载并安装」和「自动更新」开关（默认关闭）。
  打开自动更新后，后台只做检查和下载；真正切换版本前仍会再确认一次，
  绝不静默安装。升级会保留设置、启动器和 Pro 授权，失败自动回滚。
  官网还没发布有效版本清单时，提示安静隐藏，不会报错。

[中文] -----------------------------------------------------
本包自包含：README.txt（英文主说明）、使用说明.txt（中文说明）、
AgentDash.apk、电脑端程序和启动脚本都在这里，不用另外下载说明书。

【升级步骤】
  v1.04 起优先用托盘或设置页的「下载并安装」；下面仍是手动兜底步骤。
  1) 到 https://aivaultpro.com/agentdash.html 下载最新整包；
  2) 解压整个文件夹到固定位置；
  3) 退出正在运行的托盘（右键 → 退出）；
  4) 双击新目录里的「启动托盘.bat」。
  手动覆盖旧目录时请保留 dashboard/apps.json（设置与启动器）
  和授权状态文件，否则会丢配置和 Pro 授权。

【v0.44 升级必读（先看这条）】
  每台电脑首次启动都会生成一枚只属于自己的随机凭证，
  旧的共用凭证作废。所以旧版 APK、手机里存过的链接和主屏幕
  图标，升级后都会失效，必须一起换：
    1) 电脑端新包和新的 AgentDash.apk 要一起装。手机插着 USB 时
       电脑端会自动覆盖安装（现在按 APK 内容判断，不再只看文件大小）；
       没插 USB 就手动打开本目录的 AgentDash.apk 安装，或在电脑上
       打开 /setup 页重新扫码 / 复制新链接。
    2) 覆盖旧目录请保留 dashboard/apps.json：里面旧的出厂凭证
       会自动换成新的随机凭证，不用手动删，更不能删（设置和启动器
       都在这个文件里）。
    3) 重新扫 /setup 里的二维码或复制新链接，旧收藏夹用不了；
       换一台电脑就要重新扫一次，每台电脑的链接都不同。
    4) 不新增端口、不用改防火墙，仍是 TCP 8865 + UDP 8866。
  如果装在只读目录（例如 C:\\Program Files），凭证会改存到
  %LOCALAPPDATA%\\AgentDash\\，重启后仍是同一枚。

【不会自动更新】
  主界面在官网发布新版本时可能弹一条提示，只给一个官网链接，
  不会在后台下载、安装、停服务或替换任何文件，也不会改动你的
  设置和授权。升不升级、什么时候升，全部由你自己决定。

------------------------------------------------------------
RELEASE NOTES / 本版改动  __VERSION__  (maintained in Chinese)
------------------------------------------------------------
__NOTES__

完整改动历史：https://github.com/ccy123abcd/agentdash
"""


def current_notes():
    """从 CHANGELOG.md 末节抽本版改动，做最小清洗（去 markdown / 内部回退行）。
    抽不到就留一句占位，绝不因为文档格式变化让打包失败。"""
    try:
        with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as f:
            parts = re.split(r"^##\s", f.read(), flags=re.M)
        lines = parts[-1].splitlines()[1:]
        out = []
        for ln in lines:
            s = ln.strip()
            if not s or s.startswith(("- 回退", "- 验收")):
                continue
            if "git reset" in s or "backup" in s:
                continue
            out.append(s.replace("**", "").replace("`", ""))
        return "\n".join(out[:24]) or "  (no notes in CHANGELOG.md)"
    except Exception:
        return "  (no notes in CHANGELOG.md)"


# v0.38：英文优先（README.txt 是主说明），中文单独一份，内容各自完整。
# v0.41：交付目录只放 zip；这两份带版本号的说明书仍产出在 dist/ 作归档，
#        并在对话里额外交付给用户，不再复制到桌面（桌面保持干净）。
README_EN = _README_EN_TMPL.replace("__VERSION__", VERSION)
README_ZH = _README_ZH_TMPL.replace("__VERSION__", VERSION)
CHANGELOG_TXT = (_CHANGELOG_TXT_TMPL
                 .replace("__VERSION__", VERSION)
                 .replace("__DATE__", datetime.date.today().isoformat())
                 .replace("__NOTES__", current_notes()))

# 分发包 dashboard/ 里原来会带一份自用版老 README（讲「六个页面 / 不用装 APK」），
# 发给别人会误导。这里只做覆盖、不删文件（脚本不持有删除能力），改成一句指路。
SUB_README = """AgentDash 灵枢  分发包

本目录是运行代码，不需要阅读这里的说明。
Please read README.txt (English, primary) one level up.
安装与使用请看上一级的 README.txt（英文主说明）或「使用说明.txt」（中文对照）。
"""

# v0.28：授权运行态 / 私钥 / 码文件一律不进分发包。
# 客户拿到的是「干净的 5 天试用」状态，不会继承开发者自己那台机器的激活档。
# v0.31：`license_state.json.<pid>.<tid>.tmp` 这种写盘残留也必须排掉 ——
# 它们是进程被强杀时留下的状态副本，里面有完整激活码，之前漏进了 v0.30 包。
# v1.33：模式清单单独拎出来，因为**复制和清理必须用同一份**。
# `shutil.ignore_patterns` 只在 copytree 时生效，管不了复用的 staging 目录里
# 上一轮已经躺着的文件（`dirs_exist_ok=True` 不删旧文件），所以 purge_excluded()
# 要拿同一份清单再走一遍。
IGNORE_PATTERNS = (
    "__pycache__", "*.pyc", "*.pyo", "*.log", "*.npy", "*.pid",
    "apps.json", "ui-preview.html", "test_launch.py", "selftest.py",
    # v1.33：开发期文档生成器，里面有开发机的目录结构（桌面\杂\A、<项目根>\...），
    # 不是运行时依赖（没有任何模块 import 它），不该进分发包。
    "make_readme.py",
    "license_state.json", "license_state.json.bak", "device_id.json",
    "license_state.json*", "device_id.json*", "*.tmp",
    "*.key", "*.pem", "*.bak", "*_code.txt",
    # v1.09：兑换码明文清单只用于生成签名哈希清单，绝不进分发包。
    "voucher_payload.json", "voucher_codes.txt",
    # v1.53：portcfg 记的实际监听端口。是本机运行态（可能是 18865），
    # 全新安装不该带着别人的端口走；服务起来会自己写。
    ".port",
)
IGNORE = shutil.ignore_patterns(*IGNORE_PATTERNS)


def purge_excluded():
    """v1.33：把 staging 里所有命中 `IGNORE_PATTERNS` 的东西清干净。

    `IGNORE` 只管「复制时别带过来」，管不了**上一轮构建留在 staging 里的**：
    `dist/AgentDash-PC` 是复用的暂存目录，`dirs_exist_ok=True` 不会删旧文件，
    早先跑过一次就留下 15 个 pyc（每个都嵌着 `<项目根>\\...` 和
    `用户目录` 的绝对源码路径）和 `make_readme.py`（开发机目录结构）。
    v1.32 的 zip 就是这样把用户名送出去的，v1.33 第一轮又漏了 make_readme.py ——
    所以这里不能只清 pyc，必须**按同一份 IGNORE_PATTERNS 全量扫一遍**，幂等。
    """
    removed = []
    for base, dirs, files in os.walk(OUT, topdown=True):
        for d in list(dirs):
            if d in IGNORE_PATTERNS:
                p = os.path.join(base, d)
                for root, _ds, fs in os.walk(p):
                    for fn in fs:
                        removed.append(os.path.relpath(os.path.join(root, fn), OUT).replace(os.sep, "/"))
                shutil.rmtree(p, ignore_errors=True)
                dirs.remove(d)
        for fn in files:
            if any(fnmatch.fnmatch(fn, pat) for pat in IGNORE_PATTERNS):
                p = os.path.join(base, fn)
                removed.append(os.path.relpath(p, OUT).replace(os.sep, "/"))
                os.remove(p)
    return removed


def copy_dir(name, dst_name=None, ignore=IGNORE):
    src = os.path.join(ROOT, name)
    if not os.path.isdir(src):
        raise SystemExit("missing: " + src)
    dst = os.path.join(OUT, dst_name or name)
    shutil.copytree(src, dst, ignore=ignore, dirs_exist_ok=True)
    print("  +", dst_name or name)


# v1.00：纯运行态目录，打包前后都要清空（目录保留，服务运行时还会写）。
#   logs/                   运行日志 + usage.jsonl（含请求路径）
#   mic/                    mic-last.wav 是**麦克风录音本体**、mic.status.json 是状态
#   dashboard/icons/cache/  启动器图标缓存（含用户自己的程序图标）
RUNTIME_DIRS = (
    "logs",
    "mic",
    os.path.join("dashboard", "icons", "cache"),
)


def purge_runtime_dirs():
    """清空 OUT 下的纯运行态目录，返回被删掉的相对路径清单。"""
    removed = []
    for rel in RUNTIME_DIRS:
        d = os.path.join(OUT, rel)
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            p = os.path.join(d, fn)
            if os.path.isfile(p):
                os.remove(p)
                removed.append(rel.replace(os.sep, "/") + "/" + fn)
    return removed


def sweep_staging():
    """v0.41：根治「复用 staging 目录 → 旧运行态残留被带进包」。

    RELEASE.md 之前写的是「旧残留要手工清掉再重打」，v0.40 就因为
    `zoomcam/zoomcam.log` 手工清了一次才干净。这里改成构建时自动清：
    **只作用于 dist/AgentDash-PC/**，只匹配明确的运行态后缀 / 授权态前缀，
    逐个 os.remove 并打印清单；不碰源码、不碰 dist 里的交付产物、不碰桌面，
    也不用 rmtree（保留「只覆盖不删除」的增量构建方式）。
    """
    removed = []
    # v0.49F：logs/ 是纯运行态，整目录清空（不再只按后缀扫）。v0.48F 打包时
    # dist 里的服务真跑过，usage.jsonl / usage.state.json / server.err /
    # autoinstall*.json / setup_hint.json 全都不匹配 .log/.pid 后缀，被原样
    # 带进了交付包 —— usage.jsonl 里含启动记录与请求路径，绝不能外发。
    removed.extend(purge_runtime_dirs())
    removed.extend(sweep_private_files())
    for rel in removed:
        print("  - staging 残留:", rel)
    if not removed:
        print("  - staging 残留: 无")
    return removed


def sweep_private_files(quiet=True):
    """v1.19：按文件名清 staging 里的运行态 / 私有配置文件。

    ⚠️ **顺序很关键**：这个函数必须在 `copy_dir()` **之后**再跑一次。
    原来只在 copy 之前跑，而 copy 会把源码 `dashboard/` 里的同名文件重新
    复制过来 —— 也就是说源码目录里存在什么，包里就一定有什么，之前那道
    清理对「源码里本来就有的文件」完全无效（`apps.json.bak-v115-2244`
    就是这样漏出去的：它在源码 dashboard/ 里，每次复制都会带进 staging）。
    """
    removed = []
    for base, _dirs, files in os.walk(OUT):
        for fn in files:
            low = fn.lower()
            # v1.19：**真实事故**。`dashboard/apps.json.bak-v115-2244` 这种「带版本后缀的
            # 备份」endswith(".bak") 为假，被原样复制进 staging、再打进 zip。里面有真实
            # token、私人目录 `桌面\杂\A` 和 9 个私人启动器。主体 apps.json 后面会被
            # 干净默认配置覆盖，唯独备份没被覆盖，于是成了漏网的唯一真配置。
            # 规则收紧成「凡 apps.json 开头但不等于 apps.json 的，一律算配置备份」，
            # 外加通用的 .bak- / .bak. 形态（.bak-v115-2244、.bak.2026-11-29 都能盖住）。
            is_cfg_backup = low.startswith("apps.json") and low != "apps.json"
            if (low.endswith((".log", ".pid", ".tmp", ".bak"))
                    or ".bak-" in low or ".bak." in low
                    or is_cfg_backup
                    or low.startswith(("license_state.json", "device_id.json"))
                    # v1.09：明文码清单只用于生成签名清单，绝不进分发包。
                    or low in ("voucher_payload.json", "voucher_codes.txt")):
                p = os.path.join(base, fn)
                os.remove(p)
                removed.append(os.path.relpath(p, OUT).replace(os.sep, "/"))
    if not quiet:
        for rel in removed:
            print("  - 复制后清理:", rel)
    return removed


def main():
    # 不做批量删除：直接覆盖同名文件即可重建，避免脚本拥有删除能力。
    # 源文件里 server.py 始终是 8865，重跑自然会把验证时临时改的端口覆盖回来。
    os.makedirs(OUT, exist_ok=True)
    print("building", OUT)
    # v0.41：先清掉上一轮遗留的运行态文件（限定 staging 目录 + 白名单），
    # 再覆盖复制。以前这步靠手工，漏一次就会把旧日志打进交付包。
    sweep_staging()

    copy_dir("dashboard")
    copy_dir("runtime/python")
    copy_dir("platform-tools")
    copy_dir("zoomcam")

    # v1.19：**复制完必须再清一次**。sweep_staging() 在 copy 之前跑，只能清掉
    # 上一轮构建的残留；源码 dashboard/ 里本来就有的私有配置（apps.json.bak-*）
    # 会被 copy_dir 重新带回来。这一步才是真正决定「包里有没有」的那道闸。
    post = sweep_private_files(quiet=False)
    if not post:
        print("  - 复制后清理: 无")

    # v1.33：排除项单独走一遍（sweep_private_files 只管配置/日志/密钥，不管字节码和
    # 开发脚本）。上一轮 staging 遗留的 pyc 里嵌着开发机的绝对路径，会连用户名一起发出去。
    stale = purge_excluded()
    if stale:
        print("  - 排除项清理: %d 个（含 %s）" % (len(stale), stale[0]))
    else:
        print("  - 排除项清理: 无")

    # v1.00：copy_dir 会把源码里的 icons/cache（图标缓存）一起带过来，复制完再清一次；
    # mic/ 不在 copy 列表里，但保险起见同一个函数再跑一遍（幂等）。
    for rel in purge_runtime_dirs():
        print("  - 运行态清理:", rel)

    # mic/ 在自用版是运行产物（.gitignore 忽略），分发版留空目录即可，
    # server.py 会在运行时往里写。
    os.makedirs(os.path.join(OUT, "mic"), exist_ok=True)
    os.makedirs(os.path.join(OUT, "logs"), exist_ok=True)

    apk = os.path.join(ROOT, "apk", "dist", "agent-dash.apk")
    if not os.path.isfile(apk):
        raise SystemExit("missing APK: " + apk + "  (run apk/build.py first)")
    shutil.copy2(apk, os.path.join(OUT, "AgentDash.apk"))
    print("  + AgentDash.apk")

    shutil.copy2(os.path.join(ROOT, "启动托盘v2.bat"),
                 os.path.join(OUT, "启动托盘.bat"))
    shutil.copy2(os.path.join(ROOT, "install-watchdog-task.bat"),
                 os.path.join(OUT, "install-watchdog-task.bat"))

    # v1.53：运行时代码确实会用到 tools/ 里的两个文件 ——
    #   tools/audio_route.py      tray「重设麦克风默认设备」+ mic_bridge 的 VB-Cable 默认播放设备保护
    #   tools/fix_port_reserve.bat tray「修复端口被系统占用」（8865 被系统保留段吞掉时）
    # 但 tools/ 从来不在 copy_dir 清单里，所以这两个功能在**分发包里一直是静默失效**的
    # （都是 try/except 兜着，不报错，只是点了没反应）。这里按白名单只挑这两个，
    # **绝不整目录复制** —— tools/ 里还有 sign_license.py 私钥签发工具，一个字节都不能发。
    for _rel in ("audio_route.py", "fix_port_reserve.bat"):
        _src = os.path.join(ROOT, "tools", _rel)
        if not os.path.isfile(_src):
            raise SystemExit("打包缺运行时工具: tools/" + _rel)
        os.makedirs(os.path.join(OUT, "tools"), exist_ok=True)
        shutil.copy2(_src, os.path.join(OUT, "tools", _rel))
        print("  + tools/" + _rel)

    # 干净配置（不带自用版 token 以外的任何私人数据）
    with open(os.path.join(OUT, "dashboard", "apps.json"), "w", encoding="utf-8") as f:
        json.dump(CLEAN_CFG, f, ensure_ascii=False, indent=2)

    # 分发副本专用：默认文件夹已经是「按当前用户算」的写法（v1.34 起），不用再改写。
    # 老版本 server.py 里是写死的开发机桌面路径，那时才需要替换 —— 逻辑保留，兼容旧源码。
    sp = os.path.join(OUT, "dashboard", "server.py")
    txt = open(sp, encoding="utf-8").read()
    _BS = chr(92)  # 反斜杠单独拼：本文件随源码包发出，不能出现完整的开发机路径字面量
    old = 'DEFAULT_FOLDER = r"D:' + _BS + 'Desktop' + _BS + '杂' + _BS + 'A"'
    new = 'DEFAULT_FOLDER = os.path.join(os.path.expanduser("~"), "Desktop", "杂", "A")'
    if old in txt:
        open(sp, "w", encoding="utf-8", newline="").write(txt.replace(old, new))

    with open(os.path.join(OUT, "install-watchdog-task.ps1"), "w", encoding="utf-8") as f:
        f.write(TASK_PS1)
    # v0.40：包根写 VERSION，/desktop 主界面靠它显示「本包版本」。
    # 值来自 detect_version()（git tag），代码里不手写版本号，避免漂移。
    with open(os.path.join(OUT, "VERSION"), "w", encoding="utf-8") as f:
        f.write(VERSION + "\n")
    # v0.41：包内自带版本 / 升级说明，一个 zip 就含全部信息，
    # 用户不用再去下载第二份说明书；同时把「不自动更新」的边界写明白。
    with open(os.path.join(OUT, "CHANGELOG.txt"), "w", encoding="utf-8-sig") as f:
        f.write(CHANGELOG_TXT)
        print("  + 包内版本说明: CHANGELOG.txt")
    # v0.38：两份说明内容**不同** —— README.txt 英文主说明、使用说明.txt 中文对照。
    # 都用 BOM 保证 Windows 记事本不乱码；包内保留通用文件名。
    for name, text in (("README.txt", README_EN), ("使用说明.txt", README_ZH)):
        with open(os.path.join(OUT, name), "w", encoding="utf-8-sig") as f:
            f.write(text)

    # v0.37：桌面会同时摆着好几个版本的说明书，文件名不带版本根本分不清是哪一版。
    # v0.38：中英各出一份带版本号的交付副本，英文排前面（用户要求英文优先）。
    # 包内仍保留通用名（说明首行自带版本号），复制到桌面时直接用这两份。
    for fname, text in (("AgentDash-User-Guide-%s.txt" % VERSION, README_EN),
                        ("AgentDash-使用说明-%s.txt" % VERSION, README_ZH)):
        with open(os.path.join(DIST, fname), "w", encoding="utf-8-sig") as f:
            f.write(text)
        print("  + 归档说明书（对话内额外交付）:", fname)

    # 覆盖掉 copy_dir 带进来的自用版老说明，避免「六个页面 / 不用装 APK」误导用户。
    with open(os.path.join(OUT, "dashboard", "README.txt"), "w",
              encoding="utf-8-sig") as f:
        f.write(SUB_README)

    # ---- v0.28：授权相关的安全断言 ----------------------------------------
    # 公钥验签模块必须在；私钥 / 离线签发脚本 / 本机授权档 / 码文件一个都不能在。
    # tools/ 本来就不在 copy_dir 清单里，这里再兜一层，防止以后有人手滑加进去。
    for rel in ("dashboard/license_core.py", "dashboard/ed25519_pure.py",
                "dashboard/voucher_core.py", "dashboard/voucher_manifest.json",
                "dashboard/voucher_pubkey.json"):
        if not os.path.isfile(os.path.join(OUT, *rel.split("/"))):
            raise SystemExit("打包缺授权模块: " + rel)
    forbidden = []
    for base, _dirs, files in os.walk(OUT):
        for fn in files:
            low = fn.lower()
            bad = (low.endswith(".key")
                   or (low.endswith(".pem") and low != "cacert.pem")
                   or low == "sign_license.py"
                   # 只拦「private 开头 + 密钥类后缀」；numpy 自带的
                   # privatemod.f90 是 Fortran 测试源码，不能误伤。
                   or (low.startswith("private")
                       and low.endswith((".key", ".pem", ".txt", ".hex", ".seed", ".dat")))
                   or low in ("license_state.json", "device_id.json")
                   # v0.31：写盘残留（license_state.json.<pid>.<tid>.tmp）里带完整
                   # 激活码，和状态档同等对待；`*.tmp` 一律不进包。
                   or low.startswith(("license_state.json.", "device_id.json."))
                   or low.endswith((".tmp", ".bak", "_code.txt"))
                   # v1.19：同上，`.bak` 只盖住精确后缀；带版本号的备份会漏。
                   or ".bak-" in low or ".bak." in low
                   # v1.19：apps.json 的任何备份变体都算私有配置（真实 token /
                   # 私人目录 / 私人启动器），主体 apps.json 允许存在。
                   or (low.startswith("apps.json") and low != "apps.json")
                   # v1.09：兑换码明文清单绝不进包；只能有哈希清单+公钥。
                   or low == "voucher_payload.json"
                   or low == "voucher_codes.txt"
                   or low == "voucher_tool.py")
            if bad:
                forbidden.append(os.path.relpath(os.path.join(base, fn), OUT))
    if forbidden:
        raise SystemExit("拒绝打包：私钥/签发脚本/授权运行态混进分发包 -> "
                         + ", ".join(forbidden))
    # v1.09：哈希清单必须验签通过、且公钥确实在包里，防止漏签/换错公钥。
    try:
        sys.path.insert(0, os.path.join(OUT, "dashboard"))
        import voucher_core as _vc
        ok, _ = _vc.check_manifold()
        if not ok:
            raise SystemExit("兑换码清单验签失败，拒绝打包")
    except ImportError as e:
        raise SystemExit("打包期无法校验兑换码清单: %s" % e)
    print("  - license safety: public verifier present, no private key/signer/state")
    print("  - voucher safety: 哈希清单验签通过，无明文码/签发工具")
    # v1.13：AI 额度 key 属于用户私有运行态，出厂配置里必须是空的 ——
    # 万一打包时误并了本机 apps.json（里面有用户自己的 key），这里直接拦住。
    try:
        with open(os.path.join(OUT, "dashboard", "apps.json"), encoding="utf-8") as f:
            _pc = json.load(f) or {}
        _leak = [k for k, v in (_pc.get("api_keys") or {}).items() if str(v or "").strip()]
        if _leak:
            raise SystemExit("拒绝打包：出厂配置里带了 API key（%s），"
                             "key 只允许留在用户本机" % ", ".join(_leak))
    except FileNotFoundError:
        pass
    print("  - api key safety: 出厂配置无任何用户 API key")

    # "w" 模式自带覆盖，不需要先删旧 zip。
    # v0.36：「解压到当前文件夹」不该把 dashboard/ runtime/ 散一地，
    # 统一套一层顶层目录。启动/自启脚本全用 $PSScriptRoot 相对路径，换目录名无影响。
    top = "AgentDash-%s" % VERSION
    with zipfile.ZipFile(ZIP, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for base, dirs, files in os.walk(OUT):
            for fn in files:
                full = os.path.join(base, fn)
                rel = os.path.relpath(full, OUT).replace(os.sep, "/")
                z.write(full, top + "/" + rel)
    print("[OK]", ZIP, round(os.path.getsize(ZIP) / 1024 / 1024, 1), "MB")

    # ---- v1.19：成品 zip 的最终隐私审计 --------------------------------
    # 事故复盘：v1.15 / v1.18 的 zip 里都混进了 `dashboard/apps.json.bak-v115-2244`，
    # 含真实 token、私人目录、私人启动器清单；v1.15 的 part00（前 8MB，泄漏文件在
    # 偏移 82829）已经传到 LABOR。前面两道 os.walk 是「打包前清 staging」，
    # 万一以后又出现别的复制路径绕过 staging，这道直接读**成品 zip**兜底。
    with zipfile.ZipFile(ZIP) as _z:
        _bad = []
        for _n in _z.namelist():
            _b = _n.rsplit("/", 1)[-1].lower()
            if (_b.startswith("apps.json") and _b != "apps.json") or ".bak-" in _b or ".bak." in _b:
                _bad.append(_n)
        if _bad:
            raise SystemExit("拒绝交付：成品 zip 里混进了配置备份 -> " + ", ".join(_bad))
        # 再核一遍：包内 apps.json 必须没有任何真实凭据。
        try:
            _cfg = json.loads(_z.read(top + "/dashboard/apps.json").decode("utf-8"))
        except KeyError:
            raise SystemExit("拒绝交付：成品 zip 里找不到 dashboard/apps.json")
        _tok = str(_cfg.get("token") or "").strip()
        _keys = [k for k, v in (_cfg.get("api_keys") or {}).items() if str(v or "").strip()]
        if _tok or _keys:
            raise SystemExit("拒绝交付：成品 zip 的 apps.json 带凭据（token=%r, keys=%s）"
                             % (bool(_tok), ",".join(_keys) or "-"))
    print("  - zip privacy audit: 无配置备份、无 token、无 API key")

    # ---- v1.53：包体体检（随包 runtime 不许混进开发用的重依赖）-----------
    # 事故：2026-12-05 为了处理图片，往项目 runtime 里装了 opencv；12-08 打 v1.52 包时
    # 没人发现，包体从 45MB 涨到 91MB（cv2 未压缩 126MB，占随包 runtime 的一半以上），
    # 而 dashboard/ zoomcam/ tools/ 里**没有一行** import cv2。
    # 这类东西进交付包只会让用户白下几十 MB，所以做成硬闸门：要么删掉，要么显式改这份名单
    # （改名单等于承认「它确实要随包发」，别再靠"这次先这样"糊过去）。
    DEV_ONLY = ("cv2", "opencv_python", "matplotlib", "torch", "scipy", "pandas",
                "jupyter", "notebook", "ipython")
    with zipfile.ZipFile(ZIP) as _z:
        _sp = "/runtime/python/Lib/site-packages/"
        _hit = set()
        for _n in _z.namelist():
            if _sp not in _n:
                continue
            _p = _n.split(_sp, 1)[1].split("/")[0].lower()
            for _d in DEV_ONLY:
                if _p == _d or _p.startswith(_d + "-") or _p.startswith(_d + "."):
                    _hit.add(_p)
        if _hit:
            raise SystemExit("拒绝交付：随包 runtime 里混进了开发依赖 -> "
                             + ", ".join(sorted(_hit))
                             + "（项目代码没用到；从 runtime/python/Lib/site-packages 移走再打）")
    print("  - package audit: 随包 runtime 无开发用重依赖")

    # v1.04：给官网托管的小清单。**必须在 zip 生成后**才算得出 sha256/size。
    # download_url 留空是故意的：Morty 填真实直链之前，客户端 manifest() 校验失败，
    # 更新提示保持隐藏，不会出现「点了下不到」的按钮。
    import hashlib
    h = hashlib.sha256()
    with open(ZIP, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    manifest = {
        "version": VERSION,
        "date": datetime.date.today().isoformat(),
        "download_url": "",
        "sha256": h.hexdigest(),
        "size": os.path.getsize(ZIP),
        "filename": os.path.basename(ZIP),
        "note": "AgentDash 灵枢 " + VERSION + " is available.",
        "_todo_for_hoster": "Set download_url to a direct HTTPS link to this zip, then publish as latest.json.",
    }
    with open(os.path.join(DIST, "latest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print("  + 官网版本清单: dist/latest.json (不进 zip, 待填 download_url)")


if __name__ == "__main__":
    main()
