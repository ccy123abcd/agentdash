# 版本记录

> 规则：每完成一次确认过的改动，版本号 **+0.01**；从 **v0.01** 起算。
> **v1.00（2026-11-19）起为单线正式版**，不再有 F 后缀，之后按 v1.01 / v1.02 递增。
> 原则：只做增量新增，原有内容保持不动；每次改动提交后打同名 tag，并推送到本地备份仓库。

## v0.01 · 2026-11-06

- 产品定名 **AgentDash**，中文名 **灵枢**，副标题 `AGENTDASH: WEB CAM VIBE CODING`。
- 项目目录由 `droiddeck` 改名为 `<项目根>`，同步 3 份文档中的 4 处路径引用。
- 建立本地 git 仓库与本地裸仓库备份，具备版本管理、备份与回退能力。
- 代码文件、`DD-` 激活码前缀、文档原有章节与内部版本号（v1.0 / v0.1 草案）**均未改动**。

## v0.02 · 2026-11-06

- `产品规划.md` 新增 §7.3「启动按钮：跨机器通用」：记录自用版已实测的
  「输入文件夹路径 → 浏览添加快捷方式 → 系统解析启动」链路，
  以及产品版的增量清单、候选增量与验收闸门。
- 只新增一个小节与一条版本记录；原有章节、代码、自用版一律未动。

## v0.02 → v0.46F · 2026-11-15

- **代码首次移植**：把自用版 `<旧项目根>` 的 `dashboard/`、
  `apk/` 源码、`package_pc.py`、打包与授权工具、托盘/看门狗启动脚本
  共 75 个文件**复制**（非移动）进本仓库，原仓库一字未动。
- **端口错开**：TCP 看板 8765→8865、UDP 发现 8766→8866、摄像头 8768→8868、
  麦克风 8769→8869、单实例锁 38997/38998→38995/38996；
  `segno/consts.py` 里的 `8768` 是二维码纠错码参数，不是端口，保持原样。
- **出厂身份清理**：`dashboard/apps.json` 改为干净出厂配置（token 空、
  无私人启动器），首启每机随机 token + `/api/pair` 自动配对；
  源码里两处 legacy 兜底 token 换成产品版专用值，与自用版不同；
  自用机 IP `192.168.1.x` 全部替换为通用示例 `192.168.1.1`。
- **文档**：新增 §15「自用版 v0.03→v0.46 已验证结论回填」，
  把授权、配对、分发、常亮设计、断线退避、USB 网络方案写进规划；
  README 修正端口表与目录结构、状态描述。
- **版本口径**：用户 2026-11-15 定名 **v0.46F（FORMAL）**，与自用版 v0.46
  对齐但以 F 后缀区分正式线；产品版 v0.03~v0.45 无 tag，一次跳到 v0.46F。
- **未做**：运行时（137 MB）、分发包（683 MB）、`platform-tools/`、
  VB-CABLE 驱动包、私钥一律不进仓库；产品版未做真机验收，
  静态验证（语法 / i18n parity / 敏感扫描 / APK 编译）另记。

## v0.46F → v0.47F · 2026-11-19

- **移植自用版 v0.47 ~ v0.50 全部改动**（两库同源，只搬运不反向写回），端口一律落回产品版 886x。
- fix(connect): 休眠/重启后自动重连 —— `server.py` 增加独占实例锁（`INSTANCE_LOCK_PORT=39002`，与自用版 39001 错开），杜绝 `SO_REUSEADDR` 造成的 TCP/UDP 劈裂；`watchdog.py` 能识别并清理劈裂；`adb_port.py` 自动锁定真机序列（排除模拟器），adb 端口沿用 15037。
- feat(phone): 手机开机自启 —— 新增 `BootReceiver`（只监听 `BOOT_COMPLETED`）+ `BootService`（`foregroundServiceType=dataSync` 跳板），由它拉起主界面，再由前台界面启动麦克风。Android 14 禁止后台启动的 microphone 前台服务访问麦克风，绕过这步会出现「服务在跑、电平为 0」。
- fix(phone): 常亮收敛到 APP 前台 —— `onPause` 清 `FLAG_KEEP_SCREEN_ON`，页面 `wakeLock` 在隐藏时释放；退到后台 / 锁屏恢复系统 30 秒自动变暗。
- feat(mic): 省电待机 —— 手机端只在 TCP 连上电脑时才开 `AudioRecord` 并持 `PARTIAL_WAKE_LOCK`；连不上（电脑关机/休眠/关掉看板）自动停采集、放唤醒锁，只留每 20 秒一次试连；网络变化或被电脑端 adb 唤起时秒级恢复。实测音频采集占整机耗电 97%，这是夜间掉电主因。
- feat(apk): 通知栏加「停止麦克风」按钮 + `stopWithTask=false` —— 关界面不再连带停推流。
- fix(ui): 看板区分「待机中（电脑不在线，不录音）」与「手机在推，电脑没收到」；后台标签页停掉 400ms / 350ms 高频轮询。
- docs: 分发包说明书（英文 README.txt / 中文 使用说明.txt）补「省电：电脑不在线时自动待机」一节；说明书示例地址不再写死 token。
- **验证**：Python 语法全过、i18n parity 四项全空、APK 编译通过（53,734 B，与自用版同大小只差端口常量）。
- **未做**：产品版 886x 环境真机验收待跑。

## v0.47F → v0.48F · 2026-11-19

- fix(coexist): 看门狗只认本项目 server.py，mic_worker 互斥量带端口，两版可同机并存；托盘错误日志落盘；logs/ 忽略

## v0.48F → v0.49F · 2026-11-19

- fix(package): 打包前整目录清空 logs/，v0.48F 包内混入 usage.jsonl/server.err 等运行态日志

## v0.49F → v0.52 · 2026-11-19

- feat(single-line): 自用版退役，唯一源码 agentdash；版本取消 F 后缀，release.py 支持 --version

## v0.52 → v1.00 · 2026-11-19

**v1.00 = 第一个正式版。** 自用版退役，全项目单线；此后所有维护与改动都只在 v1.x 上进行。

### 单线合并
- 唯一源码仓库 `<项目根>`；老仓库 `<旧项目根>` **冻结归档、不删**，
  仅作回退参考（旧桌面快捷方式与坏掉的 `.lnk` 备份在它的 `backup/` 里）。
- 版本线统一，**取消 F 后缀**，从 v1.00 起连续递增；`tools/release.py --version vX.YZ` 可显式指定。
- 本机自启三项（`HKCU\...\Run` 的 AgentDash / ZoomCam / AgentDashWatchdog）与桌面入口全部改指本仓库。
- 授权随机器走：设备码 `E965173FFED4C3561256F059640AEE04`，迁入本仓库后
  `state=activated / pro=true / 四项全开`，无需重新发码。

### 稳定性修复（同机双版本踩出来的）
- 看门狗 `find_server_pids()` 只认本项目 `server.py`，不再把另一份安装算成「劈裂」后互杀
  —— 这是产品版每 ~20 秒重启一轮的根因。
- `mic_worker` 互斥量改为 `Global\AgentMicWorker-<PORT>`，两份安装不再抢同一把锁
  （旧症状：8869 在监听、麦克风进程却起不来）。
- 托盘 `_spawn()` 把 server 输出落盘 `logs/server.err`；`tray_v2.py` 未捕获异常写 `logs/tray-crash.log`
  —— pythonw 会把 traceback 全吃掉，以前完全无从查起。

### 打包
- `sweep_staging()` 打包前**整目录清空** `dist/AgentDash-PC/logs/`。v0.48F 因为只按
  `.log/.pid/.tmp/.bak` 后缀扫，把 `usage.jsonl` / `usage.state.json` / `server.err` /
  `autoinstall*.json` 原样打进了交付包（含启动记录与请求路径）——该 zip 已作废，不再外发。
- `logs/` 加入 `.gitignore`。
- **同一类残留再补两处**（v1.00 打包时发现）：`mic/mic-last.wav`（麦克风录音本体）与
  `dashboard/icons/cache/*.png`（启动器图标缓存）也会被带进包。新增 `purge_runtime_dirs()`，
  对 `logs/`、`mic/`、`dashboard/icons/cache/` 三个纯运行态目录在**打包前后各清一次**
  （copy_dir 会把 icons/cache 重新带过来，所以复制后必须再清）。

### 文档
- `README.md` 按 v1.00 现状重写：单线策略、启动方式、端口与单实例锁表、授权模型、
  以及实际踩过的六个坑（快捷方式、重启循环、互斥量、待机、授权锁、Win11 托盘）。
- `RELEASE.md` 顶部加「2026-11-19 起单线」段，第一节第 2 条「两库互不覆盖」标注废止。
- 新增 `tools/mklnk.py`：不依赖 COM 生成快捷方式（本机 COM 被安全策略拦）。

### 验收（本机真机：Pixel 3 XL / 8AEY0JPP7）
- 服务：8865 / 8869 / 8868 全部监听，`/api/ping` 返回 200。
- 授权：`activated`、`pro=true`、`mic/camera/tts/spirit-pet` 全开、`bound_this_device=true`、换绑余量 2。
- 手机麦克风：`755 kbps`、`sink_ok=true`、`link=usb`、设备「手机麦克风 48000Hz/16bit」。
- 手机摄像头：`640×360`、`10.0 fps`、`181 kbps`；PC 端 `/api/cam/frame.jpg` 取帧 **17,876 B**，
  画面为真实室内场景（吊灯 / 百叶窗 / 人物），非占位图。
- 分发包：`AgentDash-PC-v1.00.zip`（47.9 MB），包内 APK 53,734 B、logs 残留 0、
  无授权态与私钥、token 为空、端口 8865、中英说明书齐全。

## v1.00 → v1.01 · 2026-11-19

补两个**转化与可用性**缺口：AI 事件面板对客户是黑盒、免费用户想付钱找不到入口。

### AI 事件接入引导
- 空状态不再只有一句「暂无 AI 事件」。现在显示三行：会记录什么、本机若装了
  HERMES / Claude Code 会自动读取、以及一条**已填好本机 token** 的 curl 模板
  （桌面端才显示，手机上跑不了 curl）。
- 说明书新增「AI 事件从哪来」一节：两个自动来源（`%LOCALAPPDATA%/hermes/state.db`、
  `%USERPROFILE%/.claude/projects/**/*.jsonl`）+ `POST /api/events` 契约 + 五种类型 +
  「只念固定短句、只在前台念、不补播历史」三条行为说明。

### 付费入口（手机端原来完全走不通）
- 新增 `POST /api/license/open-buy`：让**电脑**弹出付款页，带 `client_reference_id=设备码`。
- 手机端 Pro 未解锁时，麦克风那一栏多一个「在电脑上开通 · CA$4.99」按钮，点了由电脑浏览器
  打开付款页。**手机端仍然没有内购、没有激活码输入框、没有授权判断**——服务端对手机 UA
  继续把 `LIC_BEGIN~LIC_END` 整段摘掉，只留这个导流按钮。
- 托盘新增「开通 Pro（CA$4.99）」，一步直达付款页（以前要先开设置页再点，两步）。
- 付款链接收进 `license_core.BUY_URL` / `buy_url()`，看板、手机、托盘三处共用一份，
  改价格只改一处。

### 验收
- `POST /api/license/open-buy` → `{"ok":true,"url":"…?client_reference_id=E965173F…"}`。
- 手机 UA 取页面：`<div id="licPanel">`、`<textarea class="licCode">`、`id="licBuy"` **全部不存在**；
  `proGate` 与 upsell 文案存在 → 剥离逻辑没被破坏。
- `i18n.check_parity()` 四项全空；`node --check` 看板 JS 通过；Python 全部编译通过。

### 已知断点（不属于本版）
Stripe 付款成功页尚未上线（`/agentdash/thanks` 仍落回网站首页），所以「付完自动跳回
`127.0.0.1:8865/license/redeem` 自动激活」这一段要等 Morty 那边补上；本版只把入口打通。

## v1.01 → v1.02 · 2026-11-20

- fix(reconnect): 手机开机IP漂移自动重连+看门狗adb离线兜底

## v1.02 → v1.03 · 2026-11-21

- fix(net): USB 接入后链路误显 WiFi；摄像头随 discover 切 USB；设置页显示版本号

## v1.03 → v1.04 · 2026-11-21

- feat(update): v1.04 绿色包更新闭环：检查/下载校验/目录切换回滚/双语托盘与设置页；自动更新默认关

## v1.04 → v1.05 · 2026-11-23

- feat(power): 手机断线10分钟深度待机关相机省电 + 电脑端按昨晚意图adb唤起重连

## v1.05 → v1.06 · 2026-11-23

本版改动（一键安装器 + GD 白名单，版本号由 Morty 定死 1.06；单内交付，未打 tag、未上线）：

- feat(installer): 新增 Inno Setup 安装器 `AgentDash-Setup-v1.06.exe`，一键装到
  `%LOCALAPPDATA%\AgentDash`（避开空格/中文路径），建桌面「AgentDash」+开始菜单+
  卸载程序；快捷方式直指 `runtime\python\pythonw.exe` + `dashboard\tray_v2.py`，
  工作目录为安装目录，不经过 bat、不弹黑窗。绿色 zip 退到幕后当托盘更新包。
- fix(update): `update_check.py` 的 ALLOWED_HOSTS 加入 `drive.usercontent.google.com`，
  放行 Google Drive 更新包直链（官网 302 方案的补充）。
- build: `detect_version()` 支持 `AGENTDASH_PACKAGE_VERSION` 环境变量覆盖，
  供"单内交付、暂不打 tag"的 v1.06 打包用；正常发版仍以 git tag 为准。
- 不变：dashboard 功能代码、托盘更新逻辑、v1.05 已发的 latest.json/下载页均未动，
  试用期仍是 3 天（5 天改动独立为 v1.07，见下节）。

## v1.05 → v1.07 · 2026-11-23

本版改动（试用期 3 天 → 5 天；按用户铁律「有改动就 +0.01」独立成版。
v1.06 是 Morty 单内定号、单内交付、未打 tag 未上线，故 git 区间从 v1.05 直接到 v1.07）：

- change(license): 用户拍板试用期 3 天 → 5 天。`license_core.py` 的 `TRIAL_SECONDS`
  72h→120h，中英 `lic_gate_msg` 与包内 README/使用说明、仓库 README/docs/产品规划
  全部同步；Pro 仍是 mic/camera/tts/spirit-pet 四项、收费与到期行为不变，只放宽
  试用时长。官网 3 天文案由 Morty 上线时同步改。
- build: 安装器与更新 zip 一并升版到 v1.07（`AgentDash-Setup-v1.07.exe` /
  `AgentDash-PC-v1.07.zip`），打包/验证均以本 tag 为准，不再用环境变量覆盖。
- 不变：v1.06 的一键安装器逻辑、GD 白名单、托盘更新逻辑、v1.05 已发的
  latest.json/下载页均未动。

## v1.07 → v1.08 · 2026-11-23

本版改动（安装前 EULA 同意页 + 匿名诊断回传 opt-in + 多机型兼容反馈入口；
按用户铁律「有改动就 +0.01」独立成版）：

- feat(installer): 一键安装器新增 EULA 同意页，用户必须选「I accept」才能安装；
  `installer/EULA.txt` 中英双语，含免责声明、责任限制、授权范围、设备本地数据
  说明、匿名诊断告知；包内附一份供日后查阅。实测静默安装（/VERYSILENT）跳过
  该页属显式代接受，正常向导路径必经。
- feat(diag): 新增 `dashboard/diagnostics.py` —— 匿名诊断回传，**默认关闭（opt-in）**。
  开启后只收版本号 / 系统版本 / 错误摘要 / 链路类型 / 手机品牌型号（去序列号）；
  绝不收 token / 激活码 / 设备指纹 / IP / 画面 / 录音 / 路径。端点可配置、可留空
  （留空只写本地日志）；设置页加开关与「发送反馈」按钮，中英文案同步。
  后台守护仅在 opt-in 后从现有日志抓错误摘要，默认关零开销。
- qa: 补两处此前未覆盖的验收盲点并全部通过——① 真浏览器（无头 Edge）加载看板
  端到端确认全新试用界面显示「剩余 5 天 0 小时」；② 隔离锚点拨到 6 天前模拟到期，
  验证 Pro 四项锁定、免费功能照常（改 TRIAL_SECONDS 未破坏到期逻辑）。
- fix(lab): 查明 LABOR 附件上传失败真因是单次大小上限在 8~16MB 之间（非库满），
  v1.07 改 8MB 分卷后 exe 4 卷 + zip 6 卷全部上传并逐字节校验一致。
- 不变：v1.07 的 5 天试用、v1.06 安装器逻辑/GD 白名单、v1.05 线上 latest.json/
  下载页、托盘更新逻辑均未动；回传默认关，不开启不产生任何外发。

## v1.08 → v1.09 · 2026-11-28

- feat(voucher): 100码兑换系统 + Ed25519签名清单防伪 + 双端延迟验证同步(B方案)

## v1.09 → v1.10 · 2026-11-28

- 手机麦克风不再写死 48kHz：48k 开不了自动降到 44.1k，再不行降到 16k，并让电脑端按实际采样率握手。
- 三种麦克风音源按顺序试（语音识别 → 普通 MIC → 未处理），挑能打开且有声音的那一路；全静音时也不掉线。
- 免提通话模式设置失败时退回普通录音，推流不中断。
- 手机 App 与电脑端增加协议版本号：版本对不上时电脑直接拒绝，并显示当前 APK 版本、需要版本和更新地址。
- 手机 App 每 6 小时自动检查新 APK，下载后先校验 SHA-256，再拉起系统安装器；失败静默，不影响看板。
- 通知栏「停止麦克风」按钮随版发出并核对可用。
- server.py 与 APK 里的旧出厂 token 改成占位值，真实 token 不再进包。
- 补 v1.10 验收记录（27/27，含降级链等效条件）；采样率真机两台实测仍需设备，不冒充已测。

## v1.10 → v1.11 · 2026-11-28

- README 新增「当前进度与续开发要点」：列清 v1.09/v1.10 的交付状态、待真机验收项、续开发必读文件与 LABOR/发版踩坑。
- README 当前版本从 v1.00 更新到 v1.11；授权模型补充兑换码与手机端输码框的说明。
- docs-only：无功能改动、无授权逻辑变更；v1.09/v1.10 产物保持原样。
- 修正本机 `VERSION` 标记从 1.07 对齐到当前 v1.11 tag（只影响本机看板版本显示，不涉及功能；手机 WebView 设置页的「版本」读的是电脑端标记，不是 APK 版本）。

## v1.11 → v1.12 · 2026-11-28

- feat(usb): 设置页新增「手机网络共享」三态开关：**自动 / 总是 / 从不**，默认「自动」= 升级前的 v0.46 行为（WiFi 通就不开 RNDIS，断网才兜底）。
  - `always`：手机一连上就下发 `svc usb setFunctions rndis`，跳过 WiFi 探测。
  - `never`：**只停止自动开启，不主动关闭已建立的 RNDIS** —— USB 麦克风走 `USB_ONLY`，强关会掐断正在推的麦；要关由用户在手机设置里手动做。因此不做二次确认（不产生破坏性动作）。
- 配置写进 `apps.json` 的 `usb_tether`；`server.py` 的 `apply_config` 白名单与 GET/POST `/api/config` 回包都带该字段，坏值/缺项一律回落 `auto`，老配置零迁移。
- watchdog 是独立进程、不共享 server 内存，`ensure_usb_tether()` 改为每轮自己读盘取三态值；`package_pc.py` 出厂模板默认 `auto`。
- 设置页中文/英文案成对新增（含三种模式各自说明行），`check_parity()` 四项全空。
- fix(server): 修 v1.09 遗留的阻断 bug —— `do_GET` 里 `/api/voucher/sync` 写成 `if path ==`，被同方法内 `/api/mic/sample.wav` 分支的局部 `path = ...` 赋值遮蔽，抛 `UnboundLocalError`，导致**首页与 `/api/config` 直接断连（curl 空响应）**。改为 `u.path`。此前一直跑 11-20 的旧 server 进程才没暴露，重启后立即复现并修复。
- 验收：`tools/test_v112.py` **39/39**（mock 隔离真实 adb/RNDIS，不碰正在推的 USB 麦克风）；4 文件 py_compile 过；parity 四项空；重启后 `/`、`/api/config`、`/api/ping`、`/api/cam/status`、`/api/mic/status`、`/api/net`、`/api/stats`、`/api/voucher/status` 全 200，`/api/config` 回 `usb_tether=auto`、首页渲染 3 个选项，mic 全程 `on=true link=usb` 未断。
- ⚠️ watchdog 是常驻进程（铁律三不从对话里起），**三态逻辑要下次开机/重启看门狗才加载**；本机没有把 `never` 设为默认，也没关过现有 RNDIS。

## v1.12 → v1.13 · 2026-11-28

三块新功能，全部可在设置页单独开关；默认都不参与现有布局，老用户升级后看板长得跟以前一样。

- **AI 审批弹窗（手机端）**
  - 手机 WebView 不能直连审批 Worker（CORS 只放 `aivaultpro.com`），改走**电脑端同源代理**：新增 `dashboard/approval_core.py`（沿用 `voucher_core` 的调用风格）+ `server.py` 三条本地路由 `GET /api/approval/poll`、`POST /api/approval/decide`、`POST /api/approval/test`。
  - 手机弹窗三按钮：**允许一次 / 总是允许 / 拒绝**，对齐 `allow-once / allow-always / deny`；显示「剩余 N 秒 · 超时自动拒绝」倒计时。
  - 只接受这三种决定值，**绝不执行命令、不传代码**；过期再决 410、已决再决 409，前端静默忽略。
  - 真机实测：Pixel 3 XL（`8AEY0JPP7`）点「允许一次」，服务端 `status=decided / decision=allow-once`，截图确认标题、说明、三按钮、倒计时、agent 标识全部正常。
- **AI 额度面板（用户自填 key）**
  - 设计按用户拍板：「不同用户额度不一样，让用户自己提供 API」。新增 `dashboard/quota_core.py`（后台 5 分钟刷缓存，不阻塞主循环）+ 状态页 `quota` 2×2 卡 + 电脑端 `/keys` 账户页。
  - DeepSeek 走 `/user/balance`：显示余额（充值制没有总额上限，故**不给百分比进度条**）；OpenRouter 走 `/api/v1/auth/key`：剩余 = `limit - usage`，已用比例进度条（≥70% 黄、≥90% 红），`limit=null` 显示「不限额」。
  - 未配置 / 查询失败 / 不限额都有明确文案，**绝不编造数字**。
  - **隐私（界面明示三条）**：只用来查询余额、只存在这台电脑上、不会上传给我们。key 存在本机 `apps.json` 运行态，不写日志、不回显、不下发手机。
  - `/api/config` 只回 `api_keys_configured` 布尔值；`package_pc.py` 新增拦截：出厂 `apps.json` 若有任何 key 值**直接拒绝打包**。
  - Labor 额度那一路留 `configured=false`，等 Morty 在 Worker 加只读代理后再接（token 绝不进包）。
- **更多硬件数据**
  - 新增 `dashboard/hwdata.py`（后台 5s 采样缓存）+ 状态页 `hw` 2×2 卡：GPU 温度、CPU 频率、屏幕刷新率、分辨率、电池、到手机链路 ping。
  - 本机实测可读：GPU 温度、CPU 频率 2801MHz、刷新 100Hz、3440×1440、电池 95%、ping 1ms。
  - **读不到的如实标注**：CPU 温度与风扇转速本机 WMI 返回占位符，卡片显示 `--` 并在 `title` 写明原因；未装第三方传感器库、未改本机环境。
