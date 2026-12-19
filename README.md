<div align="center">

# AgentDash

**Turn your old Android phone into a Stream Deck-style PC dashboard, webcam, and microphone.**

A free, open-core control deck for Windows — live status, app launcher, and media controls on a phone you already own. No extra hardware, no account, nothing leaves your local network.

[![Download](https://img.shields.io/badge/Download-AgentDash-2ea44f?style=for-the-badge)](https://aivaultpro.com/agentdash)
[![GitHub Release](https://img.shields.io/github/v/release/ccy123abcd/agentdash?style=for-the-badge&label=Release)](https://github.com/ccy123abcd/agentdash/releases/latest)
[![License](https://img.shields.io/badge/License-Apache--2.0-blue?style=for-the-badge)](LICENSE)
[![Rust](https://img.shields.io/badge/Built_with-Rust-orange?style=for-the-badge)](https://www.rust-lang.org/)

[Download](https://aivaultpro.com/agentdash) · [Releases](https://github.com/ccy123abcd/agentdash/releases) · [Website](https://aivaultpro.com/agentdash)

![AgentDash live PC dashboard on an old Android phone](assets/dashboard.png)

<sub>Real AgentDash dashboard screenshot: CPU, GPU, memory, network, disk, processes, and AI agent activity on a spare phone.</sub>

</div>

| **Your old phone, useful again** | **A Stream Deck without the hardware** | **Free core, yours to read** |
| --- | --- | --- |
| A drawer phone becomes a live PC dashboard: status, AI agent events, and usage at a glance, always on your desk. | One-tap app launcher, media controls, and PC actions from your phone — the macro-pad workflow, on hardware you already have. | Open-core: the Rust PC core in this repository is Apache-2.0. No account, no ads, local-network only. Camera/mic is a one-time Pro upgrade. |

## Why AgentDash?

- **Stream Deck alternative** — macro-pad style controls, app launching, and media keys on any old Android phone, instead of a $150–250 dedicated deck.
- **Phone as webcam and microphone** — Pro turns your phone camera and mic into PC devices for calls, streaming, and recording. Free 5-day Pro trial, no card required.
- **AI agent dashboard** — watch your local AI agents work: live status, events, and usage on a second screen that costs nothing.
- **Private by design** — pairing requires confirmation on the PC, the bridge protocol is authenticated, and traffic stays on your local network.
- **Written in Rust** — the PC core is a small, fast native binary. No Electron, no background bloat.

## Free vs Pro

| | Free (open source) | Pro (one-time) |
| --- | :---: | :---: |
| Live PC / AI agent dashboard | ✅ | ✅ |
| App launcher & media controls | ✅ | ✅ |
| Secure pairing (PC confirmation) | ✅ | ✅ |
| Phone as PC webcam | — | ✅ |
| Phone as PC microphone | — | ✅ |
| Voice announcements & desktop pet | — | ✅ |

Pro is a **one-time purchase (CA$4.99)**, not a subscription. Try it free for 5 days, no card required.

### ☕ Buy us a coffee, get Pro

Prefer to support development instead? **Coffee supporters receive a Pro activation key** — support AgentDash through the [official site](https://aivaultpro.com/agentdash) and your coffee comes with Pro unlocked. Same one-time key, no subscription, and it directly funds development.

## Screenshots

| App launcher | Media, camera & microphone |
| --- | --- |
| ![AgentDash one-tap app launcher](assets/launcher.png) | ![AgentDash media controls with phone camera and microphone](assets/media-camera-mic.png) |
| Launch PC apps with one tap, Stream Deck-style. | Control media, then turn on the phone camera/mic for calls and streaming (Pro). |

## Download

Install the **PC app first**, then the Android APK. The phone app alone does nothing without the PC side. One APK works for everyone: Free vs Pro is decided on the PC, never inside the APK.

| Part | Download |
| --- | --- |
| **Windows PC app (installer)** | [AgentDash-Setup-v1.67.exe](https://downloads.aivaultpro.com/AgentDash-Setup-v1.67.exe) |
| **Android phone app (APK)** | [AgentDash-v1.67.apk](https://downloads.aivaultpro.com/AgentDash-v1.67.apk) |
| All downloads & mirrors | [aivaultpro.com/agentdash](https://aivaultpro.com/agentdash) |

> [!IMPORTANT]
> Only download AgentDash from the official site or this repository's Releases. Copies from elsewhere may be modified.

## Quick start (5 minutes)

1. **Install on PC.** Run the Windows installer above. AgentDash lives in the system tray; right-click the tray icon for settings, pairing, and Pro status.
2. **Install on phone.** Download the APK above on your Android phone and install it. Android may ask you to allow installs from your browser — that is normal for APKs outside Google Play.
3. **Connect.** Put the phone and PC on the **same Wi-Fi**, or plug the phone in by **USB**. Open AgentDash on the phone; it finds your PC automatically.
4. **Confirm pairing on the PC.** A prompt appears on the PC — approve it. Pairing always requires PC confirmation, so nothing on your network can connect silently.
5. **Use it.** The phone now shows the live dashboard. Swipe/tap through the side icons for the app launcher and media controls.
6. **Try Pro free.** Enable the 5-day Pro trial (no card) to test the phone as PC webcam and microphone. In Zoom/OBS/Teams, pick the AgentDash camera/mic device after turning them on in the app.

### Troubleshooting

- **Phone cannot find the PC:** check both are on the same Wi-Fi (not guest network), or use USB. Allow AgentDash through Windows Firewall if prompted.
- **APK will not install:** allow "install unknown apps" for your browser, and make sure you downloaded the APK from the official link above.
- **Camera/mic not in Zoom or OBS:** turn camera/mic **On** in the phone app first, then re-open the device list in Zoom/OBS and select AgentDash.
- **Still stuck:** open an issue in this repository or use the contact link on [aivaultpro.com/agentdash](https://aivaultpro.com/agentdash).

## Build from source

The open-source Rust PC core in this repository:

```bash
git clone https://github.com/ccy123abcd/agentdash
cd agentdash
cargo build --release
```

## How it works

AgentDash pairs an Android app with a Rust core running on your Windows PC over your local network (Wi-Fi or USB). The phone renders the dashboard and sends control actions; the PC core executes them and streams status back. Pairing is confirmed on the PC, and every bridge connection is authenticated — a device on your network cannot silently take control.

## Status

AgentDash is actively developed. The dashboard core is free and open source; the camera/microphone bridge is the paid Pro upgrade that keeps development going. Issues and feature requests are welcome.

## License

AgentDash is **open-core** (semi-open-source):

- The code in this repository is licensed under **Apache-2.0** (see [LICENSE](LICENSE)).
- Pro features (camera/microphone bridge, voice announcements, desktop pet) are proprietary and covered by the AgentDash EULA.
- The AgentDash name and logo are trademarks of the author and are not licensed for use in derivative products.

Copyright TXJ · Tianxuanjing

---

<sub>Keywords: stream deck alternative, macro pad, phone as webcam, phone as microphone, android pc dashboard, pc remote control, ai agent dashboard, rust, windows, open core, second screen, control deck.</sub>
