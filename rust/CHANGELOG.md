# Rust 版变更记录（独立版本线 r0.xx）

## r0.57 · 2026-12-25 · 原生 Rust Dock 栏 + 桌面启动首帧优化
- 用户需求（2026-12-24 拍板，规划 docs/规划-r0.57-Dock栏与启动首帧优化.md）：桌面端可开关的居中 Dock（图标大小/悬停放大/拖动排序/自动隐藏，图标同启动页）；解决双击桌面窗口 1~2 秒白屏；不整体重写 WebView 前端，Dock 全部原生 Rust。
- 启动首帧（desktop.rs / tray.rs / index.html）：WindowBuilder with_visible(false) 隐藏创建；前端双 rAF 经 window.ipc.postMessage('__agentdash_first_frame__') 通知后显示；页面加载完成 +300ms 与总超时 2.5s 双兜底；关窗改为隐藏保温；open_desktop() 先 focus_existing() 发事件唤醒（--hidden 实例不发）；主进程退出/重启 desktop::terminate() + 子进程 /api/ping 探活防孤儿；托盘启动后延迟 3s 预热 --desktop-app --hidden（desktop_prewarm 默认 true，可关；AGENTDASH_RUST_PREWARM=off）。
- 原生 Dock（新增 src/dock.rs）：Win32 分层窗口（LAYERED|TOPMOST|TOOLWINDOW|NOACTIVATE）软件自绘（预乘 BGRA + 圆角 SDF + 双线性缩放），底部居中、DPI 缩放；读 apps.json 的 apps；单击 launcher::launch_by_id；悬停放大；拖动排序经 config_store::reorder_apps() 原子写回只改顺序；自动隐藏可选；AGENTDASH_RUST_DOCK=off。
- 配置（config_store.rs）：dock_enabled(false)/dock_size(56,36~96)/dock_magnify(true)/dock_magnify_scale(1.35,1.2~1.6)/dock_autohide(false)/desktop_prewarm(true)，summary_of 回包 + patch 夹紧 + WRITE_LOCK 串行写；/api/config 保存后 dock::refresh()；新增 dock_settings()/prewarm_enabled()/reorder_apps()。
- 图标：icon.rs 新增 app_icon_rgba(path,size) 等比缩放居中 RGBA 画布 + 单测。
- 前端：设置页新增 #desktopSec「桌面体验」组（仅 APP；显式 display:flex），滑块松手保存；首帧通知脚本兼容手机/浏览器（无 window.ipc 跳过）；i18n +15 键（643→658）。
- 真机实测修复（2026-12-25）：① Dock `wndproc` 重入（`ReleaseCapture` 同步回调 `WM_CAPTURECHANGED` → `RefCell` 重借用 panic → `extern "system"` abort 整个服务）→ `with_dock()` + `try_borrow_mut`；② 自动隐藏改 `hide_offset` 整块滑出屏幕底边（原来 `win_h-3` 置顶 Dock 会盖住任务栏）；③ 关窗隐藏改原生 `ShowWindow(SW_HIDE)`（tao `WindowState` 仍记 `VISIBLE=false`，`window.set_visible(false)` 是空操作）；④ 窗口类背景刷黑（`SetClassLongPtrW(GCLP_HBRUSH)`）+ WebView2 黑底，消除首帧 IPC 到合成完成之间约 150~250ms 的白底；冷启动无白帧、热唤醒/预热唤醒首帧即完整看板。实测：Dock 点击/悬停/拖动排序/自动隐藏/大小/开关、隐藏保温、预热唤醒全过；cargo test 170 passed / 1 ignored。
- 版本 r0.57 / versionCode 176；闸门 tools/test_rust_v057.py；cargo test 串行全过（含 dock/config_store/icon 新单测）。
- 边界：不重写共享前端、不改手机页面与 APK 原生、托盘右键菜单不动、不做任务栏替代/运行预览/LaunchPad/皮肤/多屏选择。