- fix(server): 两处路由判断改用 `u.path`，避免 `do_GET` 内局部变量 `path` 遮蔽（v1.12 已修的同类坑）。
- 验收：`tools/test_v112.py` 39/39、`tools/test_v113_hw.py` 37/37、`tools/test_v113_approval.py` 39/39、`tools/test_v113_quota.py` 38/38，合计 **153 条全过**（用随包 `runtime/python/python.exe` 跑，系统 Python 缺 `psutil`）；`check_parity()` 四项空；隔离端口 18771 端到端复验 `/keys`、`/api/quota`、`/api/approval/poll`、`/api/config`、`/api/stats` 全 200 且回包不含 key。
- 三块测试记录已交 LABOR：硬件 `f_66a1f2i174q4`、审批 `f_343n4il2g173`、额度 `f_1j221k2e2cl4`。

## v1.13 → v1.14 · 2026-11-28

只有一个修正，但性质重要：**测试脚本会把人工取证覆盖掉**。

- fix(tools): `tools/test_v113_approval.py` 每次运行都重建 `phone` 段为「待验证」，导致 v1.13 真机实测的 `manual_tap` / `tap_evidence`（Pixel 3 XL 点「允许一次」，`decided_at=1795932994`）被重跑一次就冲掉。
  - 现存记录里的取证被覆盖后，**本地文件显示"未测"，而入包交 LABOR 的却是已测版本**，两边不一致，属于会误导终验的记录污染。
  - 现在改为：脚本只改写 `rows` / `summary` 这些机器可再生的字段；`phone` 段若已有非「待…」开头的 `manual_tap`，一律原样保留，并在 `note` 里写明「本次重跑原样保留」。已实测：重跑后 `tap_evidence` / `known_limitation` 均完整。
  - 记录里补 `_do_not_overwrite` 说明，防止以后又被当成可重新生成的段落。
- fix(docs): v1.13 的自动化条数从「154 条」更正为 **153 条**（39 + 37 + 39 + 38）；原 154 是把审批记录的 40 当成通过数算错，实际 39 行 39 过。README 版本表同步。
- 附注：`tools/test_v112.py`~`test_v113_quota.py` 需用随包 `runtime/python/python.exe` 跑，系统 Python 没装 `psutil` 会直接 `ModuleNotFoundError`。

## v1.14 → v1.15 · 2026-11-28

全量验收 v1.13 时抓到两个真问题，都属于「数据/状态不一致」，不是界面小毛病。

- **fix(server)：改 API key 后额度面板要干等 5 分钟**
  - `quota_core` 有 5 分钟缓存（额度不是秒级变化，不想刷爆人家接口）。但用户在 `/keys` 填完 key，面板要等最多 5 分钟才显示余额；**清空 key 后旧余额还会继续挂 5 分钟**——既不准也难看。
  - 现在 `apply_config()` 里检测到 `api_keys` 变更就后台异步重查：`keys_changed` 标记 → `save_config()` **之后**再触发 `_refresh_quota_async()`。
  - 必须放在写盘之后：`quota_core.refresh()` 读的是磁盘文件，提前跑会读到还没写入的旧配置。
  - 异步线程跑，保存响应不被网络请求拖住；刷新失败一律吞掉，绝不影响配置保存。
  - 实测：改 key 后 `/api/quota` 的 `ts` 立即变新（1795934670 → 1795934700），不再等 5 分钟。
- **fix(tools)：额度测试会写用户真实的 `dashboard/apps.json`**
  - 这才是 v1.13 期间「假 key 删了又复活」的**真正根源**——我当时误判成"server 内存覆盖磁盘"。
  - `test_v113_quota.py` 第 4 节调 `server.apply_config()`，它内部会 `save_config()`，写的是真实配置文件。于是每次跑测试都把 `sk-SECRET-ds-123` / 200 个 `x` 这类假 key 塞进用户配置；末尾 `server.CONFIG["api_keys"] = {}` 只清内存、不写盘，磁盘上就留下来了。
  - 现在 `import server` 后立刻把 `server.CONFIG_PATH` 重定向到临时目录，测完还原。实测：跑测试前后真实 `apps.json` 的 sha256 完全一致，`api_keys` 保持 `{}`。
  - 顺带清掉了本机配置里此前残留的假 key（走 `POST /api/config` 传空串，不手改文件）。
- **fix(tools)：上传脚本每次重跑都把小件重传一遍**
  - `tools/upload_resume.py` 原来只对**分卷**做续传跳过，单件查的是一个空的 `parts` 列表，永远命中不了 → 每跑一次就把 `.iss` / `latest.json` 之类重传一次，在 LABOR 堆出一串同内容的孤儿附件，白吃 D1 空间。**库反复满，这也是推手之一。**
  - 现在单件比 `sha256` 决定是否跳过，内容变了仍会重传。实测重跑已 `SKIP` 掉两个小件。
- 新增 6 条回归测试（额度套 38 → 44）：保存 key 触发重查、清空 key 也触发、改无关配置不触发、`keys_changed` 标记存在、重查在 `save_config()` 之后。
- 验收结论：四套合计 **159 条全过**（39 + 37 + 39 + 44）；重启 8865 后七接口全 200、麦克风自动重连正常（frames 86785 → 89781 持续增长）；`quota` / `hw` 两卡开启后 DOM 字段齐全、硬件数据真实（GPU 81°C / CPU 2801MHz / 100Hz / 3440×1440 / 电池 95% / ping 2ms，CPU 温度与风扇如实为 `--`）；审批链路 `pending → allow-once → decided` 走通；`/keys` 三条隐私说明齐全。

## v1.15 → v1.16 · 2026-11-29

- **fix(apk)：手机端 `hosts` 并发崩溃 —— 「电脑重启后连不上、要手动关掉重开」的真因**
  - 真机崩溃堆栈（2026-11-29 14:07，手机时间）：
    ```
    FATAL EXCEPTION: mic-send
    Process: com.zombieold.agentdash, PID: 30764
    java.lang.ArrayIndexOutOfBoundsException: length=1; index=1
        at MicService.ensureSocket(MicService.java:876)
        at MicService$3.run(MicService.java:743)
    ```
  - 根因：`hosts` 是 `volatile String[]`，主线程 `setHosts()`（`onStartCommand` 收到电脑推来的新地址）会**整组替换**数组；后台 `mic-send` / `cam-send` 线程在 `ensureSocket()` 里先读 `hosts.length`、再读 `hosts[i]`，两次读的是**不同数组** → 越界，进程直接死，摄像头和麦克风一起没。电脑偏偏是"连不上才推地址"，所以每次唤醒几乎必然撞上。
  - 修法：`ensureSocket()` 开头先 `String[] hs = hosts;` 快照，全程只用快照；起始下标 `hostIdx` 做越界兜底；失败文案也改用快照。`MicService` / `CamService` 同一处代码同样处理。
  - 连带修：`failover` 分支的 `(hostIdx + 1) % hosts.length` 在数组被换空时会 **除零**，改成先快照再判空；`CamService` 的 `retry preferred` 与 `setHosts` 里的 `hosts[0]` 同样改局部数组；`MicService.addHost` 三处读 `hosts` 改成读局部 `cur` 并加 `synchronized`（原来 `arraycopy` 的长度可能来自另一个数组）。
  - **按用户决定，摄像头不自动开启**：不加 `cam_auto`、不做电脑端摄像头看护、不写 `cam_wanted` 意图。只修崩溃，不动自动行为。隐私边界不变。

- **feat(settings)：设置页改「分组卡片」布局，控件整体放大一档**
  - 用户反馈「内容太多挤在一起，特别设置快捷启动的设置不能太小，不好设置了」。
  - 左列三张卡：状态页模块 / 手机端 / 语言与显示；右列四张卡：启动页按钮 / 网络 / 版本与更新 / 反馈与账户。每张卡 `.setSec` 圆角 + 标题 `.setSecHd` + 小字提示，组间留白 12~14px（原 7px）。
  - 快捷启动行：图标 24 → **30px**、名称 10.5 → **12px**、行内边距 5/8 → **8/10px**、删除键命中区 **22px**；输入框 9.5 → **11.5px** 字号、按钮 10.5 → **11px**；分段开关 9.5 → **10.5px**。
  - 「选择要加进来的快捷方式」弹窗一起放大：固定 3 列改 `auto-fill minmax(158px)` 自适应，图标 20 → **28px**、文字 9.5 → **11.5px**。
  - 窄屏（`max-width:720px`，手机 WebView ≈412px）自动叠成**单列纵向滚动**，可点区域再放大一档；电脑宽屏不受影响。
  - 浅色主题同步：`.arow` 加入浅色底/边覆盖，`.setSec` 全走 `var(--card2)/var(--line)` 自动跟随。

- **APK 1.16**：`apk/AndroidManifest.xml` 版本 `110/1.10` → **`116/1.16`**，用 `apk/build.py` 重编（JDK17 + build-tools 34，签名校验通过），已 `adb install -r` 装到 Pixel 3 XL；装完手动 `am start` 拉起 `MainActivity`，`MicService` 自动恢复（frames 383 → 666 递增），摄像头保持关闭（符合"不自动开启"）。

- 验收：新增 `tools/test_v116.py` **43 条**（源码级钉住快照写法 + 设置页结构 + APK 版本 + 中英对齐）；五套合计 **202 条全过**（39 + 37 + 39 + 44 + 43）。

- **未验证（如实记录）**：崩溃修复的**真实触发场景**要等电脑下一次睡眠唤醒才会自然出现，本轮没有重启电脑、没有制造 RNDIS 换网段，所以「唤醒后自动连上」属于**修完待验**，不冒充已验。用户已同意等下次真实唤醒时验证。
## v1.16 → v1.17 · 2026-11-29

- **fix(ui)：设置页标题显示成 `set_sec_look` 这种键名（用户报「很多乱码」）**
  - 根因不是编码。页面本身是干净 UTF-8（实测 `Content-Type: text/html; charset=utf-8`、U+FFFD 计数 0）。真因是 **`dashboard/i18n.py` 改了、8865 没重启**：服务 13:05 启动，`i18n.py` 19:10 才改，Python 只在启动时 `import` 一次，运行中的进程内存里还是旧文案表；`applyI18n()` 拿不到 `set_sec_look / set_sec_net / set_sec_upd / set_sec_misc` 四个新键，就把**键名本身**写进了 `<span>`，看着就是乱码。
  - 已重启 8865（PID 29024 → 6528），四个标题恢复成「语言与显示 / 网络 / 版本与更新 / 反馈与账户」；麦克风自动重连（frames 108473 → 111466 递增）。

- **fix(ui)：前端加兜底 —— 缺键时不许把键名写进页面**
  - `T()` 拆出 `hasStr(k)`；`applyI18n()` 三个循环（`data-i18n` / `data-i18n-ph` / `data-i18n-title`）遇到缺键**直接 return，保留 HTML 里写好的中文**，不再用键名覆盖；缺键收集进 `MISSING_I18N` 并 `console.warn`，方便一眼看出是哪个键漏了。
  - `document.title` 同样只在有 `app_title` 时才替换，避免标签页变成键名。
  - 这样即使以后又忘了重启，用户看到的也是中文，而不是 `set_sec_xxx`。

- **test：新增 `tools/test_v117.py`（15 条）**
  - 静态扫 `index.html` 里所有 `data-i18n` / `data-i18n-ph` / `data-i18n-title` 键，逐个断言在 `UI_ZH` 与 `UI_EN` 都存在（不用起服务就能发现漏键）；JS 里写死的 31 个键同样核过。
  - 线上校验：抓真实首页，断言注入的 JSON 里含新键 —— **必须匹配 `"key": "` 而不是 `"key"`**，否则会被 `data-i18n="set_sec_look"` 这层标记误判成"已注入"（第一版就是这么误过的，已修）。
  - 顺带确认 TTS 侧 `speak_for()` 有 `fallback`，缺 kind 不会把键名念出来；TTS 中英键一致。

- 验收：六套合计 **217 条全过**（39 + 37 + 39 + 44 + 43 + 15）；七接口全 200；mic `on=True` 持续增长；cam 保持关闭。
- **教训记进 README**：改 `dashboard/i18n.py`（或任何服务端模块）后**必须重启 8865**，只刷页面不够 —— 前端 HTML 每次请求都读盘，但 Python 模块不会热加载。
## v1.17 → v1.18 · 2026-11-29

- **fix(i18n)：`/keys` 账户页整页只有中文，英文模式下点「Set up」跳进去是一整页中文**
  - 根因：`dashboard/keys.html` 是 v1.13 单独写的页面，40 行文案全硬编码中文，**既没有 `data-i18n`、也没有 `__I18N__` 占位符**，完全没接多语言机制。设置页「AI 额度账户 → Set up」正是跳这里。
  - 修法：整页接入和 `index.html` 同一套注入机制 —— 加 `__I18N__` / `__AGENT_THEME__` 占位符，所有文案改 `data-i18n` / `data-i18n-ph`（HTML 里保留中文兜底），`<script>` 里的状态提示、确认框、余额文案全部走 `T()`。
  - 新增 **35 个 `kp_*` 键**，中英各一份：页面标题/副标题、三条隐私说明（只查余额 / 只存本机 / 不上传，逐句翻译）、未配置/已配置、显示/隐藏、两家服务商提示、保存/清空/返回、保存中/已保存/保存失败、清空确认、余额/不限额/剩余/查询失败。
  - `kp_lang` 让页面自己把 `<html lang>` 设成当前语言，浏览器与读屏不再当成中文页。

- **验证方式（这次两种语言都真跑了）**
  - `?lang=zh` / `?lang=en` 直接对 `/keys` 生效，不用改用户配置；线上断言注入的 `kp_title` 分别是「AI 额度账户」/「AI quota account」。
  - 浏览器渲染核对：英文 `/keys` 页可见文本 **零中文**，截图确认隐私说明三句、两个输入框、按钮排版都没溢出。
  - 顺带核了主看板英文页：残留中文只剩「抖音/千问/夸克」这类 App 名、网卡名「以太网 3」、以及你自己事件流里的中文内容 —— 都是数据不是 UI 文案，属正常。
  - ⚠️ 方法学记一笔：`?lang=` 只影响**静态页面注入**，`/api/stats` 等接口仍按 `apps.json` 的 `lang` 走。要测动态数据（运行时长、电池状态）必须真切配置再切回来，否则会误判成"英文没生效"（本轮踩过一次）。

- **test：新增 `tools/test_v118.py`（18 条）**
  - 占位符存在、页面引用的 18 个键中英都在、`<script>` 里无硬编码中文（注释除外）、`kp_*` 英文不含中文、`check_parity` 四项空、线上两种 `lang` 注入值正确。

- 验收：七套合计 **235 条全过**（39 + 37 + 39 + 44 + 43 + 15 + 18）；8865 已重启加载新文案（PID 6528 → 24124）；`/keys` 中英两版渲染正常。

## v1.18 → v1.19 · 2026-11-29

- fix(package): 分发包混入 apps.json.bak-* 真实配置（token/私人目录/启动器）；staging 与成品 zip 双重拦截

## v1.19 → v1.20 · 2026-11-29

- fix(package): 清理改到 copy_dir 之后执行（v1.19 只在复制前清，源码里的备份会被复制回来）；成品 zip 隐私审计兜底

## v1.20 → v1.21 · 2026-11-29

- fix(approval): 手机端审批队列按 id 去重 + 按服务端状态剪枝（已决的会被重新弹出、队列堆重复项，点了只 409 卡死）；新增 test_v121

## v1.21 → v1.22 · 2026-11-29

- fix(release): release.py 漏写包根 VERSION，连发三版后设置页版本仍显示 1.18（desktop_page 读的就是它）

## v1.22 → v1.23 · 2026-11-30

- fix(i18n): 手机端 Pro 授权区块显示键名+中文（服务端把 lic_* 文案全过滤了）；/desktop 标题硬编码「灵枢」；lic_hint 提到手机上不存在的购买按钮

## v1.23 → v1.24 · 2026-11-30

- chore(upload): 新增 promo3/v123 上传集（语义化文件名 + 十片续传清单）；归档 v1.23 安装器 .iss

## v1.24 → v1.25 · 2026-11-30

- docs(readme): 进度表补 v1.19~v1.24；修正当前版本/安装器脚本/上传集/接口鉴权口径；记录 watchdog 延后修复

## v1.25 → v1.26 · 2026-11-30

- docs(readme): 版本号改为指向 VERSION/git tag，避免每次发版后表头滞后一版

## v1.26 → v1.27 · 2026-11-30

- fix(release): 自动同步 README 版本表（用户要求版本文档不偷懒）；补 v1.25/v1.26 行

## v1.27 → v1.28 · 2026-11-30

- docs(release): 权威发版文档去掉已废止的 F 后缀写法；写明 README 版本表与续开发注意必须同步

## v1.28 → v1.29 · 2026-11-30

- fix(phone): Chrome91 不支持 100dvh 导致页面只有内容高、底部露黑；九宫格写死两行把 9 个图标挤到裁切；窗口底色对齐看板背景；APK 1.29

### 用户报的两个现象与根因

1. **「整个 APP 没占满手机，底下还有一部分空白」**
   - 根因：`#app{height:100dvh}`。`dvh` 要 Chrome 108+，本机 ROOT 后系统 WebView 回到出厂
     **91.0.4472.114**，这条声明整条失效 → `#app` 没有高度，只按内容撑开（实测 1268px），
     窗口 1440px，底部露 **172px 纯黑**。
   - 修法：`height:100vh; height:100dvh;` 双写，老 WebView 走 vh。修后页面铺到 1403px，
     只剩约 37px 的系统手势条区域（系统绘制，非页面留白）。
2. **「快捷启动图标不完整」**
   - 根因：`.apps{grid-template-rows:1fr 1fr}` 写死两行。启动器由用户在设置页增删，现在是
     **9 个**（3 行），第三行按内容高度走 → 卡片高度不齐，矮的那行 `overflow:hidden` 把图标裁掉。
   - 修法：改 `grid-auto-rows:1fr`（行数随数量均分）；再由 JS 按 `ceil(n/3)>=3` 打
     `data-dense`，只在 3 行以上把图标收到 32px、内边距收紧 —— 6 个启动器时保持原尺寸。
3. APK：`MainActivity` 窗口底色与 WebView 底色统一成 `#060709`（原来 #0B0F14 与页面 --bg 不一致，
   加载瞬间有色差）；版本 1.16 → **1.29**（versionCode 129）。

### 验收（真机 Pixel 3 XL）

- 全新安装 APK 1.29（先 uninstall 再 install）：首启自动发现并连上电脑，看板有实时数据；
  麦克风授权后 frames 持续增长（3699 → 后续），`client=<USB 共享网段>`（USB RNDIS）。
- 启动页 9 个图标完整、三行等高、无文字截断；底部黑边从 172px 降到 37px（系统手势条）。
- PC 侧：`package_pc.py` 出 47.1 MB 干净包（隐私审计通过）；Inno Setup 编译
  `AgentDash-Setup-v1.29.exe` 32.8 MB，静默安装到临时目录 → 132.2 MB / 3110 文件、
  出厂 `apps.json` 无 token、无 license/device 档；静默卸载后目录与开始菜单项均清空。
- **手动激活码全链路实测**：移走 `license_state.json` → 状态 `expired`（试用锚点仍在，符合
  防重置设计）→ `sign_license.py --fp E965…` 签 AD3 码 → `POST /api/license/activate`
  返回 `activated` + 四项权益 → `license_core.allowed()` 四项全 True → 恢复原授权档
  （cid 658B42CA2A7C），麦克风 20 秒后自动重连。

## v1.29 → v1.30 · 2026-11-30
> ⚠️ **本小节已撤销（2026-11-30 记）**：这一版是纯文档/工具改动。按用户新定的版本政策（只有软件主体 `dashboard/` `apk/` `zoomcam/` 改动才 +0.01），v1.30 / v1.31 / v1.32 三个 tag 已删除，内容保留在提交历史里。**真正的 v1.30 见文末「Play 构建变体」那一节。**

- chore(release): 归档 v1.29 安装器 .iss；CHANGELOG 补两个手机端 bug 的根因与验收；README 记 WebView Chrome91 兼容基线

## v1.30 → v1.31 · 2026-11-30
> ⚠️ **本小节已撤销（2026-11-30 记）**：这一版是纯文档/工具改动。按用户新定的版本政策（只有软件主体 `dashboard/` `apk/` `zoomcam/` 改动才 +0.01），v1.30 / v1.31 / v1.32 三个 tag 已删除，内容保留在提交历史里。**真正的 v1.30 见文末「Play 构建变体」那一节。**

- style(changelog): 统一换行符为 CRLF（v1.29 编辑时被整篇转成 LF，产生 719 行噪音 diff）；此后 release.py 追加的也是 CRLF

## v1.31 → v1.32 · 2026-11-30
> ⚠️ **本小节已撤销（2026-11-30 记）**：这一版是纯文档/工具改动。按用户新定的版本政策（只有软件主体 `dashboard/` `apk/` `zoomcam/` 改动才 +0.01），v1.30 / v1.31 / v1.32 三个 tag 已删除，内容保留在提交历史里。**真正的 v1.30 见文末「Play 构建变体」那一节。**

- chore(upload): 新增 v129 上传集（latest/iss/apk/zip 6 片/exe 4 片，13 件已交 LABOR）

## v1.29 → v1.30 · 2026-11-30

### 手机端双版本：普通版 / Play 版（LABOR t_4e9f85fccd38）

- **新增 Play 构建变体**：`apk/build.py --play` 生成 `BuildFlags.java`（`PLAY=true`，不进仓库），
  `MainActivity` 在 UA 尾部加 ` play/1`，`server.py` 据此把 HTML 里的 `__AGENT_PLAY__` 换成 `true`，
  `index.html` 的 `PLAY` 开关摘掉 `#licBuy` / `#upsellBtn` 两个节点、`licBuy()` / `openBuyOnPc()` 直接 return、
  `renderProGate()` 只输出「去设置里输激活码 / 兑换码」。**一份源码，禁止两份代码、禁止分叉。**
- **AAB 本机自造**：本机无 Gradle，用 `aapt2 link --proto-format` 出 proto 清单 + `resources.pb`，
  手工拼 base 模块 zip，交 `bundletool build-bundle` 补 `BundleConfig.pb`，`bundletool validate` 校验，
  `jarsigner` 签名（bundletool 不负责签名）。bundletool 放 `<工具链目录>//bundletool//`，不进仓库。
- **版本号**：AAB 与普通版 APK 同为 `versionName 1.29` / `versionCode 129`（单里确认按 v1.29 做，不另立 v1.24）。
  仓库 tag 走到 v1.30 是因为源码有改动；**对外包仍是 v1.29，本次未重打包**。
- **`RELEASE.md` 新增四章「普通版 / Play 版」**：开关链路、AAB 打法与校验姿势、两版同号政策、禁止两份代码。
- **`README.md` 新增 v1.30 续开发注意**：四步开关链路、AAB 必须 jarsigner 签名、Play 版装机签名与网站 APK
  不同所以换版要重装、APK 本身不含网页所以必须配新版电脑端才生效。
- 顺手修正 README 进度表：v1.30~v1.32 三个**纯文档 tag 已撤销**（内容都在本版之前的提交里），
  合并成一行说明，不再留三个假版本号。

