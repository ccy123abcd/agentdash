# AgentDash（灵枢）源码 · Linux 版构建说明

> 本文件随源码包一起发，写给接手做 **Linux 桌面版** 的人/agent。
> 目标：**只做一个 Linux 版本，能跑起来、能用就行**。不要求功能对齐 Windows 版。
>
> - 源码版本：见包内 `VERSION` 与 `SOURCE-MANIFEST.txt`（本包由 `tools/package_src.py` 生成）
> - 本说明对应仓库 `v1.33`（2026-11-30）
> - 包里**只有源码**，没有任何编译产物（无 exe / zip / APK / AAB / runtime）

---

## 一、这东西是什么

一个**本机看板 + 手机当摄像头/麦克风**的小工具：

```
[Android 手机]  --WiFi/USB-->  [电脑 dashboard/server.py:8865]  --> 浏览器看板
       |                              ^
       |  摄像头 JPEG 推到 8868        |
       |  麦克风 PCM 推到 8869        |
       +------------------------------+
                                      |
                    OBS / Zoom / 微信 ← 虚拟摄像头（ZoomCam）+ 虚拟声卡
```

- **手机端**：Android APK（Java，`apk/`），负责采集摄像头/麦克风，主动连电脑推流。
- **电脑端**：Python 标准库为主的 HTTP 服务（`dashboard/`），出网页看板、收流、把画面喂给 OBS。
- **两者靠局域网直连**，不需要云、不需要账号。首次连接靠 UDP 广播 8866 自动发现，或用配对 token。

---

## 二、目录结构（哪些是 Linux 要重写的）

| 路径 | 作用 | Linux 移植 |
|---|---|---|
| `dashboard/server.py` | 主服务：HTTP + 全部 API + 页面路由（约 3.9k 行，核心） | **保留**，需改 Windows 调用 |
| `dashboard/index.html` | 看板前端（单文件，原生 JS，无框架） | 原样可用 |
| `dashboard/cam_bridge.py` | 收手机摄像头 JPEG（TCP 8868），出 `/api/cam/frame.jpg`、`/api/cam.mjpg` | 原样可用 |
| `dashboard/mic_bridge.py` | 收手机麦克风 PCM（TCP 8869），喂给声卡 | 保留，输出设备换 PulseAudio |
| `dashboard/mic_worker.py` | 麦克风独立进程（隔离 GIL，见文件头注释） | 原样可用 |
| `dashboard/netinfo.py` | 网卡/局域网地址探测 | 需改（Windows 的 ipconfig 解析） |
| `dashboard/adb_port.py` | adb 服务端口协调（本机统一 15037） | 原样可用 |
| `dashboard/watchdog.py` | 守护：服务挂了重启、USB 共享保活 | 改 systemd |
| `dashboard/tray*.py` `tray_win.py` | 系统托盘（纯 Win32 `Shell_NotifyIconW`） | **重写** → AppIndicator/GTK |
| `dashboard/shortcut.py` | 创建 `.lnk` 快捷方式（COM IShellLinkW） | **重写** → `.desktop` 文件 |
| `dashboard/extract_icons.py` `icons_dyn.py` | 从 exe 抽图标（Win32 HICON） | **重写** → 读 `.desktop` 的 `Icon=` |
| `dashboard/hwdata.py` | 硬件数据：CPU/GPU 温度、刷新率（WMI + user32 + nvidia-smi） | **重写** → `/sys/class/thermal`、`/proc`、nvidia-smi |
| `dashboard/license_core.py` | 授权（ed25519 验签 + 机器指纹） | 指纹来源要换（见下） |
| `dashboard/ed25519_pure.py` | 纯 Python ed25519 验签，零依赖 | 原样可用 |
| `dashboard/quota_core.py` `approval_core.py` | 用量/审批面板 | 原样可用 |
| `dashboard/i18n.py` | 中英文案（唯一文案来源） | 原样可用 |
| `dashboard/desktop_page.py` `setup_page.py` `homescreen_page.py` `cam.html` | 各子页面 | 原样可用（少量 Windows 文案） |
| `dashboard/update_check.py` `updater*.py` | 只读官网版本号比对（**不做自动更新**，这是明确的产品决定） | 原样可用 |
| `dashboard/_vendor/segno/` | 第三方：二维码生成（内嵌，别替换成 pip 包） | 原样可用 |
| `dashboard/icons/` `*.ico` `qr_*.png` | 图标资源 | 原样可用（.ico 需转 .png 给 GTK） |
| `zoomcam/zoomcam.py` | 把手机画面喂给「虚拟摄像头」（pyvirtualcam + ffmpeg dshow） | **重写** → v4l2loopback |
| `apk/` | Android 客户端源码（Java，手工 aapt2+javac+d8 构建） | **不用动**，直接装已发布的 APK |
| `installer/` | Windows 安装器（Inno Setup `.iss`） | **不需要** |
| `tools/` | 发版/打包/扫描/测试脚本 | 参考即可，Linux 不用 |
| `server/` | 早期残留的托盘壳，**未使用** | 忽略 |