## r0.56 · 2026-12-24 · 修 updater 升级后旧状态残留 + 接 Codex hooks（LABOR t_99494dca76ba629e）
- 疑点修复：updater state.json 升级后不校验 current，可能显示「有更新可用 <旧版>」甚至降级安装。load_state() 在 saved_current != 当前版本时整段作废回 idle；新增 state_is_fresh_and_newer() 在 state_json/start_download/staged_path 二次校验，杜绝降级；+2 单测。
- Codex hooks 接入（LABOR t_99494dca76ba629e）：新增 src/codex_hook.rs。~/.codex/hooks.json 一键安装/卸载（备份、只追加、只替换带 MARKER 的自己的条目、自检失败回滚）；--codex-hook 子进程 stdin 读事件，PermissionRequest 同步决策（登记→轮询→stdout 输出 Codex hookSpecificOutput.decision.behavior=allow/deny，超时不输出=交回终端绝不自动放行），Stop 上报完成事件触发手机播报；任何异常 exit 0。
- 服务端本地审批状态 + /api/codex/* 全部 token 鉴权，未配对设备无法批准；批准卡片显示完整命令 + cwd 防误点，写事件摘要先脱敏。
- 前端：#cxAppr 批准卡片（完整命令可滚动 + 允许/拒绝两按钮 + 超时倒计时）、Vibe Coding 会话状态 chip、桌面「连接」页 Codex 一键接入卡；手机/浏览器每 2.5s 轮询 /api/codex/approval/poll。
- i18n 中英 +24 键（619→643），check_parity 四项空；版本统一 r0.56 / versionCode 175；闸门 tools/test_rust_v056.py；cargo test 161 passed / 1 ignored。
- 边界：不改摄像头/麦克风/配对/Pro、不改托盘菜单、不改 r0.55 小管家/连接页结构；本机生产暂不升级、先不上传，打包齐全放桌面交付夹由用户自行上传并测试自带更新。

## r0.55 · 2026-12-24 · 桌面「小管家」+「连接」页、设置页瘦身、手机内存页一屏重排
- 用户需求（2026-12-24 拍板，规划见 docs/规划-r0.55-小管家与连接页.md）：把托盘右键里的设置/动作挪进桌面窗口可视化；桌面新增「小管家」与独立「连接」页；手机「内存」页一屏不滑动、大按钮、加深度整理、不显示自动设置与已记忆列表；托盘右键菜单完全不动。
- A 桌面「小管家」：#p-wk 的 #wkDesk 三卡（内存圆环+一键/深度整理、自动整理可视化滑块+开关+动态状态行、窗口管家三按钮+已记忆列表）；设置页内存自动清理整块移入，保留 memFreeBtn/memDeepBtn/memAutoGrid 等 ID 兼容旧闸门。
- B 桌面「连接」页：新增 #p-conn（仅 APP），连接状态 + 复制/配对/打开连接页/USB 共享 + 修复区（开机自启/重启服务/重试安装/打开日志/音频/防火墙/端口修复）。后端新增 src/conn_ops.rs 与 /api/conn/status + 11 个 POST 动作，全部 token 鉴权，复用 tray.rs 已有函数（仅 pub(crate) + 抽 copy_phone_url_quiet），不改托盘行为。
- C 设置页瘦身：桌面 APP 隐藏手机端偏好组与 VB-CABLE 指引，内存自动清理整块移出设置页。
- D 手机「内存」页一屏重排：#wkPhone 两栏 grid，双整理大按钮 ≥46px、窗口管家三按钮 ≥44px、不滚动，不显示已记忆列表与自动设置。
- i18n 中英同提交 +46 键（573→619），check_parity 四项空，rust/assets/ui_*.json 同步；版本统一 r0.55 / versionCode 174；闸门 tools/test_rust_v055.py，cargo test 153 passed / 1 ignored，无头 Chrome CDP 15/15。
- 边界：托盘右键菜单不动、手机导航不变、不改内存算法/WK 核心；/api/conn/* 仅 Rust 线。

## r0.54 · 2026-12-24 · 出厂默认看板排版对齐用户本机最美观的 8 块
- **用户需求（2026-12-24）**：「看板的默认，就按照我自己现在排的这个排版来，内存 GPU 然后四合一这些的，按照我现在的排版来作为默认，最美观」。
- 本机生产 apps.json blocks = mem/net/top/cpu/gpu/quad/procs/log（8 块），但出厂默认（空配置回退）此前是 ALL_BLOCKS 全部 13 块。
- **改动**：config_store.rs 新增 DEFAULT_BLOCKS（8 块），summary_of() 在 blocks 未配置时回退到 DEFAULT_BLOCKS；ALL_BLOCKS 仍是设置页可勾选全量清单（用户可自行加回 temp/phone/disk/hw/quota）；新增单测 default_blocks_match_user_layout_when_unset。dashboard/server.py 同步新增 DEFAULT_BLOCKS 与 BLOCKS 回退，两端一致。
- 版本线整体 +0.01：根 VERSION / rust/VERSION / APK versionName = r0.54，versionCode=173；规划文档「小管家与连接页」顺延到 r0.55。
- 闸门 tools/test_rust_v054.py（静态契约 + 隔离实例 e2e：空配置默认 8 块 / all_blocks 13 块 / 自定义持久化 / 空 blocks 拒绝不污染）；cargo test 串行全过。
- 边界：只改出厂默认排版回退，不动本机已保存配置、不动设置页全量可选项、不动前端与内存/更新/APK 逻辑；本机生产与手机已是这套排版。

## r0.53 · 2026-12-24 · 版本线统一 + 手机开机后 USB 优先重连
- **版本线统一（用户拍板）**：后续只维护 Rust 线，弃用旧 1.xx；根 `VERSION`、`rust/VERSION`、手机 APK `versionName` 全统一为 `r0.53`，一次改动整体 +0.01、手机与桌面同步发版；APK `versionCode` 单调递增到 172（Android 覆盖安装要求，不回退）。
- **手机端 USB 重连修复**（原 1.71 代码改动，随本版合并）：`preferUsbAsync()` 增加有界重试（10 次 × 3 秒）+ `hasUsbTetherIface()` + `discovering` 并发保护；`applyFound()` 落在非 USB 地址时补触发。修电脑开机后 WiFi 先通、RNDIS 晚就绪导致手机一直停在 WiFi。
- 闸门 `tools/test_v171_usb_retry.py`（跟随 r0.53 / versionCode 172）；APK 隐私扫描零命中。

## r0.52 · 2026-12-23 · 修 Rust 线 /api/icon 404（快捷方式只显示首字、没图标）
- **用户反馈（2026-12-23）**：本机启动页 YouTube / Reddit / X / 抖音 / 夸克等快捷方式只显示首字，没有图标；Hermes / OBS / Zoom 正常。
- **根因**：`/api/icon` 的 `p` 由前端 `quote_url` 编码（`%3A`、中文 `%XX`），`http::query_param` 不做 percent-decode，`icon_png` 拿编码后的路径 `fs::metadata` 失败 → 全部 404 `no icon`；apps.json 里带 `icon` 静态字段的 exe 走 `/icons/*.png` 所以正常。另外部分 .lnk（夸克）目标路径只存在 ANSI/GBK 分支，`lnk_candidates` 只扫 UTF-16LE 会漏。
- **改动**：`rust/src/hardware.rs` 新增 `url_decode()`（含单测 `url_decode_restores_quote_url_output`）；`rust/src/api.rs` `/api/icon` 先解码再取图标；`rust/src/icon.rs` `lnk_candidates` 增加 ANSI/GBK 扫描（`MultiByteToWideChar` CP_ACP）+ 单测 `lnk_scan_finds_ansi_exe_path`；`build_pixels` 取图标前把 `/` 转 `\`（Win32 API 不认正斜杠）。
- **验证**：隔离实例 `/api/icon` 对 ico / exe / YouTube / Reddit / X / 抖音 / 夸克 均 200 且图标内容正确（逐个看图核对），坏路径 404；`cargo test` 串行 150 passed / 1 ignored；闸门 `tools/test_rust_v052.py`；`test_rust_v051.py` 仍全过。
- **边界**：只改 Rust 图标接口；未改前端、内存算法、更新链、APK/Python 线；发布包默认 apps.json 不变（本机 8 个快捷方式已恢复在运行态 apps.json）。
- **回滚**：`git reset --hard rv0.51`。

## r0.51 · 2026-12-23 · 启动页双端可编辑 + 手机端窗口管家并入内存页 + 日志双端适配 + 内存整理 Wise 风格动画弹窗
- **用户需求（2026-12-23）**：①启动页快捷方式要能直接调节，手机和电脑读写同一份、两边都能改，布局手机怎样电脑就怎样；②手机端把「窗口管家」和「内存」合到一起，多显示内存状态并支持一键整理；③AI CODING 日志要适配电脑端（两端都适配）；④内存整理点完弹出 Wise Memory Cleaner 风格的清理动画，展示清理了多少内存和当前内存状态，点确认关闭。先出规划文档再动手（`docs/规划-r0.51-启动页与手机端整合.md`）。
- **改动**：
  - `dashboard/index.html` 启动页：标题条新增「编辑/完成」；编辑态卡片右上角铅笔、末尾追加「添加快捷方式」虚线卡；点卡片开管理弹层（改名 ≤20 字 / 左移 / 右移 / 删除 / 保存），点添加卡开添加弹层（网址自动补 `https://`、校验 URL、默认名取域名去 `www.`、或从文件夹选择走既有文件选择器）；保存统一 `POST /api/config {apps}`，用 Rust 归一化后的 `apps` 回写 `CFG`；双端共用同一份 apps.json，任一端改完 3 秒轮询同步，顺序一致。桌面 APP 启动网格 3 列限宽居中（max-width 1040px），与手机同布局。
  - 手机端合并页：`html:not([data-app="1"])` 时侧栏该 tab 换成芯片图标、标题「内存」、副标题「一键整理内存 · 记住每个软件窗口位置」；页面顶部新增内存块（百分比、已用/全部、已用/可用条、状态、一键整理按钮、说明）；APP 窗口下该内存块隐藏（桌面走顶部快捷条），保留原「窗口管家」标题与列表；`renderWk()` 去掉 `if (!APP) return`，非 APP 也 `wireWk()` 且页面可见时 5 秒刷新。
  - 日志页双端适配：`#p-log` 重构为 `#logWrap`（APP 窗口两栏 grid：事件 1.45fr / 用量 1fr；手机单列 flex）；事件行结构化（时间 / 类型标签 done 绿 error 红 + 播报标记 / 来源 / 文本，长文本换行不截断），最多 30 条 + 「共 N 条」，`/api/events?recent=30`；用量行结构化（标签 / 金额 / 估算说明 / 未计价）。
  - 内存整理弹窗：`#memModal` 圆环 SVG（r=54，周长 339.3，进度推进 + 扫描旋转）+ 整理中文案；完成后显示「已整理 N MB」、已用/可用前后数值与条形、修剪/处理/跳过明细、回升说明；仅结果态可点「完成」/遮罩/Esc 关闭；`memTidyModal()` 至少约 1.4 秒防闪退、请求与动画并行、忙碌防重入；桌面顶部快捷条、设置页、手机内存页三处一键整理与深度整理共用；仍保留 `renderMemory(); tick(); // r0.46` 立即刷新顶部卡片。
  - `dashboard/i18n.py` 与 `rust/assets/ui_zh.json` / `ui_en.json`：新增 38 个中英 key（`launch_*`、`app_*`、`mem_page_*`、`ev_count`、`mm_*`），中英同提交，`check_parity()` 四项全空，键总数 573。
- **边界**：未改 Rust 后端逻辑 / 内存算法 / 更新链 / APK / Python 线（Python 线没有 `/api/memory/free` 时弹窗按失败文案降级）；桌面 APP 内内存块隐藏走顶栏；窗口管家 API 权限不变。
- **验证**：无头 Chrome CDP 真渲染（隔离 Rust 实例 + 1280×820 桌面 APP / 845×411 手机 UA）37 项全过并逐张截图核对；`node --check` 内联脚本通过；`cargo test` 串行 148 passed / 1 ignored；闸门 `tools/test_rust_v051.py`；`test_rust_v050.py` 仍 99/99；真实桌面窗口与手机真机在部署后复验。
- **回滚**：`git reset --hard rv0.50`。

## r0.50 · 2026-12-23 · 桌面 APP 窗口：看板 + 设置 + 窗口管家 + 一键整理内存 + 更新合进同一个原生窗口
- **用户需求（2026-12-23）**：电脑端不能再靠浏览器凑合——托盘左键双击要打开一个正式的桌面窗口（Rust 版），把看板卡片、设置页、记忆窗口位置小工具、一键整理内存、版本更新放在同一个窗口里；托盘右键「打开看板」可以保留（浏览器打开手机风格看板）。
- **改动**：
  - `rust/Cargo.toml`：新增 `tao = "0.37"`、`wry = { version = "0.57", default-features = false }`（Windows 走系统自带 WebView2 运行时，不额外捆绑浏览器内核）。
  - `rust/src/desktop.rs`（新增）：`--desktop-app` 子进程入口。tao 创建 1280×820（最小 980×640）原生窗口，wry/WebView2 加载 `http://127.0.0.1:<端口>/?app=1&_=<时间戳>&k=<token>`；命名事件 `Local\AgentDashDesktopFocus` 做单实例（再次双击托盘只把已有窗口提到前台并退出）；WebView2 用户数据目录放 `%LOCALAPPDATA%\AgentDashRust\WebView2`（装到 Program Files 也可写，闸门可用 `AGENTDASH_RUST_WEBVIEW_DIR` 覆盖）；站外链接交给系统默认浏览器；关闭窗口只退出该子进程，HTTP/托盘/窗口管家仍在主进程运行；WebView2 不可用时退回默认浏览器打开同一地址。
  - `rust/src/main.rs`：新增 `mod desktop` 与 `--desktop-app` 早退分支（不起服务/托盘/看门狗）。
  - `rust/src/tray.rs`：`open_desktop()` 改为 `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP` 拉起 `agentdash-rust.exe --desktop-app`；托盘左键双击（`WM_LBUTTONDBLCLK`）与「连接与修复 → 打开桌面窗口」都走它；右键「打开看板」仍走浏览器 `/`，`update_click()` 未改。
  - `rust/src/api.rs`：`serve_index` 注入 `__AGENT_APP__`（仅 `?app=1` 为 true，普通浏览器/手机为 false）；新增 `GET /api/wk/status` 与 `POST /api/wk/remember`、`/api/wk/forget`、`/api/wk/restore`、`/api/wk/forget-one`（全部要 token；只回进程名与矩形，不回路径）。
  - `rust/src/window_keeper.rs`：新增 `enabled()`、`status_json()`（空表时按需从配置加载）；`forget()` 去掉 dead_code 标注供「忘记某个软件」用。
  - `rust/src/icon.rs`：新增 `window_icon_rgba()`（从随包 `agent.ico` 取 64px 图标给窗口）。
  - `dashboard/index.html`：`APP = __AGENT_APP__`；`html[data-app="1"]` 桌面外壳——宽侧栏带文字标签（看板/启动/系统/日志/媒体/窗口管家/设置）+ 顶部快捷条（当前页名、版本、内存状态、一键整理内存、更新状态/更新按钮）+ 新增「窗口管家」页（记忆当前窗口位置 / 不再记忆 / 恢复全部 / 已记忆列表 + 逐个忘记）；APP 模式不自动全屏；设置页与窗口管家页按钮在 APP 模式略放大；手机端与电脑浏览器原看板不受影响。
  - `dashboard/i18n.py` 与 `rust/assets/ui_zh.json` / `ui_en.json`：新增 17 个中英 key（`app_brand`、`tab_*`、`wk_page_*`、`wk_last_target`、`wk_no_target`、`wk_forget_one`、`wk_count`、`wk_none_restored`），`tray_home` 文案改为「打开桌面窗口 / Open desktop window」；`check_parity()` 四项全空。
- **边界**：未改更新链/内存算法/APK/Python 线；窗口是独立子进程，自动更新就地安装时 `taskkill /IM agentdash-rust.exe` 会一并关掉已打开的桌面窗口，装完重启后需再双击托盘打开（服务与运行态不受影响）。
- **验证**：`cargo test` 串行 148 passed / 1 ignored；闸门 `tools/test_rust_v050.py`（静态契约 + 隔离实例 `?app=1` 注入/`/api/wk/*` 实测）；真实开窗截图核对中英文/看板/设置/窗口管家/最小尺寸 + 单实例 + WM_CLOSE 退出已在沙箱外用任务计划手动完成（WebView2 渲染器在工具沙箱内无法起子进程会白屏，闸门不重复开窗）。
- **回滚**：`git reset --hard rv0.49`。

## r0.49 · 2026-12-23 · 更新三档模式（手动/自动下载/全自动）+ 一次确认静默安装；托盘更新行改为打开看板
- **用户反馈（2026-12-23）**：①托盘菜单那行「r0.46 · 有更新可用 r0.48」点了没反应；②想要常见软件的三档更新方式（点击安装 / 自动下载但不自动安装 / 全自动下载并安装）；③点了问一次就静默装完，不要二次确认；④托盘气泡不要做，打开界面能看到更新状态就行。
- **根因**：托盘 `ID_UPDATE` 点击只调 `check_json()` 再 `notify("发现新版本，请到看板设置页更新")`，不打开看板、不下载也不安装，气泡在 Win11 常被折叠/忽略 → 看起来完全没反应；看板流程还要两次确认（下载确认 + 安装确认）。
- **改动**：
  - `rust/src/updater.rs`：新增 `update_mode()` 三档（`manual` / `download` / `full`，兼容旧 `auto_update=true` → `download`）；自动线程每 60 秒看一次状态、非手动模式每小时最多联网检查一次；`download` 模式自动下载校验后停在 downloaded，`full` 模式下载校验完成后自动调 `install_json()` 静默就地安装并重启；新增单测 `update_mode_reads_three_modes`。
  - `rust/src/config_store.rs`：新增 `update_mode` 字段（非法值回落 `manual`），写入时同步 `auto_update` 布尔；`/api/config` 回包带 `update_mode`；新增单测 `update_mode_clamped_and_syncs_legacy_bool`。
  - `rust/src/tray.rs`：`update_click()` 改为 `open_dashboard()`，不再发托盘气泡；托盘那行仍显示版本与更新状态。
  - `dashboard/index.html`：设置页「更新方式」三档（手动 / 自动下载 / 全自动）；`beginUpdateFlow()` 改为确认一次（`upd_confirm_update`）→ 静默下载校验 → 就地安装重启，不再二次确认；按钮文案「立即更新」。
  - `dashboard/i18n.py` 与 `rust/assets/ui_zh.json` / `ui_en.json`：新增 `set_update_mode`、`upd_mode_manual`、`upd_mode_download`、`upd_mode_full`、`set_update_mode_hint`、`upd_confirm_update`，更新 `set_install_update` 与 `upd_confirm_install` 文案；中英同提交，`check_parity()` 四项全空。
- **边界**：仍沿用既有就地覆盖安装（校验 size/sha256、保留 `apps.json`/`license_state.json`/`window-keeper.json`、失败回滚）；手动模式不后台联网；只有「全自动」才自动安装。手机端 USB 优先重连另发 APK v1.70。
- **验证**：`cargo test` 串行 145 passed / 1 ignored；闸门 `tools/test_rust_v049.py`（静态契约 + 隔离实例三档 e2e：manual 不联网 / download 只下载不安装 / full 自动下载并安装 + 运行态保留 + config 回读 + 包内复核）。
- **回滚**：`git reset --hard rv0.48`。

## r0.48 · 2026-12-22 · 内存整理策略放宽（只跳过有可见窗口进程）+ 主显示改为「已用 / 全部」
- **用户反馈（2026-12-22）**：r0.46 之后第一版「只跳可见窗口 + 同应用子进程 + 同进程名」太狠，一键只剩 4–5 个进程、约 88 MB 可修剪，用户说「现在怎么点击清理都没有用了？」；另外顶部/提示要直接看「已经占用 / 全部」，不是只报可用。
- **改动**：
  - `rust/src/memory.rs`：新增 `visible_window_pids()`（`EnumWindows` + `IsWindowVisible` 收集拥有可见顶层窗口的 PID）；`free_up_safe()` 改为先快照进程表，再**只跳过** `is_protected`（系统/安全/前台/自身）和 `visible.contains(pid)`，同应用的辅助/子进程（无可见窗口）仍可整理；权限组合保持 `0x1000 | 0x0100` 不变，不杀进程。托盘/自动整理通知改写为「已修剪后台工作集 Trimmed … / 已用 → / 全部 total … / 可用（短时）…」并注明程序取回后会回涨属正常。新增单测 `visible_window_pids_callable`。
  - `dashboard/index.html`：`memResultTip()` 传入 `total`、`trimmed`、`processed`、`skipped`，提示显示修剪量、处理/跳过个数与「已用 / 全部」。
  - `dashboard/i18n.py` 与 `rust/assets/ui_zh.json` / `ui_en.json`：`mem_status` 改为「已用 {used} / {total} GB（可用 {pct}%，{gb} GB）」；按钮/提示措辞由「释放」改为「整理」（`mem_free`→一键整理内存 / `mem_deep`→深度整理（需管理员）），`mem_tip_free` / `mem_tip_deep` / `mem_section_sub` 重写并补齐 `{total}` `{trimmed}` `{processed}` `{skipped}`；中英同提交，`check_parity()` 四项全空。
  - `rust/src/tray.rs`：托盘 `mem_tip_free` / `mem_tip_deep` 通知补 `{total}` `{trimmed}` `{processed}` `{skipped}`。
- **实测（本机生产 r0.46 本地替换）**：放宽后一次整理修剪 1871 MB / 处理 39 个进程，已用 8461 → 7318 MB（5 秒）→ 7669 MB（60 秒），无「清理后反超」尖峰；此前过狠版仅 4–5 个进程 / ~88 MB。
- **边界**：未改 `EmptyWorkingSet` 权限组合、`is_protected` 名单、阈值/自动清理默认关、深度提权、更新链、APK/Python 线。整理只作用于无可见窗口的后台工作集，程序取回内存后回升（甚至短时高于整理前）属正常，文案如实说明，不承诺永久降低。
- **验证**：`cargo test` 串行；闸门 `tools/test_rust_v048.py`（策略静态断言 + 隔离实例 /api/memory/status、/api/memory/free 真数值 + i18n parity + 包内复核）。
- **回滚**：`git reset --hard rv0.47`。

## r0.47 · 2026-12-21 · 更新入口 403/失败明确提示 + 按钮更醒目；修说明页 ips 契约
- **用户真机反馈（2026-12-21）**：①看板点「检查更新」能看到有新版，点更新却没反应、不下载；②托盘「打开看板」打开的是只有 `AgentDash Rust · "desktop"` 和两行链接的裸兜底页。
- **根因（两条独立证据）**：
  - 更新：`/api/update/check` 免 token，所以能看到「有更新」；但 `/api/update/status` 与 `/api/update/download` 要 `X-Token`。旧浏览器标签 localStorage 里是过期 token 时，前端 `beginUpdateFlow()` 把 status 的 403 用 `.catch(() => ({}))` 吞成空对象直接静默 return，`postUpdate()` 也不看响应体，用户点完没有任何提示。另外更新按钮与「检查更新」同样式、体积小，普通用户容易只点检查没点下载。
  - 兜底页：`pages.rs` 给 `render_page.py` 的 `ips` 传的是 `[名称, IP]` 二元组，而打包内嵌的 `render_page.py` 契约是纯 IP 字符串数组（自己按下标 0=USB、其余=WiFi 包装）。结果 `/setup` 带 token 时在 `setup_page._pair_body()` 里对 list 调 `startswith` 抛 `AttributeError` → 渲染失败落兜底；`/desktop` 的“手机打开地址”被格式化成 `http://['USB', '...']:端口/`。旧闸门 v033 只查 `/setup` 含「打开看板」，兜底页恰好也有这句，漏检。
- **改动**：
  - `dashboard/index.html`：`postUpdate`/`getUpdateStatus` 改为把 HTTP 状态码一起带回来；新增 `updParse`/`updIsAuthErr`/`updErr`/`updAuthErr`；403 在更新区显示 `upd_err_auth`（提示刷新本页 F5 或从托盘重开看板），下载/安装/网络/超时失败也各有明确文案，不再静默；更新按钮按状态换文案（下载并安装 / 立即安装更新 / 重试更新）并加脉冲高亮；仍保留两次 `confirm`、绝不自动安装。
  - `rust/src/pages.rs`：`ips` 改为纯 IP 字符串数组（下标 0=USB 由 `render_page.py` 自己命名），修复 `/setup` 崩溃与 `/desktop` 坏地址。
  - `dashboard/i18n.py` 与 `rust/assets/ui_zh.json` / `ui_en.json`：新增 8 个中英 key（`set_install_update_ready`、`set_install_update_retry`、`upd_err_auth`、`upd_err_net`、`upd_err_fail`、`upd_err_download`、`upd_err_install`、`upd_err_timeout`），`check_parity()` 四项全空。
- **运维坑（重要）**：从 WorkBuddy 工具命令里起的 AgentDash 进程即使带 `CREATE_BREAKAWAY_FROM_JOB` 活下来，工具调用结束后其子进程创建仍被沙箱拒绝（任意子进程探测都返回 exit 5），导致 `render_page.py` 渲染失败全落兜底页。恢复生产必须通过任务计划/用户快捷方式等**沙箱外**入口启动，不能直接从工具命令起。
- **边界**：未改清单 `latest-rust.json`、下载/校验/就地安装逻辑、内存模块、APK/Python 线；`/api/update/check` 仍免 token。
- **验证**：`cargo test` 串行；闸门 `tools/test_rust_v047.py`（静态契约 + 隔离实例 /setup /desktop /homescreen 完整页 + 更新接口 403/200 + 包内复核）。
- **回滚**：`git reset --hard rv0.46`。

## r0.46 · 2026-12-21 · 修内存释放提示「越释放越多」（显示口径 + 立即刷新）
- **用户真机反馈**：一键释放内存后，提示里的数字看起来变大，以为越释放越多。
- **根因（两条独立证据）**：生产 `/api/memory/free` 三轮实测 `avail 8.8→10.4 GB`、`已用 7.2→5.5 GB`，与 CIM/PDH 口径一致，说明**内存确实释放了**；但提示文案 `mem_tip_free` 写的是「内存已释放：{gb} → {gb2} GB」，没标「可用」，用户会当成已用内存上升。同时前端点击后只调 `renderMemory()` 刷新设置页文字，顶部内存卡片要等下一次 3 秒轮询才刷新。`released_mb` 还被 `saturating_sub` 把负值截断成 0，程序重新取回内存时会出现「+0 MB」但可用下降的假象。
- **改动（只改显示，不改释放算法）**：
  - `rust/src/memory.rs`：新增 `avail_delta_mb()`，`free_up_safe()` 返回带符号 `delta_mb`，`/api/memory/free` 与深度释放结果 JSON 都带 `delta_mb`；`released_mb` 保留非负口径给旧闸门/调用方。通知同时写明可用与已用，并标注安全修剪后回升属正常。
  - `dashboard/index.html`：`memResultTip()` 用 `delta_mb` 显示带符号差值，同时显示「可用内存 / 已用内存」前后值；一键/深度释放后立即 `tick()` 刷新顶部卡片，不再等下一轮轮询。`memStatusLabel()` 补「已用」。
  - `dashboard/i18n.py` 与 `rust/assets/ui_zh.json` / `ui_en.json`：同步改 `mem_status` / `mem_tip_free` / `mem_tip_deep` / `mem_section_sub`，中英同提交，`check_parity()` 四项全空，21 个 key 与资产表逐字一致。
  - `rust/src/tray.rs`：托盘状态补「已用」，托盘通知改读 `delta_mb` 并填 `{used}` / `{used2}`。
- **边界**：未改 `EmptyWorkingSet` 权限、跳过名单、阈值/自动清理、深度提权、更新链、APK/Python 线。安全修剪后进程重新取回内存导致数字回升属正常现象，如实标注，不承诺永久降低。
- **验证**：`cargo test` 串行；闸门 `tools/test_rust_v046.py`；生产接口前后三轮真实数值与 CIM/PDH 交叉核对。
- **回滚**：`git reset --hard rv0.45`。

## r0.45 · 2026-12-21 · 修启动黑窗 + 安装器强制显示目录选择页
- **用户真机反馈（2026-12-21）**：①「之前不是说静默，现在又弹黑窗」——截图是 `启动AgentDash.bat` 的控制台窗口；②「安装包不能默认装 C 盘，要让用户选」。用户点名只改这两处，其余不动；检测更新改用户手动点，不再由我自动触发。
- **黑窗根因**：桌面快捷方式、Setup `[Run]`、开机自启三项都指向无窗口的 `wscript + start-hidden.vbs`（r0.30 起修好、包内文件完好），本身不弹窗；但留在安装目录供排查的 `启动AgentDash.bat` / `start-rust-test.bat` 从 r0.30 起就没有自隐藏逻辑，**双击它就会开可见控制台窗口**。版本没有回退，是这条一直存在的入口被触发。
- **安装目录根因**：Inno Setup 的 `DisableDirPage` 默认 `auto`，检测到之前装过就跳过「选择安装位置」页 → 本机升级直接落 C 盘 `%LOCALAPPDATA%`，用户没机会选。
- **改动（仅两处功能点）**：
  - `rust/tools/package_rust.py` 的 launch bat 模板：开头加 `if /i "%~1"=="hidden" goto :agentdash_main`，非 hidden 入口先 `start "" wscript.exe "%~dp0start-hidden.vbs"` 再 `exit /b 0`；只有 vbs 传来的 hidden 参数才真正执行原启动流程。两个 bat（`启动AgentDash.bat` / `start-rust-test.bat`）由同一模板生成，都生效。
  - `rust/tools/build_setup.py` 的 ISS 模板：`DefaultDirName` 下加 `DisableDirPage=no`，每次安装都显示目录选择页；保留 `UsePreviousAppDir` 默认值（升级预填上次目录但仍可改）。就地更新走 `{app}` 变量跟随所选目录，防火墙规则按端口不按路径，不受影响。
- **边界**：只改启动脚本模板与安装器模板；未改 Rust 源码、未改更新链/清单格式/内存模块/APK/Python 线；exe 逻辑零改动（版本号运行时读 `rust/VERSION`）。
- **验证**：`cargo test` 串行；闸门 `tools/test_rust_v045.py`（自隐藏逻辑位置/转发/vbs 未变/目录页强制/隐私/包内 bat 复核）；生成 ISS 与 zip 复核。
- **回滚**：`git reset --hard rv0.44`。

## r0.44 · 2026-12-21 · 修「查到 r0.43 却点不到更新」（旧包状态污染 + 按钮条件）
- **用户真机反馈（2026-12-21）**：看板点「检查更新」能识别线上 r0.43，但没有可点的更新入口；按原设计应在发现新版时弹「是否更新」，点「是」再走下载/安装。
- **根因（两条独立证据）**：
  - 生产 `/api/update/status` 回 `status=available, latest=r0.43, percent=100, file=AgentDash-Rust-r0.41.zip, downloaded=size=239321771`；磁盘 `AgentDash-Updates/` 里确实只有 r0.41 的旧包，清单要求的是 r0.43（239348466 / sha256 `a399…`）。
  - `updater.rs::check_json()` 只 patch `status/latest/manifest`，不清 `file/downloaded/size/percent` → 旧 r0.41 的 100% 残留到 r0.43 的 available 状态；`index.html::renderUpdate()` 只在 `status === 'downloaded'` 显示更新按钮 → 用户看不到可点入口。
- **改动**：
  - `rust/src/updater.rs`：新增 `reset_download_state_fields()`，每次 check（成功/失败分支）都清空 `percent/file/downloaded/size`；新增单测 `check_resets_stale_download_fields`。
  - `dashboard/index.html`：更新按钮在 `available / downloaded / error` 都显示；新增 `beginUpdateFlow()`，检查发现新版立即弹「是否下载」确认，确认后后台下载并轮询，完成后再弹「是否安装」确认；绝不静默安装，安装仍需第二次明确同意。
- **边界**：只修更新检查后的状态清理与前端确认链；未改清单格式、校验规则、就地安装脚本、端口放行、内存模块、APK/Python 线。
- **验证**：`cargo check` 通过；`cargo test` 串行；闸门 `tools/test_rust_v044.py`（旧包污染 e2e：check 后 100% 清零 → 下载 r0.43 校验 → 确认安装 → 就地覆盖 + 运行态哈希不变）。
- **回滚**：`git reset --hard rv0.43`。

## r0.43 · 2026-12-21 · 内存清理工具（替代 Wise Memory Cleaner 的安全子集）
- **LABOR 单 `t_3693fef98ee4f352`**：用户要 Wise 风格内存工具，但只做最安全的操作；默认关自动清理、深度清理才临时提权、跳过前台/系统进程、不写「加速/碎片整理」玄学文案，展示真实前后数值。
- **改动**：新增 `rust/src/memory.rs`（真实快照 + 只修剪后台工作集 + 可选清剪贴板 + 自动清理 + 一次性提权深度清理）；`main.rs` 接入 CLI 与后台线程；`api.rs` 加 GET `/api/memory/status`、POST `/api/memory/free`、POST `/api/memory/deep`；`config_store.rs` 加 `mem_auto`/`mem_threshold`/`mem_min_release_mb`/`mem_cpu_idle`/`mem_clear_clipboard` 五个键并 clamp；`tray.rs` 加「内存清理工具」二级与自动清理设置三级；`dashboard/index.html` 设置页同组控件；`i18n.py` + `rust/assets/ui_*.json` 同步 21 个中英 key。
- **边界**：不杀进程、不动压缩内存、不改注册表优化、不碰 APK/Python 线/更新通道；主程序永不常驻管理员，用户取消 UAC 不阻塞；数值只报系统可用内存差值与实际修剪工作集之和。
- **验证**：`cargo test` 串行 140 passed / 1 ignored；闸门 `tools/test_rust_v043.py` 32/32；隔离实例回读真实内存快照、一键释放前后可用内存、配置 clamp。
- **实测中发现的坑**：首轮 `EmptyWorkingSet` 句柄权限用了 `PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_OPERATION`，`processed=0`、可用内存没变；查微软文档确认 `EmptyWorkingSet` 还要求 `PROCESS_SET_QUOTA`（0x0100），改为 `0x1000 | 0x0100` 后闸门加了静态断言防复发。
- **真机前后数值**：首轮 6.5 GB (41%) → 9.2 GB (58%)，系统可用 +2770.4 MB，实际修剪工作集 2770.4 MB，处理 70 个后台进程、跳过 199 个；复验 9.6 GB (60%) → 9.9 GB (62%)，+335.6 MB，修剪 1147 MB，处理 20 个、跳过 248 个。前台程序与系统/安全进程均跳过，没有杀进程。
- **回滚**：`git reset --hard rv0.42`。

## r0.42 · 2026-12-20 · 自动更新改「就地更新」+ 保留运行态 + 预置端口放行
- **背景（r0.41 联网更新实测，2026-12-20）**：链路走通但发现两处缺陷：①安装脚本只搬 `apps.json`、`license_state.json`，没搬 `window-keeper.json`（新目录窗口记忆丢失，与清单 note「preserved」不符）；②新版解压到版本化新目录 `AgentDash-Rust-r0.41`，Windows 防火墙放行规则按 exe 路径绑定，新路径首次监听弹窗被取消后自动生成阻止规则 → 手机连不上。
- **用户拍板（2026-12-20，经 LABOR t_a6a927394360 批准）**：r0.42 改就地更新，覆盖旧目录、保留三份运行态文件、预置端口放行规则。
- **改动**：
  - `rust/src/updater.rs`：`install_json()` 不再解压到 `AgentDash-Rust-<版本>` 新目录，改为解压到临时 stage 目录后逐文件覆盖旧安装目录 `config::repo_root()`；复制时排除 `dashboard\apps.json`、`dashboard\license_state.json`、`dashboard\license_state.json.bak`、`dashboard\device_id.json`、`dashboard\usage.jsonl`、`dashboard\usage.state.json`、`window-keeper.json`（更新前后哈希不变）；文件覆盖带重试（等旧进程释放 exe 锁）；不再重写 Run 键/快捷方式（路径不变沿用原样）；复制完调用 `tools\ensure_firewall.ps1` 与 `--hook-install` 后从旧目录重启；结束后清理 stage 目录。抽出 `build_install_ps1()` 纯函数并加单测 `install_script_is_in_place_and_preserves_state`。
  - `tools/ensure_firewall.ps1`（新增，随包打到 `tools/ensure_firewall.ps1`）：检查端口放行规则 `AGENT-DASH-RUST-TCP`（TCP 18865,8868,8869）与 `AGENT-DASH-RUST-UDP`（UDP 8866），已存在直接退出；缺失才 `Start-Process cmd -Verb RunAs` 提权 `netsh` 删除重建（用户取消不报错、不阻塞启动）。
  - `rust/tools/package_rust.py`：包内新增 `tools/ensure_firewall.ps1`。
  - `rust/tools/build_setup.py`：ISS `[Run]` 在启动前增加 `ensure_firewall.ps1` 调用（StatusMsg: Configuring Windows Firewall...）。
- **验证**：`cargo test` 137 项全过；闸门 `tools/test_rust_v042.py`（就地覆盖/三份运行态哈希不变/无新版本目录/stage 清理/防火墙脚本与打包/Setup 接线/隐私/zip exe 一致）；`tools/test_rust_v028.py` 同步改为就地语义。
- **边界**：只改自动更新安装方式、运行态保留与端口放行；未改更新检查/下载校验/清单格式/APK/Python 线。
- **回滚**：`git reset --hard rv0.41`。

## r0.41 · 2026-12-20 · 自动更新循环对齐 Python v1.04（开关开时每小时检查 + 有新版自动下载）
- **用户需求（2026-12-20）**：「按照以前 Python 的这种逻辑去做这个 Rust 版本」——Rust 的 `auto_update` 开关此前只存配置，没有后台定时检查/自动下载。
- **对齐 Python**：`dashboard/server.py` 的 `_auto_update_loop()` 逻辑是「开关打开时每小时检查一次；有新版（available）且不忙就后台自动下载；真正切换/安装仍要用户确认；开关默认关」。Rust 按同样口径实现。
- **改动**（`rust/src/updater.rs` + `rust/src/main.rs`）：
  - `auto_update_enabled()`：读 `apps.json` 的 `auto_update`（默认 false，与 `config_store` 默认一致）。
  - `should_auto_download(auto_on, available, busy_now)`：纯判定函数（单测用）。
  - `start_auto_update()`：线程名 `auto-update`，循环 `auto_update_tick()` 后睡 3600 秒；在 `main.rs` 后台线程启动区调用（`AGENTDASH_RUST_NO_WATCHDOG=1` 隔离时不启动）。
  - `auto_update_tick()`：开关关直接返回；开 → `check_json()` → 状态 `available` 且不忙 → `start_download()`；**不调用 `install_json()`**（安装仍由用户在设置页确认）。
- **验证**：新增单测 2 项（`auto_update_enabled_reads_switch`、`auto_download_truth_table`），`cargo test` 136 项全过；闸门 `tools/test_rust_v041.py`（含「绝不自动 install」断言）。
- **边界**：只补后台自动检查+自动下载；未改下载校验/安装脚本/清单格式，未发布 `latest-rust.json`。
- **回滚**：`git reset --hard rv0.40`。

## r0.40 · 2026-12-20 · 托盘语言切换提到一级菜单 + 未设置时自动跟随系统语言
- **用户需求（2026-12-20）**：托盘右键菜单「切换语言」放到一级菜单；并自动检测系统语言——系统英文默认英文、系统中文默认中文。
- **托盘菜单**（`rust/src/tray.rs`）：`ID_LANG` 从二级「连接与修复」移到一级主菜单，排在「连接与修复▸」之后、「退出」之前（一级由 5 项变 6 项）；文案复用已有 `tray_lang_zh` / `tray_lang_en`，点击 `toggle_language()` 写 `apps.json.lang` 不变。
- **系统语言检测**（`rust/src/config.rs`）：新增 `lang_from_langid()`（primary 0x04 中文 → `zh`，其它 → `en`）与 `system_lang()`（`GetUserDefaultUILanguage` + `OnceLock` 缓存）；`locale()` 显式 `lang` 优先，没设过（无字段或空串）按 `system_lang()` 默认。`Cargo.toml` windows-sys 加 `Win32_Globalization` feature。
- **配置回包一致**（`rust/src/config_store.rs`）：`summary_of()` 的 `lang` 默认改走 `config::locale()`，避免页面注入英文文案而 `/api/config` 仍回 `zh` 的高亮不一致。
- **双语**：未新增文案（复用 `tray_lang_zh`/`tray_lang_en`），`check_parity()` 四项空。
- **验证**：新增单测 2 项（`lang_from_langid_maps_zh_and_others`、`system_lang_is_zh_or_en`），`cargo test` 134 项全过；闸门 `tools/test_rust_v040.py`。
- **边界**：只动托盘语言项位置、系统语言默认与 `/api/config` 默认 lang；未改语言切换写盘逻辑、未改 APK、未发布 `latest-rust.json`。
- **回滚**：`git reset --hard rv0.39`。

## r0.39 · 2026-12-19 · 修窗口管家「记忆当前窗口位置」点击无效/不保存
- **用户真机反馈（2026-12-19 01:52）**：托盘「记忆窗口位置小工具 → 记忆当前窗口位置」点了没反应、也没保存，运行目录没有 `window-keeper.json`；Morty 要求修「最近非 shell 前台窗口快照 + 保存失败提示」并补真机证据后重新交 handoff。
- **根因**：点托盘菜单那一刻前台窗口已经变成 shell/托盘菜单（explorer 在黑名单），旧 `remember_foreground()` 直接 `GetForegroundWindow()` 只能拿到 explorer → 返回 None，只弹提示不保存；且 `save()` 失败也返回 `Some(proc)`，把失败当成功。
- **修法**（`rust/src/window_keeper.rs`）：
  - 新增 `FocusSnap` 快照（进程名+矩形+时间）与后台线程 `wk-focus`，每 150ms 记录最近一个可见、未最小化、非黑名单、尺寸达标（w≥300 h≥200）的前台窗口；300 秒未更新视为无目标（`FOCUS_TTL`）。
  - `remember_current()` / `forget_current()` 改用 `last_target()` 快照，不再点菜单时现读前台；`RememberErr::{NoTarget,SaveFailed}`、`ForgetErr::{NoTarget,NotMemorized,SaveFailed}` 区分结果。
  - 写盘失败回滚内存表（恢复旧值/移除新值）并返回 `SaveFailed`，三级菜单不会出现没落盘的项。
  - `tray.rs` 的 `wk_remember` / `wk_forget` 按结果分别提示 `wk_tip_saved / wk_tip_savefail / wk_tip_nofocus / wk_tip_forgot / wk_tip_notmemorized`。
- **双语**：`dashboard/i18n.py` UI_ZH+UI_EN 同提交更新 `wk_tip_nofocus` 文案并新增 `wk_tip_savefail`、`wk_tip_notmemorized`，`rust/assets/ui_zh.json` / `ui_en.json` 同步，`check_parity()` 四项空。
- **验证**：新增单测 3 项（快照记忆/不再记忆落盘、过期快照忽略、写盘失败回滚）+ 1 项 ignored 真机联调 `live_capture_remember_restore`（拉起真实 charmap 窗口 → capture_foreground → remember_current 写盘 → 移走 → restore 回原位，已实跑通过）；`cargo test` 132 项全过；闸门 `tools/test_rust_v039.py`。
- **边界**：只改窗口管家记忆/不再记忆的目标获取与保存失败处理；未改恢复逻辑、配置格式、菜单结构、更新通道，未发布 `latest-rust.json`。
- **回滚**：`git reset --hard rv0.38`。

## r0.38 · 2026-12-19 · 底部网络图标：有推流即视为链路已通，按 USB 显示
- **用户反馈**：手机明明连着 USB、麦克风在推流，看板左下角网络图标却显示红色「离线」；用户原话「不就是改成 USB 么，明明就是连接状态啊」。
- **根因**：`dashboard/index.html` 的 `paintRail()` 只认 `/api/cam/status`、`/api/mic/status` 里的 `link` 字段和电脑网卡探测结果 `health.net`（`railUsb`/`railWifi`）。实测运行态 `health.net` 与 `/api/net` 都返回空（`netinfo::scan()` 没解析出适配器），`link_of()` 只能回 `'other'` → `link` 既不是 `usb` 也不是 `wifi` → 被判定成「离线」红图标。
- **修法**：`dashboard/index.html` 的 `paintRail()` 增加 `streamOn = !!(c.on || m.on)`——任一推流在走（cam 或 mic on）且链路不是 wifi，就按首选 USB 显示绿色 `USB` 图标；真走 wifi 仍显示黄色 `WiFi`；两条都没通才显示红色「离线」。未改后端 `netinfo`/桥逻辑。
- **双语**：未新增可见文案（复用 `st_offline` / `USB` / `WiFi`），`i18n.check_parity()` 四项仍空。
- **闸门** `tools/test_rust_v038.py`：版本/CHANGELOG、Node 实跑 `paintRail()` 状态组合（mic/cam on + link=other → USB，wifi → WiFi，无推流无探测 → 离线等）、源码断言、敏感零命中、parity。
- **边界**：只改共享看板前端链路显示；未改 `netinfo` 探测、桥协议、APK，未发布 `latest-rust.json`。
- **回滚**：`git reset --hard rv0.37`。

## r0.37 · 2026-12-19 · 窗口管家三级菜单「当前记忆位置的软件」+ 配置迁到用户数据目录
- **用户需求**：二级「记忆窗口位置小工具」新增一项「当前记忆位置的软件」，带出三级菜单列出已记忆的软件名；并修复「更新后好像忘了之前记录」——配置原先存在 exe 同目录，换安装位置/重装就读不到旧记忆。
- **三级菜单**：`tray.rs` WK 二级加 `AppendMenuW(wk, MF_POPUP, ...)` 三级，标题 `wk_list`；`window_keeper::list_memorized()` 返回按名排序的已记忆 process 列表，逐项 `ID_WK_LIST_ITEM_BASE(300)+索引` 挂进三级；空表显示灰字 `wk_list_empty`。点某个软件名只弹 `wk_list_tip` 提示，**不改配置、不做删除/恢复**（按用户拍板的「只显示名称」）。
- **配置持久化**：`config_path()` 主路径改到用户数据目录 `dashboard_dir().parent()/window-keeper.json`（= `%LOCALAPPDATA%\AgentDashRust\AgentDash-Rust\`，与 apps.json/logs 同层），Setup 覆盖装明确不碰、更新/重装都不丢；若新路径无文件而 exe 同目录有旧文件，则读旧文件（迁移兼容），首次「记忆当前窗口」save 写到新路径。包里不带 window-keeper.json，覆盖装不会冲掉用户记忆。
- **双语**：`dashboard/i18n.py` UI_ZH+UI_EN 同提交补 `wk_list/wk_list_empty/wk_list_tip` 3 key，`rust/assets/ui_*.json` 单行紧凑同步，`check_parity()` 四项空。
- **闸门** `tools/test_rust_v037.py`：三级菜单结构/ID 反查/配置路径/迁移兼容/包不带配置/双语/敏感零命中 + cargo test 全量串行（含 window_keeper 6 项，新增 list_memorized 单测）。
- **边界**：只改窗口管家菜单展示与配置存储位置；未改记忆/恢复逻辑本身、未切更新通道、未发布 latest-rust.json。
- **回滚**：`git reset --hard rv0.36`。

## r0.36 · 2026-12-19 · 修 Setup 覆盖安装丢本机 token/配对/Pro 授权
- **LABOR 单 `t_a6a927394360`**（Morty 验收明确要求）：Setup 覆盖安装会把包内空 `dashboard/apps.json`（`{}`）写进用户安装目录，覆盖已有 token / 配对 / Pro 授权——这是会丢用户数据的真 bug。`[UninstallDelete]` 只管卸载，不保护覆盖安装。
- **修法**：`rust/tools/build_setup.py` 的 ISS `[Files]` 段——主通配符条目加 `Excludes: dashboard\apps.json,dashboard\license_state.json,dashboard\license_state.json.bak,dashboard\device_id.json,dashboard\usage.jsonl,dashboard\usage.state.json` 排除运行态文件；再单独给 `dashboard\apps.json` 加 `onlyifdoesntexist` 条目（首次安装有模板，升级不覆盖）。
- **闸门** `tools/test_rust_v036.py`：源码结构 + 生成的 ISS 段检查 + 真机覆盖安装前后 apps.json/license_state.json 哈希不变 + 全量单测 + 隐私零命中。
- **边界**：只改安装器脚本，未改运行代码（exe 与 r0.35 相同，仍 2,150,400 B）；未切更新通道、未发布 latest-rust.json。
- **回滚**：`git reset --hard rv0.35`。

## r0.35 · 2026-12-19 · 托盘精简（一级5项）+ 记忆窗口位置小工具并入打包
- **LABOR 单 `t_8e1380d92e39`**（Morty 2026-12-18 晚放行）：托盘右键菜单精简，并把独立版窗口管家并入 AgentDash 打包，不另起进程、不双跑。
- **菜单结构**：一级只留 5 项——打开看板 / Pro 状态 / 记忆窗口位置小工具▸ / 连接与修复▸ / 退出；原 13 项全部收进两个二级菜单，逐项可达、不删功能。Pro 状态随授权显示「Pro 已激活 / Pro 状态」（复用 r0.34 的只读状态接口，不碰码值）。
- **记忆窗口位置小工具（Window Keeper）**：新增 `rust/src/window_keeper.rs`，按独立版 v0.1.5 的公开行为实现——先点目标窗口再「记忆当前窗口位置」，按 process 固定位置+大小（pinned default，全屏/拖动/缩放不覆盖）；多显示器记绝对坐标、拔屏/分辨率变拉回主屏；系统进程黑名单；配置与 `window-keeper.json`（`apps:[{process,x,y,w,h}]`）完全兼容并可迁移。二级四项逐字：恢复记忆的窗口位置 / 记忆当前窗口位置 / 不再记忆这个窗口位置 / 退出（无暂停）。托盘「退出」只停自动恢复线程（STOP 标志），不退出 AgentDash 本体。
- **单实例整合**：作为 `mod window_keeper` 编进 `agentdash-rust.exe`，随主进程启停，不另打包 `window-keeper.exe`、不抢自启项；闸门 `AGENTDASH_RUST_WK=off` 可关自动恢复，`AGENTDASH_RUST_WK_CONFIG` 指测试配置。
- **文案**：`dashboard/i18n.py` 的 UI_ZH+UI_EN 同提交补 12 个 key（含窗口管家四项、提示语），`rust/assets/ui_zh.json`/`ui_en.json` 同步，`check_parity()` 四项全空。
- **闸门** `tools/test_rust_v035.py`：一级5项结构 + 13项逐项回归 + 四项逐字 + 配置兼容 + 单实例 + 双语 parity + 敏感零命中 + cargo test 全量。
- **边界**：未改配对/Pro/摄像头麦克风桥逻辑、未切更新通道、未发布 `latest-rust.json`（等全量复验齐再发）、未动手机 APK。独立版窗口管家仍是独立程序，用户可照常单独使用。
- **源码说明**：Morty 传的 `window-keeper-v0.1.5.zip` 只含编译产物（exe+json），本模块按 exe 提取的公开行为规格实现，配置格式逐字段对齐，功能等价；未拿到独立版 `.rs` 源码。
- **回滚**：`git reset --hard rv0.34`。

## r0.34 · 2026-12-19 · 托盘右键已激活 Pro 显示「已激活」
- **用户反馈**：电脑端托盘右键菜单里一直是「购买 Pro · CA$4.99」和「Pro 激活 / 授权状态」，用户已用新码激活成功，右键还显示购买/激活入口不合适；要求「已激活就显示已激活」。
- 修法：`tray.rs` 新增 `pro_state()`（只读 `license::status_json()` 的 `state`，不接触码值）与 `pro_menu_keys(state)` 纯函数：
  - `activated` → 购买项显示 `desk_state_activated`（Pro 已激活 / Pro activated）且 **MF_GRAYED 灰显不可点**，授权项显示 `lic_state_active`（已激活 · 永久离线可用 / Activated · works offline forever）；
  - `trial` / `expired` / 空 → 维持原 `lic_buy` + `desk_m3` 入口，可点。
- 复用随包已有中英文案 key，未新增可见文案，`i18n.check_parity()` 四项全空；未动授权/激活逻辑与隐私边界。
- 闸门 `tools/test_rust_v034.py`：源码结构 + 三态单测 + 双语 key + parity + 本机只读状态回读 + cargo tray 单测；单测 `tray::tests` 7/7。
- exe **2,105,344 B**；正式 zip **2,936 条目 / 239,293,532 B**
  （sha256 `edd8e46b93c9d3f68b97011ca0e932ced542e5eafdce66572db40c6f00d99d94`），隐私扫描零命中；
  Setup `installer/output/AgentDash-Rust-Setup-r0.34.exe` **225,245,307 B**。
- **回滚**：`git reset --hard rv0.33`。

## r0.33 · 2026-12-18 · 修 /desktop 等说明页中文变菱形问号
- **用户反馈：电脑端打开说明页（浅色卡片、AgentDash 标题、USB/Windows 版本/Pro/端口 8865/启动器 bat 那段）全是菱形问号乱码**。
  主看板、手机端都正常，只有这三个说明页坏。
- 根因：`pages.rs` 调随包 Python 渲染说明页时没设 `PYTHONIOENCODING`。Windows 下 Python 子进程
  stdout 默认按系统 ANSI(GBK) 写出，Rust 侧用 `String::from_utf8_lossy` 按 UTF-8 读回，
  所有中文字节被替换成 U+FFFD → 浏览器显示菱形问号。
- **修法**：`rust/src/pages.rs` 给渲染子进程加 `.env("PYTHONIOENCODING", "utf-8")`；
  `rust/tools/package_rust.py` 内嵌的 `render_page.py` 再 `sys.stdout.reconfigure(encoding="utf-8")` 双保险。
  token 仍只走 stdin，没进命令行/日志。
- 闸门 `tools/test_rust_v033.py`：隔离实例真实渲染 `/setup` `/desktop` `/homescreen`，
  三页返回零 U+FFFD、中文标题可读，主看板与 i18n 不受影响，**18/18**。
  全量串行单测 **120/120**；v025~v032 回归全过。
- exe **2,099,712 B**；正式 zip **2,936 条目 / 239,291,314 B**
  （sha256 `8c55aaf101ec4b6f9c038abdcc27e0f0653b261c1a5b9706029778048254a5ac`），隐私扫描零命中；
  Setup `installer/output/AgentDash-Rust-Setup-r0.33.exe` **225,244,488 B**。
  已解包核对包内 `dashboard/render_page.py` 带 UTF-8 reconfigure。
- **回滚**：`git reset --hard rv0.32`。

## r0.32 · 2026-12-18 · 修摄像头关闭后左下角误报异常
- 用户反馈：多媒体页把摄像头关掉后，左下角状态栏显示红色「异常」；应当是黄色「关闭」。异常与关闭是两件事。
- 根因：后端正常断开会把 `error` 留成 `peer_closed`，前端 `paintRail()` 先判 `if (c.error)` 再判 `on/fps`，于是「用户主动关闭」被算成异常。
- `dashboard/index.html` 改为只在 `c.on && c.error` 时才判异常；`on=false` 一律 `warn + st_closed`（黄色）。没有新增文案，`st_closed` / `st_error` 中英键都在，i18n parity 四项全空。
- 这是共享看板，所以 Python 线同步发 **v1.69**（`tools/test_cam_rail_closed_v169.py` 11/11）；Rust 线本版只重打包看板，不改 Rust 源码。
- exe 仍为 **2,099,712 B**（Rust 源码未改）；正式 zip **2,936 条目 / 239,290,002 B**
  （sha256 `3fd32326c1bc28630db4287c702a5708e76fe2d1957c8f89f419eb0bdf6ea631`），隐私扫描零命中；
  Setup `installer/output/AgentDash-Rust-Setup-r0.32.exe` **225,245,392 B**。
- **回滚**：`git reset --hard rv0.31`。

## r0.31 · 2026-12-18 · 修 r0.30 默认播放设备识别（GetId vtable 槽位）
- **r0.30 实机自检发现**：`--render-guard-once` 返回 `default:""`，而 `tools/audio_route.py render`
  同时回读默认播放为 SONY 蓝牙音箱（高）。根因：`audio_guard.rs` 的 `DeviceVtbl` 少了一个填充槽，
  把 `IMMDevice.GetId` 当成 vtable 索引 4；实机索引 4 返回 `0x80070057`，索引 5 才返回端点 ID。
  端点 ID 全空 → `friendly_name()` 读不到注册表 → 守护误判「默认不是虚拟线」。
- **修法**：`DeviceVtbl` 在 `_activate` 后补 `_pad: usize`，`get_id` 落在索引 5；新增
  `device_get_id_vtable_slot` 单测用 `offset_of!` 锁住槽位；移除排查用的 `[dbg]` 输出。
- **回读证据**：修复后 `--render-guard-once` →
  `{"ok":true,"restored":false,"default":"SONY 蓝牙音箱（高）","target":"","error":""}`，
  与 Python 工具同名；`--restore-audio` 不再有调试输出，未误改用户默认播放。
- 闸门 `tools/test_rust_v031.py`（源码 + 单测 + CLI 与 Python 交叉核对）与 v025~v030 回归全过；
  串行单测 **120/120**（r0.30 的 119 + 1 条槽位回归）。
- exe **2,099,712 B**；正式 zip **2,936 条目 / 239,289,091 B**（sha256
  `6ead2fb235db8ebc5ec7a0284d595d99ad6ec76b6c3965bbc484b5a70b0402ce`），隐私扫描零命中；
  Setup `installer/output/AgentDash-Rust-Setup-r0.31.exe` **225,244,388 B**。
- **回滚**：`git reset --hard rv0.30`。

## r0.30 · 2026-12-18 · 修 VB-CABLE 占用默认播放 + 无窗口启动 + Rust 更新清单识别
- **用户反馈：微信 PC 语音消息听不见（视频声音正常、手机听同一条语音正常）**；LABOR 单
  `t_a6a927394360`。根因：VB-CABLE 安装/驱动刷新后 Windows 会把它的播放端点
  （`CABLE In` / `CABLE Input` / `扬声器 (VB-Audio Virtual Cable)`）设成默认播放或默认通讯播放，
  微信语音走进虚拟线，真实扬声器没声。Python 版 `mic_bridge._guard_render_default()` 有守护，
  Rust 版此前没有。
  - 新增 `rust/src/audio_guard.rs`：启动保存原默认播放设备（三个角色 eConsole/eMultimedia/
    eCommunications，写到 `logs/audio_default_backup.json`）；每 60 秒检查一次，默认播放确实
    被虚拟线占用才抢回真实扬声器/耳机（优先 SONY / 扬声器 / Speakers / Headphones / 耳机 /
    Realtek，否则第一个非虚拟线活动端点），用户自己选的播放设备一律不动；托盘退出和启动器
    退出后调用 `--restore-audio` 恢复原设置。COM 手写 vtable（IPolicyConfig::SetDefaultEndpoint
    索引 13），零新增依赖。
  - 新增 CLI `--render-guard-once` / `--restore-audio` 供闸门与排查用，只查音频不改服务。
- **用户反馈：每次启动弹黑色命令行窗口**：新增 `start-hidden.vbs` / `启动AgentDash.vbs`，
  快捷方式、HKCU Run、Setup 安装器、更新器安装后都改为 `wscript.exe` 隐藏运行启动器；
  `start-rust-test.bat` 保留供排查，并补上「AgentDash 已启动，关掉本窗口不影响使用，
  停止服务请托盘右键退出」中英说明；bat 结束前会调用 `--restore-audio`。
- **更新通道**：线上 `latest.json` 仍是 Python `v1.67`，Rust 版之前会误报「已是最新」。
  - 新增优先读取 `https://aivaultpro.com/downloads/latest-rust.json`（Rust 专用清单）；
    也支持环境变量 `AGENTDASH_RUST_UPDATE_MANIFEST` 指向服务端另发的清单，`download_url`
    仍走白名单 HTTPS 域名。主清单是 `v*` 时明确报 `unavailable` + 说明「Rust 专用 r* 清单
    尚未发布」，不再误报已是最新。
  - **给 Morty 的服务端清单字段需求**：`version`（必须 `r0.xx`）、`filename`
    （`AgentDash-Rust-r0.xx.zip`）、`size`（字节整数）、`sha256`（64 位小写 hex）、
    `download_url`（白名单 HTTPS 直链：aivaultpro.com / github.com / drive.usercontent.google.com
    及其子域）、`note`（更新说明）、`date`（可选）。发布到 `latest-rust.json`，或把环境变量
    指向的新 URL 告诉我，我改客户端常量即可。
- 闸门 `tools/test_rust_v030.py` 19/19（源码+CLI 实跑+无窗口启动器实跑+Python v* 清单不误报）；
  串行单测 **119/119**；v025~v029 回归全过。
- exe **2,099,712 B**；正式 zip **2,936 条目 / 239,287,993 B**（sha256 `ef4a3f881a42bc4b74cadbdab9a745810ce94e6f5f29cec0e5777c8a226e19aa`）；Setup `installer/output/AgentDash-Rust-Setup-r0.30.exe` **225,243,083 B**；隐私扫描零命中。
- **回滚**：`git reset --hard rv0.29`。

## r0.29 · 2026-12-17 · 修电脑端浏览器直接打开页面空白（回环 token 注入）
- **用户反馈：电脑端页面打开后内容全是空的**。定位：页面必须带 `?k=<token>` 才能把 token
  写进 localStorage；用户直接打开 `http://127.0.0.1:18865/` 时没有 token → `/api/config` 403 →
  前端 `CFG.blocks` 为空 → 所有 `[data-blk]` 卡片被隐藏 → 主区域一片黑。
- `api.rs` `serve_index()`：对「来源是回环 IP **且** Host 头也是本机名」的请求，在 `</head>` 前注入
  `<script>try{localStorage.setItem('agent_dash_token',"<token>");}catch(e){}</script>`；
  新增 `host_is_loopback()` 只认 `127.0.0.1` / `localhost` / `[::1]` / `::1`（带端口会剥离），
  外站域名 Host 不注入（防 DNS rebinding）；局域网/手机请求口径不变，`?k=` 旧路径照常工作。
- 闸门 `tools/test_rust_v029.py` 9/9（源码条件 + 隔离实例 127.0.0.1/localhost/evil.example/?k=/config）；
  串行单测 114/114；v027、v028 回归全过。
- exe **2,071,552 B**；正式 zip **2,934 条目 / 239,273,246 B**（sha256
  `a8b89692953285964b1b048ed084907af69607b328af03964602bb576fa1e342`），隐私扫描零命中。
- Setup 安装器 `installer/output/AgentDash-Rust-Setup-r0.29.exe` **225,234,040 B**（Inno Setup 6 编译通过）。
- **回滚**：`git reset --hard rv0.28`。

## r0.28 · 2026-12-17 · 修「录音尾音被吃」+ 托盘右键回调 + 自动更新端到端 + Setup 安装器
- **录音尾音被吃（用户反馈多个软件点发送时最后几个字听不到）**：定位到 Rust `audio_sink.rs`
  旧实现只有 100ms 预缓冲 + 2 秒上限，没有水位控制与漂移补偿；手机时钟比电脑声卡快约 0.5%，
  队列一路涨到 2 秒上限长期停住 → 停止录音时最近约 2 秒语音还在队列里没渲染出来。
  - 对齐 Python `mic_bridge`：预缓冲 8 帧（160ms）、上限 18 帧（360ms）、超过按整帧丢最旧回落到
    8 帧、水位闭环线性插值重采样（0.97~1.03）抵消时钟漂移、新连接清空队列重置预缓冲与漂移状态。
  - `/api/mic/status` 新增 `qms` / `under` / `drop` / `drift` 诊断字段；单测模拟手机时钟快 0.56%
    跑 60 秒，峰值延迟 ≤360ms、零丢帧、漂移补偿生效；隔离实例实测真实 VB-CABLE 突发 150 帧
    `drop=90`、`qms=108ms`、`sink_ok=true`。
- **托盘右键菜单没实现（用户反馈）**：`tray.rs` 的 `wndproc` 之前 `match msg { WM_RBUTTONUP => ... }`，
  但 Shell_NotifyIcon 回调消息是 `TRAY_CALLBACK`（0x8001），鼠标事件在 `lParam` 低 16 位，
  右键/双击永远进不来。改为 `TRAY_CALLBACK` + `lParam & 0xFFFF` 分发；`NIM_SETFOCUS`
  补齐 cbSize/hWnd/uID。隔离实例实测右键弹出菜单窗口 `#32768`。
- **自动更新本地端到端**：测试模式（`AGENTDASH_RUST_UPDATE_TEST=1` + `AGENTDASH_RUST_UPDATE_MANIFEST`
  / `AGENTDASH_RUST_UPDATE_TEST_ROOT`）跑通 check → download → size/sha256 校验 → downloaded →
  install 解压到 `AgentDash-Rust-<ver>`、保留 `apps.json` / `license_state.json`、拉起启动器。
  - 修：生成的 .ps1 补 UTF-8 BOM（PowerShell 5.1 默认按 ANSI 读无 BOM 脚本，中文路径会乱码）；
    正式分支更新 HKCU Run / 桌面与开始菜单快捷方式 / WorkBuddy 钩子，测试分支不 taskkill。
  - 线上仍缺 r* 清单：`latest.json` 目前是 Python v1.67，Rust 只认同线 r* 版本，
    需托管方另发 Rust 清单后才能真联网升级（本地 mock 全链路已验证）。
- **Setup 安装器**：新增 `rust/tools/build_setup.py`（Inno Setup 6）生成
  `installer/output/AgentDash-Rust-Setup-r0.28.exe`：装到 `%LOCALAPPDATA%\AgentDashRust\AgentDash-Rust`，
  无需管理员，创建桌面/开始菜单快捷方式（`dashboard/agent.ico`），可选开机自启（Run 走
  `cmd /c start start-rust-test.bat`，保留启动器环境变量），升级前只停安装目录内 Rust 进程。
  静默安装/运行/卸载自测通过。
- 闸门 `tools/test_rust_v028.py` 17/17；串行单测 114/114；v024~v027 回归全过。
- exe **2,070,016 B**；正式 zip **2,934 条目 / 239,271,199 B**，隐私扫描零命中。
- **回滚**：`git reset --hard rv0.27`。

## r0.27 · 2026-12-17 · 托盘/快捷方式换用设计稿新图标
- 用户提供设计稿图标（深色圆角底 + 白色显示器 + 蓝绿摄像头 + 绿色手机，512×512 RGBA），
  要求托盘图标改用这张。
- 源图存入 `dashboard/agent-icon.png`；`tools/make_app_icon.py` 改为优先读取该源图，
  按 16/20/24/32/48/64/128/256 LANCZOS 生成 `dashboard/agent.ico`（源图缺失才退回旧程序化绘制）。
- Rust 托盘（`tray.rs` 优先加载 `dashboard/agent.ico`）与桌面/开始菜单快捷方式图标同步生效。
- 闸门 `tools/test_rust_v027.py` 9/9；v025 图标/快捷方式闸门回归通过。

## r0.26 · 2026-12-17 · 托盘菜单对齐 Python v1.67 + 正式版口径清理
- **托盘完整对齐**：重写 `rust/src/tray.rs`，菜单结构对齐 Python `tray_v2.py`：
  状态行 / 手机连接行 / 更新行 + 分隔线 + 18 个动作（打开主界面、打开看板、安装引导、
  购买 Pro、授权与激活、复制手机地址、开启 USB 网络共享、配对手机、重启服务、重试安装 APK、
  打开日志、重设麦克风（VB-CABLE）、放行防火墙、修复端口占用、开机自启、切换语言、退出、检查更新）。
- **文案走随包 i18n**：托盘标签从包内 `assets/ui_zh.json` / `ui_en.json` 读取，
  切换语言同时写回 `apps.json`；双击托盘打开 `/desktop` 说明页。
- **真实动作**：复制手机地址、USB 共享与重装 APK（adb 端口 15037）、
  麦克风重设（随包 Python `tools/audio_route.py set CABLE`）、防火墙放行
  （18865/8868/8869 TCP + 8866 UDP）、重启服务（退出由看门狗重拉）、退出（结束全部
  `agentdash-rust.exe`）；购买链接带 `client_reference_id` 设备码（`license::buy_url`）。
- **正式版口径清理**：升级安装后的启动器改名为 `启动AgentDash.bat`；去掉 watchdog 注释、
  `fix_port_reserve_rust.bat`、`switch_to_rust.bat`、`SPEC.md` 标题里残留的「验证版」措辞。
- 闸门 `tools/test_rust_v026.py` 12/12；Rust 串行单测 112/112；v021~v025 回归全过。
- exe **2,052,096 B**；正式 zip **2,934 条目 / 239,226,591 B**，隐私扫描零命中。
- **回滚**：`git reset --hard rv0.25`。

## r0.25 · 2026-12-17 · 桌面应用图标 + 安装后自动创建电脑端快捷方式
- 用户反馈：安装完电脑端也要有桌面快捷方式；图标也要设计。
- **新应用图标**：`tools/make_app_icon.py` 生成 `dashboard/agent.ico` 多尺寸（16/20/24/32/48/64/128/256），
  口径对齐手机 APK 图标与看板：深色圆角底板 + 蓝绿资源条；小尺寸（≤24）用 3 根粗条，
  大尺寸 4 根条 + 基线，超采样 BOX 缩小，替换原来 64px 单尺寸绿点。
- **快捷方式**：新增 `rust/tools/make_shortcuts.bat`（CRLF + 纯 ASCII + 单行 PowerShell），
  用 `WScript.Shell` 在桌面和开始菜单创建 `AgentDash 灵枢.lnk`，目标为包内启动器、
  图标为 `dashboard\agent.ico`、工作目录为安装根；只补缺不覆盖已有快捷方式。
  打包启动器首启自动调用；包内同时写 `start-rust-test.bat`（ASCII 副本）供快捷方式/自启指向。
- 本机已把桌面 `.bat` 启动器换成带图标的 `AgentDash 灵枢.lnk`。
- 闸门 `tools/test_rust_v025.py` 18/18（含临时目录干跑生成 .lnk 并回读目标/图标/工作目录）。
- **回滚**：`git reset --hard rv0.24`。

## r0.24 · 2026-12-17 · 修「手机连旧 Python 服务导致麦克风图标停用」+ 干净环境依赖随包
- 用户反馈：手机看板左下角麦克风图标灰色「停用」、媒体卡写「手机在推，电脑没收到」，
  但 Rust `/api/mic/status` 是 on:true / usb / frames 在涨。
- **根因（三条独立证据）**：①旧 Python 的 `AgentDashDisabledByRust` / `AgentDashWatchdog` /
  `ZoomCam` 仍留在 HKCU Run（改名不等于停用），登录后又拉起 tray/watchdog/server，
  占了 TCP 8865 + UDP 8866；②Rust 的 UDP 发现线程启动时 bind 失败只打印一行就退出，不重试；
  ③手机广播只收到 Python 回的 `:8865`，WebView 打开的是旧 Python 看板，旧看板问的是旧
  Python 的 `/api/mic/status`（false，桥在 Rust 手里）→ 图标显示停用。Rust 的 8869 一直在收流。
- **修法**：
  - `discovery.rs`：8866 被占用时每 2 秒重试绑定，端口释放后立刻接管回自己的端口；
  - `cleanup_old.bat`：启动前先停旧 Python AgentDash 进程（watchdog 优先），再把旧 Python
    自启值移出 HKCU Run（先导出 `legacy-run-backup.reg` 备份，保留 `AgentDashRust`）；
  - 打包启动器补 `AGENTDASH_RUST_BRIDGE=1` / `CAM_PORT=8868` / `MIC_PORT=8869`
    （手机端端口写死，之前只有测试 launcher 设了，正式包会没有音视频桥）；
  - 包内纳入 `runtime/python`、`zoomcam.py`、`AgentDash.apk`、OBS 33.0.3 官方安装包、
    VB-CABLE 官方驱动包；首启 `install_deps.bat` 先查注册表/驱动，缺了才 UAC 静默安装；
    启动器把 `AGENTDASH_PYTHON` / `AGENTDASH_ZOOMCAM` 指向包内文件；
  - `/setup` `/desktop` `/homescreen` 接上 Python 页面模板（`pages.rs` + `render_page.py`，
    token 走 stdin）；隐私扫描改为扫最终 zip（散文件模式认不出 runtime/python 白名单）。
- **闸门**：`tools/test_rust_v024.py` 17/17（含隔离实例实测：先占住发现端口 → 释放 →
  Rust 自动接管并回自己的端口）；v021 闸门同步新清理脚本（干跑不删注册表）10/10。
- **回滚**：`git reset --hard rv0.23`。

## r0.23 · 2026-12-16 · mic 唤醒改由 mic_auto 驱动（r0.22 真机终验补刀）
- r0.22 真机双击后 5 分钟，手机服务仍在待机、str 没连上。回读证据：
  `/api/ping`=r0.22、意图文件 `{"cam":false,"mic":false}` 每 5s 在刷新、
  WebView 还是 r0.21 时代加载的旧页面（手机 App 进程没重启，loadConfig 不会再跑）。
  用 adb `KEYCODE_HOME` → `am start` 强制重载 WebView 后 mic **立刻自动连上**
  （USB、VB-Cable 写入正常），确认 r0.22 的前端 micStart 修复本身有效。
- **残留缺口**：电脑端启动时 wake_once 读的是 r0.22 安装目录**新建的空意图文件**，
  `intent.mic=false` → 不 push → 手机停在待机。前端修复只在 WebView 重载时跑，
  救不了「手机页面一直开着、用户只双击电脑端」的场景。
- **修法**：`wake_once()` 的 mic 条件从 `intent.mic && mic_auto` 改成只看 `mic_auto`
  （设置页的持久开关，用户关麦仍不唤）；摄像头仍是 `intent.cam && pro` 的隐私红线，不动。
- **闸门**：`tools/test_rust_v023.py` 5/5（含静态检查 mic 不再依赖 intent.mic、
  cam 隐私条件保留）+ 串行单测 109/109。
- **回滚**：`git reset --hard rv0.22`。

## r0.22 · 2026-12-16 · 修麦克风冷启动默认不自动连上
- 用户反馈（长期存在的 bug）：打开 AgentDash 后手机端还得切到麦克风页、关掉再打开才连上；
  多媒体页看着「已连接」，左下角麦克风图标却是灰的。
- **根因两条**：①共享前端 `loadConfig()` 只调 `syncMicAutoNative()`，从不重新
  `micStart()`；原生 `autoStartMic()` 只在 App 进程起来 1.2s 后跑一次，电脑晚开机 /
  WebView 重载时会错过。②`micTick()` 把待机 `st.standby` 算作 on，而 10 拍重连只在
  `!on` 分支，于是待机永远不自愈，只能手动关开一次。
  ③Rust 版还漏了 Python `wake.py` 的「意图记录 + 开机 adb 唤醒」，手机先开、电脑后开时
  同样卡待机。
- **修法**：页面配置加载后按 `mic_auto` 主动 `micStart()`（已连着只是刷新地址/token）；
  `micTick()` 新增独立 `micStandbyMiss` 计数器，standby 且服务端没收到流时限频催重连。
  Rust 新增 `src/wake.rs`：每 5s 把桥真实 cam/mic 推流状态写进 `logs/device_intent.json`，
  服务启动 3s 后按昨晚意图用 adb 带 host 拉起手机服务；隐私沿用 Python 红线——
  摄像头只在意图 true 时唤、麦克风还要 mic_auto、未授权两边都不唤，host 只从本机网卡
  探测，代码不写任何固定 IP。`zoomcam.py` 另加 `AGENTDASH_ZC_LOCK_PORT` 供闸门隔离
  实例（默认仍 38999，生产行为不变）。
- **闸门**：新增 `tools/test_rust_v022.py` 10/10；串行单测 **109/109**；
  v001~v022 全量回归通过（v020 闸门此前因生产 ZoomCam 占用 38999 误报，改用独立锁端口后 15/15）。
  i18n parity 四项空，隐私扫描零命中。
- **交付**：zip **38 条目 / 5,354,472 B**，exe **1,984,000 B**。APK 与 Python 根 VERSION
  仍 1.67；本轮不碰 APK 版本线。
- **回滚**：`git reset --hard rv0.21`；本机 r0.21 服务在用户双击新版前保持运行。

## r0.21 · 2026-12-16 · 修 r0.20 启动器闪退（bat 解析）
- 用户双击 r0.20 launcher 后窗口一闪就退。回读证据：`/api/ping` 仍 r0.19、
  18865/8868/8869 的占用 PID 与双击前完全一致，前端也没有 r0.20 的 `camFrontTimer`；
  说明清理脚本和 r0.20 进程都没真正执行，**r0.19 服务全程未被打断**。
- **根因**：`rust/tools/cleanup_old.bat` 当时是 LF 换行 + 中文注释 + `^` 折行。
  在 `chcp 65001` 下 cmd 把 `rem` / `taskkill` 行解析成乱码命令；`^` 在引号内被
  PowerShell 当字面量，整条 PowerShell 命令报错，清理段完全失效。
- **修法**：`cleanup_old.bat` 改成 **CRLF + 纯 ASCII 注释 + 单行 PowerShell 命令**
  （`Where-Object` 过滤 watchdog，不再用 `^`）；`package_rust.py` 新增 `write_bat()`
  专门用 `newline="\r\n"` 写 `.bat`，避免以后再被写回 LF。
- **闸门**：新增 `tools/test_rust_v021.py` 8/8（CRLF / 纯 ASCII / 无 caret / 单行命令 /
  打包 write_bat / 干跑识别 watchdog 且执行到 taskkill）；干跑不碰真实进程。
- **交付**：exe 与 r0.20 完全一致（1,973,248 B），只换 bat 与打包脚本；
  独立包仍是 38 条目 / 约 5.35 MB，隐私扫描零命中。
- **回滚**：`git reset --hard rv0.20`；本机 r0.19 仍在跑，无需恢复操作。

## r0.20 · 2026-12-16 · 虚拟摄像头接 Python zoomcam + 升级清理 + 默认前置
- 用户 2026-12-16 拍板三件事一起做：①虚拟摄像头这类复杂 DirectShow 喂帧继续复用 Python 版，
  Rust 不重写；②修升级时 taskkill 竞态导致的 10048；③打开摄像头默认前置，点翻转才用后置。
- **虚拟摄像头**：`zoomcam/zoomcam.py` 新增两个可选环境变量
  `AGENTDASH_BASE` / `AGENTDASH_APPS_JSON`，默认值仍是 Python 的 8865 与仓库 apps.json，
  Python v1.67 行为一字不变。Rust 新增 `src/zoomcam.rs`：仅在
  `AGENTDASH_PYTHON` + `AGENTDASH_ZOOMCAM` 都给出且 38999 空闲时 detached 拉起
  zoomcam.py，并把 base 指到 Rust 端口、token 指到 Rust apps.json；闸门隔离
  `AGENTDASH_RUST_NO_WATCHDOG=1` 时不拉，绝不污染生产实例。
  OBS Virtual Camera 的 DirectShow filter 已在本机注册，`pyvirtualcam.Camera()` 实测
  能打开，本轮不需要再 UAC regsvr32。
- **升级清理**：新增 `rust/tools/cleanup_old.bat` 并进打包白名单。启动器先按命令行杀
  `--watchdog-loop`，再杀 server，循环确认 18865/8866/8868/8869/18868/18869 释放后才启动新版，
  专治 v0.18 双击时旧 watchdog 每 10s 抢回端口的 10048。
- **默认前置**：共享前端 `dashboard/index.html` 在「从关到开」时读现有 APK 的
  `camState().cam`；若为 0（上次翻到了后置）则启动后 350ms 调 `camFlip()` 回前置。
  运行中点「翻转」照旧切后置，完全不受影响。APK 源码与 v1.67 版本号未动，不需重装/重签。
- **闸门**：新增 `tools/test_rust_v020.py` 15/15（静态接线 + stub 虚拟摄像头证明两个环境变量
  真被用上 + i18n parity 四项空）；串行单测 105/105；v001~v019 全过；v018 假更新清单
  改成按 `rust/VERSION` 动态生成下一版，复跑 35/35。隐私扫描零命中，包内无 `.py` /
  Python runtime / 生产 token。
- **交付**：独立包 38 条目 / 约 5.35 MB（exe 1,973,248 B）。独立包不自带 Python runtime /
  zoomcam.py；本机测试 launcher 用两个环境变量指到 Python 模块才启用虚拟摄像头。
- **诚实边界**：真机默认前置/翻转、Zoom 里看到手机画面、升级不再 10048，仍需用户双击
  r0.20 launcher 后确认；更新 worker 的真实联网升级仍未实测。
- **回滚**：`git reset --hard rv0.19`；本机用 r0.19 launcher 或包内 `switch_to_python.bat`。

## r0.19 · 2026-12-16 · 修 exe 启动的工作目录（OBS"打开了又报错"）
- 用户 2026-12-16 真机反馈：**YouTube 卡片能打开，OBS 打开了后面又报错**。要求「整个功能要适配好」。
  本机抓 OBS 的 Error 窗口，逐字读到根因：**`Failed to find locale/en-US.ini`**。
- **根因**：`launcher.rs` 的 exe 类型用 `ShellExecuteW` 打开，它不设工作目录，子进程继承了 r0.18
  安装目录当 cwd；OBS 这类程序按相对 exe 目录找 locale/插件，cwd 不对就找不到 `locale/en-US.ini`
  而弹 Error 框（进程其实还活着，所以手机卡片显示"已启动"绿字，用户看到的就是"打开了又报错"）。
  这与 AgentDash 的启动接口无关（直接双击 obs64.exe 同样报错），但属于我们"启动器适配好"的范围。
- **修法**：exe 类型改用 `CreateProcessW` 并把 `lpCurrentDirectory` 设为 exe 所在目录；
  url/lnk 仍走 ShellExecute（快捷方式由系统解析、自带工作目录）。同名进程切前台逻辑不变。
- **验证**（命令回读，非凭印象）：
  · 隔离实验对比——ShellExecute 启动弹 Error；`CreateProcess + cwd=exe 目录` 干净启动（窗口标题
    `OBS 33.0.3 - 配置文件: 未命名 - 场景: 未命名`，无 Error）。
  · 新增 `tools/test_rust_v019.py`：真实 apps.json 读 OBS target（测试文件不硬编码本机路径），
    隔离端口起服务 → `POST /api/launch` → 断言 200/`ok:true`/obs64.exe 进程起来/无 Error 弹窗，
    **5/5 PASS**（本机无 OBS 时相关项 SKIP，不冒充通过）。
  · 回归：`v018` 35/35，串行单测 102/102（上一轮两个失败本轮全过），`v001~v017` 全过（510 项），
    隐私扫描零命中。
- **交付**：独立包 **37 条目 / 5,340,137 B**（exe 1,956,864 B），拆包核对 VERSION=r0.19/exe 一致，
  隐私扫描零命中；体积对比见 BENCHMARK.md。
- **边界**：只改 Rust 线；Python `VERSION` 仍 1.67、APK 未动。启动器 taskkill 竞态（升级时 watchdog
  抢端口）仍未修，属另一个待用户点头的改动。
- **回滚**：`git reset --hard rv0.18`。

## r0.18 · 2026-12-16 · 补齐设置页所有「点了没反应」的功能
- 用户 2026-12-16 反馈「打开软件的功能还不能使用，每个功能都要实现并且测试」，并单独指出
  **「暂停播放，符号反了，三角形应该是点下去是播放」**。本轮只补 Rust 端占位接口与前端播放图标，
  **不改 Python `VERSION`（仍 1.67）/ APK / 版本号发版线**，新增 Rust 独立 tag `rv0.18`。
- **播放键**：`dashboard/index.html` 去掉本地假 `isPlaying` 翻转，媒体键 0xB3 本身是播放/暂停切换，
  前端读不到外部播放器真实状态，不再把三角切成两条竖线；按钮恒为三角 +「播放」文案，点击只发播放键。
  没有新增文案，中英 parity 四项全空。此文件属共享前端，随 Rust 包一起交付。
- **配置读写**：`config_store.rs` 对齐 Python `apply_config`，补齐 `all_blocks`/`block_sizes`/
  `default_folder`/`api_keys_configured`/`diag_endpoint`/`font_scale`/`auto_update`/`diag_enabled`
  等全字段；apps 项做类型/文件/名称/id 规范化，非法档位（如 CPU 6×2）拒收，合法档位补全；
  api_keys 变更后后台刷新额度。`quota.rs` 新增 `refresh_async()`。
- **启动器 / 文件夹 / 图标**：新增 `launcher.rs`（`ShellExecuteW` 打开 url/lnk/exe，exe 同名进程
  优先 `EnumWindows` 切前台；`/api/folder` 只允许配置目录下的 .lnk/.exe/.url，图标 URL 用 `?k=`），
  新增 `icon.rs`（Win32 提图标 + 纯 Rust PNG stored 编码 + `icons/cache` 按 mtime 缓存，零新依赖）。
- **审批 / 诊断 / 自检**：新增 `http_client.rs`（curl `-K -`，请求体走临时文件，头/密钥不进命令行）、
  `approval.rs`（poll/decide/test + 动态 `/api/approval/<id>/decision`，三种决定校验，同源绕 CORS）、
  `diagnostics.rs`（默认关、脱敏、只写本地日志，用户点发送且 opt-in 才外发）、
  `claude_l0.rs`（只读 `~/.claude/projects/**/*.jsonl` 增量，首见从文件尾开始，只派生项目名/完成或错误）；
  `hermes_l0.rs` 补 `selftest_event()`，POST `/api/hermes/selftest` 与 `/api/claude/selftest`
  都写进同一事件流。
- **更新 / 兑换码 / 录音 / APK**：新增 `updater.rs`（白名单 HTTPS 清单、sha256+size 双验才允许安装、
  未确认不下载、独立 worker 切目录；Rust 线只认 `r0.xx` 清单，绝不把 Python `v1.xx` 包装成 Rust 更新）、
  `voucher.rs` + `license.rs` 同步助手（只上报已兑 hash / 拉吊销 hash，不影响离线激活）、
  `mic_sample.rs`（桥内存最近 10 秒 PCM 导 WAV，无帧明确 404）、`apk.rs`（本机 APK 元数据与下载）。
  `http_client::download()` 修掉「下载完把目标文件删了」的 bug（r0.18 闸门抓到）。
- 独立包实测 **37 条目 / 约 5.34 MB**（exe 1,970,176 B，精确体积以最终 zip 为准），隐私扫描零命中；体积对比见 BENCHMARK.md。
- **闸门**：新增 `tools/test_rust_v018.py`，临时 apps/events/logs/license/update state + 本地假 Worker，
  逐项实测 35/35 PASS（配置全字段与非法值、folder 越界、图标 PNG、启动器、审批 poll/decide/test/
  动态路由、诊断默认不外发、兑换码同步、mic 404、APK 元数据、HERMES/Claude 自检、更新检查/
  下载校验、播放键静态断言）；历史 v001~v017 全回归通过（合计 512 项）；中英 parity 四项全空。
- **诚实边界**：更新安装 worker 在闸门里只测「未下载前拒绝」，真实切目录未做联网升级实测；
  手机真机界面与英文界面仍等用户双击 r0.18 launcher 后确认。APK 选路偏好仍未改（属 Python 发版线）。
- **回滚**：`git reset --hard rv0.17`；本机回退用 r0.17 目录 launcher 或包内 `switch_to_python.bat`。

## r0.17 · 2026-12-16 · 补齐看板面板数据（stats/usage/quota/hw）+ 修链路指示 USB/WiFi 跳动
- 用户 2026-12-16 双击 r0.16 后反馈：**「什么东西都没显示，然后 Wi-Fi 和 USB 会不断的跳动」**
  （adb 截图确认：手机电量 未连接、GPU 温度 --、磁盘 -- GB 可用、内存 TOP 暂无数据、
  今日花费 --；左侧链路图标在 USB / WiFi 之间来回变）。逐个查根因并修复（不碰 Python v1.67 / APK）：
  1) **面板没数据**：Rust `/api/stats` 仍是 r0.03 占位（`disk:[]`、`gpu` 全 null、`net:[]`、
     `phone:{}`、`top:[]`、`apps:[]`、`uptime:0`、`hw.notes` 是数组而不是按字段键的对象），
     `/api/usage` 回 `{"events":[]}`，`/api/quota` 回 `not_implemented`。
     r0.17 按 Python `server.py` / `hwdata.py` / `hermes_l0.py` / `quota_core.py` 逐项搬齐：
     - 新增 `src/metrics.rs`：GPU（nvidia-smi：温度/利用率/显存/功耗，1.5s 缓存，无 N 卡给 null）、
       磁盘用量（GetLogicalDriveStringsW + GetDiskFreeSpaceExW，固定/可移动盘，取前 3）、
       网卡吞吐（GetIfTable2，过滤 loopback 与 WFP FilterInterface，口径同 psutil pernic，
       6s 缓存、取前 3）、手机电量（adb `shell dumpsys battery`，5s 后台线程，端口 15037，
       中英状态文案、温度 /10）、运行时长（GetTickCount64，中英 fmt_uptime）。
     - `src/hardware.rs` 扩充：sysinfo 补 `freq_max`（CallNtPowerInformation）、`disks`、
       `gpu{name,driver}`（nvidia-smi）、`os/os_ver/host/screen/arch`、物理核数
       （GetLogicalProcessorInformationEx）；进程采集改一次快照供三处复用，补磁盘读写速率
       （GetProcessIoCounters，KB/s）；新增 `top`（同名聚合 RSS + share）、`procs`
       （白名单 exe 运行状态）、`apps`（apps.json → 启动器 id/name/type/host/exists/running/icon_url）。
     - 新增 `src/hwdata.rs`（对齐 hwdata.py）：后台 5s + 首刷；gpu_temp（nvidia-smi）、
       cpu_temp/fan_rpm（系统 CIM 查询，读不到写 notes 原因）、refresh_hz/screen
       （EnumDisplaySettingsW）、cpu_freq_mhz、battery_pct/plugged（GetSystemPowerStatus）、
       ping_ms（mic 客户端或 logs/device_intent.json → ping，中英输出解析）；`notes` 为对象。
     - 新增 `src/hermes_l0.rs`（对齐 hermes_l0.py）：用系统自带 `winsqlite3.dll` 只读打开
       `%LOCALAPPDATA%/hermes/state.db`（零新增 crate；绝不写 HERMES 库、绝不碰 API KEY）；
       首次基线按 last_seen 日期归属，之后增量按采集时间入 `logs/usage.jsonl`（>1MB 裁到 2 万行），
       状态存 `logs/usage.state.json`；会话结束/异常（error/fallback/done）走事件流播报；
       `/api/usage` 回 today/month/all 聚合（estimated 估算、未计价分组单列、by_provider）。
     - 新增 `src/quota.rs`（对齐 quota_core.py）：读 apps.json `api_keys.{deepseek,openrouter}`，
       5 分钟后台刷新；HTTPS 走系统 curl.exe，Bearer 头通过 stdin `-K -` 传入（不进命令行/不写日志），
       未配置如实返回 configured=false；`/api/quota` 不再 not_implemented。
  2) **Wi-Fi / USB 图标不断跳动**：`/api/stats.health.mic` 缺 `link` 字段 —— 前端每 3 秒
     `renderHealth` 用 `health.mic` 覆盖 `railMic` 后 link 丢失、退回 `railUsb`（显示 USB），
     350ms 后 `/api/mic/status` 又带回真实链路（WiFi）→ 图标反复跳。现在 health.cam / health.mic
     直接给完整桥状态（带 `link`）；同时 `config::hosts_csv()` 不再写死 `"127.0.0.1"` 占位，
     改为 `netinfo::info().hosts`（USB 优先、WiFi 兜底），页面注入的 `__AGENT_HOSTS__` 与
     `/api/net.hosts` 一致，手机 `micStart/camStart` 拿到的是真实 USB 首选候选表。
  3) 后台采集在 `AGENTDASH_RUST_NO_WATCHDOG=1`（闸门隔离）时不起，避免老闸门写生产 logs/usage.*。
- 新闸门 `tools/test_rust_v017.py`：静态锁接线 + 隔离端口起 Rust（假 adb/假 ping/临时 sqlite
  HERMES 库/临时 logs）真查 stats/usage/quota/首页注入，改库验证增量与 HERMES 事件。
- 旧闸门小修：v002 原断言「GPU 温度占位 / hw notes 含待搬」、v011 原断言 `"top":[]` 字面量，
  已随 r0.17 真采集改为断言真结构与真数组（闸门意图不变）。
- 独立包 `rust/dist/AgentDash-Rust-r0.17.zip` 实测 **37 条目 / 5,185,558 B**（exe 1,564,672 B），
  隐私扫描零命中。
- **诚实边界**：APK 选路偏好（Wi-Fi 先回包时优先 Wi-Fi / candidateIps 只猜 .168/.1）本轮未改
  （会动 Python 发版线版本号），等用户点头再动；真机效果等用户双击 r0.17 后确认。

## r0.16 · 2026-12-16 · 补 USB 网络共享自动开启（对齐 Python watchdog + 已 root 手机默认每次都开）
- 用户 2026-12-16 要求：手机已 root（越狱）→ 每次自动打开 USB 网络共享（默认走 USB，延迟更好）；
  没 root 的其他用户不自动打开。先查证：**Python 版与 APK 都没有 root 判定**（只有 v1.12 三态
  `usb_tether`：auto/always/never），用户记忆里的「越狱后默认开」此前没实现 —— 按用户「记录一下」
  写在这里；Rust 版此前也完全没有 adb / tether 逻辑。本轮不改 APK/Python 运行代码。
- 新增 `rust/src/tether.rs`（零新增依赖），对齐 `dashboard/watchdog.py::ensure_usb_tether` 并补 root 规则：
  · 三态 `usb_tether`（apps.json，缺项/坏值回落 auto）：
    - `never`：什么都不做（不主动关已开 RNDIS：麦克风走 USB_ONLY，关了会把麦断掉）；
    - `always`：手机在线且 rndis0 无 IP → `svc usb setFunctions rndis`；
    - `auto`（默认）：**已 root 手机等同 always**（跳过 WiFi 探测直接开）；未 root 手机沿用 Python
      （手机 wlan0 能 ping 通就不开，不通才兜底开）。
  · root 判定只「查存在」（`which su` / `which magisk` / `[ -x /system/bin/su ]` 等），
    **绝不执行 su**（不会弹 Magisk 授权框）；按序列号缓存 60s。
  · adb 端口固定 15037（对齐 `dashboard/adb_port.py`）；`adb devices` 只认唯一物理机
    （排除 emulator-*，多台不瞎猜）；adb 离线时看 Windows 侧 RNDIS 是否已有 IP（对齐
    netinfo.info(force=True)）；15s 冷却；子进程带超时 + CREATE_NO_WINDOW。
  · `--tether-once [--force]` 单次巡检子命令（打印 `decision=... reason=...` 摘要，闸门/排查用），
    不启动任何服务/线程；`netinfo.rs` 新增 `refresh()`。
  · `watchdog.rs` 每轮巡检调用 `tether::ensure(false)`（与 Python watchdog 每轮 `ensure_usb_tether()` 对齐）。
- 打包 `rust/tools/package_rust.py` 起带 `platform-tools/{adb.exe,AdbWinApi.dll,AdbWinUsbApi.dll,NOTICE.txt}`
  （独立包不再依赖 Python 仓库）；zip 33 条目/751,805 B → **37 条目/约 5.08 MB**（实测字节数见 dist 下 zip；adb 8.27 MB 压后约 4.3 MB）。
- 设置页「手机网络共享 · 自动」提示中英同步更新（`dashboard/i18n.py` + `rust/assets/ui_zh.json`/`ui_en.json`）：
  已 root 手机默认每次都自动开、未 root 沿用旧规则；`check_parity()` 四项全空。只改提示文案，
  Python 版本线保持 1.67 不动。
- 新闸门 `tools/test_rust_v016.py` **52/52 PASS**（静态接线 + 假 adb.cmd / 假 ping.cmd 真跑
  `--tether-once` 12 场景：rooted+auto 开且不探 WiFi、未 root WiFi 通跳过、WiFi 不通 / 无 IP 兜底、
  always 不查 root、never 不碰 adb、rndis 已开跳过、adb 离线、坏值/缺键回落 auto、无 adb 不回落真机、
  多台物理机跳过、adb 端口 15037、序列号、i18n 同步、隐私零命中）。
- 回归：串行 `cargo test -- --test-threads=1` **66/66 PASS**（新增 13 个 tether 单测）；
  v001~v016 全过（18/21/18/30/15/22/24/25/24/20/17/29/29/43/52/52）。
- **诚实边界**：真机效果（Magisk root 手机自动下发 `svc usb setFunctions rndis`、未 root 行为不变）
  等用户双击 r0.16 后确认；APK 的选路偏好（Wi-Fi 先回包时优先 Wi-Fi）未改，待用户点头再动。

## r0.15 · 2026-12-15 · 补 HERMES 通知钩子全链路（对齐 Python v1.36）
- 用户定调：按自己节奏把 Python 电脑端功能全部复刻到 Rust，别老问。r0.14 补完 WorkBuddy 钩子后，
  本轮补 HERMES：Python 版 `hermes_hook.py` + `hermes_notify.py` 是真实现，Rust 侧
  `/api/hermes/hook` 还是写死的 `{"ready":false}`，没有 install/uninstall，exe 也不能当通知程序。
- 新增 `src/hermes_hook.rs`（零新增依赖），和 r0.14 同一套路：
  · `agentdash-rust.exe --hermes-notify [--port N]`：HERMES 以子进程调用（stdin JSON，
    `pre_approval_request` → approval、`post_llm_call` → done；`extra.coalesced` 不重复弹卡；
    `tool_input.command` 兜底；空产出 / `platform=cron|subagent|batch` 不报完成；
    `AGENTDASH_NOTIFY_DONE=0` 只关完成通知；文案对齐中英模板 + FALLBACK + 截 155 字；
    命令/消息先脱敏（sk- / Bearer / token= / 32+ hex / 40+ base64）；任何异常 exit 0；
    支持 `--selftest approval|done` 与 `--print-config`）。
  · GET `/api/hermes/hook` 返回真实状态（hermes_home / hermes_installed / script_installed /
    script_stale / hook_written / events / allowed / ready），字段与 Python 版一致；
  · POST `/api/hermes/hook/install|uninstall` 写/删四样东西：`<HERMES>/agent-hooks/agentdash-notify.json`
    旁挂配置（只写看板目录，不写 token）、`<HERMES>/config.yaml` 末尾带 marker 的 `hooks:` 段、
    `<HERMES>/shell-hooks-allowlist.json` 两条 (event, command) 登记；改 config.yaml 前先备份、
    结构自检失败回滚；config.yaml 已有别人的顶层 `hooks:` 时拒绝写入（code 3）；已有旧 Python
    安装（`agentdash-notify.py` 命令/白名单/脚本）会被认领替换，卸载时一并清理；重复 install 幂等。
  · 和 Python 的差异（诚实说明）：Rust 没有 Python 运行时，钩子命令直接指向本 exe
    `"<exe 正斜杠>" --hermes-notify --port <当前端口>`，不再往 HERMES 目录复制 .py；
    `script_installed` = exe 存在且（旁挂 json 或老 python 脚本）存在；`script_stale` 恒 false。
  · 复用 r0.14 的 `workbuddy_hook::post_event_any`（只连 127.0.0.1、X-Token 运行时从 apps.json 读）
    与 `arg_port`；`hermes_notify` 的端口优先级：`--port` > `AGENTDASH_RUST_PORT` > 看板 `.port` > 18865。
- 新闸门 `tools/test_rust_v015.py` **52/52 PASS**：静态锁接线/占位清除/备份/老脚本认领；
  隔离端口 + 隔离 HERMES_HOME + 隔离 apps.json 起 Rust；验初始状态、install（config.yaml 保留原配置、
  两条命令指向本 exe、旁挂 json 无 token、白名单两条带 ISO 时间、备份存在、重复幂等）；
  真跑 exe --hermes-notify 喂审批/coalesced/tool_input/完成/cron/空产出/静音开关/脱敏/坏 JSON/
  --selftest approval|done/--print-config；验 uninstall 清干净；验 config.yaml 已有别人 hooks: 时
  返回 400/code 3 且一字不改；错误 token 403；Python 三端口不变；隐私扫描零命中。
- 回归：串行 `cargo test -- --test-threads=1` **53/53 PASS**（新增 6 个 hermes 单测）；
  v001~v014 全过（18/21/18/30/15/22/24/25/24/20/17/29/29/43），v015 52/52。
- **诚实边界**：本机检测到真实 HERMES 目录（`%LOCALAPPDATA%/hermes`）里仍是 v1.36 Python 钩子，
  按红线**没有自动改写**，等用户在设置页点「接入」才切换；闸门验证的是隔离 HERMES_HOME 下的
  完整链路，真机 HERMES 触发后手机出声由用户自用确认。本轮不改 APK/Python/前端。

## r0.14 · 2026-12-15 · 补 WorkBuddy 语音提示钩子全链路（修「语音没了」）
- 用户双击 r0.13 后报「语音没了」。两条线都查了：
  ① 手机麦克风链路正常（`/api/mic/status` on:true、frames 持续涨、sink_ok:true、手机绿色启用）；
  ② 手机 TTS 播报本身也正常（直接 POST `/api/events` 的 done 事件，手机日志
     `tts gate on → speak adtts1 rc=0 → finish failed=false → tts gate off`）。
  真正断的是「AI 干完活 → 事件」这一端：Rust 没有事件源，`/api/workbuddy/hook` 是写死的
  `{workbuddy_installed:false,ready:false}`，没有 install/uninstall；WorkBuddy 的
  `settings.json` 仍指向 Python 的 `runtime/python/pythonw.exe dashboard/workbuddy_notify.py`，
  它读 `dashboard/.port` 读不到就回落 8865，而 Python 已停、Rust 在 18865 → 事件全丢。
- 本版把 Python `workbuddy_hook.py` + `workbuddy_notify.py` 平移到 Rust 同一个 exe：
  新增 `src/workbuddy_hook.rs`（零新增依赖）。
  · `agentdash-rust.exe --hook-notify --port N`：stdin 读钩子 JSON，按 hook_event_name
    派生 done/approval（Stop / PermissionRequest / PermissionDenied / Notification 仅
    permission 类），脱敏后 POST `127.0.0.1:N/api/events`（token 运行时读 apps.json）；
    任何异常都 exit 0，不拖累 WorkBuddy；`AGENTDASH_WB_NOTIFY=0` 可静音；支持 `--selftest`。
  · GET `/api/workbuddy/hook` 返回真实状态；POST `/api/workbuddy/hook/install|uninstall`
    读写 `~/.workbuddy-ai/settings.json`：只认自己的条目（MARKER + 旧版 workbuddy_notify.py
    一并认领替换），别人的钩子（SessionStart 等）一字不动；改前备份、临时文件 + rename
    原子替换、写后自检失败回滚；command 指向当前 exe + `--hook-notify --port <当前端口>`，
    路径运行时推导、正斜杠加引号（Git Bash 兼容）。
  · 另加 `--hook-status` / `--hook-install` / `--hook-uninstall` 三个小命令便于安装与诊断。
  · `json.rs` 新增 `to_pretty()`（2 空格缩进），写用户 settings.json 不压成一行。
- 新闸门 `tools/test_rust_v014.py` **43/43 PASS**：静态锁接线/占位清除/原子写/备份/只连回环；
  隔离端口 + 隔离 WORKBUDDY_HOME + 预置 SessionStart 与旧 Python 钩子，验 install 只替换自己的、
  保留别人的、备份存在、幂等；真跑 exe --hook-notify 喂 Stop / stop_hook_active /
  PermissionRequest / Notification permission_prompt / idle_prompt / 坏 JSON / selftest /
  静音开关，验事件流出现 WORKBUDDY done/approval 且 speak_text 正确；uninstall 清干净并保留
  SessionStart；错误 token 403；Python 三端口不变；隐私扫描零命中。
- 回归：串行 `cargo test -- --test-threads=1` **47/47 PASS**（新增 5 个单测：json pretty +
  workbuddy_hook 4 个）；v001~v013 全过（18/21/18/30/15/22/24/25/24/20/17/29/29），v014 43/43。
- **诚实边界**：闸门验证的是「Rust 钩子写入 settings.json + exe 通知子命令 → 事件流」；
  真机上 WorkBuddy 触发钩子后手机实际出声仍由用户自用确认（本轮不改 APK/Python/前端）。
  本机 WorkBuddy `settings.json` 在安装 r0.14 后执行 `agentdash-rust.exe --hook-install`
  完成切换（旧 Python 钩子被认领替换）；不冒充已由用户实际听感验收。

## r0.13 · 2026-12-15 · 补多媒体页「媒体键 + 音量 + 静音」真实系统控制
- 用户点名：录音现在可用不要动，但多媒体按钮、音量调节要全部重测。r0.12 真机自测发现
  「上一首/播放/下一首」只改前端图标、`/api/media` 返回 404；音量条和喇叭按钮无反应，
  `/api/stats.audio` 一直写死 `{"ok":false,"vol":0,"mute":true}`。
- 根因：Rust 把这两项留成占位（`not_implemented("media")` + 写死的 audio），而 Python 版
  `dashboard/server.py::do_media()` 是真实现（keybd_event 发 VK_MEDIA_* + WASAPI
  `IAudioEndpointVolume` 读写默认播放设备音量）。这是 Rust 移植既有缺口，非 r0.12 引入、
  也非 APK 问题。本版只补这一个面，**不动录音(VB-CABLE sink)/推流/APK/Python/前端**。
- 实现新增 `src/media.rs`，零新增依赖（windows-sys 加 3 个 feature：Win32_System_Com /
  Win32_Media_Audio / Win32_UI_Input_KeyboardAndMouse）：手写 COM vtable 走
  `CoCreateInstance(MMDeviceEnumerator) → GetDefaultAudioEndpoint(eRender,eConsole)
  → Activate(IAudioEndpointVolume)`，实现 `Get/SetMasterVolumeLevelScalar`、`Get/SetMute`；
  媒体键用 `keybd_event`。沿用 Python 的两条老经验：COM 接口线程绑定故**每次现取不缓存**、
  音量写用进程级 `Mutex` 串行化（避免多 HTTP 线程抢写导致音量跳回旧值）。
  `/api/stats.audio` 改为实时真值；`POST /api/media` 接受 `{action,value}` 并回
  `{ok,msg,audio}`，与 Python 契约一致。
- 新闸门 `tools/test_rust_v013.py` **29/29 PASS**：静态锁住接线/feature/去占位；
  隔离端口真起 Rust 读真 audio（本机 vol=40、ok=true），未知 action 被拒且不产生副作用，
  音量「写回当前值」幂等成功且 mute 未变（闸门刻意不发媒体键、不切静音，避免改用户系统状态），
  错误 token 403、Python 三端口前后不变、隐私零命中。
- 回归：串行 `cargo test -- --test-threads=1` **41/41 PASS**（新增 3 个 media 单测）；
  v001~v012 全过，v013 29/29。旧的 `pair_auth` 并行测试竞态只记录未改（见 r0.12）。
- **诚实边界**：闸门只证明接口读写真系统音量；真机点按钮的实际听感、
  OBS MJPEG 联动、真码激活、托盘/UAC/看门狗仍待用户自用确认。用户要求本轮「全部重测」，
  真机多媒体/音量复验在安装 r0.13 后由助手用 adb 直接做，不冒充已验收。

## r0.12 · 2026-12-14 · 修左侧链路指示一直「离线」
- 用户反馈「USB 一下离线一下断线」：先自己查真机与接口，确认**主连接没断**
  （`rConnTx` 一直是「已连接」，一段时间内也没有 `offline() from page` 重载），
  断的是左侧状态栏 `riNet`。Rust 侧 `/api/net` 与 `/api/stats.health.net`
  都还是占位空串，`health.cam.link` 更写死成 `"usb"`（摄像头关着也是 usb）；
  共用前端 `paintRail()` 拿不到 USB/WiFi 信息，就落到红字「离线」。
- 修复只补显示数据口径：新增 `src/netinfo.rs`，按 `dashboard/netinfo.py`
  同一口径实时扫网卡（`ipconfig /all` 描述关键字 + IPv4 行，10 秒缓存，
  不认本地化网卡名、不写死任何 IP），给 `/api/net`、`/api/stats.health.net`
  和 cam/mic 的 `status.link` 供数；`health.cam.link` 改为按客户端地址
  用 `link_of()` 算。**没有动推流、鉴权、配对、前端、Python 版或 APK。**
- 源码里单测原本写了开发机内网 IP，按红线改成通用占位/协议保留地址；
  `tools/scan_private.py` 对全部改动文件零命中。
- 新闸门 `tools/test_rust_v012.py` **29/29 PASS**：隔离端口真起 Rust，
  与同机 Python `dashboard/netinfo.py` 的 usb/wifi/order 逐字段对比、
  `hosts` 是 order 的 CSV、`health.net` 与 `/api/net` 一致、
  `health.cam.link` 按客户端地址算、cam/mic status 带 `link`、
  `top/proc_top5/procs/net/disk/apps` 仍是数组、错误 token 403、
  Python 8865/8868/8869 前后状态不变、隐私零命中。
- 回归：串行 `cargo test -- --test-threads=1` **38/38 PASS**；
  v001~v011 全过（18/21/18/30/15/22/24/25/24/20/17）。
- **新发现的旧坑（未改，等用户点头）**：`cargo test` 默认并行时
  `pair_auth::tests::approve_is_one_shot_and_ip_bound` 偶发失败
  （12 次里 11 次失败，串行 6/6 全过）。根因是三个测试共用全局
  `pair_auth STATE`，`window_closed_rejects_new_request` 的 `close_window()`
  会清掉另一个测试刚写入的 approved；`src/pair_auth.rs` 自 rv0.11 起未改，
  与本轮 netinfo 无关。属于测试隔离问题，不在本次「链路显示」范围内，
  只记录不改产品代码；回归以串行为准。
- **诚实边界**：本轮只修链路显示数据；真机 `riNet` 是否稳定显示 USB、
  摄像头和 OBS MJPEG 联动、麦克风听感、真码激活、托盘/UAC/看门狗
  仍待用户自用确认，不冒充已验收。Python 根 `VERSION` 仍 1.67，
  Python 源码/APK/桌面 v1.67 交付夹一概未动。

## r0.11 · 2026-12-14 · 修 `/api/stats.top` 类型导致页面每 5 秒重载

- 真机 r0.10 验证时看到 `AgentDashNet: offline() from page` 每 ~5 秒一次、
  WebView 反复 `found → load → connected → offline`。无头浏览器复现并抓到异常：
  `renderStatus (d.top || []).slice is not a function`。
- 根因：Rust `api_stats()` 把 `"top"` 写成格式字符串里的转义字面量 `{{}}`，
  实际输出 `"top":{}`；共用前端 `dashboard/index.html` 的 `renderStatus()`
  用 `(d.top || []).slice(...)`，`{}` 为真值但没有 `.slice` → `tick()` 的 `catch`
  调 `setOnline(false)`，连续两次触发 `AgentDash.offline()` → 页面重载 → 死循环。
  这也是真机点摄像头「开」后 `/api/cam/status` 一直不亮的原因：页面根本没机会稳定停在多媒体页。
- 修复：只把 `"top":{{}}` 改成 `"top":[]`，不动鉴权顺序、不动协议、不动前端、
  不动 Python 版 `dashboard/` / 根 `VERSION` / APK。
- 新闸门 `tools/test_rust_v011.py`：静态锁住 `"top":[]` 且禁止回退 `{{}}`；
  隔离端口真起 Rust 读 `/api/stats`，断言 `top/proc_top5/procs/net/disk/apps`
  全是数组、错误 token 仍 403、Python 8865/8868/8869 前后状态不变、隐私零命中。
- 回归：Rust 单测仍 35/35；v001~v010 全过（18/21/18/30/15/22/24/25/24/20）；
  v011 新闸门 **17/17 PASS**。
- **诚实边界**：本轮只修看板重载死循环；摄像头是否真能推流、OBS MJPEG 画面、
  真码 UI 激活、听感与托盘/UAC/看门狗仍按各自未验项记录，不冒充已验收。
  Python 根 `VERSION` 仍 1.67，Python 源码/APK/桌面 v1.67 交付夹一概未动。

## r0.10 · 2026-12-14 · 兑换码激活（本地验签，真码不落盘）
- 新增 `src/license.rs`：对齐 Python `voucher_core.py` / `license_core.py` 的
  **`AGENTDASH-XXXX-XXXX-XXXX` 兑换码分支**：规范化去空格/连字符 → SHA-256 →
  在**已签清单**里查哈希 → 写本机 `license_state.json`。只存 `VOUCHER-<hash>`，
  绝不存明文码。验签用 `ed25519-dalek` + `sha2`，canonical 消息与 Python
  `SIG_DOMAIN + json.dumps({"v":1,"hashes":sorted(hashes)}, sort_keys=True, separators=(",",":"))`
  逐字节一致，清单被改就整份拒收。清单/公钥只有 hash + 签名，无私钥、无明文码。
- 接上现有前端：`POST /api/license/activate`、`POST /api/license/open-buy`、
  真实 `GET /api/license/status`，`/api/stats.license` 从写死的 `inactive` 改成真实状态。
  前端激活输入框一字未改，仍只发 `code`，不回显明文码。
- `package_rust.py` 随包带 `voucher_manifest.json` + `voucher_pubkey.json`
  （只有 hash / 签名 / 公钥，已过隐私扫描），但仍不带 Python 运行时、`.py` 源码、生产 token。
- 新闸门 `tools/test_rust_v010.py` **20/20 PASS**：临时生成测试密钥签一个**假码**清单，
  在隔离目录里真激活一次 → 状态变 `activated` → 同码二次 `already_used` →
  格式错码 `bad_code` → 状态文件只有 hash 没有明文 → 生产清单/apps.json 未被改动 →
  改动文件隐私扫描零命中。真实激活码**没有**写进代码、包、日志、截图、测试记录或 LABOR 留言。
- 回归时发现并修掉一个**本轮真 bug**：`api_stats()` 插入 `license` 时格式化参数放到了末尾，
  而占位符在 `mem` 之前，导致 `/api/stats.mem.pct` 变成数组；顺序已改为与占位符一致，
  v002 重新 21/21 通过。不是旧闸门误报。
- 旧闸门 v001/v003~v008 原先把「Python 8865 必须在听」写死；本机已按用户要求切到 Rust
  验证态、Python 是按设计停掉的。检查改为**闸门前后端口状态比对**（既不强制 Python 运行，
  也不允许 Rust 抢占/顶掉它）；v008 写死 `r0.08` 的版本判断改成 `>= r0.08`。
  没有放宽任何鉴权/协议检查。
- 回归：Rust 单测 **35/35**；v001~v010 全过（18/21/18/30/15/22/24/25/24/20）。
  独立包实测 exe **987,136 B**、zip **约 0.62 MB / 33 条目**
  （比 r0.08 的 0.56 MB 略大，主要是 Ed25519 验签依赖；文档随包，精确字节数以包体为准）。
- **诚实边界**：本轮只实现 `AGENTDASH-` 兑换码；AD3 本地签名码、b64u 服务器 license、
  在线凭证换码/换绑/吊销同步**尚未搬**。真码只由用户在设置页手动输入一次，
  本版未代替用户激活；用户实测 Pro 解锁、摄像头/麦克风状态仍待自用确认。
  Python 根 `VERSION` 仍 1.67，Python 源码/APK/桌面 v1.67 交付夹一概未动。

## r0.09 · 2026-12-14 · 修 UDP 发现回错 IP（手机连自己被拒）
- 真机切换才发现：`discovery.rs` 原样把 UDP 请求源 IP 回给手机；手机据此得到
  `http://<手机自己的IP>:18865`，TCP 连自己 → `Connection refused`，页面一直
  「正在寻找电脑」并进入 `reconnect #9 / heal exhausted` 忙循环。