### 验收（实测，不是推演）

- **服务端注入**：同一条 URL 只换 UA —— 普通 UA 得 `PLAY = false`，`play/1` UA 得 `PLAY = true`。
- **DOM 差异**：无头 Edge 用两种 UA 各 dump 一次 DOM —— 普通版 `id="licBuy"` 存在 1 个，Play 版 0 个（节点被摘掉）。
- **锁定提示**：把 `renderProGate` 抽到 node 里用假 DOM 跑 —— 普通版 innerHTML 含 `<span ... id="upsellBtn">`，
  Play 版只有一行文字、没有任何按钮。
- **真机**：Play APK（56 KB）装上后读回 `versionCode=129 / versionName=1.29`；页面正常、九宫格 9 个图标完整、
  底部无黑边；测完装回普通版，麦克风 12 秒内重连（frames 递增、`sink_ok=true`）。
- **AAB**：`bundletool build-apks --mode=universal` 抽出的 APK 读回 `versionCode=129 versionName=1.29`，
  `apksigner verify` 证书与普通版 APK 同一把（debug 证书 SHA-256 `3a8b0bf5…`）。

### 回退

- 普通版 APK / zip / exe 全部留在 v1.29，不受影响；Play 版只是新增构建变体，去掉 `--play` 就是原来的构建。

## v1.30 → v1.31 · 2026-11-30

### 红线：交付件里不许有开发机的 IP / 路径（用户当场定为红线）

- **事故**：`MainActivity.java` 写死 `FALLBACK_IP = "192.168.1.x"`（本机 WLAN 地址）与
  `USB_FALLBACK = {"192.168.42.x"}`（旧 RNDIS 地址），从 v0.06 一路发到 v1.29 ——
  **每一个发出去的 APK 都带着**。dex 里的常量编译期固化，发出去收不回来，只能换版本号重发。
- **清掉**：`FALLBACK_IP` → `192.168.1.1`（通用占位，路由器网关，谁看都一样）；
  `USB_FALLBACK` → 空数组（候选地址本来就从各网卡推 `.1` / `.168` + UDP 广播，那条写死的地址早就连不上）。
- **顺手抓出第二处**：`aapt2` 会把**资源源路径**记进 `resources.pb`，用绝对路径编译就把
  `<项目根>//apk//res//...` 一起打进 AAB。改成 `cwd=apk` + 相对路径，现在记的是 `res\...`。
- **闸门**：新增 `tools/scan_private.py`，扫本机真实 IP / 真实 token / 本机绝对路径 /
  任意非白名单内网 IP / 疑似密钥；`apk/build.py` 结尾自动跑，**命中就 sys.exit 不出包**。
  `--self-test` 拿 v1.29 老包验，必须报出那两条地址（已验：命中 2 处）。
- **规范**：`RELEASE.md` 新增〇章「红线」（优先级高于本文件其它所有条款），
  写清白名单只有 4 个地址、往白名单加东西等于改红线要用户点头；README 新增 v1.31 续开发注意。

### 新装用户不需要任何地址（真机实测，不是推演）

- 卸载 → 重装 1.31 → 首启 **10 秒内自动发现电脑**并连上（内存 / CPU / GPU / 日志全在跳），
  弹麦克风授权，允许后 6 秒内推流恢复（frames 810 递增、`sink_ok=true`）。
- 结论：占位地址写什么都能用，真正起作用的是 UDP 广播 + 候选地址探测，不是那条常量。

### 产物

- `dist/AgentDash-v1.31.apk`（57,830 B，sha256 `94210420…`）、
  `dist/AgentDash-v1.31.aab`（52,476 B，sha256 `980bfdff…`），
  **同为 versionName 1.31 / versionCode 131**。
- 两个包过红线扫描零命中；AAB 用 `bundletool build-apks --mode=universal` 反解读回 131 / 1.31，
  签名与 APK 同一把 debug 证书（SHA-256 `3a8b0bf5…`）。
- zip / exe 仍是 v1.29（本次只重出手机端两件，PC 件下次打包统一到 v1.31）。

### 回退

- 手机端回退到 v1.29 会把那两条内网地址带回来，不建议；要回退就只回退功能不回退这次清理。

## v1.31 → v1.32 · 2026-11-30

- **修「APP 多了个绿色边框」**：用键盘 / 遥控器 / `adb shell input text` 操作时，WebView 会拿到
  View 级焦点，系统就在**整个 WebView 外圈**画一圈绿色焦点高亮框
  （`android:defaultFocusHighlightEnabled` 在 API 26+ 默认是开的）。
  `MainActivity` 里加 `web.setDefaultFocusHighlightEnabled(false)`（带 SDK 判断）关掉，
  页面自己的焦点样式不受影响。
- **定位过程**（记下来省下次时间）：截图逐像素比对 → 绿框 bbox 正好等于 WebView 的 bounds
  （171..2958 × 0..1432，让开摄像头挖孔和手势条，不是页面元素）→
  `dumpsys activity top` 看到 `WebView{... .F......}` 处于 focused →
  下拉通知栏让它失焦，绿框立刻消失 → 确认是**系统焦点高亮**，不是页面样式、也不是 v1.31 改出来的。
- 触屏用户本来不会遇到：本次是 WB 用 `adb input text` 输开机密码时触发的，不是产品缺陷；
  但插了蓝牙键盘就会看到，所以还是关掉。
- 产物：APK 与 Play AAB **同为 1.32 / 132**，红线扫描零命中；实测同一套键盘解锁流程下绿框不再出现。

## v1.32 → v1.33 · 2026-11-30

### 红线续：分发包里还藏着 25 处开发机信息（打 v1.32 zip 时扫出来的）

- **`dashboard/__pycache__/` 15 个 pyc**：每个都嵌着 `<项目根>//...` 和
  `用户目录`。staging 是复用目录，上一轮遗留的 pyc 没被清掉 —— `IGNORE` 只管
  「复制时别带过来」，管不了「已经在那儿的」。新增 `purge_excluded()`：复制后按
  **同一份 `IGNORE_PATTERNS`** 全量走一遍，见到就删，幂等。
  （第一版只清了 pyc，`make_readme.py` 照样躺在 staging 里被打了进去 —— 所以改成按清单全扫，
  这正是「只管复制不管残留」这个坑的第二条证据。）
- **`dashboard/extract_icons.py`**：`APPS` 里写死 `用户目录//AppData//...` 和两个 E: 盘路径。
  这个文件**不能删**（`icons_dyn` 运行时要 import 它的 `save_icon`），改成
  `%LOCALAPPDATA%` / `%APPDATA%` / `%ProgramFiles%` 展开。
- **`dashboard/make_readme.py`**：开发期文档生成器，里面有 `桌面//杂//A`、`<项目根>//agent-dash`；
  没有任何模块 import 它 → 加进 `IGNORE`，不进包。
- **注释里的开发机 RNDIS 网段**：`netinfo.py` / `server.py` 的 `10.194.163.x` → 通用示例 `192.168.42.x`
  （代码本身按网卡实时探测，不依赖这个例子）。
- **注释/文档字符串也要去敏（第二轮）**：`scan_private.py` 扫的是**字节**，注释里写一个完整地址
  同样算命中。所以 `netinfo.py` 的示例再收成 `192.168.42.x`（去掉最后一段数字）、
  `extract_icons.py` 的说明去掉用户目录字面、`server.py` 的 `is_global` 说明把那个公网 DNS
  例子改成「公共 DNS 之类」。教训：**讲红线的那段话本身也可能踩红线** —— 这份 CHANGELOG
  的第一版就因此被闸门拦下来了。
- **`tools/scan_private.py` 加目录白名单**（`runtime/python/`、`platform-tools/`、`_vendor/`）：
  这些是 Python 标准库 / 官方二进制里本来就有的示例 IP 和构建机路径，不放行会淹掉真问题。
  白名单只按目录放行，加项目自己的目录 = 改红线。
- **`apk/build.py` 不再整个清空 `apk/dist`**：原来每次编译开头都 `rmtree`，把上一版产物一起删掉
  （v1.29 的 APK 就是这样只剩 zip 里那一份，回滚差点没料）。现在只清中间目录，输出按名覆盖。

### 规范补全

- `RELEASE.md` 新增 **〇·二 行为规范**（用户 2026-11-30：「有些是原则上的，别犯错」）：
  动运行态先记后恢复（重装 APK 会丢摄像头权限）、只做增量、只复制不删除、不虚报、
  **隐私问题必须主动上报**（写清泄漏内容 / 影响版本 / 怎么清 / 闸门在哪 / 还要对方做什么）。

### 验收

- `scan_private.py` 扫 `dist/AgentDash-PC-v1.33.zip` + `installer/output/AgentDash-Setup-v1.33.exe`：**零命中**。- 包内 `VERSION` = v1.33；包内 `AgentDash.apk` 与 `dist/AgentDash-v1.33.apk` 同一份（sha256 一致）。
- 出厂 `apps.json`：`token` 空、`folder` 空、`apps` 空。
- 四个产物同号：APK / AAB / zip / exe 全部 **1.33（versionCode 133）**。

## v1.33 → v1.34 · 2026-12-02

- feat(hermes): 审批提示接进 DASH（只读通知）—— 新增 dashboard/hermes_approval_notify.py + tools/install_hermes_hook.py；HERMES 侧必须用 shell hooks（gateway hooks 不覆盖 Desktop）且非 TTY 要预写白名单；README 补 v1.34 续开发注意

### 起因（用户问「HERMES 的 AI permission 为什么没在 DASH 跳出来」）

查清了：**不是 BUG，是审批链路缺「上报方」**。DASH 的 AI 审批卡片只是
`approval_core.py` 去 Worker 拉 `/api/agentdash/approvals?since=`；仓库里**没有任何
agent 侧上报代码**，唯一能造审批的是 `/api/approval/test`（v1.13 联调测试卡）。
实测：Worker 近 2 小时 `approvals: []`；`~/.hermes/hooks/` 空目录；
`webhook_subscriptions.json` 只有 `labor`；`config.yaml` 无 agentdash 字样。
HERMES 自己的「拒绝 / 运行」是本地 TUI 阻塞提示，不外发、不落库。

### 新增

- `dashboard/hermes_approval_notify.py`：HERMES shell hook 调用的通知脚本。
  stdin 读 HERMES 的 JSON 载荷（审批字段在 `extra` 里）→ 脱敏（`sk-*` / Bearer /
  `token=` / 32 位以上 hex / 长 base64）→ `POST 127.0.0.1:8865/api/events`
  （`kind=approval`，手机 TTS 念「需要你确认」）。token 运行时从 `apps.json` 读、
  不写死；全程 `try/except`，任何失败 `exit 0`，绝不拖累 HERMES 本体。
- `tools/install_hermes_hook.py`：幂等安装/卸载器。复制脚本 → 写旁挂 json（只写看板目录）
  → `config.yaml` 追加 `hooks:` 段（带 marker，先备份，已有别人顶层 `hooks:` 就拒装）
  → 写 `shell-hooks-allowlist.json`。支持 `--status` / `--dry-run` / `--uninstall`。

### 三个坑（写进 README「v1.34 续开发注意」）

1. **HERMES 侧只能用 shell hooks**：`~/.hermes/hooks/` + `HOOK.yaml` 只给网关
   （Telegram/Discord）加载，**CLI / TUI / Desktop 一律不加载**（hooks.md:28）；
   plugin hooks 也只到 CLI + Gateway。Desktop 里生效只有 `config.yaml` 的 `hooks:` 段。
2. **非 TTY 必须预写白名单**：`(event, command)` 不在 `shell-hooks-allowlist.json` 里
   就不执行且**不报错**（`agent/shell_hooks.py:_prompt_and_record` 拿不到 TTY 直接 False）。
   安装器代写；手工装漏了就是「装了等于没装」。
3. **只读就是只读**：`pre_approval_request` 是观察钩子，返回值被忽略、不能预先回答
   （hooks.md:1542）→ 手机上点任何按钮都不会放行 HERMES。所以卡片文案写
   「请在电脑上确认」，**不给决定按钮**。真能点只有 `hermes serve` 的
   `POST /v1/runs/{id}/approval`，另做。

### 验证

- 用与 HERMES 完全相同的载荷结构（`hook_event_name` + `extra.command/description/surface`）
  实跑一次：`logs/events.jsonl` 落 `kind=approval`、`speak_text=需要你确认`；
  `GET /api/events?recent=2` 能拉到；手机前台截图确认 VIBE CODING 日志首行
  `00:12 approval HERMES · 待确认：rm -…`。
- **未验证**：HERMES 真实触发（要等下一次危险命令，且 Desktop 需开新会话才注册钩子）。
- **未做**：Worker 侧回执通道（要 Morty 定契约）；`on_human_input_request`（sudo / clarify）
  未接；日志卡片不在首屏时事件不轮询，通知不会弹（既有设计，未改）。
- 本次只动 PC 端；APK / AAB / zip / exe 未重打包，仍为 v1.33。


## v1.34 → v1.35 · 2026-12-02

- feat(hermes): 补「任务完成」通知（post_llm_call）—— L0 适配器只在会话结束时发，实测 27 个会话 ended_at 全空导致永不触发；hermes_notify.py 按 hook_event_name 分支，安装器同时注册两个事件并支持重写已有 hooks 段

### 起因（用户：「HERMES 现在做完任务会通知吗？我都没听到呀」）

v1.34 只接了**审批**通知，任务完成根本没接。原来那条路是 `dashboard/hermes_l0.py`
读 `state.db` 的 `sessions.ended_at`，**只有会话结束**（`cli_close` /
`webhook_complete` / `orphan_reap`）才发一句「已完成」。实测本机：
**27 个会话 `ended_at` 为空**，最近一条结束记录停在 **11-20** —— Desktop 聊天会话
一直挂着不结束，这条链路等于永久失效。

### 改动

- `dashboard/hermes_approval_notify.py` → **`dashboard/hermes_notify.py`**（改名，职责扩成两类事件）：
  - `pre_approval_request` → `kind=approval`，文案「待确认：…（请在电脑上确认）」
  - `post_llm_call` → `kind=done`，文案「已完成：{用户消息前 28 字}」
  - `post_llm_call` 只在**成功轮次**触发；`platform` 是 cron / subagent / batch 的跳过，
    没产出 `assistant_response` 的轮次也跳过（避免「空完成」通知）
  - 新开关 `AGENTDASH_NOTIFY_DONE=0`：只关完成通知，审批通知照发
  - 载荷里的 `conversation_history` 整段不落盘，只取 `user_message` 摘要
- `tools/install_hermes_hook.py`：注册**两个**事件（`pre_approval_request` + `post_llm_call`），
  白名单同时登记两条；已有 `hooks:` 段时**整段重写**而不是「保留」——
  v1.34 的实现只追加、不补，新事件永远进不去（这次踩到了，已修）。
  marker 检测改成按前缀 `# --- AgentDash`，兼容 v1.34 写下的旧注释。

### 验证

- 用 HERMES 同构载荷实跑 `post_llm_call`：`events.jsonl` 落 `kind=done`、
  `speak_text=任务完成了`；手机前台截图确认日志首行
  `00:33 done HERMES · 已完成：帮我看看 C…`。
- 审批链路回归：同一次安装后 `pre_approval_request` 白名单仍在，00:15 / 00:25 两条真实
  powershell 审批都正常落盘。
- **未验证**：HERMES 真实一轮对话结束时的触发（要等下一次真实回答，且 Desktop 需开新会话
  才注册新钩子）。
- 本次只动 PC 端；APK / AAB / zip / exe 未重打包，仍为 v1.33。


## v1.35 → v1.36 · 2026-12-02

- feat(hermes): 一键接入 —— 安装逻辑从 tools/ 挪进 dashboard/hermes_hook.py（tools 不进包，前两版外部用户拿不到），设置页新增「HERMES 通知」卡片（三态检测/接入/断开，写 config.yaml 前备份，没装 HERMES 整卡隐藏）

### 起因（用户：「HERMES 这个功能，如果其它用户装了，会直接可以使用么？」）

**不能。** 三个硬障碍：① 对外包还是 v1.33，连 `hermes_notify.py` 都没有；
② `package_pc.py` 只复制 `dashboard/ runtime/ platform-tools/ zoomcam/`，**`tools/` 明确不进包**，
v1.34/v1.35 的安装器外部用户根本拿不到；③ 没有任何自动检测，别人装完什么都不会发生。

### 改动

- **`dashboard/hermes_hook.py`（新增）**：安装/卸载/状态的**唯一实现**（原 `tools/install_hermes_hook.py`
  的逻辑搬过来）。为什么要搬：`dashboard/` 会跟着分发包走，`tools/` 不会。
  对外提供 `status()` / `install(dry=False)` / `uninstall()`，返回结构化结果而不是打印。
- **`tools/install_hermes_hook.py`**：缩成命令行壳（`--status / --dry-run / --uninstall`），
  给开发机和文档用，逻辑不再重复一份。
- **服务端新增三条路由**（都走 `_authed()`）：
  `GET /api/hermes/hook`（纯读三态）、`POST /api/hermes/hook/install`、
  `POST /api/hermes/hook/uninstall`。
- **设置页新增「HERMES 通知」卡片**：显示 已接入 / 未接入 / 未完成 / 未检测到 HERMES；
  按钮「接入」「断开」；**没装 HERMES 时整张卡隐藏**（不骚扰）；点接入弹确认框，
  说明会写 `config.yaml`（先备份）；成功后提示「开一个新会话后生效」。
- 中英文案 13 个键（`set_sec_hermes` / `hermes_*`），`check_parity()` 四项全空。

### 为什么不做「启动时静默自动装」

要改的是 **HERMES 自己的 `config.yaml`**，写坏了 HERMES 直接起不来。所以设计成
**用户点一下才动手 + 先备份 + 结构自检 + 失败回滚**，不做静默安装。

### 验证

- `GET /api/hermes/hook` 返回 `ready:true`、两个事件 `allowed:true`。
- 走接口做完整往返：`uninstall` → `ready:false`（hooks 段、白名单、脚本、旁挂 json 全撤）
  → `install` → `ready:true`；之后 `hermes hooks list` 仍是两项 `✓ allowed`。
- 设置页实截（1440×1060）：卡片显示「HERMES 通知 / 已接入」+ 提示语 + 「断开」按钮，
  无重叠、无溢出。
- 重启 8865 后运行态核对：麦克风仍 `on:true`（帧数继续涨），摄像头保持关闭（重启前就是关的）。
- **未验证**：没装 HERMES 的机器上卡片隐藏（本机装了 HERMES，走不到那条分支）；
  外部用户从零安装的完整体验（要等真打包）。
- 本次只动 PC 端；APK / AAB / zip / exe 未重打包，仍为 v1.33。


## v1.36 → v1.37 · 2026-12-02

- feat(tray): 托盘菜单全量走 i18n（11 项 + v2 的 15 项），语言唯一来源改为服务端 apps.json.lang，托盘内加中英切换（走 /api/config 带 X-Token），三边联动

### 起因

LABOR 单 `t_d0c4d5be9f48`（Morty 派）：托盘菜单 11 项硬编码中文，不跟语言设置走；
托盘里要加语言切换，切完托盘、手机、电脑看板三边一起变。

### 改动

- **`tray.py`（pystray 版）**：11 项菜单改 `lambda: T("desk_mN")`；新增
  `tray_locale()` / `T()` / `toggle_language()`，语言读 `apps.json.lang`，
  切换走 `POST /api/config`（带 `X-Token`，**不直接改文件**——正在跑的服务看不到），
  切完 `icon.update_menu()`。
- **`tray_v2.py`（实际在跑的 Win32 版）**：`_tray_ui()` 不再按 Windows 显示语言猜，
  改为复用 `legacy.tray_locale()`；15 项菜单全部走 `_T()`；新增「语言」项。
  `_post_update()` 增加可选 body，语言切换与更新检查共用一条带鉴权的通道。
- `i18n.py` 新增 6 个键（`tray_home` / `tray_shortcut` / `tray_zoom_on` /
  `tray_zoom_off` / `tray_lang_zh` / `tray_lang_en`），`check_parity()` 四项全空。
  其余 12 项复用已有的 `desk_m1~m12` 和 `lic_buy`。

### 坑（已写 README 续开发注意）

1. **有两个托盘**：`tray.py` 和 `tray_v2.py`，本机自启跑的是 **v2**；
   任务单里只写了 `tray.py:591-607`，只改那份等于白改。两个都要动。
2. **老 v2 的语言来源是 Windows 显示语言**（`GetUserDefaultUILanguage`），
   跟 `apps.json.lang` 无关；这正是「看板切英文、托盘还是中文」的根因。
3. **「英文零中文」要注意语言项自己**：`tray_lang_zh` 这条键在英文表里也有中文，
   但英文模式下代码只用 `tray_lang_en`，所以实际渲染零中文（实测扫描确认）。

### 验证

- 语法编译通过；`check_parity()` 四项全空。
- 英文模式下 19 个菜单键扫描：只有永远不会在英文模式下渲染的 `tray_lang_zh` 含中文，
  实际菜单项零中文；patch `tray_locale()` 后 `tray_v2._T()` 立即跟着变，联动成立。
- 实测 `POST /api/config {"lang":"en"}` → 新进程读到 `en`；再切回 `zh` → 读到 `zh`，
  已恢复用户原来的语言。
- **未验证**：真机托盘右键菜单截图（当前托盘进程还是旧代码，需用户重启托盘才生效）；
  打包后的红线扫描（等最终打包统一做）。
- 本次只动 PC 端；APK / AAB / zip / exe 未重打包，仍为 v1.33。


## v1.37 → v1.38 · 2026-12-02

- feat(phone-font): 字号三档（小/默认/大，写 apps.json），窄屏下限从 0.78 抬到 0.92/1.00，按视口宽度+screen 短边判设备；顺手修 #status 直开时 CFG TDZ 打断整段脚本的 bug

### 起因

LABOR 单 `t_c9447ddbb4b4`（Xctbl55 折叠屏外屏字太小）：老口径
`k = clamp(w/700, 0.78, 1.15)` 只看板宽，窄屏压到 0.78 → 正文 `9.5*0.78 ≈ 7.4px`，看不清。

### 改动

- `index.html` 的 `applyBoard()`：`--k` 下限改为 0.92（普通屏）/ 1.00（窄设备），
  窄设备按 **视口宽度 `matchMedia('(max-width:430px)')` + `screen` 短边** 判，不再只看板宽；
  乘三档系数 `small=0.94 / normal=1 / large=1.20`，上限 1.35。
  默认档只抬下限，不强推用户改字号。
- 设置页「语言与显示」加字号分段控件，点完 `saveCfg()` 写 `apps.json` +
  `applyBoard()` 立即生效，重启后仍在。
- `server.py`：`GET /api/config` 返回 `font_scale`；`POST /api/config` 只收三档，
  其它值回落 `normal`。
- `i18n.py` 新增 5 键（`set_font` / `font_small|normal|large` / `font_hint`），
  `check_parity()` 四项全空。

### 顺手修掉的 bug（重要）

直接以 `/#status` 打开页面时，脚本第 1335 行 `showPage('status')` 会调 `applyBoard()`
读 `CFG`，而 `let CFG` 在后面才声明（TDZ）→ `ReferenceError` 打断**后面整段脚本**，
动态数据、字号缩放全都不跑。`#p-status` 静态就带 `.on`，这一调用本来就是多余的；
改成只对非首屏页调用，配置回来后 `applyBlocks()` 正常补算。

