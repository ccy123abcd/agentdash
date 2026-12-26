# AgentDash Rust 版 · 架构规格（正式版）

> 建立日期：2026-12-14。用户拍板：电脑端用 Rust 重写，**只做"好搬 + 中等"**，
> 难搞的系统绑定层（托盘 / 麦克风 / 摄像头 / 看门狗 / 注册表 / UAC）**暂不做**。
> 目标：先用起来，运行稳定后再逐步全替换。本文件只增不改（和 RELEASE.md 同一纪律）。

## 一、版本管理（用户特别强调：专门一个 Rust 版本，不许污染 v1.xx）

- **代码位置**：同一仓库 `E:/Projects/agentdash/rust/` 子目录。与 Python 版 `dashboard/` 并列，
  共用前端 `dashboard/index.html` 和历史文档，不另起仓库、不开分支。
- **版本线**：Rust 版独立版本号，从 **r0.01** 起（Python 版当前 v1.67，两条线互不相干）。
  - 版本文件：`rust/VERSION`（内容 `r0.01`）。
  - git tag 前缀：`rv0.01`、`rv0.02`…（`git tag -a rv0.01`），与 `v1.xx` 一眼区分。
  - CHANGELOG：Rust 版单独记在 `rust/CHANGELOG.md`，不写进根目录的 CHANGELOG.md。
- **发版纪律**：Rust 版改动 → 更新 `rust/VERSION` + `rust/CHANGELOG.md` → commit
  `[rv0.01]` → `git tag -a rv0.01` → `git push backup main --tags`。**没打 tag 不算做完**。
  纯自用调试（未跑通）可以不打 tag，但一旦开始"给用户用"就必须走完整流程。
- **Python 版绝不受影响**：不得修改 `dashboard/`、根目录 `VERSION`、`apk/`、`installer/`。
  Rust 版任何构建产物不进 PC zip / EXE / APK。

## 二、共存与端口（用户拍板：独立端口并行跑）

- Python 版 8865（或 portcfg 让位后的 .port）**保持不动**、继续服务现有手机。
- Rust 版默认端口 **18865**（对应 Python 的 ALT_PORTS 首选），可用环境变量
  `AGENTDASH_RUST_PORT` 覆盖。Rust 版**不写** `dashboard/.port`（那是 Python 版三方共享状态）。
- 单实例锁用独立端口或文件（如 `rust/.instance.lock`），不与 Python 的 `INSTANCE_LOCK_PORT` 冲突。
- UDP 发现协议保持 `AGENTDASH?` → `AGENTDASH!<ip>:<port>`；Rust 版回**自己的端口**，
  手机如需连 Rust 版，靠 UDP 发现自动跟随，不重装 APK。
  注意：两个版本同时跑会同时回 UDP 发现，手机取最先到的包——自用验证时**只开一个**服务，
  或靠明确 IP/端口直连区分。
- r0.09 修正（真机事故）：回包里的 IP 必须是**电脑到手机这条链路的本机 IP**
  （对齐 Python `local_ip_for()`，UDP `connect(手机源地址)` 后读 `local_addr()`），
  **不是请求源 IP**。源 IP 是手机自己的地址，回给手机会让它连自己 →
  `Connection refused` → 页面永久「正在寻找电脑」。端口仍回 Rust 自己的 HTTP 端口。
  闸门期间可用 `AGENTDASH_RUST_DISCOVER_PORT` 避开生产 8866。

## 三、一期范围（用户拍板：看板 + 只读 API 骨架）

### 做
1. HTTP 服务：多线程，绑定 `0.0.0.0:<Rust 端口>`，静态文件服务复用 `dashboard/index.html`
   （前端一个字不改）。
2. UDP 8866 发现协议：`AGENTDASH?` → `AGENTDASH!<ip>:<port>`。
3. 鉴权：token 从 `dashboard/apps.json` 读（只读，不写）；`X-Token` 头 / `?k=` 查询参数，
   **`?k=` 优先命中直接放行**（避免 v1.67 的 `_authed()` 先记账锁 IP 陷阱）。
4. 只读 API（返回结构与 Python 版对齐，前端能直接渲染）：
   - `/api/ping`、`/api/stats`、`/api/net`、`/api/mic/status`、`/api/cam/status`
   - `/api/events`、`/api/i18n`、`/api/license/status`
   - `/icons/*`、`/manifest.json` 等静态资源
5. 好搬的纯逻辑（能搬多少搬多少）：i18n 文案表、授权状态读取（只读）、端口配置解析。
6. 运行数据采集：一期先用轻量实现（读系统信息 / 静态占位），不强求与 Python 版采集口径完全一致。

### 不做（明确边界，用户拍板"难搞的不做"）
- 托盘（tray / tray_v2 / tray_win）、系统通知、自启、注册表、快捷方式。
- 麦克风桥（mic_bridge / sounddevice / VB-Cable）、摄像头桥、视频流。
- 看门狗（watchdog）、进程守护、UAC 提权、adb 唤起。
- 任何写入 API（配置写入 / 配对确认 / 更新安装 / 授权激活）——一期只读。
- 前端可见内容不改 → 不触发 i18n 双语改动（Rust 只提供数据，文案表沿用现有键）。

### 降级行为（前端能跑起来但不崩）
- 未实现的 API 返回明确 JSON（如 `{"error":"not_implemented","module":"mic"}`）
  或 Python 版同结构的空值；绝不返回 500 或HTML错误页把前端搞崩。
- `/api/mic/status` 一期可返回 `{"on":false,"error":"rust_stub"}` 之类，
  前端显示"未连接"即可。

## 四、验证标准（一期能不能算"跑起来"）
1. `cargo build --release` 通过，无警告或警告可接受。
2. Rust 版独立端口启动，Python 版 8865 同时正常、互不干扰。
3. 浏览器/手机访问 Rust 端口：`/` 看到完整看板页面，`/api/ping` 回 200。
4. UDP 发现回 Rust 端口。
5. 前端调用的各个只读 API 返回结构对齐，页面无 JS 报错、无空白卡片。
6. 闸门测试（rust/tests/ 或 tools/）锁住：端口隔离、鉴权顺序、`?k=` 优先、发现协议。

## 四之二、资源占用对比（用户 2026-12-14 要求，必须有）

重写有没有意义要靠数字说话，不靠感觉。基线数据写在 `rust/BENCHMARK.md`：
- **基线采集时机**：Python 版仍在正常运行时先采，存证不丢（v1.67 生产版）。
- **对比口径完全一致**：同样的指标、同样的采集方式、同样的空闲/运行状态。
- **必比指标**：
  1. 常驻内存 RSS（主进程 + 子进程总和）；
  2. 进程数 / 线程数 / 句柄数；
  3. CPU 占用（空闲稳态）；
  4. 磁盘占用（分发包体积 / 解压后体积）；
  5. 启动耗时（冷启动到 `/api/ping` 200）。
- **一期说明**：Rust 一期只做看板骨架，功能少于 Python 版，对比时必须注明
  "同等功能下"的口径差异，不许拿缺失功能当"节约"来邀功。诚实标注哪些是功能差异、
  哪些才是实现差异带来的真正节约。

## 五、完整移植路线图（用户 2026-12-14 拍板：彻底开发完、能正常用了才切换）

> 用户原话「肯定要彻底开发完再切啊，确保我能正常使用才行」。
> 目标：**Rust 版功能追平 Python v1.67，用户实际用一段时间无问题后，才切换主服务。**
> 在此之前 Python 版始终是生产版，Rust 版只在独立端口自用验证。
> 每一阶段都必须「写完 + 闸门测试 + 真机/浏览器实验 + 打 rv0.xx tag」才算完成，
> **不许拿没验过的东西冒充完成**（用户反复强调的铁律）。