- 按 Python `dashboard/server.py::local_ip_for()` 口径修：本机起临时 UDP socket，
  `connect(手机源地址)` 只选路由不发包，用 `local_addr().ip()` 回「电脑到手机这条
  链路的本机 IP」+ Rust 端口；拿不到才退回源 IP。端口仍来自 `config::port()`。
- `config` 新增 `DISCOVER_PORT=8866` 与 `AGENTDASH_RUST_DISCOVER_PORT` 覆盖（闸门避让），
  启动横幅改读运行时 `config::version()`，不再打 r0.02 常量。
- 新增 Rust 单测 `local_ip_for_loopback_is_loopback`；新闸门 `tools/test_rust_v009.py`
  静态锁住「不能回 src.ip()」+ 运行时验证发现回包端口跟随 HTTP 端口、
  `?k=` 鉴权不变、Python 源码线未被改动。
- **诚实边界**：r0.09 只修发现回包 IP；LABOR `t_26d2b19848b5` 的 Pro 激活仍被
  r0.08 的只读 `/api/license/status` 占位卡住，未实现激活接口/UI，不冒充已激活。
  Python 根 `VERSION` 仍 1.67，Python 源码/APK/桌面 v1.67 交付夹一概未动。

## r0.08 · 2026-12-14 · 独立包 / 首启 token / Python↔Rust 切换脚本
- 新增 `rust/tools/package_rust.py`：从 `rust/target/release/agentdash-rust.exe` +
  `rust/assets/*.json` + `dashboard/index.html/cam.html/keys.html/manifest.json/icons` +
  `server/assets/tray.ico` + Rust 工具脚本打独立 zip；**包内 apps.json 是空 `{}`**，
  绝不打进 Python 运行时、`.py` 源码、生产 token / apps.json / `.port`。
  默认要求最新 tag `rv0.xx` 与 `rust/VERSION` 对齐；`--allow-untagged` 仅供闸门。