### 验证（CDP 模拟 390×844 窄屏，非推测）

| 档位 | `--k` | 卡片正文 |
|---|---|---|
| 默认 | 1.000 | 9.5px |
| 大 | 1.200 | 11.4px |
| 小 | 0.940 | 8.93px |

`narrow=1` 判定生效；英文设置页实截确认「Font size / Small / Default / Large」与提示语全英文，
无横向溢出；激活入口边界 `#licPanel` x=66..378、`#licCode` x=75..369（视口 390），
**未被挤出可视区**。测试后已把 `font_scale` 恢复 `normal`。

### 未验证

- 折叠屏外屏 / 内屏 / 普通手机三档真机截图（本机只有 Pixel 3 XL，无折叠屏）——
  这是单子的验收项，需 Morty 或用户补真机证据。
- 系统字号设置跟随未接（用的是视口宽度 + screen 短边这条设备信号，满足「至少认一条」）。
- 打包后的红线扫描（等最终打包统一做）。
- 本次只动 PC 端 HTML + i18n；APK / AAB / zip / exe 未重打包，仍为 v1.33。


## v1.38 → v1.39 · 2026-12-02

把 Android 应用包名从 `com.zombieold.agentdash` 改成 `com.agentdash.app`（用户在 Play Console
看到旧包名后要求改），两版 APK/AAB 都按新包名重打，PC 端组件名同步跟上。

### 改动

- `apk/AndroidManifest.xml`：package 与 fileprovider authority 都改新包名；版本号随本版升到
  `versionCode=139 / versionName=1.39`。
- `apk/src/com/zombieold/agentdash/` → `apk/src/com/agentdash/app/`：7 个 Java 文件的
  `package` 声明同步改；`AgentFileProvider`/`Updater` 走 `getPackageName()`，自动跟随新 authority。
- `apk/build.py`：`PKG` 改新包名；工具链根目录加环境变量覆盖 `AGENTDASH_TOOLCHAIN_DIR`，
  仓库里仍只留 `<工具链目录>` 占位，**不把开发机绝对路径写回脚本**。
- `dashboard/autoinstall.py` 的 `PKG`、`dashboard/mic_bridge.py` / `wake.py` 的组件名改新包名；
  `tools/test_v110.py` / `test_v113_approval.py` / `test_v113_hw.py` / `test_v116.py` 的源码路径同步。
- 🚨 `tools/test_v113_hw.py`：重跑时把手机私网地址写进了 `v113-hw-test-record.json`，
  命中隐私红线。已恢复测试记录并给 `ping_host` 加脱敏，再跑扫描零命中。
- `tools/release.py`：`dirty_files()` 现在把 `git status --porcelain` 的 `旧路径 -> 新路径`
  拆成右侧真实路径再 stage —— 本次改名时 `git add` 曾把整串当文件名直接失败。
- `README.md` / `RELEASE.md`：补包名纪律、工具链环境变量、测试记录脱敏和新版续开发注意。

### 验证（命令回读，非凭印象）

- `git grep`：`com.zombieold` / `zombieold` 在**已跟踪源码与配置中零命中**；
  唯一残留是 `CHANGELOG.md` 里历史堆栈记录，按「不改历史」原则保留。
- 普通版 `aapt2 dump badging apk/dist/agent-dash.apk`：
  `package: name='com.agentdash.app' versionCode='139' versionName='1.39'`。
- Play 版 APK 同样 `com.agentdash.app / 139 / 1.39`；AAB 用
  `bundletool dump manifest --xpath=/manifest/@package` 读出 `com.agentdash.app`；
  `bundletool build-apks --mode=universal` 抽出的 universal.apk 再用 aapt2 读回
  `com.agentdash.app / 139 / 1.39`。
- Play dex 串扫描：`stripe` / `checkout` / `payment` / `buy` 全部零命中；
  三个产物 dex 里旧包名零命中，新包名（dex 的 `com/agentdash/app` 形式）各 53 处。
- `tools/scan_private.py` 对普通 APK、Play APK、Play AAB 三项均零命中。
- 真机（Pixel 3 XL，adb 15037）：自动安装已把 1.39/139 装成新包；`am start -n
  com.agentdash.app/.MainActivity` 后前台记录是该 Activity，截图确认 WebView 看板已加载，
  弹的是录音授权（按 Back 取消，未代用户授权）。随后已把旧包 `com.zombieold.agentdash`
  切回前台，麦克风 `on=true` 且 frames 持续增长、摄像头仍 `off`，运行态已恢复。
- `tools/test_v113_hw.py` 37/0（脱敏后重跑）；`test_v110.py` / `test_v116.py` 仍报
  APK 版本断言 FAIL —— 这两份脚本钉死 v1.10 / v1.16，旧断言不是本次改名回归，不当门控。

### 未验证 / 边界

- 旧包**没有被卸载**：手机现在两个应用并存、两个图标；当前麦克风仍由旧包供流。
  是否卸载旧包由用户决定，不代删。
- 新包运行时权限未授予，因此**没有**用新包做过麦克风/摄像头推流实测；
  新包只验到「安装 + 启动 + 页面加载 + 授权弹窗」。
- PC 分发包（zip/exe）按用户要求仍不重打，对外包仍停在 v1.33；最终打包时须从 v1.39 tag 出包。
- 最终打包后的全量红线扫描要等打包时统一做（本次 APK/AAB 三项已单独过闸门）。

## v1.39 → v1.40 · 2026-12-02

用户补充「三个融合成一个安装器，用户一次装好，不要多个软件跳出来」。本版把 OBS 虚拟摄像头
静默融合进 AgentDash 安装器；VB-CABLE 因官方许可冲突，按用户最终决定改为自装指引。

### 改动

- 新增 `installer/AgentDash-Setup-v1.40.iss`：构建时把固定版本 OBS Studio 官方 Windows
  安装包解到 `{tmp}`，安装阶段用 NSIS `/S` 静默装；`IsOBSInstalled()` 检测已装 OBS 就跳过。
  `PrivilegesRequired=admin` 只保留一次 UAC，子安装器继承 elevated token，不再弹 OBS 窗口。
- 新增 `installer/fetch_deps.py`：从官方 CDN 下载 OBS Studio 33.0.3 Windows x64 安装包
  （193,809,816 字节），按官方 GitHub release 的 SHA-256
  `700be33c01468c2a1e43820bbcc49ba914f570f0f82250022bb680fba43b2a67` 校验；
  大二进制放 `installer/deps/` 并 gitignore，不进仓库。
- VB-CABLE **不嵌入、不拆包、不改官方包**。官网 licensing 页面允许嵌入静默安装，但官方原包
  `readme.txt` 写「未获作者同意不得集成进另一个安装流程」；用户明确改为自行安装。
  `dashboard/mic_bridge.py` 的错误提示改为给出官方来源并提示装完重启；
  设置页「手机端」卡片新增双语 `vbc_hint` 与 `www.vb-cable.com` 链接。
- `installer/EULA.txt` 末尾追加双语「第三方组件说明」：OBS Studio GPLv2 + 源码地址，
  VB-CABLE donationware 且未随包分发；前面原有中英条款块未重排。
- 新增 `tools/test_v140_installer.py` 静态闸门；`RELEASE.md` 四章补第三方依赖纪律与规范变更记录。

### 验证

- `ISCC.exe AgentDash-Setup-v1.40.iss` 编译成功（`Verification successful`），
  生成的 `installer/output/AgentDash-Setup-v1.40.exe` 是**用临时占位 staged 做的语法编译产物**，
  不是最终交付包。第一次编译时 `hidewait` flag 不被本机 Inno 6 支持，已去掉。
- `tools/test_v140_installer.py`：16 passed / 0 failed，覆盖 .iss 静默开关、OBS 已装跳过、
  VB-CABLE 未嵌入、官方 SHA-256 固定、`.gitignore`、i18n parity、EULA 双语署名。
- 下载到本地的 OBS 安装包 sha256 与官方 release digest 一致；大小 193,809,816 字节。
- `i18n.check_parity()` 四项全空；重启 8865 后 `?lang=en` 注入的 `STR.vbc_hint` 是
  `Install the official VB-CABLE yourself, then restart your PC:`；中文页有链接。
- 重启服务期间按规矩盯了运行态：麦克风 `on=true`、frames 持续增长；摄像头仍 `off`。
  第一次 kill 没成功，服务没换进程、英文键没生效；改用强制结束后 watchdog 拉起新进程才生效。

### 未验证 / 边界

- **没有真实全新 Windows 静默安装实测**：本机已装 OBS 33.0.2，`.iss` 会走「跳过 OBS」分支；
  NSIS `/S` 是官方安装包支持的开关，且官方论坛确认 x64 可用，但本版不能声称已端到端验收。
- UAC 权限路径、安装到 `%LOCALAPPDATA%` 是否落在正确用户、OBS 虚拟摄像头装完是否可用，
  都要在干净 VM 或用户电脑上验。
- VB-CABLE 由用户自行安装；装完仍需重启电脑，AgentDash 才会识别到虚拟声卡。
- PC zip / 最终 Setup 包按用户要求仍不重打；当前对外包仍 v1.33。最终打包要从 v1.40 tag 出包，
  并重新跑全量红线扫描。

## v1.40 → v1.41 · 2026-12-02

用户 02:02 改口：「先不管了，直接静默安装把，VB-CABLE，等作者找过来再说了」。本版覆盖
v1.40 的「VB-CABLE 自装」决定，把官方原版驱动包也静默融合进 AgentDash 安装器。

### 改动

- `installer/fetch_deps.py` 增加 VB-CABLE 官方 `VBCABLE_Driver_Pack46.zip`
  （1,324,680 字节，SHA-256 `bc44e8974191a5a2427d6c979e2dab08dbb09925f3f435dfa2f0ba3e45b6eb90`），
  仍只在构建时下载，二进制不进 git。包内 `VBCABLE_Setup_x64.exe` 是没有公开静默开关的
  自绘 Win32 对话框程序，所以新增 `dashboard/install_vbcable.py`：解压到临时目录
  （**不改、不拆、不重打包**），隐藏 Setup 窗口，用 Win32 `BM_CLICK` 点 Install Driver，
  已检测到虚拟声卡则跳过。
- 新增 `installer/AgentDash-Setup-v1.41.iss`：OBS 与 VB-CABLE 两个官方包都只解到 `{tmp}`
  并 `deleteafterinstall`；`[Run]` 依次静默装 OBS、运行 VB-CABLE helper。
  `PrivilegesRequired=admin` 仍只保留一次 UAC。
- `dashboard/i18n.py` 的 `vbc_hint` 改为「已随安装器静默安装；未识别请重启/重装官方原版」，
  `dashboard/mic_bridge.py` 报错同步改；EULA 版本戳改 v1.41，第三方说明改为
  VB-CABLE 已原样捆绑，并保留 donationware、来源和 licensing 链接。
- `RELEASE.md` 四章把 v1.40 的「VB-CABLE 不捆绑」改成 v1.41 的风险接受记录；
  `README.md` 新增 v1.41 续开发注意，明确 `test_v140_installer.py` 已是历史门控。
- 新增 `tools/test_v141_installer.py`（19 项静态闸门）。

### 验证

- `installer/fetch_deps.py` 实跑：OBS 复用已校验文件，VB-CABLE 从官方 CDN 下载并校验通过；
  两个依赖都存在 `installer/deps/`。
- `ISCC.exe AgentDash-Setup-v1.41.iss` 编译成功（`Verification successful`），
  产物是用临时占位 staged 做的语法编译，不是最终交付包。
- `tools/test_v141_installer.py`：19 passed / 0 failed，覆盖两个官方 SHA、官方下载域名、
  `.iss` 静默开关、helper 的 `BM_CLICK`、EULA 双语署名、i18n parity。
- `install_vbcable.py` 在本机实跑返回 0，日志为 `skip: VB-CABLE already present`，
  确认已装环境不会重复安装。
- 本机已装 OBS 33.0.2，安装器会走「跳过 OBS」分支，未验证 OBS `/S` 真安装路径。

### 风险 / 未验证 / 边界

- 🚨 **授权风险由用户明确接受**：官网 licensing 页面允许 VB-CABLE AS IS 嵌入 + 静默安装
  并署名，但官方包内 `readme.txt` 写「未获作者同意不得集成进另一个安装流程」。
  已在 `RELEASE.md` 四章和本 changelog 留痕；作者找来时按记录处理，不改包、不换虚拟声卡。
- **没有干净 Windows VM 实测**：VB-CABLE helper 的隐藏窗口 + `BM_CLICK` 路径、
  OBS `/S` 真安装、UAC 后 `%LOCALAPPDATA%` 落点、重启后虚拟设备识别，都不能声称已验收。
- 重启 8865 后 watchdog 已拉起新服务进程；HTTP 文案复验被安全策略拦截，未冒充已复核；
  改用 adb 确认手机侧 `MicService` 仍在、`CamService` 未起，运行态未被本次改动打断。
- PC zip / 最终 Setup 包按用户要求仍不重打；对外包仍 v1.33。最终打包要从 v1.41 tag 出包，
  并重新跑全量红线扫描。

## v1.41 → v1.42 · 2026-12-02

用户指出合规边界：VB-CABLE 可以静默装子窗口，但**不能静默到不提来源和 donationware**，
否则就落入「未授权再分发/捆绑」地带。官网规则允许的路线是「嵌入产品 + 明示来源 + 可捐助」。

### 改动

- `RELEASE.md` 四章新增「合规底线」：静默只用于隐藏 VB-CABLE/OBS 子安装窗口；
  EULA 和设置页提示必须同时写明来源 `www.vb-cable.com`、donationware、
  “all participations are welcome / 欢迎捐助”；对外普通安装必须看到 EULA 页，
  `/VERYSILENT` 只用于内部测试，不作为对外安装方式。规范变更记录追加一行。
- `dashboard/i18n.py` 的 `vbc_hint` 中英双语补上来源、donationware、捐助说明；
  设置页现在直接是合规披露的一部分，不再只靠 EULA。
- `installer/EULA.txt` 版本戳与第三方说明标题改 v1.42，保留英文优先 + 中文对照的条款块顺序。
- 新增 `tools/test_v142_attribution.py`：10 项署名闸门。

### 验证

- `tools/test_v142_attribution.py`：10 passed / 0 failed，覆盖 EULA 标题、来源、
  donationware、捐助邀请（中英）、i18n parity、应用内提示双语完整、规范记录。
- 重启 8865 后 watchdog 拉起新服务；adb 确认手机 `MicService` 仍在、`CamService` 未起。

### 未验证 / 边界

- 对外安装时 EULA 页是否如预期显示，仍要在最终 Setup 真机安装时确认；
  内部 `/VERYSILENT` 测试不能替代这条。
- 授权风险本身不因本版消失：官网页面允许署名嵌入，官方包内 readme 更严；
  用户已接受，记录保留在 `RELEASE.md` 四章与 v1.41 changelog。
- PC zip / 最终 Setup 仍未重打；最终打包从 v1.42 tag 出包并跑全量红线扫描。

## v1.42 → v1.43 · 2026-12-02

LABOR 五单合一发版：托盘语言、字体自适应、包名更新、安装器 EULA、依赖融合与署名合规
全部合进同一版。用户明确「改动就加 0.01，别问」，所以本次为版本对齐和交付再升一版。

### 改动

- `apk/AndroidManifest.xml` 的 `versionCode`/`versionName` 从 139/1.39 对齐到 143/1.43。
- 新增 `installer/AgentDash-Setup-v1.43.iss`：沿用 v1.42 的一次 UAC、OBS `/S`、
  VB-CABLE 官方原包 helper 与署名路线，staging / 输出名 / 应用版本全部改 1.43。
- `installer/EULA.txt` 版本戳与第三方说明标题改 v1.43；英文优先、中文在后不变。
- `tools/test_v142_attribution.py` 从 v1.43 起跟随 `VERSION`，保持署名闸门有效。
- 新增 `tools/test_v143_release.py`：检查 VERSION / tag / Manifest / EULA / `.iss`
  同号；加 `--artifacts` 后检查四件产物文件名存在。
- `RELEASE.md` 三章补「v1.43 起四件同号」；README 补 v1.43 续开发注意。

### 验证

- i18n `check_parity()` 四项全空；v1.41 安装器静态闸门 19/19；
  v1.42 署名闸门在版本标记调整前为 12/12，调整后随 VERSION 继续检查。
- `scan_private.py --self-test` 命中 v1.29 老包两处内网 IP，确认红线闸门有效。
- 用户 2026-12-02 02:58 先要求 Play APK 与正常 APK 两份都在，03:01 又明确正式交付
  只要普通 APK + Play 上架 AAB；`dist/AgentDash-Play-v1.43.apk` 仅作内部开关测试件，
  不复制桌面、不进 LABOR 交付清单。正式四件与内部 Play APK 同为
  `com.agentdash.app / 143 / 1.43`。
- Play 变体 dex 扫描：`stripe` / `checkout` / `payment` / `buy` 三项产物均零命中；
  三个 dex 的新包名引用各 53 处。
- `tools/test_v143_release.py --artifacts`：16/16，确认四件正式产物存在且 VERSION / tag /
  Manifest / EULA / `.iss` 全部为 1.43；`test_v141_installer.py` 19/19；
  `test_v142_attribution.py` 12/12。
- `aapt2 dump badging` 读普通 APK： `com.agentdash.app / 143 / 1.43`；Play APK 同值；
  `bundletool dump manifest` 读 AAB 的 package / versionName / versionCode 同值。
- ISCC 6.7.4 最终编译成功（`Successful compile`），源文件来自
  `installer/staged-v143/AgentDash-v1.43/`，`dashboard/` 与 `runtime/` 未多嵌一层。
- `scan_private.py` 四件成品全部零命中；自测用 v1.29 老包能抓到两处内网 IP，
  证明闸门有效。exe 是压缩包，扫描器提示内部字符串扫不到；同一版 PC ZIP 已单独扫描。
- SHA-256：APK `71a7170e85a68f94b5af1370543e7873fdf50318fa9d0b7efb554b6990abc95f`；
  AAB `d63ee87359989b02b1f7baec47833b2a4d9120589701daabf21da9b9abbcdf4b`；
  PC ZIP `ad7ae33a30e24fe36dcd861f86687dfd41b5050e2bdd5fbb712cc7523f730cfc`；
  Setup `0206a70dd6cea40035a1c81755aa6b63c368273e57c42dd05d4a53bc09f688c2`。

### 未验证 / 边界

- 干净 Windows VM 内 EULA 页、OBS `/S`、VB-CABLE helper 窗口消息、UAC 和重启后
  虚拟设备识别仍未验证，静态闸门不能替代真机安装。
- 线上 `latest.json` 仍由 Morty 维护；本站内更新端到端测试受当前 manifest 版本限制。

## v1.43 → v1.44 · 2026-12-02

LABOR `t_5b06f34b00e8`：Play Console 以目标 API 34 为由拦截 v1.43 发布，
按 Morty 要求只升 targetSdk 与版本号，其他功能/UI/包名/付费入口一字不动。

### 改动

- `apk/AndroidManifest.xml`：`targetSdkVersion` 34 → 36，`minSdkVersion` 保持 24；
  `versionCode` 143 → 144，`versionName` 1.43 → 1.44，包名 `com.agentdash.app` 不变。
- `apk/build.py`：两处 `aapt2 link --target-sdk-version` 由 34 → 36。
  **只改 Manifest 不够**——aapt2 link 的参数会覆盖清单值，必须同步改这两处。
- 新增 `tools/test_v144_aab.py`：检查 VERSION/tag/Manifest/build.py 同号与 targetSdk 36，
  并从成品 AAB 回读包名、版本、targetSdk，扫 dex 付费串。

### 验证

- `tools/test_v144_aab.py --aab`：20/20。成品 AAB 用 bundletool 回读为
  `com.agentdash.app / versionCode 144 / versionName 1.44 / targetSdkVersion 36 /
  minSdkVersion 24`；dex 内 `stripe/checkout/payment/buy` 全零命中。
- `scan_private.py` 对 `dist/AgentDash-v1.44.aab` 零命中；构建脚本内的红线闸门也零命中。
- `bundletool validate` 与 `jarsigner` 签名均通过（debug 证书，Morty 需用官方上传密钥重签）。
- SHA-256：`f9a5cf74dee6aec55d735a0f33aa988a558540a9321f379c468c962cfec417e2`。

### v1.44 补打普通版 APK（用户 18:00 定「每版 APK + Play 成对」）

- 用户明确：以后每次更新普通版 APK 和 Play AAB 两个版本都要有、同号、缺一不可。
  v1.44 初版只交了 AAB，本轮补齐 `dist/AgentDash-v1.44.apk`。
- 从 v1.44 tag 的同一套代码构建（`apk/build.py`，`BuildFlags.PLAY=false`），
  回读 `com.agentdash.app / 144 / 1.44 / targetSdk 36 / minSdk 24`；`apksigner verify` 通过。
- 签名证书 SHA-256 `3a8b0bf5...c34aa6` 与 v1.43 **完全一致**（同一把 debug keystore），
  手机可直接覆盖安装，无需卸载。
- 红线扫描零命中；SHA-256 `00438458bc61b90213364e81f22a0e141602ed4fd320f3d808f6e6815146715a`。
- `RELEASE.md` 三章加「每版 APK + AAB 成对」规矩 + 规范变更记录一行。

### 未验证 / 边界

- 不动普通版 APK / PC ZIP / Setup EXE；本版只交付 Play AAB。
- Play Console 上传与发布由 Morty 用官方上传密钥重签后完成，本机不冒充已验证。

## v1.44 → v1.45 · 2026-12-02

修复双 APK 并存导致的双路推流：换包名后旧包没卸时，两个 App 各推一路到 8869，
码率翻倍（1505 vs 755 kbps）、丢帧一半、语音识别变差。

### 改动

- `dashboard/mic_bridge.py`：新增 `_CUR_SOCK` 记录当前活跃连接；新连接握手成功后
  **主动 shutdown + close 上一条连接**，保证 VB-CABLE 永远只有一个音频源。
  被顶替的旧连接退出时不再无条件 `_close_sink()`（只在 `mine` 即自己仍是当前连接时才关），
  避免把新连接正在用的虚拟声卡流关掉。
- 新增 `tools/test_v145_single_conn.py`：mock 两条连接验证顶替逻辑，不碰真实 8869 端口和声卡。

### 验证

- `test_v145_single_conn.py` **8/8**（发版后复验）；`py_compile` 过；i18n parity 四项全空。
- 两版产物：`AgentDash-v1.45.apk` / `AgentDash-v1.45.aab` 均回读
  `com.agentdash.app / 145 / 1.45 / targetSdk 36 / minSdk 24`；
  签名 SHA-256 `3a8b0bf5...c34aa6` 与 v1.44 一致；dex 四个付费串零命中；
  构建内闸门与独立 `scan_private.py` 均零命中。
- SHA-256：APK `f89b9e5d...b9ab42f5`，AAB `2987f0f4...a14761cf`；
  桌面 `D:/Desktop/AgentDash-v1.45-交付/` 副本哈希与仓库一致，复制后复扫零命中。
- 补记：`release.py` 只写 `VERSION`、不改 `apk/AndroidManifest.xml`，首轮构建回读仍是
  144/1.44；已单独提交 `01bcf5e` 把 Manifest 同步到 145/1.45 并把 tag 重指到该提交。

### 未验证 / 边界

