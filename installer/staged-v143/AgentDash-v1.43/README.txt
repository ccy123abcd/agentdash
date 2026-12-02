AgentDash 灵枢 — PC Package · User Guide  v1.43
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
     AgentDash-v1.43/ folder - move that folder wherever you like.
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
  curl -X POST http://127.0.0.1:8865/api/events     -H "X-Token: <token from dashboard/apps.json>"     -H "Content-Type: application/json"     -d '{"source":"MY_AGENT","kind":"done","text":"report ready"}'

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
    Target     <package>\runtime\python\pythonw.exe
    Arguments  "<package>\dashboard\tray_v2.py"
    Start in   <package>
  An older shortcut named "AGENT 看板" pointed at
  dashboard\tray.py (the obsolete tray). Fix its three fields as above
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