- 打包脚本在写 zip 前对每个暂存文件跑 `tools/scan_private.py`；闸门再对**zip 本体**
  扫一次（exe 是自解压壳，内部字符串扫不到，必须扫 zip）。
- `config::ensure_token()`：独立包首启发现 token 为空，用 `pair_auth::new_nonce()` 生成
  32 位 token 并原子写回包内 `dashboard/apps.json`；并行验证时生产 token 已存在，**只读不覆盖**。
  `config::version()` 增加包根 `VERSION` 候选，packaged exe 不再报默认 r0.02。
- `config::repo_root()` 统一给托盘图标 / 端口修复脚本定位，包内也能找到。
- 新增 `src/switch.rs` + `rust/tools/switch_to_rust.bat` / `switch_to_python.bat`：
  用户手动执行 `--switch-rust` / `--switch-python`，只改 HKCU Run：
  切 Rust 时把 Python `AgentDash` 备份成 `AgentDashDisabledByRust` 再写 `AgentDashRust`；
  切回时恢复并删除 Rust 项。脚本有 `pause` 确认提示，**不删文件、不碰 apps.json/token/APK**，
  只影响下次登录，立即切换要用户自己停/起服务。闸门只做静态检查，**没有真写注册表**。
- 新闸门 `tools/test_rust_v008.py` **25/25 PASS**：实打临时 zip → 拆包核对（31 entries、
  0 个 .py、无 token、关键文件齐全）→ zip 隐私零命中 → 解包到临时目录直接启动，
  验证首启生成新 token 且 `?k=` 通过 / 错误 token 403；Python 三端口全程未受影响。