### 阶段清单（按依赖顺序，每阶段一个 rv0.xx tag）

- **r0.01 ✅ 已完成**：看板骨架 + 静态前端 + UDP 发现 + 只读 API + 鉴权 + 启动脚本 + 资源基线。
- **r0.02 ✅ 已完成**：真实 CPU / 内存 / 系统信息 / 进程，对齐 `/api/stats`（GPU/网络流量仍诚实标注待搬）。
- **r0.03 桥协议基础（2026-12-14 实际交付）**：按现有 APK 协议重写握手（不抄 Hermes 的 AUTH），
  收流骨架 + 状态接口 + 独立端口 18868/18869，默认关闭；不搬虚拟声卡。
  原计划的「配置写入 + 事件流」顺延到 r0.04。
- **r0.02 原说明（保留）**：真实 CPU / 内存 / GPU / 进程 / 磁盘 / 网络流量 / 系统信息，
  对齐 Python 的 `/api/stats` 口径，页面显示真实数字而非 0。用 windows-sys 调系统 API。
  **验收**：浏览器页面能看到与 Python 版接近的真实数据（CPU%/内存/GPU温度/进程列表），
  两版并排截图对比，误差在合理范围。
- **r0.03 配置写入 + 事件流**：`/api/config` 写入、事件流读写、审批、i18n 切换。
  > 2026-12-14 阶段调整：Hermes 融合先行落地为「r0.03 桥协议基础」，本条顺延到 r0.04。
  > **r0.04 已交付**：配置白名单写入 + events.jsonl 读写 + TTS 短句；审批核心仍未搬。
- **r0.04 ✅ 已完成**：配对与鉴权完整流程（窗口/确认/限速/老 APK 窗口放行）。
  PC 确认暂用本机 `/api/pair/confirm`，系统托盘弹窗未做（r0.07 再搬）。
- **r0.05 ✅ 已完成**：麦克风桥 18869 TCP + 握手 + PCM 收 + VB-CABLE 渲染（cpal）。
  闸门只发静音验证声卡真打开、PCM 真进队列；听感留用户实测。
- **r0.06 ✅ 已完成**：摄像头 MJPEG 流 `/api/cam.mjpg`，格式对齐 Python
  `multipart/x-mixed-replace; boundary=frame`；按 seq 去重、20 秒无帧断开。
  闸门用模拟 APK 推流在 HTTP 端读到两帧；**真实 OBS 媒体源显示仍待用户自用确认**。
- **r0.07 ✅ 已完成（代码+闸门）**：Win32 托盘 + 配对 MessageBox 确认 + 独立自启项
  `AgentDashRust` + 端口修复 UAC 脚本 + 单例 watchdog（`--watchdog-loop` / `--watchdog-check`）。
  **真实托盘可见/点击、UAC 提示、注册表写入、杀进程重拉未在本机交互桌面实测**，
  必须用户自用确认后才能切主服务。
- **r0.08 ✅ 已完成（代码+闸门）**：独立绿色 zip（不是 Windows 安装器 EXE）+ 首启 token +
  用户手动执行的 Python↔Rust 自启切换脚本。包内无 Python 源码/运行时/生产 token。
  **切换脚本未真写注册表、真实托盘/UAC/OBS/听感未实测**；用户自用验收后才切主服务。
- **r0.09 ✅ 已完成（真机事故修复）**：UDP 发现回包改为「电脑到手机这条链路的本机 IP」
  （`local_ip_for()`，不是请求源 IP），并加 `AGENTDASH_RUST_DISCOVER_PORT` 闸门避让端口。
  真机连自己被拒的根因修复；资源口径沿用 r0.08，不拿修复邀功。
- **r0.10 ✅ 已完成（代码+闸门）**：对齐现有前端的**兑换码激活**。`AGENTDASH-` 码走
  SHA-256 哈希 + Ed25519 已签清单本地验真，只写 `VOUCHER-<hash>`，不存明文码；
  `/api/license/activate` / `/api/license/open-buy` / 真实 `/api/license/status` 已接，
  `/api/stats.license` 同步。清单与公钥随包分发（只有 hash/签名/公钥），无私钥。
  **只覆盖 `AGENTDASH-` 兑换码**；AD3、b64u 服务器 license、在线换绑/吊销同步未做。
  真码只由用户在设置页手动输入，代码/包/日志/截图/测试记录/LABOR 留言一律零命中。
- **r0.11 ✅ 已完成（真机事故修复）**：`/api/stats.top` 从字面量 `{}` 改为 `[]`。
  r0.10 真机验证出现页面每 ~5 秒 `offline() from page` 重载，根因是共用前端
  `renderStatus()` 对 `d.top` 调 `.slice()`，而 Rust 返回空对象（真值、无 `.slice`）。
  只修数据类型，不改前端、不改鉴权顺序、不碰 Python 版；新闸门 `tools/test_rust_v011.py`
  锁住数组类型与错误 token 403。摄像头「开」按钮此前点不动是该重载死循环的连带现象，
  本版只解除阻断，不冒充摄像头/OBS 已验收。
- **r0.12 ✅ 已完成（显示数据修复）**：左侧链路指示 `riNet` 一直「离线」不是主连接断，
  而是 Rust `/api/net`、`/api/stats.health.net` 占位空串、`health.cam.link` 写死。
  新增 `src/netinfo.rs` 对齐 Python `dashboard/netinfo.py` 的网卡扫描口径
  （描述关键字 + IPv4 行 + 10 秒缓存，不认本地化名称、不写死 IP），
  给 `/api/net`、`health.net`、cam/mic `status.link` 供数，`link_of()` 按客户端
  地址前三段判 usb/wifi/other。只补显示数据，不改推流/鉴权/前端/Python/APK；
  新闸门 `tools/test_rust_v012.py` 29/29 PASS。
  真机 `riNet` 稳定显示与 OBS 联动仍待用户验收。
- **r0.13 ✅ 已完成（代码+闸门，对齐 Python 缺口）**：多媒体页的媒体键/音量/静音此前是
  Rust 移植占位（`/api/media` = not_implemented，`/api/stats.audio` 写死）。
  新增 `src/media.rs` 用 windows-sys 手写 WASAPI COM vtable（零新增依赖，加 3 个 feature），
  按 Python `do_media()` 同一口径：keybd_event 发 VK_MEDIA_PLAY/NEXT/PREV，
  `IAudioEndpointVolume` 读写默认播放设备的音量/静音；COM 接口每次现取不缓存、
  音量写进程级 Mutex 串行化。`/api/media` 接 `{action,value}`→`{ok,msg,audio}`，
  `/api/stats.audio` 改真值。不改录音 sink/推流/前端/Python/APK；
  闸门 `tools/test_rust_v013.py` 29/29 PASS（幂等写回当前音量、不切静音不发媒体键），
  真机按钮听感/OBS 仍待用户验收。
- **r0.14 ✅ 已完成（代码+闸门）**：WorkBuddy 语音提示钩子全链路（修 r0.13 双击后「语音没了」）。
  新增 `src/workbuddy_hook.rs`：exe 增加 `--hook-notify [--port N]` 通知子命令（stdin 读钩子事件、
  派生 done/approval、POST 本机 `/api/events`，异常 exit 0）与 `--hook-status/install/uninstall`；
  `/api/workbuddy/hook` 改真实状态，接 `POST /api/workbuddy/hook/install|uninstall`，
  只认领自己的条目、先备份、原子写、失败回滚、路径运行时推导。`json.rs` 加 `to_pretty()`。
  不改 APK/Python/前端；闸门 `tools/test_rust_v014.py` 43/43 PASS。
  真机 WorkBuddy 触发后手机出声仍待用户自用确认。