---

## 三、依赖

### 运行时（Python 3.10+，仓库里用的是 3.13）

```bash
# 第三方只有两个（其余全是标准库）
pip install pillow psutil
# 音频回放（把手机麦克风喂给声卡）：
pip install sounddevice          # Linux 上走 ALSA/Pulse，需要 libportaudio2
```

- **Pillow**：图标/JPEG 解码
- **psutil**：CPU/内存/网络计数
- **sounddevice**：仅麦克风回放需要（`mic_bridge.py` 里是**延迟导入**的，没有也能跑，只是没声音）
- **内嵌**：`dashboard/_vendor/segno`（二维码），不要改成 pip 安装

### 外部程序（可选，缺了功能降级）

| 程序 | 用途 | 缺了会怎样 |
|---|---|---|
| `adb` | 手机 USB 调试、端口转发、USB 共享保活 | 只能走 WiFi |
| `ffmpeg` | ZoomCam 抓本机摄像头 | 虚拟摄像头不可用 |
| `nvidia-smi` | GPU 温度/占用 | 该模块显示「无数据」 |
| `pyvirtualcam` | 虚拟摄像头输出 | 同上 |

---

## 四、Linux 上最小可跑（建议先做这一步）

**先不要碰托盘、虚拟摄像头、授权**，只把「看板能开、手机能连、画面能看到」跑通：

```bash
# 1) 解压
unzip AgentDash-src-v1.33.zip && cd AgentDash-src-v1.33

# 2) 依赖
python3 -m venv .venv && . .venv/bin/activate
pip install pillow psutil

# 3) 起服务（前台跑，能直接看日志）
python3 dashboard/server.py
```

预期：终端打印监听 `0.0.0.0:8865`，浏览器打开 `http://127.0.0.1:8865/` 能看到看板。

**自检接口**（这几条不用 token，先确认服务活着）：

```bash
curl -s http://127.0.0.1:8865/api/ping      # {"ok":true,...}
curl -s http://127.0.0.1:8865/api/stats     # 系统状态 JSON
```

**手机连上来**：手机装 `AgentDash-v1.33.apk`（已发布版本，versionCode 133），
和电脑同一个局域网，打开 App 会自动发现并配对；看不到画面就手动填 `http://<电脑IP>:8865`。
端口别改：手机端默认扫 **8865/8866**。

> 端口约定（不要改）：`8865` HTTP、`8866` UDP 发现、`8868` 摄像头 TCP、`8869` 麦克风 TCP。
> 老文档里出现的 `8765/876x` 是已废弃的旧端口，别写回去。

---

## 五、Linux 必须替换的 Windows 部分（逐项）