- 全量回归：Rust 单测 **30/30**；v001~v008 全过（18/21/18/30/15/22/24/25）。
- 资源复测（托盘/watchdog 关）：空闲 RSS 7.96 MB / 3 线程 / 125 句柄；
  MJPEG 两帧 8.05 MB / 5 线程 / 132 句柄；exe 864,256 B；
  **独立 zip 584,408 B（0.56 MB）**，对比 Python PC zip 47.3 MB。见 BENCHMARK.md。
- **诚实边界**：切换脚本没有真跑（不写用户注册表），没有做 Windows 安装器 EXE，
  只有绿色 zip + 启动脚本；真实托盘/UAC/OBS/听感仍需用户自用确认。
  Python v1.67 仍是生产版，切主服务的最终动作必须用户明确执行。

## r0.07 · 2026-12-14 · 托盘 / 配对确认 / 自启 / 端口修复 / 看门狗
- 新增 `src/tray.rs`：纯 Win32 托盘（零新增托盘依赖）。按 Python `tray_win.py` 的坑处理：
  **顶层窗口**、WNDPROC 常驻、弹菜单前 `SetForegroundWindow` + 之后 `WM_NULL`/`NIM_SETFOCUS`、
  图标绝对路径、`TaskbarCreated` 重建、`ChangeWindowMessageFilterEx` 提权消息放行、
  退出 `NIM_DELETE` 防幽灵图标。消息循环独占 `rust-tray` 线程，业务不阻塞它。