- **r0.15 ✅ 已完成（代码+闸门）**：HERMES 通知钩子全链路（对齐 Python v1.36）。
  新增 `src/hermes_hook.rs`：exe 增加 `--hermes-notify [--port N]` 通知子命令（stdin 读
  `pre_approval_request`/`post_llm_call` → approval/done，脱敏、平台/空产出/静音过滤、
  `--selftest approval|done`、`--print-config`，异常 exit 0）；GET `/api/hermes/hook` 改真实状态，
  接 `POST /api/hermes/hook/install|uninstall` 读写 `<HERMES>/config.yaml`（marker 段、先备份、
  自检回滚、已有别人 hooks: 时拒绝 code 3）、`shell-hooks-allowlist.json` 与旁挂 json；
  老 Python 钩子条目/白名单/脚本认领替换并可在卸载时清理。命令直接指向本 exe（不复制 .py）。
  不改 APK/Python/前端；闸门 `tools/test_rust_v015.py` 52/52 PASS。
  本机真实 HERMES 仍是 Python 钩子，按红线未自动改写，等用户点「接入」。

### r0.16（2026-12-16）：USB 网络共享自动开启 + 已 root 手机默认每次都开
- 新增 `src/tether.rs`，由 watchdog 每轮巡检调用（对齐 Python `ensure_usb_tether`）：
  `usb_tether` 三态（never 不动 / always 手机在线且 rndis0 无 IP 就开 / auto 默认）；
  **auto 下已 root 手机（adb shell 查得到 su/magisk，只查存在不执行 su）等同 always**，
  跳过 WiFi 探测直接 `svc usb setFunctions rndis`；未 root 手机沿用 Python（wlan0 ping 通就不开）。
  adb 固定端口 15037，唯一物理机序列号，adb 离线看 Windows RNDIS，15s 冷却。
- `--tether-once [--force]` 单次巡检子命令；`netinfo::refresh()`；独立包新增 `platform-tools/`
  （adb.exe + 两个 DLL + NOTICE）。设置页 auto 提示中英同步（root 手机自动开）。
- 闸门 `tools/test_rust_v016.py` 52/52 PASS；单测 66/66；v001~v016 全过。APK/Python 运行代码未改。

### r0.17（2026-12-16）：看板面板数据补齐 + 链路指示修复
- 用户反馈 r0.16 真机「什么都没显示 + Wi-Fi/USB 不断跳动」。新增 `src/metrics.rs`（GPU/磁盘/
  网卡吞吐/手机电量/uptime）、`src/hwdata.rs`（温度/风扇/刷新率/电池/ping，5s 后台）、
  `src/hermes_l0.rs`（winsqlite3.dll 只读 HERMES state.db → 用量账本/事件，/api/usage）、
  `src/quota.rs`（apps.json api_keys → DeepSeek/OpenRouter 余额，curl -K stdin 传头，/api/quota）。
- `hardware.rs` 补 sysinfo 全字段 / 进程磁盘 IO / 内存 TOP / 应用启动器 apps / 白名单 procs。
- `api.rs` health.mic 用完整状态（带 link），修 3s tick 覆盖 railMic 导致 USB/WiFi 跳动；
  `config::hosts_csv()` 改用 `netinfo::info().hosts`（USB 优先），不再注入 127.0.0.1 占位。
- 后台采集在 `AGENTDASH_RUST_NO_WATCHDOG=1` 时不起（闸门隔离）。APK/Python 运行代码未改。
- 闸门 `tools/test_rust_v017.py`；单测 77+；v001~v017 全过。

### r0.18（2026-12-16）：设置页功能补齐（启动/文件夹/图标/审批/诊断/更新/兑换码/自检）
- 用户反馈「打开软件的功能还不能使用，每个功能都要实现并且测试」，另指出播放键三角被切成暂停竖线。
- 新增 `launcher.rs` / `icon.rs` / `http_client.rs` / `approval.rs` / `diagnostics.rs` /
  `claude_l0.rs` / `updater.rs` / `voucher.rs` / `mic_sample.rs` / `apk.rs`；`hermes_l0.rs` 补自检。
- 对齐前端所有调用点：配置全字段与 apps 校验、启动器、文件夹扫描、图标、审批代理、诊断预览/发送、
  HERMES/Claude 自检、更新检查/下载/安装、兑换码状态/同步、mic WAV、APK 元数据/下载。
- 新增 `tools/test_rust_v018.py`（35/35），v001~v017 全回归；中英 parity 四项全空。
- 共享前端 `dashboard/index.html` 播放键恒为三角 +「播放」，不再用本地假 `isPlaying` 切成暂停。
- APK/Python 运行代码未改；更新安装 worker 的真实联网升级仍未实测，等用户自用确认。

### r0.19（2026-12-16）：修 exe 启动工作目录（OBS"打开了又报错"）
- 用户真机反馈 YouTube 能开、OBS 打开后又报错；抓 OBS Error 窗口读到 `Failed to find locale/en-US.ini`。
- `launcher.rs` exe 类型从 `ShellExecuteW` 改为 `CreateProcessW` + `lpCurrentDirectory`=exe 所在目录；
  url/lnk 保持 ShellExecute。`OBS_DATA_PATH` 环境变量方案实测不必要，仅设 cwd 即够。
- 新增 `tools/test_rust_v019.py`（5/5，本机无 OBS 时 SKIP）；v018 35/35、串行单测 102/102、
  v001~v017 全过、隐私零命中。Python 1.67/APK 未动。启动器 taskkill 竞态另案待用户点头。

### r0.20（2026-12-16）：虚拟摄像头复用 Python + 升级清理 + 默认前置
- 用户拍板：DirectShow 喂帧不重写 Rust，继续用 Python `zoomcam.py`；Rust 只负责
  「叫它上班」并把端口 / apps.json 指到 Rust 这边，不复制一份复杂实现。
- 接线：`main.rs` → `zoomcam.rs::ensure_zoomcam()` → 环境变量
  `AGENTDASH_PYTHON` / `AGENTDASH_ZOOMCAM` → detached 拉起 Python 脚本；
  `AGENTDASH_BASE` / `AGENTDASH_APPS_JSON` 由 Rust 传给脚本，38999 单实例锁双保险。
- 包边界：独立包仍不带 Python runtime / `.py`；没设环境变量就静默跳过，主功能零影响。
- 默认前置走共享前端 `camState().cam` + `camFlip()`，不碰 APK 版本线；
  升级清理走 `cleanup_old.bat`（先 watchdog、后 server、再确认端口）。

### r0.21（2026-12-16）：修 r0.20 启动器闪退（bat 解析）
- r0.20 的 `cleanup_old.bat` 用 LF + 中文注释 + caret 折行，cmd 在 `chcp 65001` 下
  解析乱，清理没执行，双击窗口一闪就退；r0.19 服务未被打断。
- 约束写进实现：`cleanup_old.bat` 必须 CRLF + 纯 ASCII 注释；
  PowerShell 过滤 watchdog 用单行 `Where-Object`，不许用 `^` 折行；
  `package_rust.py` 用 `write_bat()` 写 `.bat`，不许再用 `write_text()`。
- 闸门 `tools/test_rust_v021.py` 静态 + 干跑双验证，不碰真实进程。

### r0.22（2026-12-16）：麦克风冷启动自动连接（对齐 wake.py）
- 用户长期反馈：打开 AgentDash 后麦克风左下角灰，必须手机端关开一次才连。
- 共享前端两处修：`loadConfig()` 之后按 `mic_auto` 主动 `micStart()`；
  `micTick()` 对 standby 且服务端无流的情形独立限频催重连（不再被「待机算 on」吞掉）。