- 双路现场已在上版通过卸载旧包消除，本版防护用 mock 验证，未在真机上重造双 App 并存场景。
- 防护只作用于电脑端桥接，手机旧包不卸仍会连上来，但会被新连接立刻顶替、不再双路写声卡。

## v1.45 → v1.46 · 2026-12-02

用户反馈「App 要能常亮，现在过一段时间屏幕就暗」，要求做成设置项。

### 改动

- 设置页「手机端」新增 **屏幕常亮** 开关（默认开，不动老用户原行为）。
  - `apk/src/.../MainActivity.java`：新增偏好键 `keep_screen_on` + Bridge 方法
    `setKeepScreenOn(boolean)`；`onCreate` / `onResume` 改为按偏好调
    `applyKeepScreenFlag()`（开=加 `FLAG_KEEP_SCREEN_ON`，关=清掉跟随系统熄屏）。
  - `dashboard/index.html`：`#prefGrid` 加开关、`applyKeepScreen()` / `setKeepScreen()`；
    前端 `wakeLock` 也遵守该开关（关掉后页面可见时不再无条件重新锁屏）。
  - `dashboard/server.py`：`/api/config` 读写 `keep_screen`（默认 true），换手机/重装仍保留。
  - `dashboard/i18n.py`：中英 `keep_screen_label`。
- 新增 `tools/test_v146_keep_screen.py`：三端（Java / Web / Server）接线一致性 + i18n parity。

### 验证

- `test_v146_keep_screen.py` **17/17**；i18n parity 四项全空；`py_compile` 过。
- 实测本机手机（v1.45）：App 真正在前台 35 秒（> 系统 30 秒超时）后仍 `Awake`、
  窗口 `fl=KEEP_SCREEN_ON`，说明前台常亮本来有效；会暗的是退到后台/切走（v0.47 设计）。
  本版把这件事交给用户自己选。

### 产物与装机验证（构建后回填）

- **产物身份**（回读 `aapt2 dump badging`）：`com.agentdash.app`，`versionCode=146`、
  `versionName=1.46`、`minSdk=24`、`targetSdk=36`、`compileSdk=34`（本机 SDK 只有 34）。
  APK 57830 B / SHA-256 `c304f230…116e6`；AAB 52745 B / SHA-256 `011bde9f…efe48`。
- **签名**：APK `apksigner verify` 过，证书 SHA-256 `3a8b0bf5…34aa6`；
  AAB 用 `jarsigner -verify` 过（AAB 是 zip 结构、manifest 在 `base/manifest/`，
  `apksigner` 不适用，会报 `Missing AndroidManifest.xml`）。
- **红线闸门**：APK / Play APK / AAB 三件 `scan_private.py` 零命中；交付到
  `D:/Desktop/AgentDash-v1.46-交付/` 后对副本复扫仍零命中；dex 内
  `stripe/checkout/payment/purchase/buy/upsell` 关键词全 0。
- **装机**：手机（Pixel 3 XL / `8AEY0JPP7`）上 `base.apk` 的 md5 `7613e850…4f0f1`
  与 `dist/AgentDash-v1.46.apk` 完全一致，确认跑的就是本次构建的包。
- **常亮真机**：App 窗口 `mAttrs` 带 `fl=KEEP_SCREEN_ON`（默认开生效）；
  dex 内 `setKeepScreenOn` / `keep_screen_on` / `applyKeepScreenFlag` 各 1 处。
  注意 `FLAG_KEEP_SCREEN_ON` 是编译期内联常量（0x80），dex 里查不到属正常。
- 装机后麦克风运行态恢复确认：`kbps 755`（单路正常值，双路会是 1505）、
  8869 上 1 条 ESTABLISHED、`drop 0`、`under 0`、`sink_ok true`。

### 未验证 / 边界

- **关闭路径未做真机切换**：本想 `POST /api/config {"keep_screen":false}` 后重启 App
  验证 flag 被清，该写入被本机安全策略拦下，按规矩不换等价命令重试。
  关闭路径目前只有 `test_v146_keep_screen.py` 的接线校验（17/17），**未真机验收**。
- 关闭开关后的「跟随系统熄屏」依赖系统 `screen_off_timeout`（本机 30 秒），不同 ROM 可能不同。

### 打包补记：PC 四件补齐到 v1.46

v1.44~v1.46 三次只出了手机端两件，PC 侧（Setup exe / PC zip）停在 v1.43，
导致四件不同号。用户 2026-12-02 定：「PC 也改版本就好了，没变化就直接加版本号，
保持一致即可」。所以按 **不改运行代码、只跟随版本号** 重出 PC 两件：

- `installer/AgentDash-Setup-v1.46.iss`：照 v1.43 复制，只改 `MyAppVersion`、
  `OutputBaseFilename`、`MyExeName`、`SourceDir`（`staged-v143` → `staged-v146`）
  与文件源路径；OBS / VB-CABLE 融合逻辑一行未动。
- `installer/EULA.txt`：三处版本戳 v1.43 → v1.46（标题、英文第三方组件标题、
  中文第三方组件标题），正文条款一字未改。
- `dist/AgentDash-PC-v1.46.zip` 46799974 B / SHA-256 `4b211f56…dea53`；
  `dist/AgentDash-Setup-v1.46.exe` 226228914 B / SHA-256 `adfc5050…99290`
  （第二次编译，第一次漏改 EULA 已废弃重编）。exe `ProductVersion=1.46`。
- ZIP 内 `AgentDash-v1.46/`：`VERSION` = v1.46、内嵌 `AgentDash.apk` 与
  `dist/AgentDash-v1.46.apk` **SHA-256 完全一致**、`dashboard/` 含 v1.45 的
  `_CUR_SOCK` 与 v1.46 的 `keep_screen`（12/7/2 处），确认不是旧快照。
- 新增 `tools/test_four_artifacts.py`：把 v1.43 那份写死版本的闸门改成**跟 `VERSION` 推导**，
  一版到底不用再新建测试文件。查 tag / Manifest / EULA / iss / i18n parity，
  加 `--artifacts` 再查四件存在性、ZIP 顶层目录、包内 VERSION、包内 APK 哈希、
  exe 的 `ProductVersion`（用 ctypes 调 `version.dll`，按 `VarFileInfo\Translation`
  枚举语言块，不写死语言 ID）。本次 **21/21**。
  `tools/test_v143_release.py` 保留不动，作 v1.43 历史闸门。
- 红线：四件（含桌面副本）`scan_private.py` 零命中；exe 只报一处
  `1.0.0.0`（Inno 版本资源里的占位 IP，非本机地址）。
- **未做**：Setup exe 未在本机跑一遍安装（本机已装 OBS/VB-CABLE，装一遍会动运行态）；
  干净环境安装验证按用户决定留到次日。exe 的安装行为相对 v1.43 无任何脚本改动，
  只是版本号变了。

## v1.46 → v1.47 · 2026-12-02

用户报「常亮又又又灭了，说明刚才没解决」。复测后确认机制本身有效，但**清标志的时机**
留了空档，本版把空档堵掉，并加上可观测日志。

### 诊断结论（先说事实）

- 19:29~19:41 手机**解锁**、App 在前台不动，`mScreenState` 连续 12 分钟 `ON`
  （系统超时只有 30 秒），`mWakeLockSummary=0x23` 含 `STAY_AWAKE` —— 前台常亮是好的。
- 19:41 手机进入锁屏（`dumpsys trust` 里 `deviceLocked=1`、`mDreamingLockscreen=true`），
  Activity 被系统 stop，`fl=KEEP_SCREEN_ON` 随之失效，屏幕正常熄灭。
  **锁屏状态下任何 App 都保不住屏幕**，这不是本 App 能改的。
- 熄屏记录里 `mLastSleepReason=timeout`，但有一次只过了 10 秒（超时设置是 30 秒），
  说明当时窗口已不在「可见持屏窗口」里。

### 改动

- **不再在 `onStop` 里清 `FLAG_KEEP_SCREEN_ON`**。停掉的窗口本来就不在可见窗口列表，
  WindowManager 不会把它算成持屏窗口，留着标志对省电零影响；而清掉会在
  「已 resume、标志还没加上」的瞬间留空档。现在只在用户关开关时才清。
- `onPause` 里也不再清（v0.47 的老写法），改为 `onStart` 补标志。
- 新增 View 级 `web.setKeepScreenOn(...)`，作为窗口 flag 之外的第二道保险。
- 新增日志 `AgentDashKeep`：每次加/清都带 reason（`onCreate` / `onStart` / `onResume` /
  `settings=` / `onStop`），下次再灭可以直接 `adb logcat -s AgentDashKeep` 查出是谁清的。
- 新增 `tools/test_v147_keep_screen.py`（18 项）；`tools/test_v146_keep_screen.py` 的
  调用计数断言跟着改成数带 reason 的调用。

### 验证

- `test_v147_keep_screen.py` **18/18**；`test_v146_keep_screen.py` **17/17**。
- 装机（Pixel 3 XL）后日志实测：`keepScreen=true reason=onCreate` → `onStart` → `onResume`
  → `onStop flag-kept on=true`（**确认不再清**）→ 页面回调 `settings=true`。
- 窗口 `fl=KEEP_SCREEN_ON` 已加；`mWakefulness=Awake`。

### 未验证 / 边界

- **锁屏状态下的常亮无法实现**：手机锁屏后 Activity 必被系统 stop，
  系统不会让后台 App 持屏。若在锁屏状态下期待常亮，属系统限制，本 App 改不了。
- 解锁 + 前台长时间回归**已补做**（2026-12-02 19:52~19:58，v1.47 装机后）：
  解锁后启动 App，`mResumedActivity` 一直是 MainActivity，连续 **5 分 8 秒**
  （20 次采样 × 15 秒）`mWakefulness=Awake`、`mScreenState=ON`，系统超时只有 30 秒，
  **一次没掉**；`AgentDashKeep` 日志里只有 `onResume` 与 `settings=true`，
  没有 `onStop` 抖动。
- 采样期间每 15 秒连打三次 `dumpsys`，把手机压出 `under 428` / `drop 10`；
  停手后两者不再增长，帧率 51.7 fps、`kbps 755`、`sink_ok true`，属压测副作用不是回归。

## v1.47 → v1.48 · 2026-12-03

两件（LABOR 单 `t_cc77ae2801dc` Play 版拆分 / `t_e3004049f59c` 安装器自动停旧版）。

### Play 版（AAB）与网站 APK 正式分开

- **清单按变体生成**：`AndroidManifest.xml` 用成对标记
  `<!-- AGENTDASH:PLAY_STRIP_BEGIN -->` / `PLAY_STRIP_END` 圈出「只有网站 APK 才要」的声明；
  `apk/build.py --play` 编译时把标记内整段删掉，另存 `build/manifest-play.xml` 再交 aapt2
  （**只一份源码**，不搞两份清单；产物写 `build/` 且用相对路径，避免 v1.31 那条
  「aapt2 把绝对路径记进资源表」的红线）。
- Play 版剔除：`REQUEST_INSTALL_PACKAGES` 权限 + `AgentFileProvider`（只为装更新包存在）。
- `Updater.check()` 开头加 `if (BuildFlags.PLAY) return;` —— Play 版连
  `/api/apk/latest` 都不问，更新完全交给 Google Play；网站 APK 行为不变。
- 两件同版本号：`versionCode 148` / `versionName 1.48`，包名仍 `com.agentdash.app`。

### 安装器升级不再弹「关闭应用程序」