- 托盘菜单：打开看板 / 允许新设备配对（2 分钟）/ 修复端口被系统占用（UAC）/ 开机自启（可勾选）/ 退出。
  `/api/pair` 产生新请求时通过 mpsc 交给托盘线程弹**中英双结合一** MessageBox，用户点 Yes 才
  调 `pair_auth::confirm(nonce, true)`；闸门用 `AGENTDASH_RUST_TRAY=off` 关掉，确认接口仍可本地调用，不卡死。
- 开机自启写 HKCU Run 的**独立值 `AgentDashRust`**，命令指向当前 exe 并带 `--server`；
  绝不覆盖 Python 的 `AgentDash` 自启项。
- 新增 `rust/tools/fix_port_reserve_rust.bat`：托盘以 `runas` 拉起，UAC 后恢复动态端口范围
  `49152-65535`、重启 winnat，针对 Rust 独立端口 **18865/18868/18869**；不动 Python 8865/8868/8869。
- 新增 `src/watchdog.rs` 与三种模式：默认双击 = server + detached 拉 watchdog；`--server` 只起服务；
  `--watchdog-loop` 用命名互斥保证单例，每 10s 探 `/api/ping`，不健康就 `CREATE_BREAKAWAY_FROM_JOB`
  detached 重拉 `--server`；`--watchdog-check` 只探活，给闸门用。