- Rust 新增 `src/wake.rs`：意图记录（每 5s）+ 开机按意图 adb 唤醒（3s 后一次）。
  红线：摄像头默认关、只在意图 true 时唤；麦克风要 mic_auto；未授权两边不唤；
  host 只从本机网卡探测，绝不写开发机 IP。
- `zoomcam.py` 的锁端口可用 `AGENTDASH_ZC_LOCK_PORT` 覆盖（默认 38999），
  让闸门在生产 ZoomCam 运行时也能起隔离实例；Python 版默认行为零变化。
- 闸门 `tools/test_rust_v022.py` 10/10，单测 109/109。

### r0.23（2026-12-16）：mic 唤醒改由 mic_auto 驱动
- r0.22 真机终验：双击新版后手机没自动连，因为 wake 读的是安装目录新建的空意图文件
  （intent.mic=false），前端 micStart 又只在 WebView 重载时跑。
- mic 唤醒条件改成只看 `mic_auto`（设置页持久开关，关麦仍不唤）；
  cam 仍严格 `intent.cam && pro`，隐私红线不动。
- 闸门 `tools/test_rust_v023.py` 5/5，单测 109/109。

### r0.24（2026-12-17）：旧 Python 共存接管 + 干净环境依赖
- **发现端口接管**：`discovery::serve()` 在 8866 被占用时不再退出，每 2 秒重试 bind；
  端口释放后自动接管回包，手机零改动重新发现到 Rust 端口。
- **旧版接管**：`cleanup_old.bat` 除清旧 Rust 外，按命令行停掉旧 Python AgentDash
  （watchdog 优先，再 tray/server/mic_worker/zoomcam），并把 HKCU Run 里旧的
  AgentDash/ZoomCam 值移出（先导出 `legacy-run-backup.reg` 备份；`AgentDashRust` 保留）。
- **包内依赖（r0.24 起正式包口径）**：`runtime/python`、`zoomcam/zoomcam.py`、
  `apk/dist/agent-dash.apk`、`deps/OBS-Studio-33.0.3-Windows-x64-Installer.exe`、
  `deps/VBCABLE_Driver_Pack46.zip`；`install_deps.bat` 每次启动先查 OBS 卸载项与
  VB-CABLE 音频类驱动，缺失才 `RunAs` 静默安装。打包脚本内置两份依赖的固定 sha256/大小校验，
  复制 `runtime/python` 时按 Python 正式包口径排除 `__pycache__`/`.pyc`/本机配置。
- **启动器**：`启动AgentDash.bat` 显式设 `AGENTDASH_RUST_BRIDGE=1`、`CAM_PORT=8868`、
  `MIC_PORT=8869`、`AGENTDASH_PYTHON`、`AGENTDASH_ZOOMCAM`（手机端端口写死 8868/8869）。
- **说明页**：`/setup`、`/desktop`、`/homescreen` 由 `pages.rs` 通过 `render_page.py`
  （stdin 传参，token 不进命令行/日志）调用随包 Python 页面模板渲染；非本机且未带正确
  `?k=` 时只显示说明不给凭证。
- **隐私扫描**：改扫最终 zip（`scan_private.py` 对散文件只取 basename，认不出
  `runtime/python/` 白名单会误报）。
- 闸门 `tools/test_rust_v024.py` 17/17；v021 闸门同步新清理脚本 10/10。

### r0.25（2026-12-17）：应用图标 + 电脑端快捷方式
- `dashboard/agent.ico` 改为 `tools/make_app_icon.py` 生成的多尺寸图标（16~256），
  深色圆角底 + 蓝绿资源条，对齐 APK/PWA 品牌；≤24px 用 3 根粗条，≥32px 4 根条 + 基线。
- `rust/tools/make_shortcuts.bat`：首次启动由打包启动器调用，在桌面与开始菜单创建
  `AgentDash 灵枢.lnk`（目标 `start-rust-test.bat`，图标 `dashboard\agent.ico`，工作目录安装根）；
  只补缺不覆盖；支持 `AGENTDASH_SHORTCUT_DIR` 供闸门重定向到临时目录。
- 包内新增 ASCII 启动器副本 `start-rust-test.bat`（与 `启动AgentDash.bat` 同内容）。
- 闸门 `tools/test_rust_v025.py` 18/18。

### r0.26（2026-12-17）：托盘菜单对齐 Python v1.67 + 正式版口径
- `tray.rs` 重写为与 Python `tray_v2.py` 同构：状态/手机/更新三行 + 分隔线 + 18 个动作，
  标签统一从随包 `assets/ui_zh.json` / `ui_en.json` 读取；双击托盘打开 `/desktop`。
- 所有动作接真实实现（复制手机地址、USB 共享、重装 APK、麦克风重设、防火墙放行、
  修复端口占用、重启/退出、自启、切换语言、检查更新、购买链接带设备码）。
- 正式版口径：升级安装启动器改名 `启动AgentDash.bat`；清除源码/脚本/规格标题中残留的
  「验证版 / validation build」措辞。
- 闸门 `tools/test_rust_v026.py` 12/12；串行单测 112/112。

### r0.27（2026-12-17）：托盘/快捷方式换用设计稿图标
- 设计源图 `dashboard/agent-icon.png`（512×512 RGBA）；`tools/make_app_icon.py` 优先从源图
  生成多尺寸 `dashboard/agent.ico`（16~256，LANCZOS），源图缺失才退回旧程序化绘制。
- Rust 托盘与桌面/开始菜单快捷方式统一使用 `dashboard/agent.ico`。
- 闸门 `tools/test_rust_v027.py` 9/9。

### r0.28（2026-12-17）：录音尾音修复 + 托盘右键回调 + 更新器端到端 + Setup
- `audio_sink.rs` 对齐 Python `mic_bridge`：8 帧预缓冲（160ms）/18 帧上限（360ms）/超限整帧丢最旧
  回落到 8 帧/水位闭环线性插值重采样（0.97~1.03）/新连接重置队列与漂移状态；
  `/api/mic/status` 增加 `qms`、`under`、`drop`、`drift` 诊断。
- `tray.rs` 回调按 `TRAY_CALLBACK`（0x8001）+ `lParam & 0xFFFF` 分发右键/双击，`NIM_SETFOCUS`
  补齐结构体字段；右键菜单恢复。
- `updater.rs` 测试模式可重定向安装根与清单 URL；安装 .ps1 写 UTF-8 BOM；正式分支保留用户配置、
  更新 Run/快捷方式/钩子；本地 mock 清单端到端闸门覆盖。
- `rust/tools/build_setup.py` 生成 Inno Setup 安装器；开机自启 Run 走
  `cmd /c start start-rust-test.bat` 保留启动器环境变量。
- 闸门 `tools/test_rust_v028.py` 17/17；串行单测 114/114。

### r0.29（2026-12-17）：电脑端浏览器直接打开页面空白修复
- `api.rs` `serve_index()`：回环来源且 Host 为本机名（`127.0.0.1`/`localhost`/`[::1]`/`::1`）时，
  在 `</head>` 前注入 `localStorage.setItem('agent_dash_token', "<token>")`；外站 Host 不注入
  （防 DNS rebinding），局域网/手机请求与 `?k=` 路径不变。
- 闸门 `tools/test_rust_v029.py` 9/9；串行单测 114/114。

### r0.30（2026-12-18）：VB-CABLE 默认播放守护 + 无窗口启动 + Rust 清单识别
- `audio_guard.rs`：保存启动时原默认播放设备（3 角色）；每 60 秒检查，默认播放被 VB-CABLE
  占用才恢复真实扬声器/耳机；托盘退出与启动器退出后 `--restore-audio` 恢复；用户自选设备不动。
- `start-hidden.vbs` / `启动AgentDash.vbs`：快捷方式/自启/Setup/更新器都走 wscript 隐藏启动，
  不再弹黑色命令行窗口；bat 保留排查用途并带「关窗口不影响使用」中英提示。
