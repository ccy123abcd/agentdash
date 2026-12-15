> **来源说明**（2026-12-14）：本文由 Hermes 于 2026-12-13 调研，原件在
> `agentdash-rust-hermes-20261214.zip`，长生天尊提供。原样收录不改正文，
> 作为 AgentDash Rust 移植版（本 `rust/` 主线）的技术调研参考。
> 注意：Hermes 原型用的是旧握手协议（`AUTH <token>`），与现有 APK 的
> `AGENTAUTH`+`AGENTMIC` 不兼容——可复用其分包/sink/共享帧头思路与本文调研，
> 但握手必须按现有协议重写。详见 SPEC.md 五章。

# Rust 版风险与现成方案（2026-12-13 调研）

## 结论先行
电脑端核心（网络、协议、缓冲、鉴权）Rust 毫无风险，原型已证明。
风险全在 Windows 虚拟设备本体：它本质是 COM DLL / 驱动级组件，
Rust 只是写它的语言之一，生态比 C++ 薄，且要管理员注册、签名、
兼容 Zoom/Teams/Chrome/OBS 各自的枚举方式。麦克风自研驱动是
签名内核项目，不做；沿用 VB-CABLE。

## 现成方案（能抄就抄，查过许可证）
| 方案 | 是什么 | 许可证 | 能不能用 |
|---|---|---|---|
| Plugcam | Rust+Tauri 手机当摄像头，Windows 虚拟摄像头用 Softcam fork | Apache-2.0（Softcam MIT） | ✅ 路线可借鉴/复用，闭源商用没问题 |
| Softcam | 小型 C++ DirectShow 虚拟摄像头 filter，共享内存喂帧 | MIT | ✅ 首选底座，改名/CLSID/共享内存名 |
| VirtualCam crate | Rust 跨平台虚拟摄像头 API，Win11 MF + OBS 后端 | AGPL-3.0 | ❌ 闭源产品不能抄代码，只能看思路 |
| Lenny | Rust 核心+DirectShow/MF 双摄像头 | GPL-3.0 | ❌ 同上 |
| OBS Virtual Camera | 现版路线，共享内存队列 | GPL（OBS 本体） | 现版已在用；Rust 版若继续依赖 OBS 就没甩掉大包 |
| MFCreateVirtualCamera | Win11 官方虚拟摄像头 API，Store 应用可见 | 系统 API | Win11 专用，需 COM source DLL（约 1.5-3k 行），DLL 须装 Program Files，Frame Server 以系统账户加载 |
| VB-CABLE | 现版虚拟麦克风 | 免费ware，需署名 | ✅ 继续用，Rust 只负责 WASAPI 渲染 PCM 进去 |
| cpal / wasapi crate | Rust 音频流（WASAPI） | MIT/Apache | ✅ 麦克风渲染、回环采集都成熟 |

来源：
- https://dev.to/qwinty/building-an-open-source-droidcam-alternative-with-no-phone-app-scrcpy-rust-and-a-directshow-1i4e
- https://github.com/Qwinty/plugcam/issues/35
- https://lib.rs/crates/virtualcam

## 具体风险清单
1. DirectShow 摄像头 Win10/11 通吃 Zoom/Chrome/OBS，但 Windows 自带
   相机、Teams 新版、Store 应用只认 Media Foundation 摄像头。
   全覆盖 = 两套 DLL 都维护，这是最大工作量，不是 Rust 本身。
2. 32 位应用要 x86 DLL，64 位要 x64 DLL，两份都要构建注册。
3. 注册 COM DLL 要管理员权限；未签名 DLL 进系统进程可能触发
   Defender/SmartScreen/EDR 启发式拦截。现版安装器未签名已有此问题，
   Rust 版不会自动变好，证书仍是那笔钱（OV $129/年起，用户此前定先不办）。
4. 共享内存跨账户安全：DLL 被系统服务账户加载，映射必须带 DACL，
   不能用 NULL DACL，否则同机其他账户能读画面。原型已用 token 鉴权
   堵网络面，共享内存面做 DLL 时必须同等处理。
5. H.264 解码：Rust 纯软解要引 FFmpeg（体积+许可证），走 Media
   Foundation 硬解要写 COM 调用；或改协议让手机发 JPEG（带宽换简单）。
6. 麦克风：自研虚拟声卡 = AVStream 驱动 + 微软签名，周期以月计，
   不做。VB-CABLE 路线风险低，但分发条款/署名要继续守现版做法。
7. 手机端不在 Rust 版范围：Android 采集仍原生，协议兼容现版端口即可。

## 建议顺序
现版先把 Play 搞定（AAB 上传/真机验证/演示视频/12 测试员）；
Rust 版并行做 1-2 天 Windows 真机 spike 只验虚拟摄像头 DLL 一条路，
通了再决定是否全量迁移，不通就停在原型、损失封顶。