- 新增 `PrepareToInstall` → `StopOldAgentDash()`：写一个临时 `.ps1`，
  用 CIM 按**可执行文件路径**过滤（必须以 `{app}\` 开头）停进程，**先停看门狗**
  （否则它会把托盘重新拉起来、文件又锁上），再停其余，最后轮询确认清空。
  判据是路径不是进程名：用户机器上别的 `pythonw.exe`、别的 `adb.exe`（调其它设备）一个不碰。
- `[Setup]` 加 `CloseApplications=no` / `RestartApplications=no`：
  Inno 的 Restart Manager 提示从配置上就出不来，不是「尽量不弹」。
- `[Run]` 装完直接拉起新版托盘，`runasoriginaluser`（不能继承管理员令牌）；
  旧行为「装完不启动」作废。
- 停不下来时给一句人话提示（退出托盘再继续），不硬装。

### 验证

- 两版清单核对：网站 APK 有 `REQUEST_INSTALL_PACKAGES` + fileprovider；
  Play APK/AAB 两者都没有；`bundletool dump manifest` 复核 AAB 一致。
- Play AAB 的 `dex/classes.dex` 搜 `stripe/buy/checkout/payment` **零命中**。
- 两包 `scan_private.py` 零命中。
- 安装器两场景实测（旧版在跑 / 旧版没跑）见 LABOR 单 handoff。

### 边界

- 只动「应用内更新 + 权限」和「安装器进程处理」；不动功能、不动 UI、不改包名、不动电脑端主程序。
- 卸载器仍是 Inno 默认行为（卸载时若托盘在跑仍会提示关程序），本版不在范围内。

## v1.48 → v1.49 · 2026-12-03

看门狗补上托盘监护 —— 用户 2026-12-03 报「托盘不见了」，根因是看门狗只管
server / mic / zoomcam，**托盘是唯一没人盯的进程**（HKCU Run 只在登录时生效）。

- `dashboard/watchdog.py` 新增 `find_tray_pids()` + `ensure_tray()`：
  - 判据是**命令行含 `tray_v2.py` 且路径在本项目目录下**，不误伤用户别的 pythonw；
  - 每轮巡检（15s）检查托盘，没了就拉起；30s cooldown 防失败时狂拉；
  - 拉起复用 `launch_server()` 的 BREAKAWAY 三档降级（0x1000208 → 0x208 → 0），
    **脱离父作业对象**——否则从 WorkBuddy 对话起的看门狗拉出的托盘会被一起回收（实测踩过）；
  - 升级暂停标记（`.agentdash-updating`）之后才检查托盘，不干扰安装器切目录。
- `tools/test_v149_tray_watchdog.py` 静态闸门 21/21（含判据/flags/顺序/原逻辑保留）。
- 实测：杀掉托盘 → 独立看门狗 8 秒内拉回（PID 3416），BREAKAWAY flags=0x1000208 生效。
- 边界：用户点托盘菜单「退出」会连带停服务，看门狗按既有逻辑重启服务时也会一起把托盘拉回——
  这是「托盘=常驻」的设计，不是 bug。

## v1.49 → v1.50 · 2026-12-08

- fix(watchdog): 识别端口被系统保留(WinError 10013)时退避避免空转刷屏；新增管理员修复脚本+规范回写

## v1.50 → v1.51 · 2026-12-08

- fix(tools): 端口修复脚本改双击自动提权 + 重启 winnat 免重启电脑；修正文档中重启才生效的错误表述

## v1.51 → v1.52 · 2026-12-08

- feat(port): 8865 被系统保留段独占时自动让位，手机靠发现协议跟随（v1.52）

**问题**：系统重启后 Hyper-V/WSL 从被压小的动态端口段（`MaxUserPort=15000` →
`1024-15000`）里划走保留段 `8806-9405`，把 8865/8866/8868/8869 全吞了。
`bind` 报 `WinError 10013`，看板起不来、手机一直停在「正在寻找电脑」。
v1.50 只做到「识别 + 别空转」，**没有出路**——用户仍然连不上。

- **新增 `dashboard/portcfg.py`（唯一端口来源）**：8865 能绑就用 8865；绑不上按
  `(18865, 28865, 38865, 15001, 25001)` 找下一个能绑的，结果写 `dashboard/.port`。
  候选全部落在 `15001-49151`——这段在任何 `MaxUserPort` 配置下都不是动态端口段，
  也就不会被划进保留段。
- **手机端零改动**：UDP 发现协议本来就是 `AGENTDASH!<ip>:<端口>`，服务端回实绑端口，
  手机 `base = "http://" + addr` 自动跟随。**存量 APK 不用重装**。
- **五个进程认同一个端口**：`server.py`（resolve + 绑成功后 save）、`watchdog.py`
  （健康检查 / 清占坑端口每轮现读）、`tray.py` 与 `tray_v2.py`（探活、开网页、杀端口现读）、
  `setup_page.py`（APK 下载链接改用实参端口，原来写死 8865 会下不了包）、
  `hermes_notify.py`（从看板目录的 `.port` 读，否则通知静默发到空端口）。
- **`watchdog.py` 的退避条件升级**：原来「8865 是 10013 就跳过重启」，现在只有
  **所有候选端口都不可用**才退避——单是 8865 被占不再算死局，服务会自己换端口。
- **托盘新增「修复端口被系统占用」**（`desk_m13`，中英双语）：只在 8865 真被保留段独占时
  出现。点了走 `ShellExecuteW(runas)` 起 `tools/fix_port_reserve.bat`，后台线程盯着 8865
  一旦能绑就自动重启服务回默认端口。**提权只能从托盘发起**——Agent 进程不在交互会话，
  `runas` 会被系统直接拒（返回 5）。
- **`tools/fix_port_reserve.bat` 转 CRLF**：原来存成 LF，cmd 解析括号块会错，双击没反应。
- **本机实测**：服务在 18865 起来，`/api/ping` 回 200，`dashboard/.port` = 18865，
  手机 `/proc/net/tcp` 里可见 `10.103.49.231 → 10.103.49.52:0x49B1`（=18865）的活跃连接，
  手机屏幕实时刷新。**摄像头/麦克风仍不可用**（8868/8869 编进 APK，HTTP 让位救不了），
  要彻底解决得改发现协议 + 出新 APK，本版没做。

## v1.52 → v1.53 · 2026-12-08

- chore(pkg): 剔掉误装进随包 runtime 的 opencv，包体 91MB→45MB；打包加开发依赖硬闸门

**问题**：打出来的 v1.52 包 **91MB**，而 v1.49 只有 45MB。查下来随包 `runtime/python/Lib/
site-packages` 从 65MB 涨到 192MB，涨的 126MB 全是 **opencv（cv2）**——2026-12-05 处理图片时
装进项目 runtime 的，`dashboard/` `zoomcam/` `tools/` 里**没有一行** import 它。

- 把 `cv2` 与 `opencv_python-5.1.0.95.dist-info` 移出随包 runtime（存到项目外的
  `E:/Projects/_unused_runtime/`，没删，要恢复直接移回）。
- **`package_pc.py` 新增硬闸门 `DEV_ONLY`**：成品 zip 的 `site-packages` 里出现
  cv2 / opencv / matplotlib / torch / scipy / pandas / jupyter / notebook / ipython
  任一即 `SystemExit` 拒绝交付。要么移走，要么显式改名单（改名单 = 承认它确实要随包发）。
  这类东西混进来只会让用户白下几十 MB，而且不报错、没人会注意。
- 包体回到 **45.0 MB**，`numpy` / `PIL` 保留（`mic_bridge` 与 `zoomcam` 真的在用）。

## v1.53 → v1.54 · 2026-12-08

- fix(pkg): 分发包补 tools/audio_route.py 与 fix_port_reserve.bat（这两个功能一直静默失效）；.port 不再进包

**问题（查 v1.53 包内容时顺带发现的两个老坑）**：
1. `tools/` **从来不在** `package_pc.py` 的 `copy_dir` 清单里，但运行时代码有三个地方要用：
   `tray.py` 的「重设麦克风默认设备」（`tools/audio_route.py`）、`mic_bridge.py` 的
   VB-Cable 抢默认播放设备保护（同上）、`tray_v2.py` 的「修复端口被系统占用」
   （`tools/fix_port_reserve.bat`）。三处都是 `try/except` 兜着 —— **不报错，只是点了没反应**，
   所以从 v1.00 起分发包里这几个功能一直是失效的，没人发现。
2. `dashboard/.port`（v1.52 新增的实际端口记录）被 `copy_dir` 一起带进了包，
   等于把开发机的端口状态发给新用户。

- `package_pc.py` 按**白名单**只复制 `tools/audio_route.py` 与 `tools/fix_port_reserve.bat`，
  **绝不整目录复制**——`tools/` 里还有 `sign_license.py`（私钥签发工具），一个字节都不能发。
  缺文件直接 `SystemExit`，不再静默漏。
- `.port` 加进 `IGNORE_PATTERNS`（复制与清理共用同一份清单，两处同时生效）。
- 包体仍 45.0 MB，包内 `VERSION` = v1.54；已核验包内**有**两个 tools 文件、
  **没有** `.port` / `sign_license.py` / `cv2`。

## v1.54 → v1.55 · 2026-12-08

- fix(apk): 13+ 启用推流前申请通知权限；开机通知渠道 MIN→LOW（v1.55）

**LABOR `t_c1147cd711c6`**。背景：App 声明了 `POST_NOTIFICATIONS` 却从未在运行时申请。
Android 13+ 新装默认通知全关，权限没给时前台服务通知**不进通知栏、只在任务管理器可见**；
审核员多为 13+，看到的就是「后台静默采集」。天尊的 Pixel 3 XL 是 Android 12（SDK 31），
没有这个权限、通知默认通，**所以在他机上永远复现不出来**。

- **MainActivity**：新增 `REQ_NOTIFICATION=4713` 与 `withNotificationPermission(Runnable)`。
  SDK≥33 且未授予时先申请、回调里再起服务；SDK<33 直接执行，**12 及以下行为零变化**。
  门槛放在 `startCamService()` / `startMicService()` **内部**，覆盖按钮、`autoStartMic`、
  `REQ_CAMERA`/`REQ_MIC` 回调、后台自动拉起所有入口，不用逐个改调用点。
  队列 `pendingAfterNotification`（ArrayList）防「同时点 cam + mic」互相覆盖。
  **用户拒绝通知也照常起服务**——通知只是提示，不是采集权限，拒了就把推流废掉是功能倒退。
- **BootService**：渠道 `agentdash_boot` → **`agentdash_boot2`**（必须换 id：Android 对已存在
  渠道忽略 importance 修改，只改代码不生效），`IMPORTANCE_MIN` → `IMPORTANCE_LOW`。
  摄像头 / 麦克风渠道本来就是 LOW，未动。
- **版本**：versionCode/versionName **155 / 1.55**，仓库 VERSION 同步 v1.55。
- **静态闸门** `tools/test_v155_notification.py`：13/13 通过（声明 / 版本 / 申请 / 门槛位置 /
  回调恢复 / boot 渠道 id+等级 / cam+mic 不低于 LOW）。
- **真机（Pixel 3 XL / Android 12）**：装 v1.55 → 重启 → 日志确认
  `boot received` + `boot -> MainActivity launched`；`agentdash_boot2` importance=2；
  锁屏通知栏可见「手机麦克风正在推给电脑 / 锁屏/退桌面不影响 · 点「停止」才关」；
  **没有多弹权限框**；摄像头按隐私约定未由程序自动开启，未验证其通知。
- **Android 13+ 无真机可验**，抽屉行为由系统保证（权限允许即显示），已在 handoff 注明未实测。

## v1.55 → v1.56 · 2026-12-08

- fix(apk): 电脑离线自动放弃屏幕常亮，重连后恢复（v1.56）

**问题**：用户反馈「电脑关了，第二天手机没电；手动关机就有电」。实测复现：
手机连着电、App 在前台、屏超时设 30 秒，临时断网 36 秒后屏幕**仍然 ON**，
窗口标志 `fl=KEEP_SCREEN_ON`。根因是 v1.46 加的「屏幕常亮」开关默认开，
`applyKeepScreenFlag()` 在 onCreate/onStart/onResume 无条件加标志，
`showOffline()` 只切提示页、**从不撤标志**——电脑关机不等于屏幕可以熄。
MicService 的待机放锁（v0.49）和 CamService 的深度待机（v1.05）一直正常，
所以耗电大头是**屏幕本身**，不是采集。

- **只改 `MainActivity` 的三处**：新增 `pcOffline` 状态；`applyKeepScreenFlag()`
  改为 `keepScreenOnEnabled() && !pcOffline`；`showOffline()` 在 `offlineShown`
  早退**之前**置位并清标志（顺手 `evaluateJavascript(releaseAwake)` 兜底放页面
  wakeLock）；`onPageFinished()` 只在 `url.startsWith("http")` 真加载成功时清回
  并恢复。**没碰** MicService 的 `PARTIAL_WAKE_LOCK`、CamService 的深度待机、
  前台服务、`START_STICKY`、`mic_auto`、系统屏幕设置。
- **不引入新文案**：离线页中英并列原文未动，只改行为，不触发 i18n 双语同步。
- `tools/test_v156_standby.py` 静态闸门 12/12（含「清标志必须在早退之前」、
  「addFlags 全项目只有一处」、「WakeLock 与深度待机未被误删」）。
- **真机证据待编译装机后补**（Pixel 3 XL / Android 12）：在线 `pc-online` +
  `KEEP_SCREEN_ON`；断网 36 秒 `pc-offline` + 标志消失 + `mScreenState=OFF`；
  恢复网络后 `pc-online` + 标志回来。未验前不写「已验收」。

## v1.56 → v1.57 · 2026-12-08

- fix(apk): 改用原生 TCP 探活决定屏幕常亮，修掉 v1.56 缓存页不触发离线的问题（v1.57）

**v1.56 为什么没生效（如实记录）**：v1.56 把「恢复常亮」挂在 `onPageFinished()`、
「撤常亮」挂在 `showOffline()`。真机验证发现：**WebView 一直显示缓存的看板页时，
轮询失败只触发 JS 的 `AgentDash.offline()` 重连，既不重载页面也不走 `showOffline()`**；
连续断网 65 秒，`KEEP_SCREEN_ON` 仍在、屏幕仍 ON。另外 v1.56 记录里那次「断网 36 秒
复现」不成立 —— `ip link set rndis0 down` 需要 root，实际没生效，USB 共享一直通着，
屏幕常亮是**正确**的。两条都在这里更正，不改 v1.56 的历史节。

- **v1.57 改为原生探活单独决定**：`pcProbeTick` 每 5 秒在子线程 TCP connect
  `baseHost():basePort()`（350ms 超时），连续 3 次失败（15 秒）才置 `pcOffline=true`
  并撤常亮；一次成功就清零并恢复。**不再看 WebView 回调**，缓存页不会再骗过状态机。
- **`basePort()` 必读**：UDP 发现可能回 18865 等备选端口，探活若写死 8865 会
  永远判离线。端口从当前 `base` 现读，读不到才回落常量。
- `showOffline()` 仍保留快速撤常亮（首次真进离线页时），但**恢复只由探活负责**。
- 静态闸门 `tools/test_v157_standby.py` 17/17；v1.56 的闸门脚本由本版替换。
- **真机证据待装机后补**：在线 `pc-probe-online` + `KEEP_SCREEN_ON`；断两条网络
  15 秒后 `pc-probe-offline` + 标志消失 + 30 秒后 `mScreenState=OFF`；恢复网络
  5 秒内 `pc-probe-online` + 标志回来。未验前不写「已验收」。

## v1.57 → v1.58 · 2026-12-08

- fix(apk): showOffline 不再抢常亮状态，探活唯一决定（v1.58）

**v1.57 真机验证结果（这次是真证据）**：停掉电脑端服务（含托盘/看门狗）后，
5 秒内窗口 `KEEP_SCREEN_ON` 消失、`pc-probe-offline` 落日志；30 秒时
`mScreenState=OFF`，50 秒仍 OFF。按项目规定的 BREAKAWAY 方式恢复服务后，
`pc-probe-online` 回来、常亮恢复、`/api/ping` 200。

**但发现重连抖动**：恢复期间 `showOffline()`（v1.56 留下的辅助触发）和探活
互抢状态，日志出现 `pc-offline → pc-probe-online → pc-offline → pc-probe-online`
来回翻，屏幕会跟着闪。

- **v1.58 只删不改**：`showOffline()` 不再碰 `pcOffline` / 常亮标志，
  屏幕常亮**只由 `pcProbeTick` 一个地方决定**。离线页照常显示，不再参与状态机。
- 静态闸门 `tools/test_v158_standby.py` 16/16（新增「showOffline 不再改常亮」）。
- 端口跟随、5s×3 次探活、30 秒熄屏等行为与 v1.57 一致。

## v1.58 → v1.59 · 2026-12-08

- perf(phone): 屏幕常亮改事件驱动，去掉 5 秒常驻轮询，熄屏后零新增开销（v1.59）

**用户诉求**：「既要省电又要体验好，不能一直查」。v1.57/58 的 `pcProbeTick`
是 5 秒一次、自我调度的**无限循环**——从 App 启动一直跑到进程死，哪怕屏幕灭了、
电脑关了一整夜。用户一针见血：「一直 5 秒查绝对不行」。

- **删掉常驻轮询**：`PC_PROBE_MS` / `pcProbeTick` / `pcProbing` / `pcFails` /
  `postDelayed(this, ...)` 全部移除，静态闸门逐项确认无残留。
- **改由两个事件驱动**：
  ① **页面现有 3 秒 tick** 的 `setOnline()` 结果通过新增 `AgentDash.pcState(bool)`
  桥接告诉原生——连续 2 次失败才报离线（迟滞留在页面侧，沿用 v0.26 逻辑）。
  **零新增网络请求**，页面本来就在查 `/api/stats`。
  ② **用户点亮手机** `onResume` 时 `probeOnce()` 做**一次性** TCP connect
  （几毫秒），不再自我调度。熄屏后手机端零新增开销。
- **写入口收敛**：`applyPcOnline(ok, reason)` 是唯一改 `pcOffline` 的地方，幂等
  （状态没变不碰屏幕标志），避免 v1.57 那种 showOffline 与探活互抢的抖动。
- **403 不算离线**：授权锁定说明电脑在线，只是没权限，`setOnline(false, ..., false)`
  不撤常亮；此前会把「锁着」误判成「电脑关了」。
- **静态闸门** `tools/test_v159_standby.py` 24/24（含 6 项「轮询确已删除」检查）。
- **待用户两天实测**：亮屏时电脑关机能否撤常亮并 30 秒熄屏、解锁后能否秒级
  恢复常亮、熄屏后是否真的零开销。**未实测前不写「已验收」**。

## v1.59 → v1.60 · 2026-12-09

- fix(pc): 休眠恢复后 UDP 发现按请求来源链路回地址，修掉"必须手动点 Windows USB 弹窗才能连上"（v1.60）

**用户反馈**：电脑休眠恢复后手机没自己连上；Windows 弹出"USB 网络连接"确认框，点掉后立刻连上。

**根因（两条独立证据坐实，不是 v1.59 省电代码的锅）**：
- 点确认前手机只有 WiFi、**没有 rndis0**；点完才拿到 RNDIS 地址，PC 的 Remote NDIS 网卡（以太网 3）同时拿到同网段地址。（具体内网地址已脱敏，不写进交付物）
- `server.py` 的 `discover_loop()` 旧逻辑 `ip = netinfo.info()["usb"] or local_ip_for(...)` **无条件 USB 优先**：休眠恢复后 Windows 把 USB 网络共享当新网络弹确认框，RNDIS 网卡可能还挂着旧 IP 但实际不通；手机只能走 WiFi 广播发现，PC 却回了一个手机到不了的 USB 地址，于是手机一直卡在"正在寻找电脑"，直到用户手动点弹窗、USB 真通了才恢复。
- 页面截图点确认后显示"已连接 33分"，走的是 WiFi 链路。熄屏零轮询是用户 v1.59 定的设计，本次不动。

**修复**：`netinfo.py` 新增 `reply_ip_for(src_ip, data, via)` + 纯函数 `link_of_in()`；`discover_loop()` 改为按请求来源链路回地址：
- USB 网段来的请求 → 回 USB（**保留原有 USB 优先**，媒体推流仍走 USB）；
- WiFi 网段来的请求 → 回 WiFi（本次修复点，休眠恢复时手机只有 WiFi 也能连）；
- 认不出来源（跨网段/中间网络）→ 按系统路由 `local_ip_for`，最后才用 USB/WiFi 兜底。
- `reply_ip_for` 内部用 `info(force=True)`，不吃 10 秒缓存里的旧 USB IP。

**验收**：静态闸门 `tools/test_v160_discover.py` 15/15（含故障态场景 A：PC 挂旧 USB IP、手机只有 WiFi 时回 WiFi）；`py_compile` dashboard/netinfo.py + server.py 全过。**未做真机重启验证**：改的是运行代码，需重启 PC 端服务才生效；用户当前页面在线、未打断，留待用户重启后实测（下次休眠恢复不点弹窗能否自连）。

**四件同号（2026-12-09 用户定「发布版都要全部一起提交，版本统一起来」）**：本版按发布版口径，
手机端源码虽零改动，仍把 `versionCode/versionName` 159→160 升号重打包，与 PC zip 同号。
普通 APK / Play APK / Play AAB / PC zip 四件全部 v1.60；EULA 三处戳 + Setup v1.60 iss 同步。
此前「对外包可低一位」的旧规就此废止。

**回滚**：`git reset --hard v1.59`；二进制回退用 `dist/` 里的 v1.59 PC 包。

## v1.60 → v1.61 · 2026-12-10

- fix(security): 修复局域网任意设备三步接管电脑的高危洞 + cam/mic 桥无鉴权伪造推流 (v1.61)
- feat(update): 检查更新时显示本次更新说明（如「安全漏洞修复」），装不装由用户自己定 (v1.61)

**来源**：Morty 2026-12-10 审计 v1.60 发现高危洞，天尊点头派修（LABOR 单 t_4eb5d251e703）。

**根因（攻击链三步）**：
1. `GET /api/pair` 对任何局域网来源直接返回本机 token，`/setup` 页面同样给局域网来源显示 token —— 每机随机 token 形同虚设；
2. 拿到 token 后 `POST /api/config` 可写 apps 列表（`apply_config` 不限制 target）；
3. `POST /api/launch` 对 target 执行 `os.startfile`。
同一 WiFi 下任何设备三步即可在用户电脑上任意启动程序。另 `cam_bridge(8868)`/`mic_bridge(8869)` 绑 0.0.0.0 且 accept 后只查 license 不验 token，局域网任何人可推假画面/假音频冒充手机。

**修复（只动鉴权层，不动推流/计费/看板）**：
- **配对口收紧**：新增 `dashboard/pair_auth.py`（配对窗口 + PC 确认 + 失败限速，纯逻辑可单测）。`/api/pair` 与 `/setup` 默认不发 token；托盘新增「允许新设备配对（2 分钟）」菜单调本机-only 的 `/api/pair/open` 开窗口；窗口内新设备请求生成 nonce → 服务进程弹 Windows 确认框显示请求设备 IP → 用户点「是」才发 token，拒绝/超时/弹窗失败一律不发（fail-closed）。窗口外一律 403 且响应体不含 token。
- **已配对设备不受影响**：请求自带正确 token（X-Token / ?k=）时直接放行，不受窗口管辖，升级后不用重新配对。
- **桥握手**：新增 `dashboard/bridge_auth.py`，手机连 cam/mic 桥首包发 `AGENTAUTH <token>\n`，PC 校验通过才进帧/PCM 流程，验不过立即断开；token 由 server 启动时注入（同进程共享）。老 APK 无握手 → 仅配对窗口开着时放行一次并提示升级，窗口外断开（fail-closed）。
- **token 加固**：新生成的 token 从 64 bit（`token_hex(8)`）加长到 128 bit（`token_hex(16)`）；老 token 原样保留（避免已配对手机被锁门，取舍：只新生成时用长 token）。鉴权失败按来源 IP 计数，连续 10 次锁 5 分钟；本机回环地址不参与限速（防自锁）。
- **更新提示**：设置页「检查更新」后显示本次更新说明（含安全修复提示，走 i18n 中英同步）；仅显示、不自动下载/安装，装不装由用户决定。

**验收**：静态闸门 `tools/test_v161_security.py` 44/44（含三条攻击链、桥握手正确/错误/老APK、限速、中英 parity）；闸门实测抓出并修复 2 个真 bug（限速计数被误清、`_LEGACY_ALLOW` 列表越界）。`py_compile` 全过；i18n `check_parity()` 四项全空。**未做真机验证**：PC 弹窗可见性需在真机确认（服务同用户会话起，预期可见但未见实测证据）；老 APK 窗口内放行、新 APK 握手需在已配对手机上实测。按规矩未实测不写已验收。

**回滚**：`git reset --hard v1.60`；二进制回退用 `dist/` 里的 v1.60 四件。

## v1.61 → v1.62 · 2026-12-11

- fix(phone): 手机硬重启后 App 自启却连不回电脑 —— 重连收成唯一入口、标志必清、有限退避 + 补 RNDIS 事件源 (v1.62)

**来源**：长生天尊 2026-12-11 报「watchdog 硬重启后 App 自启了却连不回电脑，须手动重开」，
Morty 建单 `t_c040941ec50e`。本版在 v1.61 基线上只动**手机端连接/自愈**，
配对鉴权（v1.61）一行未碰。

**四条怀疑逐条核实（真机取证，Pixel 3 XL / API 31）**：

| # | 怀疑 | 结论 | 证据 |
| --- | --- | --- | --- |
| ① | USB 共享重启换网段，但 `load()` 用缓存 `last_ip` 连旧地址 | **成立** | 手机 prefs 里 `token_<host>` 按电脑地址存，历史留下 **8 个不同地址键**（6 个不同 `10.x/24` + 2 个 `192.168.x`）；`dumpsys tethering` 显示 `enableLegacyDhcpServer: false`（新 tethering DHCP 每次随机挑 `10.x/24`），所以每次开共享电脑地址都会变，缓存必然过期 |
| ② | `onResume` 的 `reconnectAsync` 太早，RNDIS 尚未拉起 | **成立（时序）** | `dumpsys usagestats`：开机后约 45 秒 `ACTIVITY_RESUMED`，`onResume` 立刻重发现；此刻 `ip -4 addr` 只有 wlan0 有地址、rndis0 还没 IPv4 |
| ③ | `registerNetworkCallback` 只监听 `NET_CAPABILITY_INTERNET`，RNDIS 无此 capability | **成立** | `dumpsys connectivity` 的 `Current Networks` 只有 wlan0 一个 `NetworkAgentInfo`，而 `ip addr` 里 rndis0 明明在（手机是 USB 共享的网关，下行接口不建 Network），所以该回调永远不为 RNDIS 触发 |
| ④ | 离线页无 JS tick，形成死胡同 | **成立** | `offlineHtml()` 里一行 JS 都没有，页面上没有任何东西能再触发重连；原生那条链 `discovering` 只在 `discover()` 两个分支里清，中间抛 `Error`（开机内存紧张时可能）就永久卡 `true`，之后所有重连被挡掉；失败分支还只会拿**同一个旧地址**反复 load，从不主动放弃 |

**修法（只动手机端连接层，推流/计费/看板/鉴权未碰）**：
- **重连唯一入口**：`reconnectAsync()` 收口，`try/catch(Throwable)` + `handler.post` 三件套，
  `discovering` 只在这一个地方清 —— 任何异常路径都不会再把标志卡死。
- **`discover()` 改成纯查找**：返回地址或 `null`，不再自己 post / load / 改 `base`；
  副作用集中在新的 `applyFound()`。
- **有限退避重试**：未连接时 2/4/8/15/30/45/60/60 秒（8 次≈3.7 分钟），用完只等事件；
  连上立刻清零。**已连接状态下手机端零定时器**，v1.59「熄屏零轮询」结论不变。
- **补 RNDIS 事件源**：注册系统广播 `android.net.conn.TETHER_STATE_CHANGED`（实测能收到），
  USB 共享一开就重连；网络回调改走 `reconnectAsync()`（原来在 UI 线程直接 `discover()`，
  最坏卡 4 秒）。
- **离线页可点重试**：`offlineHtml()` 加一行 `AgentDash.offline()`，点一下立刻重试。
- **不再把失败页当成功**：新增 `loadFailed` 标记，失败的主框架回调 `onPageFinished` 不再
  置 `pageLoaded` / 清 `offlineShown` / 写 `ever_connected`。
- **观测**：统一 `AgentDashNet` 日志（`load` / `reconnect #N` / `found` / `discover none` /
  `heal #N` / `connected` / `disconnected`），下次真机重启可直接抓这个 tag 判成败。

**验收（真机，v1.62 覆盖安装）**：
- ① 把缓存地址改成同网段一个没人用的地址 → 启动后 **0.4 秒**广播找到真地址、页面加载成功、
  `last_ip` 自动纠正。
- ② 用 `iptables` 临时丢弃出站 UDP 8866（模拟「电脑此刻还不可达」）→ 日志依次出现
  `heal #1..#4`（2s/4s/8s/15s），**放行后第 5 轮（30s）自动 `found` + `connected`，
  全程零手动操作**；这正是重启后「网段晚到」的场景。
- ③ 连上之后日志不再出现 `heal`（零定时器）；页面 tick 仍走原有桥接，未新增轮询。
- ④ 重启后麦克风自动恢复（`/api/mic/status` `on=true`、`frames` 增长、`link=usb`），
  token 未被清空、已配对手机照常连接（`?k=` 老 token 直接放行）。
- **未实测**：真机硬重启（由长生天尊做，抓 `AgentDashNet` 日志即可判定）；
  离线页「点一下重试」需解锁后点，测试时手机锁屏无法点击，仅代码自检。

**补修（真机联调时发现，属 v1.61 安全修复的回归，一并在本版修掉）**：
手机升级到 v1.62 后麦克风报「不是麦克风流（magic 不对）」，`frames=0`。
- **根因（两处叠加）**：
  ① `bridge_auth.configure(TOKEN)` 只在 `server.py` 里调用，可**麦克风桥跑在独立进程**
     `mic_worker.py`（`mic_bridge.start()` 用 `Popen` 拉起，与看板进程隔离），那边
     `_TOKEN` 一直是空 → `verify_line()` fail-closed → 新 APK 的 `AGENTAUTH` 握手全被拒；
  ② PC 看门狗用 adb 拉 `MicService` 时只给 `--es host`，**不带 token**；服务端
     `authToken` 为空就不发握手，桥按老 APK 处理：窗口外直接拒、窗口内吃掉首帧后报 magic。
  两者叠加的表现就是「手机显示在推、电脑一帧都收不到」，而且**重启电脑后必然复现**
  （旧进程是 v1.60 代码没有握手，才掩盖到今天）。
- **修法（只动鉴权取值，不碰推流协议 / 帧格式 / 音频参数）**：
  · `bridge_auth.py` 新增 `configure_from_env()`，从 `AGENTDASH_TOKEN` 取 token（空则保持空，仍 fail-closed）；
  · `server.py` 在 `configure(TOKEN)` 之后把同一个 token 写进 `os.environ`，`mic_bridge`
    拉起 worker 时 `env=dict(os.environ)` 自然继承，**不复制第二份 token 逻辑**；
  · `mic_worker.py` 起桥前、`mic_bridge.py` 导入时各调一次 `configure_from_env()`；
  · `MicService.java` / `CamService.java`：`authToken` 为空时用 `savedToken(host)` 从
    `SharedPreferences` 的 `token_<host>` 兜底 —— 谁拉起服务（App / 开机跳板 / adb 看门狗）都能握手。
- **验证**：重启看板服务后 `on=true / frames 增长 / error 空`；再模拟看门狗
  （`am start-foreground-service ... --es host <ip>`，不给 token）拉起，同样 `on=true`。

**本版改动文件清单（便于回滚比对）**：
| 文件 | 改了什么 |
| --- | --- |
| `apk/src/.../MainActivity.java` | 重连单入口 `reconnectAsync`、`discovering` 单点清除、`discover()` 改纯查找、`applyFound()`、有限退避 `scheduleHeal`、`markConnected/markDisconnected`、`registerTetherReceiver`、`loadFailed`、离线页可点重试、`AgentDashNet` 日志（含 `offline() from page`，排查「谁在反复重连」先看这条） |
| `apk/src/.../MicService.java` | `onStartCommand` 里空 token 兜底 + 新增 `savedToken()` |
| `apk/src/.../CamService.java` | 同上 |
| `apk/AndroidManifest.xml` | versionCode 161→162、versionName 1.61→1.62 |
| `dashboard/bridge_auth.py` | 新增 `configure_from_env()` |
| `dashboard/server.py` | 写 `os.environ["AGENTDASH_TOKEN"]`（5 行） |
| `dashboard/mic_worker.py` | 起桥前 `configure_from_env()`（5 行） |
| `dashboard/mic_bridge.py` | 导入时兜底 `configure_from_env()`（5 行） |
| `installer/EULA.txt` | 三处版本戳 1.62 |
| `installer/AgentDash-Setup-v1.62.iss` | 新增（复制 v1.61，版本号/SourceDir 改 162） |
| `tools/test_v162_heal.py` | 新增静态闸门 35 项 |
| `tools/upload_labor_v162.py` | 新增交付上传脚本（不进包） |
| `CHANGELOG.md` / `README.md` / `RELEASE.md` / `VERSION` | 本版记录、续开发注意、四章 §19、版本号 |

**已知项（本版未改，写清楚免得误会）**：手机**锁屏**时日志里会出现约 4 秒一次的
`offline() from page` → `reconnect` → `load` 循环。这是**页面 v0.26 的既有设计**：
页面 3 秒 tick 连续 2 次拿不到数据就调 `AgentDash.offline()` 让 App 重新找电脑；锁屏时
WebView 的请求被系统节流，于是判定离线。**不是 v1.62 引入**（老版本同样如此），也
不影响「解锁后正常显示」与「重启后自连」。真要收敛得改页面在线判定（`index.html`
的 `setOnline`），属于看板功能改动，超出本单范围，留给后续版本评估。本版只加了一条
`offline() from page` 日志，便于下次直接判定来源。

**回滚**：`git reset --hard v1.61`；二进制回退用 `dist/` 里的 v1.61 四件。

## v1.62 → v1.63 · 2026-12-11

**这是 v1.61 安全单（`t_4eb5d251e703`）被打回后的补修版**，与 v1.62 的手机自愈合并交付。
Morty 2026-12-11 00:25 验收 v1.61 不通过，逐条实测后列了 3 个必修 bug；本版把 3 条全部修掉，
并补上他要求的**端到端**测试（上一版只有静态断言，所以「代码看着对、跑起来错」没被抓住）。

### 必修 ①：配对同意后永远拿不到 token

- **现象**：PC 弹窗点「是」，手机轮询 `/api/pair?poll=<nonce>` 永远 403 `pair_pending`，新机永远配不上。
- **根因**：`server.py::_pair_prompt` 点同意时既把 nonce 记进 `_PAIR_APPROVED` 集合，
  又调 `pair_auth.confirm(nonce, True)` —— 而 `confirm()` 的实现是 **pop 掉** pending。
  轮询分支看到 `_pair_approved(nonce)` 为真，再调一次 `confirm()`，此时 pending 已空，
  必然 `(False, "")`。实测输出：
  `popup YES -> confirm: (True, '<手机IP>')` → `phone poll -> confirm: (False, '')`。
