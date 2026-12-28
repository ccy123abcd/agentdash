# AgentDash (RustyFiles Add-on)

AgentDash is a Windows PC dashboard with an Android phone companion. This RustyFiles
add-on package contains the free core only: a native desktop window plus a local web
dashboard that shows CPU, GPU, memory, disk, network, temperatures, processes and a
quick app launcher, and pairs with the free AgentDash Android app over your local
network.

## What is included

- `agentdash.exe` — native Windows x64 executable (free core, Rust).
- `dashboard/` — local dashboard pages and the 5-step phone setup guide.
- `assets/` — UI strings.
- `LICENSE` — Apache License 2.0.

**Not included:** the Pro camera streaming and Pro voice/microphone streaming features
(and their code and resources) are NOT part of this add-on package. Pro features are
available separately from the official site: https://aivaultpro.com/agentdash-download

## Usage (5 steps)

1. **Install the Android phone app first.** Scan the QR code on the first-launch setup
   page (it opens https://aivaultpro.com/agentdash-download), or connect the phone over
   USB and click "Install via USB" on the setup page. The phone app is required — the PC
   window has nothing to pair with until the phone app is installed.
2. **Connect the phone and the PC on the same network.** Use the same Wi-Fi network, or
   enable USB tethering on the phone and plug it into the PC.
3. **Open the AgentDash app on the phone, then pair and confirm on the PC.** Click
   "Open pairing window" on the setup page; when the phone sends a pairing request,
   approve it on the PC.
4. **Use the free dashboard on the PC.** The window shows CPU, GPU, memory, disk,
   network, temperatures, processes and the app launcher; the paired phone mirrors the
   same dashboard.
5. **Optional Pro features are not in this package.** Pro camera and Pro voice streaming
   are not included in this RustyFiles add-on; get them separately from the official
   site: https://aivaultpro.com/agentdash-download

## Settings, data and removal

- Settings, pairing token, license state, logs and WebView2 cache are stored in
  `%APPDATA%\AgentDashAddon` — outside the version folder, so add-on updates never
  erase them. On Windows with a custom profile they follow `%APPDATA%`.
- Start with Windows is **off by default** (if enabled from the dashboard, it uses its
  own Run value `AgentDashRustyFilesAddon`, separate from any other AgentDash install).
- Auto-update is **off** (RustyFiles manages add-on updates).
- Uninstall: run `agentdash.exe --uninstall`. It asks the running add-on window to
  exit, removes its own Run value / scheduled task if present, writes a record to
  `%APPDATA%\AgentDashAddon\uninstall-last.json` and exits within seconds. Data in
  `%APPDATA%\AgentDashAddon` is left in place (outside the program folder), following
  the RustyFiles convention; delete that folder manually if you want it removed.

## Appearance (look.json)

When launched by RustyFiles, AgentDash follows the add-on `look.json` at runtime:
theme (light / dark / black), accent, font, text size (`text_percent`), language,
colors, and window material. `glass` is applied with the Acrylic fallback (reported in
the dashboard status as `material_requested: "glass"`, `material_applied: "acrylic"`).
Without `RUSTYFILES_LOOK`, it looks for `look.json` two folders above the program
folder (`<add-ons folder>/look.json`). `--theme` and `--lang` are accepted, and
unknown command-line arguments are ignored silently.

## Network behavior (full disclosure)

- **Local only by default:** AgentDash runs an HTTP dashboard server on port `8865`
  (the port the AgentDash phone app uses; falls back to `18965`, `28965`, `38965`,
  `15001` if busy) reachable from this PC and from devices on your local network, and a
  UDP discovery listener on port `8866` (falls back to `18966`) that only answers
  discovery queries from AgentDash phone apps (it sends no broadcasts and contacts no
  server).
- **Outbound requests happen only on explicit user action:**
  - Clicking **"Install via USB"** on the setup page downloads the official Android APK
    from `https://aivaultpro.com/downloads/AgentDash.apk` (or an APK URL you provide
    with the `AGENTDASH_ADDON_APK_URL` environment variable) to
    `%APPDATA%\AgentDashAddon\downloads\AgentDash.apk`, then runs `adb install -r`
    with the Android platform-tools already on your PC.
  - Clicking links to the official site / purchase page opens them in your default
    browser (`https://aivaultpro.com/...`).
  - The optional endpoint `POST /api/voucher/sync` (never called automatically) would
    contact `https://aivaultpro.com/api/agentdash` to report redeemed voucher hashes
    and fetch revocations; license activation itself is verified offline with Ed25519.
- **Nothing else:** no background update checks, no telemetry or diagnostics uploads,
  no analytics, no accounts, no ads. (Update check returns `store_managed` locally
  without network access.)

## Command line

- `agentdash.exe [--theme light|dark|black|system] [--lang en|zh-Hans] [--onboarding] [--server]`
- `agentdash.exe --uninstall` — undo own Run value / scheduled task, exit promptly.

License: Apache-2.0 (see `LICENSE`). Source: the `addon/rustyfiles` branch of the
AgentDash repository.