### 5.1 托盘（`tray.py` / `tray_v2.py` / `tray_win.py`）

Windows 版用 `ctypes` 直接调 `Shell_NotifyIconW`，零依赖。Linux 上换任意一种：

- 轻量：`pystray`（Pillow 已在依赖里）
- 原生：GTK3 `AppIndicator3`（GNOME 需装 AppIndicator 扩展）

托盘里需要保留的能力（看 `tray.py` 的业务函数，直接 import 复用即可）：
启停服务、打开看板、重启服务、开机自启、显示当前连接状态（在线/离线）。

### 5.2 开机自启（`install-watchdog-task.ps1` 是 Windows 任务计划）

Linux 用 systemd 用户服务，例：

```ini
# ~/.config/systemd/user/agentdash.service
[Unit]
Description=AgentDash dashboard
[Service]
WorkingDirectory=%h/AgentDash
ExecStart=%h/AgentDash/.venv/bin/python dashboard/server.py
Restart=always
[Install]
WantedBy=default.target
```

`systemctl --user enable --now agentdash` + `loginctl enable-linger $USER`。

### 5.3 麦克风回放（`mic_bridge.py`）

协议不变：手机推 16-bit PCM 到 8869，电脑收下来喂给输出设备。
Windows 上喂的是「VB-Audio Virtual Cable」；Linux 上两种做法：

- **最简单**：`sounddevice` 直接输出到默认 sink（自己听得见，但 OBS/Zoom 抓不到）
- **要给别的程序当麦克风**：建一个 PulseAudio 虚拟输入
  ```bash
  pactl load-module module-null-sink sink_name=agentdash_mic
  pactl load-module module-remap-source master=agentdash_mic.monitor source_name=agentdash_mic_src
  ```
  然后让 `sounddevice` 输出到 `agentdash_mic` 这个 sink，其他程序选 `agentdash_mic_src` 当麦克风。

### 5.4 摄像头虚拟设备（`zoomcam/zoomcam.py`）

Windows 用 `pyvirtualcam` + `ffmpeg -f dshow`。Linux：

```bash
sudo modprobe v4l2loopback video_nr=10 card_label="AgentDash Cam" exclusive_caps=1
```
把帧写进 `/dev/video10`（`pyvirtualcam` 支持 v4l2 backend，或直接 `ffmpeg -f rawvideo` 管道）。
本机摄像头源用 `ffmpeg -f v4l2 -i /dev/video0` 替换 `dshow`。

### 5.5 机器指纹（`license_core.py`）

Windows 版指纹 = `MachineGuid` + 磁盘 UUID + 主板 + BIOS + CPU 的 SHA-256 前 16 字节。
Linux 等价物：

- `/etc/machine-id`（首选，稳定）
- `/sys/class/dmi/id/product_uuid`、`board_serial`、`bios_version`（需 root 才能读全）
- 组合后同样取 SHA-256 前 16 字节

⚠️ **授权逻辑本身不要改**：验签、位掩码、试用期、换绑规则都在 `license_core.py`，
它决定了付费用户的权益。移植只换「指纹怎么算」，不要加任何绕过/后门/通用码。
Linux 版如果要单独定价，让 Morty 那边出新的授权配置，别在客户端里硬改。

### 5.6 硬件数据（`hwdata.py`）

| Windows 来源 | Linux 替代 |
|---|---|
| WMI `Win32_TemperatureProbe` | `/sys/class/thermal/thermal_zone*/temp` |
| `user32.EnumDisplaySettingsW` 取刷新率 | `xrandr --current` 或 DRM |
| `nvidia-smi` | 一样可用 |
| `psutil` 的 CPU/内存/网络 | 一样可用 |

读不到的项**返回 `None` 就行**，前端已经按「无数据」显示，不要为了凑数据去猜。

### 5.7 图标与快捷方式（`extract_icons.py` / `shortcut.py`）

