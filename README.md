# AgentDash 灵枢

> **AGENTDASH: WEB CAM VIBE CODING**

把闲置的安卓手机变成电脑的**摄像头 + 麦克风**，附带一个手机端的电脑看板。

- **免费版**：完整实时看板（CPU/内存/磁盘/网络/显卡/温度）、应用启动器、多媒体控制
- **Pro（CA$4.99 买断）**：手机当麦克风、手机当摄像头、语音朗读、桌宠

---

## 当前版本：v1.00

**2026-11-19 起全项目单线**：只有本仓库 `E:/Projects/agentdash`，只有一个版本号。
老仓库 `E:/Projects/agent-dashboard`（原自用版）**冻结归档、不再改动**，仅作回退参考。

- 版本号从 v1.00 起连续递增（`v1.01`、`v1.02`…），**不再有 F 后缀**
- 日常运行 = 本仓库源码；对外发布 = `package_pc.py` 打出的干净 zip
- 发版纪律见 [`RELEASE.md`](RELEASE.md)，改动记录见 [`CHANGELOG.md`](CHANGELOG.md)

## 怎么跑起来

```bat
rem 本机日常（改代码即时生效，端口 8865）
启动托盘v2.bat

rem 等价于
runtime\python\pythonw.exe dashboard\tray_v2.py
```

启动后看板地址：`http://127.0.0.1:8865/`（托盘双击图标也能打开）。

首次启动会自动生成一枚只属于这台电脑的 token，写回 `dashboard/apps.json`；
手机端连上后走 `/api/pair` 自动配对，**不需要手动复制粘贴**。

> 接口鉴权：`/api/stats`、`/api/license/status` 这类只认请求头 `X-Token`；
> `?k=` 查询参数只给图片类接口（`/api/cam/frame.jpg`）用。
> `/api/mic/status`、`/api/cam/status` 免鉴权，方便手机侧看状态。

## 端口与单实例锁

| 用途 | 端口 | 单实例锁 |
| ---- | ---- | -------- |
| HTTP 看板 | 8865 | 39002 |
| UDP 发现 | 8866 | — |
| 摄像头 TCP | 8868 | — |
| 麦克风 TCP | 8869 | 38997 / 38998（托盘） |
| adb server | 15037 | — |
| ZoomCam | — | 38999 |

> adb 用 15037 是因为 Windows 保留端口段 4990–5089 含默认的 5037，
> 会偶发 `adb daemon` 起不来（重启也无效）。

## 目录

```
dashboard/       PC 端：服务、看板、桥接、授权、i18n、托盘
apk/             Android 端源码：MainActivity / CamService / MicService
tools/           发版(release.py)、发码(sign_license.py)、adb 端口等工具
zoomcam/         Zoom / OBS 虚拟摄像头桥接
docs/            需求与设计文档
runtime/         随包 Python 运行时（不进 git）
platform-tools/  随包 adb（不进 git）
dist/            打包产物（zip、说明书、latest.json）
package_pc.py    绿色分发包打包脚本（版本从 git tag 读）
```

## 授权模型

- **一次购买、永久离线可用**：激活只需联网一次，之后断网照常。
- **一码一机**：授权绑机器指纹（`MachineGuid + UUID + 主板 + BIOS + CPU` 的 SHA-256 前 16 字节），
  每自然月可换绑 2 次，无账号体系。
- **5 天本地试用**（v1.06 起，原为 3 天）：新机首次启动即开始，试用结束只锁 Pro 四项，免费功能永久可用。
- **APK 永久免费**：手机端没有任何购买入口和授权逻辑，判断只在电脑端。
- **没有通用码 / 测试码 / 后门**。私钥只在仓库之外，`tools/sign_license.py` 也不进分发包。

在线发码服务：`https://license.aivaultpro.com`
（`/api/license/redeem`、`/rebind`、`/by-session`、`/api/stripe/webhook`）。

## 常见问题（都是实际踩过的）

| 现象 | 原因 / 处理 |
| ---- | ----------- |
| 双击快捷方式没反应 | 本机 COM 被安全策略拦，手写的 `.lnk` 可能丢参数；改用 `启动托盘v2.bat` |
| 服务每 ~20 秒重启一次 | 同机装了第二份 AgentDash，旧版看门狗按 `server.py` 字样匹配会互杀；v0.48F 起按项目路径隔离 |
| 麦克风进程不起来，但 8869 在监听 | `mic_worker` 旧版互斥量是死名，两版抢同一把锁；v0.48F 起互斥量带端口 |
| 手机显示「待机中（电脑不在线，不录音）」 | 正常省电行为：连不上电脑就停采集、放唤醒锁，每 20 秒试连一次 |
| 看板能开但麦克风/摄像头锁着 | 试用到期或未激活，见「授权模型」 |
| 托盘图标在 Win11 看不到 | 被收进任务栏溢出区，点向上的小箭头 |

## 第三方

- **VB-Audio Virtual Cable** — 捐赠软件，来源 <https://www.vb-cable.com>。
  本项目仅**原样分发**其官方安装包，未做任何修改。欢迎支持作者。
- Python 运行时（PSF 许可证）
