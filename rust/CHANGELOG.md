# Rust 版变更记录（独立版本线 r0.xx）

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