- 更新检查优先读 `latest-rust.json`；线上 Python `v*` 清单报 unavailable + 说明，不再误报最新。
- 闸门 `tools/test_rust_v030.py` 19/19；串行单测 119/119。

### r0.31（2026-12-18）：修默认播放设备识别（GetId vtable 槽位）
- r0.30 的 `audio_guard.rs` 把 `IMMDevice.GetId` 当成 vtable 索引 4，实机返回 `0x80070057`；
  正确索引是 5。`DeviceVtbl` 补一个 `_pad: usize` 后，端点 ID 与友好名恢复正常，
  VB-CABLE 占用检测才真正生效。
- 新增 `device_get_id_vtable_slot` 单测（`offset_of!` 锁住索引 5），移除临时 `[dbg]` 输出。
- 闸门 `tools/test_rust_v031.py` 用「源码 + 单测 + CLI 与 Python 工具交叉回读」三条证据验收；
  串行单测 120/120。

### r0.32（2026-12-18）：摄像头关闭态与异常态分离
- `dashboard/index.html` `paintRail()`：后端正常关闭摄像头的 `error=peer_closed` 不再算异常；
  只有 `on=true` 且带 error 才显示红色 `st_error`，`on=false` 一律黄色 `st_closed`。
- 共享看板同改 Python 线 v1.69，闸门 `tools/test_cam_rail_closed_v169.py` 11/11；
  Rust 本版只重打包看板，不改 Rust 源码。

### r0.33（2026-12-18）：/desktop 说明页中文乱码修复
- `pages.rs` 调随包 Python 渲染 `/setup` `/desktop` `/homescreen` 时未设 `PYTHONIOENCODING`；
  Windows 下子进程 stdout 默认 GBK，Rust 按 UTF-8 lossy 读回 → 中文变菱形问号（U+FFFD）。
- 修法：子进程固定 `PYTHONIOENCODING=utf-8`，内嵌 `render_page.py` 再 reconfigure stdout 双保险；
  token 仍只走 stdin。闸门 `tools/test_rust_v033.py` 用隔离实例验证三页零 U+FFFD、中文可读 18/18。

### r0.34（2026-12-19）：托盘右键已激活 Pro 显示「已激活」
- `tray.rs` 新增 `pro_state()`（只读 `license::status_json()` 的 `state`）与 `pro_menu_keys(state)` 纯函数：
  `activated` 时购买项显示 `desk_state_activated` 且灰显、授权项显示 `lic_state_active`；
  `trial`/`expired`/空维持 `lic_buy` + `desk_m3` 可点入口。
- 复用随包双语 key，不新增可见文案、不碰码值；闸门 `tools/test_rust_v034.py` + 三态单测。

### r0.39（2026-12-19）：窗口管家记忆改用前台窗口快照 + 保存失败回滚
- 点托盘菜单那一刻前台已变成 shell/菜单（explorer 在黑名单），旧 `remember_foreground()` 现读
  `GetForegroundWindow()` 只能拿到 explorer → None，用户点了「记忆当前窗口位置」没反应、不保存。
- `window_keeper.rs` 新增 `FocusSnap`（进程名+矩形+时间，300s 过期）与 `wk-focus` 线程每 150ms
  记录最近一个可记忆前台窗口；`remember_current()` / `forget_current()` 用快照，返回
  `RememberErr` / `ForgetErr` 区分无目标/未记忆/写盘失败，失败回滚内存表；`tray.rs` 补
  `wk_tip_savefail` / `wk_tip_notmemorized` 双语提示。闸门 `tools/test_rust_v039.py`；
  ignored 真机联调 `live_capture_remember_restore` 已实跑通过；`cargo test` 132 项。

### r0.40（2026-12-20）：托盘语言切换提到一级 + 自动跟随系统语言
- `tray.rs` 的 `ID_LANG` 从二级「连接与修复」移到一级主菜单（连接与修复▸ 后、退出前）；
  文案仍复用 `tray_lang_zh` / `tray_lang_en`，点击仍走 `toggle_language()` 写 `apps.json.lang`。
- `config.rs` 新增 `lang_from_langid()`（primary 0x04 中文 → `zh`，其它 → `en`）与
  `system_lang()`（`GetUserDefaultUILanguage`，`OnceLock` 缓存）；`locale()` 显式 `lang` 优先，
  没设过（无字段或空串）按系统语言默认；`config_store.rs` 的 `summary_of()` 默认 lang 同源，
  页面/托盘/配置回包三处一致。`Cargo.toml` 加 `Win32_Globalization` feature。
  闸门 `tools/test_rust_v040.py`；`cargo test` 134 项。

### r0.41（2026-12-20）：自动更新循环对齐 Python v1.04
- `dashboard/server.py` `_auto_update_loop()`：`auto_update` 开关打开时每小时检查一次，有新版且不忙就后台自动下载，安装仍需用户确认，默认关。
- Rust `updater.rs` 新增 `auto_update_enabled()`（读 apps.json，默认 false）、`should_auto_download()` 纯函数、`start_auto_update()`（线程 `auto-update`，`auto_update_tick()` + 3600s 循环）；`auto_update_tick()` 在 `available` 且不忙时调 `start_download()`，**绝不调 `install_json()`**。`main.rs` 在后台线程启动区调用（`AGENTDASH_RUST_NO_WATCHDOG=1` 不启动）。
- 闸门 `tools/test_rust_v041.py`；`cargo test` 136 项。

### r0.42（2026-12-20）：自动更新改「就地更新」+ 保留运行态 + 预置端口放行
- 背景：r0.41 联网更新实测暴露两处缺陷——安装脚本没搬 `window-keeper.json`；装到新版本目录 `AgentDash-Rust-<版本>` 后 Windows 防火墙按 exe 路径绑定的放行规则失效（新路径弹窗被取消后生成阻止规则），手机断连。
- `updater.rs`：`install_json()` 改为解压到临时 stage → 逐文件覆盖旧安装目录 `config::repo_root()`，排除并保留 `dashboard\apps.json`、`dashboard\license_state.json`、`dashboard\license_state.json.bak`、`dashboard\device_id.json`、`dashboard\usage.jsonl`、`dashboard\usage.state.json`、`window-keeper.json`；不建新版本目录、不改 Run 键/快捷方式；复制后调用 `tools\ensure_firewall.ps1` 与 `--hook-install`，从旧目录重启并清理 stage。抽出 `build_install_ps1()` + 单测。
- 新增 `tools/ensure_firewall.ps1`（随包）：检查 `AGENT-DASH-RUST-TCP`（18865,8868,8869）/ `AGENT-DASH-RUST-UDP`（8866）端口规则，缺失才 UAC 提权 `netsh` 删除重建；`package_rust.py` 打包该文件；`build_setup.py` `[Run]` 启动前调用。
- 闸门 `tools/test_rust_v042.py`（e2e 就地更新 + 三份运行态哈希不变 + 无新目录 + stage 清理）；`test_rust_v028.py` 改为就地语义；`cargo test` 137 项。

