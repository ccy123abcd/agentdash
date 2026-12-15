# Rust 版变更记录（独立版本线 r0.xx）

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