- **修法**：批准状态统一由 `pair_auth` 管，`server.py` 不再保存任何批准集合。
  `confirm(allow=True)` 改为把请求**移进** `_APPROVED`（带来源 IP + 时间戳），
  新增 `take_approved(nonce, ip)` 由轮询**一次性**取走：校验未过期、来源 IP 与申请 IP 一致，
  取走即删；IP 不符时**不删除**（防止别人猜 nonce 把记录烧掉）。
  另把轮询分支挪到「窗口是否还开着」判断**之前** —— 用户在窗口最后几秒点同意、
  窗口随后到期，这条批准仍应能取走一次（批准本身已经过「窗口内申请 + PC 人工点同意」两道）。

### 必修 ②：`/setup` 在窗口内绕过 PC 确认

- **现象**：配对窗口一开，同网段任何设备直接 `GET /setup` 就拿到 token，PC 点同意形同虚设。
- **根因**：`trusted = (carried == TOKEN and bool(carried)) or pair_auth.window_open()`。
- **修法**：窗口**不再**等于可信。只认两种来源：本机（`127.0.0.1` / `::1`，托盘就是从本机打开
  `/setup` 的）或已配对（URL 带正确 `?k=`）。新设备一律走 `/api/pair` 的「窗口 + PC 确认」流程。

### 必修 ③：老 APK 桥放行会吃掉首帧

- **现象**：老 APK 在配对窗口内被放行后，摄像头黑屏/麦克风无数据 —— 桥的解析器失步。
- **根因**：`bridge_auth.read_handshake` 逐字节 `recv` 到 `buf`，发现不是 `AGENTAUTH`
  就把 `buf` **丢掉**再返回放行。老 APK 的 cam 帧头+JPEG / mic 20 字节握手全被吞。
  实测：208 字节首帧 → 放行 True，但解析器剩余 **0** 字节。
- **修法**：改成先用 `MSG_PEEK` **只偷看、不消费**：
  确认是 `AGENTAUTH` 才真正 `recv` 掉这一行；不是（老协议）就**一个字节都不读走**，
  原样留给桥的解析器。函数签名不变，`cam_bridge` / `mic_bridge` 一行都没改。

### 测试

- 新增 `tools/test_v163_pair_e2e.py`（**34 项**，真 HTTP 打真 `Handler`，不是看源码字符串）：
  把 `server.Handler` 起在 `127.0.0.1` 随机端口，PC 弹窗用桩替换成返回「是/否」，
  走完整链路验：窗口外 403 且无 token → 窗口内申请 → 点同意 → 轮询拿到 token →
  同一 nonce 只能取一次 → 点拒绝 → 403 → 已配对设备窗口外仍能取。
  另用一个把 `client_address` 伪装成 `10.1.1.50` 的 Handler 验 `/setup` 对**局域网来源**
  窗口开着也不给 token；桥握手用**真 socketpair** 按字节核对首帧完整。
- `tools/test_v161_security.py` 的假连接补上 `MSG_PEEK` 语义（原来 `recv` 不认 flags），44/44 仍全过。
- 静态锁：`server.py` 里不许再出现独立批准集合、轮询必须走 `take_approved`、
  `trusted` 表达式不许含 `window_open`、`take_approved` 必须在窗口判断之前。

### 逐文件改动

| 文件 | 改了什么 |
| --- | --- |
| `dashboard/pair_auth.py` | 新增 `_APPROVED` 记录；`confirm()` 同意时转「待消费」而非丢弃；新增 `take_approved()`；开/关窗口时一并清空 |
| `dashboard/server.py` | 删掉 `_PAIR_APPROVED` 集合与 `_pair_approved()`；`_pair_prompt` 统一调 `pair_auth.confirm(nonce, ret == 6)`；轮询改 `take_approved` 并前移到窗口判断之前；`/setup` 的 `trusted` 去掉 `window_open()`、改为「本机 or 已配对」 |
| `dashboard/bridge_auth.py` | `read_handshake` 改 `MSG_PEEK` 判定，老协议零消费；`import socket` |
| `tools/test_v163_pair_e2e.py` | 新增端到端闸门 34 项 |
| `tools/test_v161_security.py` | 假连接 `recv(n, flags=0)` 支持 `MSG_PEEK` |
| `apk/AndroidManifest.xml` | versionCode 162→163、versionName 1.62→1.63 |
| `installer/EULA.txt` | 三处版本戳 1.63 |
| `installer/AgentDash-Setup-v1.63.iss` | 新增（复制 v1.62，版本号/SourceDir 改 163） |
| `CHANGELOG.md` / `README.md` / `RELEASE.md` / `VERSION` | 本版记录、续开发注意、§20、版本号 |

**回滚**：`git reset --hard v1.62`；二进制回退用 `dist/` 里的 v1.62 四件。

## v1.63 → v1.64 · 2026-12-11

用户要求「落地即可，其它功能不变」。本版只做两件事：修麦克风链路卡死 + 给 WorkBuddy 加语音提示钩子。

### ① 麦克风：修「linked=true 但链路已死」卡死

- **实测**：杀掉电脑端 `mic_worker` 后，手机连续 152 秒 `on=false / frames=0`；
  看门狗每 20 秒用 adb 重发 `mic.start` 全部无效，音频进程被重新拉起后也不恢复，
  必须手动 `stop-service` + `start`。
- **根因**（`MicService.java`）：
  1. `ensureSocket()` 用 `Socket.isConnected()` 判活 —— 对方关闭连接后这个标志仍是 true，
     坏 socket 被当成正常；
  2. 写帧失败后把 `nextRetryAt` 推到 3 分钟；
  3. `noteLinkFail()` 要「连续失败 8 秒」才降级，但退避期内循环直接 `continue`，
     8 秒攒不满，`linked` 卡在 true；
  4. 看门狗 adb 唤起置的 `retryNow` **只在 `!linked` 分支被读取**，
     卡在 `linked=true` 时完全无效。
- **修法**：新增 `WRITE_FAIL_RETRY_MS=2000` 与 `WRITE_FAIL_GIVEUP=3`：
  · 写失败先做 2 秒短重试（不再一律 3 分钟）；
  · 连续 3 次写失败就明确 `markLinked(false)` 进待机，交给 standby 分支接管；
  · `retryNow` 在「确实处于退避态」时也生效，强制拆旧 socket 立刻重连；
  · 写成功 / 停服务时清 `writeFails`。
  健康推流的原有行为（v1.05 降级迟滞 8 秒、v0.49 待机 3 分钟、唤醒锁、偏好 token 兜底、握手首帧）全部保留。
- 闸门：`tools/test_v164_mic_heal.py` 17/17（含「原行为仍在」的反向断言）。
- **真机验收（v1.64 装机实测）**：16:37:39 杀掉 `mic_worker`（PID 21364）→
  看门狗 16:37:52 拉起新进程（PID 15568）→ 手机 16:37:58 自动连回，
  PC 侧 `on=true / frames` 持续增长。**从杀进程到恢复 19 秒，从新进程起来到连回 6 秒**。
  对比 v1.63 同操作 152 秒仍是 `on=false`，且看门狗每 20 秒的 adb 唤起全被吞。

### ② WorkBuddy 干完活 / 需要权限时手机也念一句

- 新增 `tools/workbuddy_notify.py`：**和 Hermes 通知桥同一套口径** ——
  只 POST 本机 `127.0.0.1` 的 `/api/events`，token 运行时从 `apps.json` 读，
  端口跟随 `dashboard/.port`，命令/消息先脱敏，任何失败都静默 exit 0。
- 映射：`Stop` → `kind=done`（「任务完成了」）；`PermissionRequest` / `PermissionDenied`
  和 `Notification` 里的 `permission_prompt` → `kind=approval`（「需要你确认」）；
  `idle_prompt` 等其它通知保持安静；`stop_hook_active=true` 不播报（防递归）。
- **APK 和服务端一行未改**：`source` 本来就是任意字符串，按 `kind` 决定播报固定短句，
  绝不把对话正文送出去。与 Hermes 的区别只是 `source=WORKBUDDY`。
- 本机钩子已注册在 `~/.workbuddy-ai/settings.json`：`Stop` / `PermissionRequest` / `Notification`，
  原 `SessionStart` 钩子保持不动。**配置先备份为 `settings.json.bak-v164-20261211-163556`**。
- 开关：`AGENTDASH_WB_NOTIFY=0` 可关；自测 `python tools/workbuddy_notify.py --selftest`。
- 闸门：`tools/test_v164_workbuddy_hook.py` 18/18；
  模拟四种载荷实测：Stop/PermissionRequest/权限通知各写一条 `speak=true` 事件，
  闲置通知写入 0 条。

### 逐文件改动

| 文件 | 改了什么 |
| --- | --- |
| `apk/src/.../MicService.java` | `writeFails` 计数、`WRITE_FAIL_RETRY_MS` / `WRITE_FAIL_GIVEUP`；写失败短重试+连续失败降级；`retryNow` 在 linked 退避态也生效；成功/停服务清计数 |
| `tools/workbuddy_notify.py` | 新增 WorkBuddy 钩子桥（本机 POST，脱敏，静默失败） |
| `tools/test_v164_mic_heal.py` | 新增 17 项麦克风闸门 |
| `tools/test_v164_workbuddy_hook.py` | 新增 18 项钩子闸门 |
| `apk/AndroidManifest.xml` | versionCode 163→164、versionName 1.63→1.64 |
| `installer/EULA.txt` | 三处版本戳 1.64 |
| `installer/AgentDash-Setup-v1.64.iss` | 新增（复制 v1.63，版本号/SourceDir 改 164） |
| `CHANGELOG.md` / `README.md` / `RELEASE.md` / `VERSION` | 本版记录、续开发注意、§21、版本号 |

**已知边界**：手机语音只在看板页面可见时念（`eventsVisible()`），锁屏/离线页不补播 ——
与 Hermes 通知完全相同，不是本版引入。

**回滚**：`git reset --hard v1.63`；二进制回退用 `dist/` 里的 v1.63 四件。
WorkBuddy 钩子回退：把 `settings.json.bak-v164-20261211-163556` 复制回
`~/.workbuddy-ai/settings.json`（会同时去掉 Stop/Notification/PermissionRequest 三项）。

## v1.64 → v1.65 · 2026-12-11

**背景**：v1.64 的 WorkBuddy 语音钩子只能在这台开发机用 —— 脚本放 `tools/`（不进分发包），
钩子 command 写死 `E:/Projects/agentdash/...`，而且注册只发生在我本机的 `settings.json`。
用户点名要适配"别人电脑、不同用户名、不同安装目录"，故本版完整通用化。

### 改动

- **脚本进随包目录**：`tools/workbuddy_notify.py` → `dashboard/workbuddy_notify.py`
  （`git mv`）。`package_pc.py` 只复制 `dashboard/ runtime/ platform-tools/ zoomcam/`，
  放 `dashboard/` 才会跟着 PC zip / Setup EXE 走。这正是 v1.34/v1.35 的 `hermes_hook.py`
  踩过并已记进规范里的同一个坑。
- **新增 `dashboard/workbuddy_hook.py`**（装/卸/状态模块，照 `hermes_hook.py` 的成熟模式）：
  · 脚本**不复制出去**，command 直接指向本包内 `dashboard/workbuddy_notify.py` ——
    升级 AgentDash 后钩子自动用新脚本，不会在用户目录留旧副本；
  · 路径全部由 `__file__` / `sys.executable` 推导，**零硬编码**；Windows 下转成正斜杠并加引号
    （WorkBuddy 的 command hook 走 Git Bash）；
  · 只认自己写的条目（description 带 marker 或 command 指向 `workbuddy_notify.py`，
    后者用于把 v1.64 手装的旧钩子替换掉），**别人的 `SessionStart` 等钩子一个字不动**；
  · 写前备份 `settings.json.bak-agentdash-<时间戳>`，写后自检，失败自动回滚；幂等，可卸载；
  · 支持 `WORKBUDDY_HOME` / `WORKBUDDY_CONFIG_DIR` 环境变量覆盖用户目录（测试用，也方便多实例）。
- **服务端**：GET `/api/workbuddy/hook` 读状态；POST `/api/workbuddy/hook/install|uninstall`
  装/卸。都走 `_authed()`，错误不抛出。
- **设置页**：新增「WorkBuddy 语音提示」卡片（检测到 `~/.workbuddy-ai` 才显示），
  点「接入」才写配置，和 HERMES 卡片同款。中英文案 14 个键 `UI_ZH`/`UI_EN` 同提交补齐。
- **测试**：`tools/test_v165_workbuddy_portable.py` **40/40**，其中模拟了另一台机器
  （不同 HOME、别人的 `SessionStart` 钩子、其它顶层配置），验证安装/幂等/卸载/不覆盖。

### 逐文件改动

| 文件 | 改了什么 |
| --- | --- |
| `dashboard/workbuddy_notify.py` | 从 `tools/` 移入（随包分发），路径推导不变 |
| `dashboard/workbuddy_hook.py` | 新增安装/卸载/状态模块 |
| `dashboard/server.py` | 新增 3 个 `/api/workbuddy/hook*` 接口 |
| `dashboard/index.html` | 新增设置页卡片 + `renderWorkBuddyHook()` |
| `dashboard/i18n.py` | 新增 14 个 `wb_*` / `set_sec_workbuddy` 中英键 |
| `tools/test_v165_workbuddy_portable.py` | 新增 40 项通用化闸门 |
| `CHANGELOG.md` / `README.md` / `RELEASE.md` / `VERSION` | 本版记录、续开发注意、§22、版本号 |

**验证**：本机 HTTP 实测 `status`→`ready:true`、`install` 成功且备份、二次 install 幂等、
`uninstall` 后只剩 `SessionStart`。**真机（别人电脑）未实测**，靠闸门模拟异机目录覆盖。

**回滚**：`git reset --hard v1.64`；用户侧卸载走设置页「断开」或 `workbuddy_hook.uninstall()`。


## v1.65 → v1.66 · 2026-12-11

**急修：手机看板黑屏 + 每 3 秒重载（用户实测"现在都没法用"）。** 本版只改手机 App 一处，服务端/设置页/配对逻辑一行未动。

### 根因（真机抓包锁定，不是猜）

- **现象**：adb 实拍手机主区全黑、卡片数据全是 `--`、左侧红点"无权限"；logcat 每 3.3 秒一轮
  `offline() from page → reconnect #1 → found → load`，无限重载。电脑端 6 页 + 9 接口全正常。
- **抓取证据**：临时在 `Handler.log_message` 记录 10.157.* 请求，看到
  `/api/stats`、`/api/config`、`/api/events`、`/api/mic/status` 等**全部 403**，
  而免 token 的 `/`、`/icons/*` 是 200 —— 这是 `pair_auth` IP 锁定的典型特征。
- **根因链**：
  1. 手机 `fetchToken()`（MainActivity）从 v1.61 起**无凭证** GET `/api/pair`；
  2. v1.61 加固后该调用返回 403 并 `pair_auth.fail(src)` +1；
  3. 页面每次重载都触发一次，约 10 次（30 秒）攒满 `FAIL_LIMIT` → 手机 IP 被锁 5 分钟；
  4. `_authed()` 里 `is_locked` 检查在 token 校验**之前**，被锁后即使带正确 token 也是 403；
  5. 页面 `/api/stats` 403 → `setOnline(false)` ×2 → `offline()` → 重载 → 再次失败 → **死循环**。
  这是 v1.61 安全加固埋下的、v1.63 配对加固时没有覆盖到的回归。
- **间歇性 explanation**：平时手机不频繁重载，fail 攒不满就不锁；一旦某个诱因（网络抖动/token 变更/
  APK 重装）触发第一轮 reload，就自我强化成死循环，直到重启 server 清空内存计数才恢复。

### 修法（最小改动，只动一处）

`apk/src/com/agentdash/app/MainActivity.java` 的 `fetchToken()`：请求 URL 加上已缓存 token
`?k=<Uri.encode(cached)>`。这样走 `/api/pair` 的「已配对设备」分支返回 200，
`pair_auth.success(src)` 顺带清空该 IP 的失败计数，自愈通道恢复，不再攒锁。
- 未开配对窗口也不影响：已配对设备带正确 k 不受窗口管辖（v1.61 设计如此）。
- 新设备无 cached token 时行为不变（仍走配对窗口流程）。
- 服务端、配对逻辑、设置页、i18n、桥握手**全部未改**。

### 真机验收（adb 实拍 + 日志）

- 装机 v1.66（versionCode 166）后，因旧锁仍在内存需重启一次 server 清空；
  之后连续观测 **45 秒**：零 `offline()`、零 reload、手机看板满屏真实数据
  （内存 11.7/16GB、CPU 62%、GPU 4%/81°C、进程、VIBE 日志）、左侧绿色"已连接"。
- 服务端请求日志该时段 **75 个请求全 200**（之前全是 403）。
- 静态闸门 `tools/test_v166_fetchtoken.py` 6/6（URL 带 cached token、`?k=`、Uri.encode、顺序、服务端未改）。

### 逐文件改动

| 文件 | 改了什么 |
| --- | --- |
| `apk/src/.../MainActivity.java` | `fetchToken()` 加 `?k=<cached>`，走已配对分支，清 fail 计数 |
| `apk/AndroidManifest.xml` | versionCode 165→166、versionName 1.65→1.66 |
| `installer/EULA.txt` | 三处版本戳 1.66 |
| `installer/AgentDash-Setup-v1.66.iss` | 新增（复制 v1.65，版本号/SourceDir 改 166） |
| `CHANGELOG.md` / `README.md` / `RELEASE.md` / `VERSION` | 本版记录、续开发注意、§23、版本号 |

**回滚**：`git reset --hard v1.65`；二进制回退用 `dist/` 的 v1.65 四件。

## v1.66 → v1.67 · 2026-12-11

**急修：v1.66 只堵住了 `/api/pair`，真正把手机 IP 锁死的是主页图标 `/api/icon`。** 本版只改服务端一处鉴权顺序；手机端源码、设置页、i18n、配对逻辑一行未动。

### 根因（adb 真机 + 临时访问日志双重取证）

- 用户反馈 v1.66 装机后主页面仍会整体变黑、设置页也"出问题"。adb 抓图仍是主区黑屏，logcat 仍有
  `offline() from page → reconnect #1 → found → load` 循环。
- 临时在 `Handler.log_message` 里记录手机来源请求的 `pair_auth._FAILS` 与锁定状态，抓到关键序列：
  `GET /api/icon?p=...&k=<TOKEN>` 依次把 fail 计数推到 3→5→6→8→9，随后 `/api/icon` 变成
  `locked=True`，紧接着 `/api/mic/status` 返回 403。
- `/api/icon` 走 `_authed_any(u.query)`。原实现**先调 `_authed()`**：`<img>` 带不了 `X-Token` 请求头，
  于是 `_authed()` 先 `pair_auth.fail(src)` +1；虽然随后 `?k=<TOKEN>` 回退能放行，失败计数已经记上了。
  主页 9 个图标 × 多次重载路径探测，几十秒内攒满 `FAIL_LIMIT=10`，把手机自己的 IP 锁 5 分钟；
  被锁期间 `is_locked` 在 token 校验之前，带正确 token 的 `/api/stats` 也 403 →
  `setOnline(false)`×2 → `offline()` → 重载 → 再攒 fail → 死循环黑屏。
- **v1.66 的修正并非无效，但只覆盖了 `fetchToken()` 这一条 fail 源**；图标这条源没堵住，所以用户实测仍坏。
  本版把这个事实写清楚，避免以后只盯 `fetchToken()`。

### 修法（最小改动）

`dashboard/server.py` 的 `_authed_any()` 调整为**先查 `?k=`，命中就直接 `return True`，不再调用 `_authed()`**；
只有 `?k=` 不存在或不对时才回退到 `_authed()`。这样带正确 token 的图标请求完全不进失败计数。

### 真机验收（adb 实拍 + 日志）

- 重启服务加载修复后强制 WebView 重载，连续观测 **90 秒**：零 `offline()`、零 `reconnect`、零 `load`；
  主页面满屏真实数据（内存 11.3/16 GB、CPU 76%、GPU 54%/91°C、进程列表、VIBE 日志），左侧绿色"已连接"。
- 逐页点开设置页并滚动左右两栏：状态页模块 / 手机端 / 语言与显示 / Pro 授权 / 启动页按钮 / 网络 /
  版本与更新 / 反馈与账户 全部正常，无黑屏、空白、错位或文字截断；再切回主页面静置 **60 秒**仍满屏数据、绿色"已连接"。
- 两次观测 logcat 均无 `offline() from page` / `reconnect` / `load http` 循环。
- 新增闸门 `tools/test_v167_icon_auth.py`：确认 `_authed_any()` 先查 `?k=` 再 `_authed()`、`?k=` 命中直接返回、
  无诊断代码残留，结果 **PASS**（脚本打印 5 项 OK）。
- 临时访问日志与 `logs/diag2.log` 已清除，不随包分发。

### 逐文件改动

| 文件 | 改了什么 |
| --- | --- |
| `dashboard/server.py` | `_authed_any()` 先查 `?k=` 再回退 `_authed()`，修图标请求自锁 |
| `tools/test_v167_icon_auth.py` | 新增 5 项专项闸门 |
| `tools/test_v166_fetchtoken.py` | 历史断言改为「v1.66 当时服务端未改」+「当前 dashboard 改动仅 `server.py`」，兼容 v1.67 已知修复，避免旧闸门误报 |
| `apk/AndroidManifest.xml` | versionCode 166→167、versionName 1.66→1.67（四件同号，手机端逻辑未变） |
| `installer/EULA.txt` | 三处版本戳 1.67 |
| `installer/AgentDash-Setup-v1.67.iss` | 新增（复制 v1.66，版本号/SourceDir 改 167） |
| `CHANGELOG.md` / `README.md` / `RELEASE.md` / `VERSION` | 本版记录、续开发注意、§24、版本号 |

**回滚**：`git reset --hard v1.66`；二进制回退用 `dist/` 的 v1.66 四件。

## v1.67 → v1.68 · 2026-12-18

- **手机端「正在寻找电脑」页按系统语言单语显示**：`MainActivity.offlineHtml()` 之前把中文和英文用
  「 / 」拼在同一行（正在寻找电脑 / Looking for your PC、正在局域网内自动搜索 / Searching the local network、
  WiFi 或 USB 网络共享… / WiFi or USB tethering、点一下立即重试 / Tap to retry now）。现在按
  `Locale.getDefault().getLanguage()` 判断：系统语言是 `zh` 只显示中文，其它只显示英文。
  PC 关机时拿不到电脑端语言配置，所以跟手机系统语言走（与引导页 `guideHtml()` 口径一致）。
- 闸门 `tools/test_v162_heal.py` 仍过（离线页保留重试桥 `AgentDash.offline()` 与中英文案字面量）。
- 本版同步升号重出五件：PC zip / Setup exe / 普通 APK / Play APK / AAB（均 1.68 / 168）。
- **回滚**：`git reset --hard v1.67`；二进制回退用 `dist/` 的 v1.67 四件。

## v1.68 → v1.69 · 2026-12-17

- fix(rail): 摄像头关闭显示黄色关闭态而非异常。后端正常断开会留 `error=peer_closed`，
  前端 `paintRail()` 先判 `if (c.error)` 才判 `on/fps`，把用户主动关闭算成红色异常。
  改为只在 `c.on && c.error` 时判异常；`on=false` 一律 `warn + st_closed`（黄色）。
  没有新增文案，`st_closed` / `st_error` 中英键都在，`check_parity()` 四项全空。