### r0.43（2026-12-21）：内存清理工具（替代 Wise Memory Cleaner 的安全子集）
- LABOR `t_3693fef98ee4f352`：要求做 Wise 风格内存工具，但只做最安全的操作；默认关自动、深度清理才临时提权、跳过前台/系统进程、不写「加速/碎片整理」玄学文案，展示真实前后数值。
- `rust/src/memory.rs`：`GlobalMemoryStatusEx` + `GetPerformanceInfo` 出真实快照；`EmptyWorkingSet` 只修剪后台进程工作集（<8MB、前台、自身、PID 0/4、系统/安全/Defender 白名单跳过）；`GetProcessMemoryInfo` 记录实际修剪量；可选清剪贴板；自动清理每 5 分钟检查，可用低于阈值且（可选）CPU <5% 才动作，释放不足 `mem_min_release_mb` 不通知。
- 深度释放：`--memory-deep-free` 一次性子进程入口，`ShellExecuteW(...,"runas",...)` 临时提权，`NtSetSystemInformation(SystemMemoryListInformation/MemoryPurgeStandbyList)` 清 Standby 后再修剪后台工作集，写结果 JSON 后退出；主程序永不常驻管理员，用户取消 UAC 不阻塞。
- 接入：`main.rs` 早处理 CLI + 后台线程；`api.rs` GET `/api/memory/status`、POST `/api/memory/free`、POST `/api/memory/deep`；`config_store.rs` 五个配置键 `mem_auto` / `mem_threshold` / `mem_min_release_mb` / `mem_cpu_idle` / `mem_clear_clipboard`（默认 false/20/100/true/false，后端 clamp）；`tray.rs` 新增「内存清理工具」二级 + 自动清理设置三级；`dashboard/index.html` 设置页同组控件；`i18n.py` 与 `rust/assets/ui_*.json` 同步中英 21 个 key。
- 边界：不杀进程、不动压缩内存、不写注册表优化、不碰 APK/Python 线/更新通道；数值只报系统可用内存差值与实际修剪工作集之和。
- 老坑：`EmptyWorkingSet` 句柄必须同时有 `PROCESS_QUERY_LIMITED_INFORMATION`（0x1000）与 `PROCESS_SET_QUOTA`（0x0100）；误用 `PROCESS_VM_OPERATION`（0x0008）会静默跳过所有进程。闸门 v043 已锁死该权限组合。

### r0.56（2026-12-24）：修 updater 升级后旧状态残留 + 接 Codex hooks（LABOR t_99494dca76ba629e）
- updater：`load_state()` 磁盘 current 与当前版本不一致时整段作废回 idle；`state_is_fresh_and_newer()` 在 state_json/start_download/staged_path 二次校验，杜绝升级后显示「有更新可用 <旧版>」或降级安装；+2 单测。
- Codex hooks：新增 `src/codex_hook.rs`；`~/.codex/hooks.json` 一键安装/卸载（备份、只追加、MARKER 识别自己条目、原子写 + 自检 + 回滚）；`--codex-hook` 子进程 stdin 读事件，PermissionRequest 同步决策（stdout 输出 Codex `hookSpecificOutput.decision.behavior=allow|deny`，超时/异常不输出=交回终端绝不自动放行），Stop 上报完成事件；任何异常 exit 0。
- `api.rs` 新增 `/api/codex/*`（GET hook/approval/poll/decision + POST install/uninstall/request/decide/stop/selftest），全部 token 鉴权，未配对设备无法批准；批准卡片含完整命令+cwd 防误点，摘要脱敏。
- 前端 `#cxAppr` 批准卡片、Vibe Coding 会话状态 chip、桌面「连接」页 Codex 一键接入卡；i18n +24 键（619→643）；版本统一 r0.56 / versionCode 175；闸门 `tools/test_rust_v056.py`。
- 本机生产暂不升级、先不上传，打包齐全放桌面交付夹由用户自行上传并测试自带更新。

### r0.55（2026-12-24）：桌面「小管家」+「连接」页、设置页瘦身、手机内存页一屏重排
- 规划文档 `docs/规划-r0.55-小管家与连接页.md` 已拍板，本版实施 A/B/C/D 四项；托盘右键菜单完全不动、手机导航不变。
- A 桌面「小管家」：`#wkDesk` 三卡（内存圆环可视化 + 一键/深度整理、自动整理开关+动态状态行+阈值/最少释放滑块、窗口管家三按钮+已记忆列表）；设置页内存自动清理块移入，保留旧 ID 兼容 v043/v046/v048/v050/v051 闸门。
- B 桌面「连接」页：新增 `#p-conn`（`.appOnly`，仅 APP）；`src/conn_ops.rs` 实现 `GET /api/conn/status` 与 11 个 POST 动作，复用 `tray.rs` 函数（仅放开 `pub(crate)` + 抽 `copy_phone_url_quiet`），全部 token 鉴权。
- C 设置页瘦身：桌面 APP 隐藏手机端偏好组与 VB-CABLE 指引，内存自动清理块移出设置页。
- D 手机「内存」页一屏重排：`#wkPhone` 两栏 grid、双整理大按钮 ≥46px + 窗口管家三按钮 ≥44px、不滚动、不显示已记忆列表与自动设置。
- i18n 中英 +46 键（573→619）、资产表同步；版本统一 r0.55 / versionCode 174；闸门 `tools/test_rust_v055.py`。

### r0.54（2026-12-24）：出厂默认看板排版对齐用户本机最美观的 8 块
- 用户要求新装用户一上来就是本机这套最美观的排版：`mem, net, top, cpu, gpu, quad, procs, log`（8 块）。
- `config_store.rs` 新增 `DEFAULT_BLOCKS`，`summary_of()` 空配置回退到它；`ALL_BLOCKS`（13 块）仍是设置页可勾选全量清单，用户可自行加回 temp/phone/disk/hw/quota。
- `dashboard/server.py` 同步 `DEFAULT_BLOCKS` 与 `BLOCKS` 空配置回退，Python/Rust 两端一致。
- 版本线统一 +0.01：`VERSION` / `rust/VERSION` / APK `versionName` = r0.54，`versionCode=173`；闸门 `tools/test_rust_v054.py`。「小管家与连接页」规划顺延到 r0.55。

### r0.53（2026-12-24）：版本线统一 + 手机开机后 USB 优先重连
- 版本线统一：根 `VERSION` = `rust/VERSION` = APK `versionName` = `r0.53`；弃用 1.xx；APK `versionCode` 单调递增 172；tag `rv0.53`。
- 手机端 `MainActivity.java`：`preferUsbAsync()` 有界重试 10×3s + `hasUsbTetherIface()` + `discovering` 保护，`applyFound()` 非 USB 补触发；修电脑开机后停留 WiFi。
- 闸门 `tools/test_v171_usb_retry.py` 跟随 r0.53。

### r0.52（2026-12-23）：修 /api/icon 404（query 参数解码 + ANSI/GBK lnk 扫描）
- `hardware.rs`：新增 `url_decode()`（percent-decode，含 UTF-8 多字节与 `%3A`），单测 `url_decode_restores_quote_url_output`。
- `api.rs`：`/api/icon` 先 `url_decode(p_raw)` 再 `icon_png`（之前直接拿编码后的 p 做 metadata → 全部 404 no icon）。
- `icon.rs`：`lnk_candidates` 增加 ANSI/GBK 分支扫描（`MultiByteToWideChar` CP_ACP，`acp_to_string`），夸克等只存 ANSI 路径的 .lnk 也能提取图标；`build_pixels` 把 `/` 转 `\` 再调 Win32 API；单测 `lnk_scan_finds_ansi_exe_path`。
- 闸门 `tools/test_rust_v052.py`（隔离实例 ico/CJK 文件名/exe/合成 ANSI lnk/坏路径）。

### r0.51（2026-12-23）：启动页双端可编辑 + 手机端窗口管家并入内存页 + 日志双端适配 + 内存整理动画弹窗
- 启动页：`dashboard/index.html` 编辑态（铅笔 / 添加卡 / 管理弹层改名与左右移与删除 / 添加弹层网址补 https 与默认名取域名 / 从文件夹选择），保存 `POST /api/config {apps}` 回写归一化 apps；双端共用 apps.json，3 秒轮询同步；桌面 APP 3 列限宽居中与手机同布局。
- 手机端：非 APP 窗口侧栏 tab 变「内存」（芯片图标 + 标题「内存」+ 副标题），页首内存块（百分比/已用/全部/条/状态/一键整理/说明）在 APP 下隐藏；`renderWk()` 去掉 `if (!APP) return`，非 APP 也 wireWk + 5 秒刷新。
- 日志：`#logWrap` 桌面两栏 grid / 手机单列 flex；事件结构化行（时间/类型+播报/来源/文本，长文本换行），最多 30 条 + 计数 + `/api/events?recent=30`；用量结构化行。
- 内存弹窗：`#memModal` 圆环 SVG 进度 + 扫描旋转 → 结果（已整理 MB、已用/可用前后与条、明细、备注、失败文案）；仅结果态可关；`memTidyModal` 最短约 1.4 秒、请求并行、忙碌防重入；三处入口共用，保留 `tick();  // r0.46` 立即刷新。
- `dashboard/i18n.py` + `rust/assets/ui_zh.json` / `ui_en.json`：新增 38 键（573 键），parity 四项空。闸门 `tools/test_rust_v051.py`。