- 修 `main.rs` 启动横幅仍打印 `config::VERSION`（r0.02 常量）的漂移，改成运行时 `config::version()`。
  `启动Rust验证版.bat` 动态读 `rust/VERSION`、显式打开托盘，不再写死 r0.01。
- 闸门：Rust 单测 **30/30**；v001 18/18、v002 21/21、v003 18/18、v004 30/30、
  v005 15/15、v006 22/22、新 `tools/test_rust_v007.py` **24/24** PASS。
  v007 静态核对 Win32 托盘/确认/自启/UAC/watchdog 路径，运行时验证关托盘后配对不阻塞、
  `--watchdog-check` 在服务在/不在分别回 true/false；Python 三端口全程未受影响。
- 资源复测（闸门口径：托盘关、watchdog 关，桥开、声卡关）：空闲 RSS 8.04 MB / 3 线程 / 125 句柄；
  MJPEG 两帧推送 8.14 MB / 5 线程 / 132 句柄；exe 854,528 B。见 BENCHMARK.md。
- **诚实边界**：本轮**没有**在交互桌面里亲眼看到托盘图标、没点过右键菜单、没触发真实 UAC、
  没写注册表、也没真杀进程验证 watchdog 重拉。静态+探活闸门通过不等于界面可用，
  必须由用户双击 `启动Rust验证版.bat` 自用确认。Python v1.67 仍是生产版。