- 闸门 `tools/test_cam_rail_closed_v169.py` 11/11（含关闭后 `peer_closed` 的真实状态回放）。
  本版只提交共享看板，不重打 Python 五件；Rust 线同步发 r0.32 让手机端拿到该修复。

## v1.69 → v1.70 · 2026-12-23

- **手机端重连后优先 USB 网络共享**（用户 2026-12-23：电脑重启/重连后手机一直挂在 WiFi，USB 明明插着）：
  - `discover()` 以前取 UDP 第一个响应，`255.255.255.255` 走默认路由 WiFi 往往先回 → 一直选 WiFi。
    现在收集响应时**优先采用 USB 共享网段（rndis/usb 网卡前缀）返回的电脑地址**，同一轮里再等一会儿 USB 那条；
    没有 USB 响应才用第一个（WiFi 兜底），没有 USB 共享网卡时行为与原来一致。
  - `preferUsbAsync()` 改走 `discover()`：原来 TCP 只试各网段 `.1/.168`，找不到 DHCP 分配的电脑地址（如 `.65`），等于没生效。
  - 页面从离线恢复在线（`pcState(true)` 翻转）时也重新选路；`applyFound()` 记住走 USB 时的电脑地址（`last_usb_ip`）给 TCP 兜底优先试。
  - 启动、重连、点亮屏幕都会走同一套 USB 优先逻辑。
- 真机实测：v1.70 安装后启动时 `last_ip=192.168.1.103`（WiFi），logcat `found 10.157.26.65:18865` 立即切到 USB，
  电脑端 `/api/stats` 麦克风 `client=10.157.26.111, link=usb`。
- 闸门 `tools/test_v170_usb_prefer.py`；`tools/test_v162_heal.py` 35/35、`tools/test_v160_discover.py` 15/15。

## r0.53 · 2026-12-24 · 全项目版本线统一到 r0.xx + 修电脑开机后手机停留 WiFi
- **版本线统一（用户 2026-12-24 拍板）**：后续只维护 Rust 线，弃用旧 1.xx 版本号；
  根 `VERSION`、`rust/VERSION`、手机 APK `versionName` 全部统一为 `r0.53`，
  整体进度一次 +0.01、两端同步发版；`versionCode` 保持单调递增（172，Android 不允许回退）。

- **修电脑开机后手机一直显示 WiFi（用户 2026-12-24：今天开机完 USB 明明插着，连接还是 WiFi）**：
  - 现场：手机左下角 WiFi；电脑端 `/api/mic/status` `client=192.168.1.83, link=wifi`；手机 `rndis0=10.157.26.111`、电脑 `以太网 3=10.157.26.65`，USB 侧 HTTP 从手机实测 200。重开 App 后 logcat `found 10.157.26.65:18865`、`mic client=10.157.26.111, link=usb`，说明发现逻辑没问题，是「晚就绪没有后续触发」。
  - 根因：v1.70 的 `preferUsbAsync()` 只跑一次 `discover()`。电脑重启 / USB 共享刚开时 WiFi 先通、RNDIS 晚十几秒才就绪，这一次拿到 WiFi 就返回且不再重试；之后没有 tether 事件也没有离线翻转，手机就一直停在 WiFi。
  - `preferUsbAsync()`：USB 共享网卡在但 discover 拿到的不是 USB 地址时，后台**有限重试** `USB_PREFER_TRIES=10` 次、间隔 `USB_PREFER_GAP_MS=3000`（约 30 秒）；已是 USB 地址 / 没开 USB 共享 / 电脑不可达立即退出，不是常驻轮询。新增 `hasUsbTetherIface()` 覆盖 tether 广播刚到时 rndis0 还没拿到 IPv4 的窗口；并发保护加上 `discovering`。
  - `applyFound()`：重连先落在 WiFi 时补一次 `preferUsbAsync()`（tether 广播 / 点亮屏幕 / 页面离线恢复后经 reconnectAsync 落到 WiFi 的路径都能进重试）。
  - 真机验证（v1.71 安装后）：① 正常启动走 USB（logcat `found 10.157.26.65:18865`、`/api/mic/status` `client=10.157.26.111, link=usb`、手机左下角 USB）；② 临时给 rndis0 加副 IP `10.200.0.1/24` 让 `usbTetherPrefix()` 不匹配电脑 USB 地址，触发重试路径：logcat `prefer usb retry 1..10` 每约 4 秒一次、第 10 次后停止（有界），删除副 IP 重启恢复 USB；③ 说明：未真重启电脑复现「WiFi→USB 晚就绪」（当时本机 WLAN 已断开），修复基于现场状态、真机日志与代码路径。
  - 生产 `apk/dist/agent-dash.apk` 与 `apk/AndroidManifest.xml` 同步到 1.71，`/api/apk/latest` 返回 `171 / 1.71`。
- 闸门 `tools/test_v171_usb_retry.py` 11/11（静态契约 + APK 隐私扫描）；本版只改 APK 与生产分发 APK，未动共享前端 / Rust / Python 服务。

## r0.54 · 2026-12-24 · 出厂默认看板排版对齐用户本机最美观的 8 块
- **用户需求（2026-12-24）**：「看板的默认，就按照我自己现在排的这个排版来，内存 GPU 然后四合一这些的，按照我现在的排版来作为默认，最美观」。
- 本机生产 `apps.json` 的 `blocks` 是 `["mem","net","top","cpu","gpu","quad","procs","log"]`（8 块，去掉了 temp/phone/disk/hw/quota），但出厂默认（空配置回退）此前是 `ALL_BLOCKS` 全部 13 块。
- **改动**：
  - `rust/src/config_store.rs` 新增 `DEFAULT_BLOCKS`（8 块），`summary_of()` 在 `blocks` 未配置时回退到 `DEFAULT_BLOCKS`；`ALL_BLOCKS` 仍是设置页可勾选的全量清单，用户可自行加回 temp/phone/disk/hw/quota；新增单测 `default_blocks_match_user_layout_when_unset`。
  - `dashboard/server.py` 新增 `DEFAULT_BLOCKS`，`BLOCKS` 空配置回退到 `DEFAULT_BLOCKS`；`apply_config` 与 `/api/config` 返回 `all_blocks` 不变（两端一致）。
  - 版本线同步 +0.01：根 `VERSION` / `rust/VERSION` / APK `versionName` = `r0.54`，`versionCode=173` 单调递增；规划文档 `docs/规划-r0.54-小管家与连接页.md` 顺延为 `r0.55`（r0.54 由默认排版占用）。
- 闸门 `tools/test_rust_v054.py`（静态契约 + 隔离实例 e2e：空配置默认 8 块 / all_blocks 13 块 / 自定义持久化 / 空 blocks 拒绝不污染）；`tools/test_v171_usb_retry.py` 跟随 r0.54 / versionCode 173；`cargo test` 串行全过。
- 边界：只改出厂默认排版回退，不动本机已保存配置、不动设置页全量可选项、不动前端与内存/更新/APK 逻辑；本机生产与手机已是这套排版，无需改动。

## r0.55 · 2026-12-24 · 桌面「小管家」+「连接」页、设置页瘦身、手机内存页一屏重排
- **用户需求（2026-12-24 拍板，此前只落规划文档 `docs/规划-r0.55-小管家与连接页.md`）**：把托盘右键里的设置/动作挪进桌面窗口可视化；桌面新增「小管家」与独立的「连接」页；手机「内存」页改成一屏不滑动、大按钮、加深度整理、不显示自动设置与已记忆列表；托盘右键菜单完全不动。
- **A 桌面「小管家」**（`#p-wk` 的 `#wkDesk`）：原「窗口管家」tab 桌面改名「小管家」（手机仍「窗口管家」）；三卡布局——内存整理卡（Wise 同款圆环显示可用 %、已用/全部、双色条、一键整理 + 深度整理）、自动整理卡（开关 + 动态状态行 + 阈值/最少释放滑块 5–80%/0–4096 MB + 仅 CPU 空闲/清空剪贴板，滑块松手才保存）、窗口管家卡（三按钮 + 已记忆列表）；设置页原有内存自动清理整块移入此处，保留 `memFreeBtn`/`memDeepBtn`/`memAutoGrid` 等 ID 兼容旧闸门。
- **B 桌面「连接」页**（新增 `#p-conn`，仅 APP）：连接状态（端口 / 手机在线 / 电量 / 地址）+ 复制地址 / 配对手机 / 打开连接页 / USB 共享 + 修复区（开机自启 / 重启服务二次确认 / 重试安装手机端 / 打开日志目录 / 音频修复 / 防火墙修复 / 端口修复）。后端新增 `rust/src/conn_ops.rs` 与 `/api/conn/status`（GET）+ 11 个 POST 动作，全部 token 鉴权，复用 `tray.rs` 已有函数（仅放开 `pub(crate)` + 抽 `copy_phone_url_quiet()`），不改托盘行为。
- **C 设置页瘦身**（仅桌面 APP）：隐藏「手机端」偏好组与 VB-CABLE 指引；内存自动清理整块从设置页移除（手机端也不再显示自动设置）。
- **D 手机「内存」页一屏重排**（`#wkPhone`）：两栏 grid（左内存状态 + 一键整理/深度整理大按钮 ≥46px，右窗口管家三按钮 ≥44px），`#p-wk` 不滚动；不显示已记忆列表与自动整理设置；深度整理只放左卡，不占窗口管家按钮位置。
- i18n 中英同提交新增 46 键（573→619），`check_parity()` 四项空，重新生成 `rust/assets/ui_zh.json` / `ui_en.json`。
- 版本线 +0.01：根 `VERSION` / `rust/VERSION` / APK `versionName` = `r0.55`，`versionCode=174`。
- 闸门 `tools/test_rust_v055.py`（静态契约 + i18n parity/资产一致 + 隔离实例 e2e）；无头 Chrome CDP 15/15（桌面小管家/连接/设置页、英文、手机 845×411 一屏不滚动 + 大按钮）；`cargo test` 串行全过。
- 边界：托盘右键菜单不动、手机导航不变、不改内存算法/WK 核心；Python 线 `dashboard/server.py` 仅前端 HTML/文案变化，新 `/api/conn/*` 为 Rust 线专属（Python 线下连接页不显示）。

## r0.56 · 2026-12-24 · 修 updater 升级后旧状态残留 + 接 Codex hooks（LABOR t_99494dca76ba629e）
- **疑点修复（用户点头）**：updater 缓存 `state.json` 升级后不校验 `current`，可能显示「有更新可用 <旧版>」甚至拿旧 manifest 降级安装。
  - `rust/src/updater.rs`：`load_state()` 在磁盘 `current` 与当前版本不一致时整段作废回 idle（不再只覆写 current 留着旧 status/manifest）；新增 `state_is_fresh_and_newer()` 在 `state_json` / `start_download` / `staged_path` 二次校验「状态属于当前版本且 manifest 比当前新」，杜绝降级。新增 2 个单测（旧 current 作废、同 current 旧 manifest 判不新鲜）。
- **Codex hooks 接入（LABOR t_99494dca76ba629e）**：把 Codex 接到 Vibe Coding 面板——任务完成手机声音提醒 + 请求批准时手机批准/拒绝按钮。
  - `rust/src/codex_hook.rs`（新模块）：
    - `~/.codex/hooks.json` 一键写入/卸载（备份原文件、只追加/替换带 MARKER 的 AgentDash 条目、别人钩子一字不动、原子写 + 自检 + 失败回滚）；`PermissionRequest`（timeout 180）+ `Stop`（timeout 15）两事件，`command`/`commandWindows` 双写。
    - `--codex-hook --port N` 子进程：stdin 读事件 JSON；PermissionRequest 是同步决策钩子，登记待批准 → 轮询本机决策 → stdout 打印 Codex 决策格式 `{"continue":true,"hookSpecificOutput":{"hookEventName":"PermissionRequest","decision":{"behavior":"allow"|"deny","message":"..."}}}`；**超时/异常不打印决策，交回 Codex 终端处理，绝不自动放行**；Stop 上报完成事件 → 手机播报 + 通知；任何异常 exit 0，不拖累 Codex。
    - 服务端本地审批状态（内存态）+ `/api/codex/*` 全部沿用配对 token 鉴权，未配对设备无法批准；批准卡片始终含完整命令 + 项目路径，防误点；写事件流的摘要先脱敏。
  - `rust/src/api.rs`：GET `/api/codex/hook`、`/api/codex/approval/poll`、`/api/codex/hook/decision`；POST `/api/codex/hook/install|uninstall|request|decide|stop|selftest`，全部 token 鉴权。
  - 前端 `dashboard/index.html`：新增 `#cxAppr` 批准卡片（完整命令可滚动 + 项目路径 + 允许/拒绝两按钮 + 超时倒计时）、Vibe Coding 会话状态 chip（`#cxSessChip`/`#cxSessLog`，空闲/运行中/等待批准/已完成）、桌面「连接」页 Codex 一键接入卡；手机/浏览器每 2.5s 轮询 `/api/codex/approval/poll`。
  - i18n 中英同提交 +24 键（619→643），`check_parity()` 四项空，资产表同步。
- 版本线 +0.01：根 `VERSION` / `rust/VERSION` / APK `versionName` = `r0.56`，`versionCode=175`。
- 闸门 `tools/test_rust_v056.py`（静态契约 + i18n parity/资产 + 隔离实例 e2e：updater 旧状态作废与拒绝降级、全部 /api/codex/* 无 token 403、完整命令登记/批准/拒绝/重复决定拒绝、决策输出 Codex allow/deny 格式、Stop 写 done 事件、hooks.json 安装卸载往返）；`cargo test` 串行 161 passed / 1 ignored。
- 边界：只改 updater 新鲜度与 Codex hooks 接入；不改摄像头/麦克风/配对/Pro、不改托盘右键菜单、不改 r0.55 小管家/连接页结构；按用户要求本机生产暂不升级、先不上传线上清单，打包齐全放桌面交付夹由用户自行上传并测试自带更新。

## r0.57 · 2026-12-25 · 原生 Rust Dock 栏 + 桌面启动首帧优化（不重写 WebView 前端）
- **用户需求（2026-12-24 拍板，规划 `docs/规划-r0.57-Dock栏与启动首帧优化.md`）**：桌面端加一个可开关的居中 Dock（参考 BitDock 最小集：图标大小、悬停放大、拖动排序、自动隐藏）；桌面端双击打开有 1~2 秒白屏，要解决首帧；不整体重写 WebView 前端，Dock 全部原生 Rust。
- **A 启动首帧优化（`rust/src/desktop.rs` / `tray.rs` / `index.html`）**：
  - 窗口 `with_visible(false)` 隐藏创建；前端双 `requestAnimationFrame` 后经 `window.ipc.postMessage('__agentdash_first_frame__')` 通知，Rust 收到后显示窗口；另加页面加载完成 + 300ms、总超时 2.5 秒双重兜底，绝不永久隐藏。
  - 关窗改为隐藏保温（不退出进程）；再次双击托盘 `open_desktop()` 先用 `focus_existing()` 发命名事件唤醒（`--hidden` 预热实例不发事件避免误弹）；主进程退出/重启 `desktop::terminate()` 发退出事件结束子进程，子进程每 5s 探活 `/api/ping` 连续 3 次失败自动退出防孤儿。
  - 托盘启动后延迟约 3 秒预热 `--desktop-app --hidden`（配置 `desktop_prewarm` 默认 true，可关；`AGENTDASH_RUST_PREWARM=off` 闸门关闭）。
- **B 原生 Rust Dock 栏（新增 `rust/src/dock.rs`）**：
  - Win32 分层窗口（`WS_EX_LAYERED|TOPMOST|TOOLWINDOW|NOACTIVATE`）自绘（预乘 BGRA + 圆角 SDF 抗锯齿 + 双线性图标缩放），不依赖 WebView2；主屏工作区底部水平居中，Per-Monitor DPI。
  - 图标与顺序直接读 `apps.json` 的 `apps`（与启动页同一份，配置保存后 `dock::refresh()` + 400ms 轮询同步）；单击复用 `launcher::launch_by_id`；悬停放大（中心最大、左右邻居衰减）；拖动排序经 `config_store::reorder_apps()` 原子写回（只改顺序保留 folder/blocks/token 等，失败恢复）；可选自动隐藏（离开下滑、靠近底边出现）。
  - 配置字段（`config_store.rs` 白名单 + clamp）：`dock_enabled` 默认 false、`dock_size` 36~96 默认 56、`dock_magnify` 默认 true、`dock_magnify_scale` 1.2~1.6 默认 1.35、`dock_autohide` 默认 false、`desktop_prewarm` 默认 true；`/api/config` 保存后通知 Dock 刷新；`AGENTDASH_RUST_DOCK=off` 闸门关闭。
- **C 设置页「桌面体验」组（`index.html`，仅桌面 APP）**：Dock 开关 / 图标大小滑块 / 悬停放大 + 倍率滑块 / 自动隐藏 / 桌面窗口预热开关 + 提示；`#desktopSec` 显式 `display:flex` 避免被 `.appOnly{display:inline}` 覆盖；i18n 中英 +15 键（643→658），`check_parity()` 四项空，资产表同步。
- **D 真机实测修复（2026-12-25，沙箱外隔离实例）**：
  - Dock 窗口过程重入：`on_lbutton_up` 里 `ReleaseCapture()` 会同步回调 `WM_CAPTURECHANGED`，`RefCell` 二次 `borrow_mut` panic，而 `extern "system"` 里 panic 直接 abort 整个服务进程（点 Dock 图标服务就崩）。统一改 `with_dock()` + `try_borrow_mut`，重入时跳过。
  - 自动隐藏下滑量改为滑到屏幕底边之外（`hide_offset` = 窗高 + 任务栏高度）：原来只滑 `win_h-3`，置顶 Dock 会反过来盖住任务栏。
  - 关窗隐藏改原生 `ShowWindow(SW_HIDE)`：窗口是 `with_visible(false)` 创建、后来原生 `ShowWindow` 显示的，tao 内部 `WindowState` 仍记 `VISIBLE=false`，再 `window.set_visible(false)` 会被当无变化跳过（窗口关不掉）。
  - 彻底消除白屏：隐藏 WebView2 里前端 rAF 约 200ms 就发首帧 IPC，但 WebView2 合成首帧要等窗口显示后约 150~250ms，期间露出 tao 默认白底；窗口类背景刷黑（`CreateSolidBrush(0)` + `SetClassLongPtrW(GCLP_HBRUSH)`）+ WebView2 黑底后，冷启动实测无任何白帧（先深色再内容），热唤醒/预热唤醒首帧直接是完整看板。
  - 实测结论：Dock 显示/悬停放大/点击启动/拖动排序写回 apps.json/自动隐藏/图标大小/开关均通过；`WM_CLOSE` 隐藏保温同 PID 唤醒；预热 `--desktop-app --hidden` 被唤醒秒显；无头 CDP 33/33；cargo test 170 passed / 1 ignored。
- 版本线 +0.01：根 `VERSION` / `rust/VERSION` / APK `versionName` = `r0.57`，`versionCode=176`。
- 闸门 `tools/test_rust_v057.py`（静态契约 + i18n/资产 + 单测 + 隔离实例配置 e2e）；`cargo test` 串行全过；真实窗口首帧/Dock 验证见交付说明。
- 边界：不整体重写 WebView 前端、不改手机端页面/APK 原生代码、不改托盘右键菜单、不做任务栏替代/运行预览/LaunchPad/皮肤/多屏选择。

## r0.58 · 2026-12-25 · 修就地更新撞文件占用中断（通用，非仅本机）
- **故障现象**：用户在 r0.55 点更新升 r0.57，安装脚本报 `platform-tools\adb.exe 正由另一进程使用`，更新卡死；主进程已被 `taskkill` 杀掉却没重启，服务停摆、目录半新半旧。
- **根因（通用设计缺陷，任何用户电脑都可能触发）**：`install_json()` 生成的 bat 只 `taskkill /IM agentdash-rust.exe`，只杀主进程；它派生的子进程（`platform-tools\adb.exe`、`runtime\python\python.exe` 跑 `zoomcam.py`、WebView2 等）仍留在安装目录里独占锁定 exe/dll；ps1 里 `Copy-Item` 撞锁重试 5 次后 `throw`，`$ErrorActionPreference='Stop'` 让整段中断，跳过末尾重启。
- **修复（`rust/src/updater.rs::build_install_ps1`）**：
  - 覆盖前按「可执行文件位于旧安装目录」通用清理所有子进程（`Get-CimInstance Win32_Process` + 路径前缀匹配，不靠进程名白名单；斜杠规范化 `/`→`\` 防路径混用漏匹配；最多 3 轮，处理父子进程链）。
  - 单文件 `Copy-Item` 重试后仍失败只记入 `AgentDash-Updates/install-failed.log`，不 `throw`、不中断整体更新；`Expand-Archive`/遍历异常也包进 try 兜底。
  - 末尾无论如何都兜底重启服务（start-hidden.vbs / 启动AgentDash.bat），绝不留「服务被杀却没拉起」；`$ProgressPreference='SilentlyContinue'` 消除解压刷屏；去掉 `install_json()` 里重复的 `script_bat` 定义。
- **验证**：`cargo test` 170 passed / 1 ignored（新增 r0.58 脚本契约断言）；隔离模拟安装目录实测两种占用：① 安装目录内 python 子进程锁 `runtime\python\python.exe` → 按路径清子进程 + 0 失败覆盖 + apps.json 保留 + 兜底重启；② 外部进程（非安装目录子进程）独占锁单文件 → 只记 `install-failed.log`、其它文件照常覆盖、兜底重启仍触发。
- 版本线 +0.01：根 `VERSION` / `rust/VERSION` / APK `versionName` = `r0.58`，`versionCode=177`。
- 边界：只改 `updater.rs` 安装脚本与单测，不动 Dock / 首帧 / 前端 / i18n / 托盘菜单 / 手机端。

## r0.59 · 2026-12-25 · 启动页 Dock 一键开关按钮
- **用户需求**：Dock 开关原本只在「设置 → 桌面体验」里，用户要在「启动」页上直接有一个打开/关闭 Dock 的按钮，一点就能开/关。
- **前端（`dashboard/index.html`）**：启动页 `.ticker` 底部栏「编辑」按钮左侧新增 `#launchDockBtn`（`appOnly`，仅桌面 APP 显示）；初始文案「打开 Dock」，启用后切换「关闭 Dock」并绿色高亮（`.on`）；点击翻转 `CFG.dock_enabled` 走 `saveCfg({dock_enabled})`，成功同步设置页 `#dockEnabledGrid` 与按钮态，失败回滚并提示。
- **i18n**：中英同提交 +2 键（658→660）：`launch_dock_on` / `launch_dock_off`；`check_parity()` 四项空，资产表 `rust/assets/ui_zh.json` / `ui_en.json` 同步。
- **验证**：无头 CDP 10/10（按钮可见/文案切换/高亮/落盘 dock_enabled/设置页同步/英文 Hide Dock/非桌面端隐藏）；两段 JS `node --check` 通过。
- 版本线 +0.01：根 `VERSION` / `rust/VERSION` / APK `versionName` = `r0.59`，`versionCode=178`。
- 边界：只加启动页按钮 + i18n，不动 Rust 后端 / Dock 实现 / 首帧 / 托盘菜单 / 手机端页面。