### r0.44（2026-12-21）：修「查到新版却点不到更新」
- 根因：`check_json()` 只 patch status/latest/manifest，不清上一轮的 `percent/file/downloaded/size`；r0.41 联调留下的 `r0.41.zip + 100%` 污染了 r0.43 的 available 状态。前端 `renderUpdate()` 又只在 `status === 'downloaded'` 显示更新按钮，于是用户看到「发现新版」却没有入口。
- `updater.rs`：新增 `reset_download_state_fields()`，check 成功/失败分支都清零下载状态；新增单测 `check_resets_stale_download_fields`。
- `dashboard/index.html`：更新按钮在 `available / downloaded / error` 都显示；新增 `beginUpdateFlow()`，检查发现新版立即弹「是否下载」确认，确认后下载并轮询，下载完再弹「是否安装」确认；绝不静默安装。
- 闸门 `tools/test_rust_v044.py`（旧包污染 e2e：check 清零 → 下载校验 → 确认安装 → 就地覆盖 + 运行态哈希不变）。

### r0.45（2026-12-21）：双击 bat 自隐藏 + 安装器强制显示目录选择页
- 黑窗：r0.30 起快捷方式/Setup `[Run]`/自启都指向 `wscript + start-hidden.vbs`（无窗口），但 `启动AgentDash.bat`/`start-rust-test.bat` 双击仍开可见控制台。launch 模板开头加 hidden 判定：非 hidden 入口转发 vbs 后 `exit /b 0`，只有 vbs 传来的 hidden 才跑原流程。原末尾 `if /i not "%~1"=="hidden" pause` 保留。
- 安装目录：Inno `DisableDirPage` 默认 `auto`，检测到旧安装就跳过选择页 → 强制 `DisableDirPage=no`，每次都让用户选；`UsePreviousAppDir` 保持默认以预填上次目录；就地更新走 `{app}` 变量跟随所选目录，防火墙规则按端口不按路径。
- 闸门 `tools/test_rust_v045.py`。只改两个脚本模板，Rust 源码与 exe 逻辑未动。

### r0.46（2026-12-21）：修内存释放提示「越释放越多」
- 根因不是释放算法：`/api/memory/free` 实测可用 8.8→10.4 GB、已用 7.2→5.5 GB，与 CIM/PDH 一致；文案把「可用内存」写成「内存」，且前端点完只刷新设置页文字、顶部卡片要等 3 秒轮询。`released_mb` 用 `saturating_sub` 把负值截成 0，程序重新取回内存时会显示「+0 MB」但可用下降。
- `memory.rs` 加 `avail_delta_mb()`，结果 JSON 增 `delta_mb`（带符号）；`released_mb` 保留旧非负口径。通知同时给可用/已用前后值。
- `index.html` 的 `memResultTip()` 用 `delta_mb` 并补 `{used}` / `{used2}`，点击释放后立即 `tick()` 刷新顶部卡片；`memStatusLabel()` 补已用。`i18n.py` 与 `rust/assets/ui_*.json` 同步中英四键；`tray.rs` 托盘状态与通知同步补已用/带符号差值。
- 边界：不改 `EmptyWorkingSet` 权限、白名单、阈值、提权链、更新链；安全修剪后内存回升属正常，文案如实标注，不承诺永久降低。闸门 `tools/test_rust_v046.py`。

### r0.47（2026-12-21）：更新入口 403/失败明确提示 + 说明页 ips 契约修复
- 更新前端：`postUpdate`/`getUpdateStatus` 返回 `http` 状态码；403（旧 token/过期）显示 `upd_err_auth` 刷新重试提示，不再被 `.catch(() => ({}))` 吞掉；下载/安装/网络/超时失败均有 `upd_err_*` 文案；更新按钮按 `available/downloaded/error` 换文案并脉冲高亮；仍两次 confirm、不自动安装。
- 说明页：`pages.rs` 的 `ips` 改为纯 IP 字符串数组，对齐 `package_rust.py` 内嵌 `render_page.py`（下标 0=USB、其余 WiFi，由 Python 包装成 `[名称, IP]`）。修 `/setup` 带 token 抛 `AttributeError` 落兜底页、`/desktop` 出现 `http://['USB', '...']` 坏地址。
- 运维：生产进程必须在沙箱外入口启动（任务计划/用户快捷方式）；工具命令里起的进程即使 breakaway，工具调用结束后子进程创建会被沙箱拒绝（exit 5），页面渲染全落兜底。闸门 `tools/test_rust_v047.py`。

### r0.49（2026-12-23）：更新三档模式 + 一次确认静默安装 + 托盘更新行改为打开看板
- 根因：托盘更新行点击只 `check_json()` + 托盘气泡（常被折叠），不打开看板也不安装；看板流程要两次确认。
- `updater.rs`：`update_mode()` 三档 manual/download/full（旧 `auto_update=true` 兼容为 download）；自动线程 60 秒轮询、非手动每小时检查一次；download 只下载校验，full 下载完成后自动 `install_json()` 静默就地安装重启。
- `config_store.rs`：`update_mode` 字段 clamp + 同步 `auto_update`，回包带 `update_mode`。`tray.rs`：`update_click()` → `open_dashboard()`，去托盘气泡。
- `index.html`：设置页三档「更新方式」；`beginUpdateFlow()` 确认一次（`upd_confirm_update`）后静默下载安装重启，不再二次确认。`i18n.py` + `rust/assets/ui_*.json` 同步新增/改写键，parity 四项空。
- 边界：就地覆盖安装、校验、运行态保留、回滚机制未改；手动模式不后台联网。闸门 `tools/test_rust_v049.py`。

### r0.48（2026-12-22）：内存整理策略放宽 + 主显示改为「已用 / 全部」
- 背景：r0.46 后第一版策略同时跳过可见窗口 PID、其后代与同名进程，实测只剩 4–5 个进程、~88 MB 可修剪，用户反馈「点了没用」；显示上用户要求直接看「已占用 / 全部」。
- `memory.rs`：新增 `visible_window_pids()`（`EnumWindows` + `IsWindowVisible`）；`free_up_safe()` 先快照进程表，只跳过 `is_protected`（系统/安全/前台/自身）+ 拥有可见顶层窗口的 PID，同应用的无窗口子进程仍可整理；权限仍 `0x1000 | 0x0100`，不杀进程。通知改报 trimmed/processed/skipped + 已用/全部 + 可用（短时）。
- `index.html`：`memResultTip()` 传 `total`/`trimmed`/`processed`/`skipped`。`i18n.py` 与 `rust/assets/ui_*.json`：`mem_status` 主显已用/全部；「释放」改「整理」；提示补全部与计数；中英同提交，parity 四项空。`tray.rs` 托盘通知补 `{total}/{trimmed}/{processed}/{skipped}`。
- 实测：修剪 1871 MB / 处理 39 个，已用 8461→7318 MB（5s）→7669 MB（60s），无回涨尖峰。边界：权限组合、跳过名单、自动清理默认关、深度提权、更新链均未改。闸门 `tools/test_rust_v048.py`。