## r0.06 · 2026-12-14 · 摄像头 MJPEG 流（OBS 媒体源格式对齐）
- 新增 `/api/cam.mjpg`：沿用 Python `cam_bridge.mjpeg_iter()` 的分片格式
  `--frame` + `Content-Type: image/jpeg` + `Content-Length`，响应头
  `multipart/x-mixed-replace; boundary=frame`、无 `Content-Length`、`Connection: close`。
- `http.rs` 给 `Response` 加长连接分支：普通接口仍走一次性 body + Content-Length；
  MJPEG 由专用写循环接管，只在 `CamState.seq` 变化时推新帧，20 秒无新帧断开让 OBS 重连。
  **seq 跨连接单调递增**，手机换链路重连时不会让已连上的 OBS 漏帧。
- `bridge_service.rs` 新增 `latest_with_seq()` 与单调递增 `seq`；`/api/cam/frame.jpg`
  行为不变，`/api/cam/status` 结构不变。
- 新闸门 `tools/test_rust_v006.py` **22/22 PASS**：静态检查路由/响应头/seq 去重/
  20 秒超时；模拟 APK 推两帧到测试端口，HTTP 端真读到两个 multipart 分片且旧帧不重复；
  错误 token 403、`/cam.html` 仍 200、Python 8865/8868/8869 全程未受影响。
- 回归：Rust 单测 **28/28**；v001 18/18、v002 21/21、v003 18/18、v004 30/30、
  v005 15/15 全过；`?k=` 优先与 fail 记账顺序未被改动。
- 资源复测（测试端口，桥开启、声卡关）：空闲 RSS 7.52 MB / 3 线程 / 113 句柄；
  MJPEG 两帧推送期间 7.60 MB / 5 线程 / 120 句柄；exe 725,504 B。见 BENCHMARK.md。
- **诚实边界**：验证的是「模拟 APK 推流 → Rust 分片输出 → HTTP 端读到两帧」，
  **没有接真实 OBS 媒体源画面**，最终画面显示仍需用户自用确认；托盘、看门狗、
  自启、安装器、虚拟摄像头仍未做，Python v1.67 仍是生产版。

## r0.05 · 2026-12-14 · VB-CABLE 渲染链路（麦克风真能喂进虚拟声卡）
- 引入 `cpal 0.15`（MIT/Apache，调研见 HERMES-RISK.md），按 VB-CABLE 设备名
  （virtual cable / vb-audio / cable input / cable in）枚举输出端点。
- 新增 `src/audio_sink.rs`：
  - cpal 0.15 的 WASAPI `Stream` 既非 Send 也非 Sync，设备枚举/建流/播放
    全部放在专用线程 `rust-audio-sink`，主线程只通过 mpsc 发 Start 命令；
    避免把 Stream 塞进全局 Mutex 的编译错误。
  - 新增 100ms 抖动预缓冲 + 2 秒队列上限（与 Python mic_bridge 口径一致），
    16bit 单声道 PCM 复制到输出声道。
  - 新增 `sink_frames` 原子计数，状态接口可回读「 PCM 真的推进了渲染队列」。
- **逐个端点重试**：第一台 VB-CABLE 端点被 Python 生产麦占用时
  （`0x8889000A` AUDCLNT_E_DEVICE_IN_USE），会自动试下一个匹配端点；
  实测最终在「扬声器 (VB-Audio Virtual Cable)」成功，且与 Python 共享模式共存。
- `bridge_service.rs` 的 mic 状态回读真实 `sink` / `sink_ok` / `sink_frames`；
  `/api/stats.health.mic` 同步。闸门可用 `AGENTDASH_RUST_SINK=off` 关声卡，
  避免测试音污染用户转录软件。
- 闸门：Rust 单测 **27/27**；v001 18/18、v002 21/21、v003 18/18、
  v004 30/30、新 v005 **15/15** PASS。
  v005 **只发静音帧**验证「TCP→鉴权→20字节头→PCM→cpal 输出流打开」，
  不往用户转录里塞测试音；生产麦 `on:true` 且来源 IP 未变，三个 Python 端口未受影响。
- 资源复测：桥空闲 RSS 7.54 MB / 3 线程 / 113 句柄；mic 推流+声卡激活
  RSS 10.90 MB / 6 线程 / 191 句柄；exe 0.69 MB（cpal 静态链入）。见 BENCHMARK.md。
- **诚实边界**：声卡设备已真打开、PCM 帧已真的进入输出回调，但** audible 听感未实测**
  （闸门发的是静音，避免打断用户转录）；最终听感仍需用户自用确认。
  老 APK 配对窗口、虚拟摄像头 DLL、看门狗/托盘/自启仍未做。

## r0.04 · 2026-12-14 · 配置写入 / 事件流 / 配对窗口（老 APK 可窗口内放行）
- 新增 `src/pair_auth.rs`：照搬 Python v1.61/v1.63 三件套 —— 2 分钟配对窗口、
  PC 确认（一次性批准 + 来源 IP 绑定）、同 IP 10 次失败锁 5 分钟。
  `rec.lock_until==None` 是「累计中」不能清零的老坑照样避开。
  nonce 用 OS 随机种子 + 时间 + PID + 原子计数生成，无 rand 依赖。
- 新增 `/api/pair/open` `/api/pair/close` `/api/pair/status`（本机-only）、
  `/api/pair`（局域网设备）、`POST /api/pair/confirm`（本机确认）。
  **本阶段没有系统托盘弹窗**，PC 端用本地 confirm 接口点同意，不冒充已做托盘。
- 新增 `src/config_store.rs`：POST `/api/config` 白名单写入 apps.json，
  只改 blocks/apps/folder/haptic/mic_auto/keep_screen/auto_update/diag_enabled/
  api_keys/usb_tether/diag_endpoint/lang/font_scale/theme/refresh_ms/block_sizes，
  token 原样保留；临时文件 + rename 原子落盘。
  写入测试可用 `AGENTDASH_RUST_CONFIG_PATH` 指到副本，绝不碰生产配置。
- 新增 `src/events.rs`：GET/POST `/api/events` 与 Python events.jsonl 同格式，
  服务端统一分配单调 id，按 kind 出 speak_text（TTS 表导出到 rust/assets/tts_*.json），
  绝不念原始 text。`AGENTDASH_RUST_EVENTS_PATH` 可指临时文件。
- 修 `json.rs` 的 `\uXXXX` 解码：Python `json.dumps` 默认转义中文，
  不解码会让事件流中文变成字面 `\u9700\u8981`。
- `bridge_service.rs` 的老 APK 放行改为跟随配对窗口：窗口内保留首帧继续解析，
  窗口外 fail-closed（修掉 r0.03 里 legacy 一律拒收的半成品判断）。
- `authed()` 接入失败限速，但 `?k=` 命中仍直接 return true，v1.67 教训不回退。
- 闸门：Rust 单测 **25/25**；v001 18/18、v002 21/21、v003 18/18、新 v004 **30/30** PASS。
  v004 用临时 apps.json/events.jsonl 验证配对一次性、配置 token 不丢、TTS 英文短句、
  老 APK 窗口内首帧/窗口外拒绝；Python 8865/8868/8869 全程未受影响。
- 资源复测：桥开启 RSS 5.95 MB / 3 线程 / 79 句柄 / exe 0.50 MB，见 BENCHMARK.md。
- **未做**：系统托盘弹窗确认、虚拟声卡渲染、看门狗/自启、安装器。

## r0.03 · 2026-12-14 · 桥协议基础 + 独立端口收流（不开虚拟声卡）
- 用户拍板「自己定方向，目的就是用 Rust 把这一套跑起来」；吸收 Hermes 原型后定一条线融合：
  复用其长度分包/帧上限/constant-time 比较/Sink trait/SharedFrameHeader/Stats/RISK，
  **握手按现有 APK 协议重写**（`AGENTAUTH <token>\n` + `AGENTMIC` 20 字节头）。
- 新增 `src/bridge.rs`：用 `TcpStream::peek` 对齐 v1.63 的 MSG_PEEK 修复，
  老 APK 二进制首帧一个字节都不吞；新 APK 认证通过才消费整行。
- 新增 `src/bridge_service.rs`：cam 18868 / mic 18869 独立端口收流，
  必须显式 `AGENTDASH_RUST_BRIDGE=1` 才启动；默认完全不碰 Python 8868/8869。
  - cam：4 字节大端长度 + JPEG，SOF 解析宽高，保留最新帧供 `/api/cam/frame.jpg`。
  - mic：20 字节头 + 4 字节大端长度 PCM，算 RMS 电平，保留最近 10 秒 PCM。
  - **诚实标注**：`sink=rust_capture_only`、`sink_ok=false`，虚拟声卡渲染尚未搬。
- `/api/cam/status`、`/api/mic/status`、`/api/cam/frame.jpg` 接真实桥状态；
  `/api/stats.health.cam/mic` 同步；不再回 `not_implemented`。
- 修复版本漂移：`/api/ping` 原来写死 r0.01，改为运行时读 `rust/VERSION`。
- 闸门：`cargo test` 16/16 PASS（含 4 个 APK 协议回环 + cam/mic 服务回环）；
  `tools/test_rust_v001.py` 18/18、`v002.py` 21/21、`v003.py` 18/18 PASS；
  Python 版 8865/8868/8869 全程未受影响。
- 资源复测：桥开启 RSS 5.88 MB / 3 线程 / 79 句柄 / exe 0.38 MB，见 BENCHMARK.md。
- **未做**：老 APK 配对窗口放行、虚拟声卡（WASAPI/VB-CABLE）、托盘/看门狗、写入 API。

## r0.02 · 2026-12-14 · 真实数据采集（页面有真实数字）
- 用户拍板「彻底开发完、能正常用了才切换」，SPEC 补完整移植路线图 r0.02~r0.08。
- Cargo.toml 引入 windows-sys 0.52（探测确认可联网拉取），用 Win32 API 采集。
- 新增 `src/sysinfo.rs`：CPU 使用率（GetSystemTimes 增量）、每核百分比、内存（GlobalMemoryStatusEx）。
- 新增 `src/hardware.rs`：系统信息（注册表读 CPU 型号/主板/BIOS）、进程列表
  （Toolhelp32Snapshot + GetProcessTimes + GetProcessMemoryInfo 拿 RSS，按 CPU 降序）。
- `/api/stats` 接入真实采集：cpu/mem/sys/procs/proc_top5 全是真实值；
  GPU 温度/网络流量/音频/health 仍诚实标注「待搬」，不冒充完成。
- 验收：`tools/test_rust_v002.py` 21/21 PASS；r0.01 闸门 18/18 回归通过；
  DOM dump 确认页面渲染真实数据（内存 57%、9.2/16GB、进程 pythonw 13%/35M、chrome 11%/133M）。
- 诚实标注：CPU 每核值是整体分摊的近似（Python 用 PDH 拿真实逐核），标 `src:rust` 不冒充精确；
  headless 截图黑是渲染时序问题，DOM 数据真实（已验证，不是页面 bug）。
- 状态：数据采集完成；GPU/网络流量/音频待后续阶段。

## r0.01 · 2026-12-14 · 一期骨架建立
- 建立 `rust/` 子目录与架构规格 SPEC.md，版本线独立（tag 前缀 rv0.xx），不污染 Python 版 v1.xx。
- 独立端口 18865 并行运行，Python 版 8865 不动；复用现有前端 dashboard/index.html。
- 一期范围：HTTP 服务 + 静态前端 + UDP 发现 + 只读 API + token 鉴权（?k= 优先）。
- 暂不做：托盘 / 麦克风 / 摄像头 / 看门狗 / 注册表 / 写入 API。
- 状态：规格已定，代码骨架开发中。

## r0.58 · 2026-12-25 · 修就地更新撞文件占用中断（通用）
- 根因：`install_json()` bat 只 `taskkill /IM agentdash-rust.exe`，主进程派生子进程（`platform-tools\adb.exe`、`runtime\python\python.exe` 跑 zoomcam、WebView2 等）仍占安装目录 exe/dll；ps1 `Copy-Item` 撞锁重试失败即 `throw`，`$ErrorActionPreference='Stop'` 中断并跳过重启，服务停摆、半新半旧。
- 修复 `build_install_ps1`：覆盖前按「可执行文件位于旧安装目录」用 `Get-CimInstance Win32_Process` + 路径前缀（`/`→`\` 规范化）通用清理所有子进程（最多 3 轮）；单文件覆盖失败只记 `AgentDash-Updates/install-failed.log` 不中断；末尾无论如何兜底重启；`$ProgressPreference='SilentlyContinue'`；去掉 `install_json()` 重复 `script_bat`。
- 验证：cargo test 170 passed / 1 ignored（+r0.58 脚本契约断言）；隔离模拟目录实测「安装目录内子进程锁 exe」与「外部进程锁单文件」两场景均通过（清子进程/0 失败覆盖/保留 apps.json/兜底重启）。
- 版本 r0.58 / versionCode 177；只改 updater.rs，不动 Dock/首帧/前端/i18n/托盘/手机端。

## r0.59 · 2026-12-25 · 启动页 Dock 一键开关按钮
- 前端 `dashboard/index.html`：启动页 `.ticker` 新增 `#launchDockBtn`（appOnly 仅桌面 APP），随 `CFG.dock_enabled` 切换「打开 Dock / 关闭 Dock」+ 绿色高亮，点击走 `saveCfg({dock_enabled})` 并同步设置页 `#dockEnabledGrid`。
- i18n 中英 +2 键（658→660）：`launch_dock_on` / `launch_dock_off`；parity 四项空，资产表同步。
- 无头 CDP 10/10；版本 r0.59 / versionCode 178；只改前端 + i18n，Rust 后端不动。