- 图标：Windows 是从 `.exe` 抽 HICON；Linux 应用都有 `.desktop` 文件，
  直接读 `Icon=` 字段（可能是主题图标名，去 `/usr/share/icons` 找 PNG/SVG）。
- 快捷方式：`.lnk` → `.desktop` 文件，写到 `~/.local/share/applications/`。
- 这两块是「桌面应用启动器」功能，**可以最后做**，不影响核心链路。

### 5.8 USB 共享 / adb

Windows 版靠 `svc usb setFunctions rndis` 开 USB 网络共享、靠 adb 保活。
Linux 上：

- USB 网络共享：`nmcli` 管（手机插上后 NetworkManager 会多一个 `usb0` 网卡），
  或者直接让用户用 `adb reverse tcp:8865 tcp:8865`（走 adb 通道，最省事）。
- adb 服务端口：代码里统一用 **15037**（`adb_port.py`），不要改回 5037
  （Windows 保留端口段会撞，Linux 上没这问题但保持一致省心）。

---

## 六、构建与分发（Linux）

没有 Gradle/CMake 这类构建系统，**Python 直接跑源码**就是全部构建过程。

```bash
# 开发跑
python3 dashboard/server.py

# 打包成单目录（推荐，别做单文件，音频子进程用得到相对路径）
pip install pyinstaller
pyinstaller --noconfirm --name AgentDash \
  --add-data "dashboard: dashboard" \
  --hidden-import sounddevice \
  dashboard/server.py
```

分发包建议：`AgentDash-linux-v1.33.tar.gz`（含 `.venv` 或 PyInstaller 产物 + `VERSION`），
外加一份 `.desktop` 启动项。

**验收标准（自检清单）**：

- [ ] `python3 dashboard/server.py` 起得来，`/api/ping` 返回 ok
- [ ] 浏览器能打开看板，数字在动
- [ ] 手机 APK 能连上（自动发现或手填 IP），摄像头画面能看到
- [ ] 断开手机 → 看板 3 次轮询后显示离线，不崩
- [ ] 关掉服务再起，端口不被残留进程占着

---

## 七、红线（必须遵守）

1. **不许把开发机/用户的私人信息写进代码或文档**：内网 IP、绝对路径、token、密钥、用户名。
   仓库自带扫描器：`python3 tools/scan_private.py <包或目录>`，命中即不许发。
2. **私钥绝不进包**：`apk/keystore/debug.keystore` 已从包里剔除；要给 Android 重签名，
   自己 `keytool -genkeypair` 生成一份（默认口令 `android`，别名 `androiddebugkey`）。
3. **授权不许绕过**：不做通用码、测试码、后门、本地改状态。
4. **端口不许改回 876x**（8865/8866/8868/8869 是手机端写死的）。
5. **不做自动更新**：`/desktop` 只读官网 `latest.json` 比版本号给个跳转按钮，
   不下载、不替换、不停进程（这是产品决定，不是没做完）。
6. **Android `targetSdk` 保持 34**，别升 35/36（会撞 Android 15+ 的前台服务限制）。

---

## 八、遇到问题先看哪里

| 现象 | 先看 |
|---|---|
| 服务起不来 | `dashboard/run.log`（`pythonw` 下 stdout 是 None，代码会兜底写文件） |
| 手机连不上 | `/api/stats` 里的本机 IP 对不对；防火墙 8865/8866 放行 |
| 有画面没声音 | `mic_bridge` 是不是延迟导入失败（缺 `sounddevice`/`libportaudio2`） |
| 托盘图标不显示 | GNOME 要装 AppIndicator 扩展 |
| 授权一直未激活 | 指纹算法改过 → 换绑（每自然月 2 次），别硬改状态文件 |

仓库里还有两份文档值得看：`README.md`（Windows 版全貌 + 各版本演进）、
`RELEASE.md`（发版纪律与红线，含事故记录）。