### r0.50（2026-12-23）：桌面 APP 窗口（看板 + 设置 + 窗口管家 + 一键整理内存 + 更新合一）
- 用户拍板：电脑端要有正式桌面窗口，不再用浏览器凑合；托盘左键双击打开新窗口，右键「打开看板」保留浏览器。
- `src/desktop.rs`：`--desktop-app` 子进程（tao + wry/WebView2），加载 `/?app=1&_=<ts>&k=<token>`；命名事件单实例；数据目录 `%LOCALAPPDATA%\AgentDashRust\WebView2`（`AGENTDASH_RUST_WEBVIEW_DIR` 可覆盖）；站外链接走系统浏览器；WebView2 失败退回浏览器；关闭窗口只退子进程。
- `tray.rs open_desktop()` 改为拉起 `--desktop-app`；`WM_LBUTTONDBLCLK` 表达式不变。`api.rs` 注入 `__AGENT_APP__` + `/api/wk/*` 五个接口（status/remember/forget/restore/forget-one，均要 token）。
- `index.html`：`html[data-app="1"]` 宽侧栏 + 顶部快捷条 + 窗口管家页；APP 模式禁自动全屏。`i18n.py` 新增 17 个中英 key，`tray_home` 改为「打开桌面窗口」。
- 注意：WebView2 渲染器在 WorkBuddy 工具沙箱内无法正常创建子进程（页面白屏、JS 不执行），真机开窗验证要在沙箱外（任务计划 + explorer 拉起）跑；闸门 `tools/test_rust_v050.py`。

### 与 Hermes 原型的关系（2026-12-14 用户拍板：一条线融合）
- 用户此前让 Hermes 写过一份 Rust 音视频桥原型（`agentdash-rust-hermes-20261214.zip`，
  风险调研收录在 `rust/HERMES-RISK.md`）。用户定方向：**以本 rust/ 为主线融合，
  目的就是用 Rust 把这一套跑起来**。
- Hermes 原型的价值：长度前缀分包、帧上限校验、constant-time token 比较、
  VideoSink/AudioSink trait、SharedFrameHeader(ADRS) 共享内存帧布局、Stats、selftest 思路，
  以及 RISK.md 的 Windows 虚拟设备调研 —— **这些复用**。
- **不能直接抄的部分**：Hermes 握手是 `AUTH <token>`（长度前缀包），现有 APK/Python
  是 `AGENTAUTH <token>\n`（v1.61+，MSG_PEEK 兼容老 APK）+ 麦克风 20 字节 `AGENTMIC` 头。
  协议不同 → 握手必须按现有协议重写，否则接不上用户手机。
- Hermes 原型是零依赖、只做桥、无看板；本主线 r0.01/r0.02 的看板/前端/采集/鉴权保留。
- 结论：r0.05/r0.06 音视频桥以 Hermes 核心为骨架，握手换成现有协议，纳入本主线版本线。

### 阶段纪律
- 每阶段独立 tag（rv0.02…），commit `[rv0.xx]`，rust/CHANGELOG.md 记录。
- 每阶段结束更新 rust/BENCHMARK.md 对应指标。
- 任何阶段发现「做了会破坏现有稳定性」的问题，先记下来问用户，不擅自继续。
- 麦克风/摄像头桥动运行态时遵守：改前先查推送状态，收工前亲手恢复 Python 版推流。

### r0.57（2026-12-25）：原生 Rust Dock 栏 + 桌面启动首帧优化
- 不整体重写共享前端（WebView2/手机/浏览器仍同源）；桌面启动改为隐藏创建 + 前端首帧 IPC 显示 + 页面加载/2.5s 双兜底；关窗隐藏保温，托盘 `focus_existing()` 直接唤醒已有子进程（`--hidden` 预热实例不触发事件），主进程 `desktop::terminate()` 与子进程 `/api/ping` 探活防孤儿；托盘启动延迟 3s 预热 `--desktop-app --hidden`（`desktop_prewarm` 默认 true，`AGENTDASH_RUST_PREWARM=off` 可关）。
- 新增 `src/dock.rs`：主进程独立线程 Win32 分层窗口自绘（`WS_EX_LAYERED|TOPMOST|TOOLWINDOW|NOACTIVATE`，预乘 BGRA、圆角 SDF、双线性缩放），主屏工作区底部居中；图标/顺序读 `apps.json` 的 `apps`（同启动页），单击走 `launcher::launch_by_id`，悬停放大、拖动排序经 `config_store::reorder_apps()` 原子写回只改顺序、可选自动隐藏；`AGENTDASH_RUST_DOCK=off` 关闭。
- 配置字段：`dock_enabled`(false) / `dock_size`(56, 36~96) / `dock_magnify`(true) / `dock_magnify_scale`(1.35, 1.2~1.6) / `dock_autohide`(false) / `desktop_prewarm`(true)；`config_store::apply` 与 `reorder_apps` 共用 `WRITE_LOCK` 原子写；`/api/config` 成功后 `dock::refresh()`。
- 设置页 `#desktopSec`「桌面体验」组仅桌面 APP 显示（显式 `display:flex`，避免 `.appOnly{display:inline}` 覆盖）；i18n +15 键（643→658）；闸门 `tools/test_rust_v057.py`；版本 r0.57 / versionCode 176。
- 实测约束：Dock `wndproc` 统一 `with_dock()` + `try_borrow_mut`（`ReleaseCapture` 会同步回调 `WM_CAPTURECHANGED` 造成重入，`extern "system"` 里 panic 会 abort 整个服务）；自动隐藏 `hide_offset` 滑到屏幕底边外（否则置顶 Dock 盖住任务栏）；桌面关窗用原生 `ShowWindow(SW_HIDE)`（tao 对隐藏创建的窗口 `set_visible(false)` 是空操作）；窗口类背景刷黑避免首帧 IPC 到 WebView2 合成之间露白底。

### r0.58（2026-12-25）：就地更新抗文件占用（通用）
- 生成安装脚本 `build_install_ps1` 三道防线：① 覆盖前按 `ExecutablePath` 前缀（规范化斜杠、OrdinalIgnoreCase）通用结束所有「从旧安装目录运行」的进程，最多 3 轮覆盖父子进程链，不依赖进程名白名单；② 单文件 `Copy-Item` 重试后失败只记 `AgentDash-Updates/install-failed.log` 不 `throw`，整体更新与解压异常都包进 try；③ 末尾无论成败都兜底启动 `start-hidden.vbs` / `启动AgentDash.bat`，杜绝「taskkill 后服务没拉起」。
- 约束：清理只针对 `ExecutablePath` 落在 `$oldRoot` 下的进程，不碰系统进程与用户其它程序；`$test` 模式（`AGENTDASH_RUST_UPDATE_TEST=1`）跳过清进程/防火墙/钩子/真实重启，供闸门隔离测试。

### r0.59（2026-12-25）：启动页 Dock 一键开关
- 启动页 `.ticker`「编辑」旁新增 `#launchDockBtn`（`html[data-app="1"] .appOnly` 仅桌面显示），状态与设置页 `#desktopSec` 共用 `CFG.dock_enabled`：启用时文案「关闭 Dock」+ `.on` 绿色高亮，停用「打开 Dock」；点击 `saveCfg({dock_enabled})` 落盘后同步两处 UI，失败回滚。i18n +2 键（658→660），版本 r0.59 / versionCode 178。
