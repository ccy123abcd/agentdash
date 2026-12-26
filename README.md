# AgentDash 灵枢

> **AGENTDASH: WEB CAM VIBE CODING**

把闲置的安卓手机变成电脑的**摄像头 + 麦克风**，附带一个手机端的电脑看板。

- **免费版**：完整实时看板（CPU/内存/磁盘/网络/显卡/温度）、应用启动器、多媒体控制
- **Pro（CA$4.99 买断）**：手机当麦克风、手机当摄像头、语音朗读、桌宠

---

## 当前版本

以 [`VERSION`](VERSION) 与最新 git tag 为准（`git describe --tags --abbrev=0`）——
**不要在本文件硬编码版本号**，发版脚本每次 +0.01，写死就会滞后一版。
对外发布包另看 `dist/latest.json` 的 `version`：仓库版本与对外包版本允许差一位
（只改工具/文档的版本不重打包），具体差在哪看下面进度表的状态列。

**2026-11-19 起全项目单线**：只有本仓库 `<项目根>`，只有一个版本号。
老仓库 `<旧项目根>`（原自用版）**冻结归档、不再改动**，仅作回退参考。

- 版本号从 v1.00 起连续递增（`v1.01`、`v1.02`…），**不再有 F 后缀**
- **2026-12-24 起全项目统一 Rust 线 `r0.xx`**：弃用旧 1.xx（Python/APK 号），
  根 `VERSION` = `rust/VERSION` = APK `versionName` = `r0.59`，每次改动整体 +0.01、两端同步发版；
  APK `versionCode` 仍单调递增（176）仅供 Android 覆盖安装，不与 r0.xx 数字对应。
- 日常运行 = 本仓库源码；对外发布 = `package_pc.py` 打出的干净 zip
- 发版纪律见 [`RELEASE.md`](RELEASE.md)，改动记录见 [`CHANGELOG.md`](CHANGELOG.md)

## 当前进度与续开发要点（2026-11-30）

> v1.09 / v1.10 已交 LABOR `in_review`；v1.11 仅补本文档与发版记录；v1.12 新增手机网络共享三态设置并修复 voucher 路由断连；v1.13 加 AI 审批弹窗、AI 额度面板、硬件详情卡。
> v1.19~v1.24：修打包泄密、审批队列重复弹窗、包根 VERSION 漏写、英文模式 i18n，并补上传工具。
> 每条版本的功能、验收与回退细节以 [`CHANGELOG.md`](CHANGELOG.md) 对应小节为准。

### 版本状态

| 版本 | 内容 | 状态 / 待办 |
| ---- | ---- | ----------- |
| v1.09 | 100 个 Pro 兑换码：Ed25519 签名哈希清单（包内无明文码/私钥）、本地离线激活、双端延迟验证同步、后台上报/吊销 | 代码 + 生产签名 + 24/24 测试完成，zip/exe/测试记录已交 LABOR；**待用户真机点按验收、Morty 填 `latest.json.download_url` 托管** |
| v1.10 | 麦克风采样率 48k→44.1k→16k 自适应、三音源非静音探测、免提失败回退；APK↔PC 协议版本门控；APK 侧载自更新；token 占位 | 27/27 静态+等效测试完成，tag/zip/exe/APK 已交 LABOR；**真机三项未测**（两台不同采样率上限设备出声、协议不匹配提示、APK 拉起安装） |
| v1.11 | 本 README 进度章节 + 发版记录 | 文档-only，无新增功能 |
| v1.12 | 「手机网络共享」三态设置（自动/总是/从不，默认自动）；修 v1.09 遗留 `do_GET` 局部 `path` 遮蔽导致首页/设置页断连 | 39/39 测试 + HTTP 全接口 200 已验；**watchdog 需下次开机/重启才加载三态逻辑**；未设 `never` 为默认、未关现有 RNDIS |
| v1.13 | ①AI 审批弹窗（手机三按钮 + 电脑端同源代理）；②AI 额度面板（用户自填 key 查 DeepSeek/OpenRouter 余额）+ 电脑端 `/keys` 账户页；③硬件详情卡（GPU 温度/CPU 频率/刷新率/电池/ping） | 153 条自动化全过；Pixel 3 XL 真机点按已验；三块测试记录已交 LABOR；**Labor 额度等 Morty 加只读代理**；quota/hw 两卡默认关，需在设置页手动开启 |
| v1.14 | 修 `test_v113_approval.py` 重跑覆盖真机取证的问题（`phone` 段改为只读保留）；v1.13 自动化条数更正为 153 | 重跑验证：`tap_evidence` / `known_limitation` 完整保留，`rows` 39/39 | 仅工具与文档改动，**未改任何运行代码**，8865 无需重启 |
| v1.15 | ①改 API key 后额度面板立刻重查（不再干等 5 分钟，清空后旧余额也不残留）；②修 `test_v113_quota.py` 写用户真实 `apps.json` 的问题（「假 key 复活」真正根源） | 159 条全过（39+37+39+44）；重启后七接口 200、mic 自动重连（86785→89781）；两卡渲染与审批链路均已实测 | 动了 `server.py`，**必须重启 8865 才生效**（已重启并验证） |
| v1.16 | ①修手机端 `hosts` 并发崩溃（`ensureSocket` 先快照，唤醒后不再「连不上、要手动重开」）；②设置页改分组卡片布局 + 快捷启动行/选择弹窗整体放大，窄屏叠单列；③APK 1.16 重编并装到真机 | 202 条全过（39+37+39+44+43）；APK 编译签名通过、真机装后 mic 自动恢复（383→666 递增） | **崩溃修复的真实场景（电脑睡眠唤醒）要等下次自然唤醒验证**，本轮不冒充已验；摄像头按用户决定不自动开启 |
| v1.17 | ①设置页标题显示成 `set_sec_look` 键名（用户报「乱码」）—— 根因是 `i18n.py` 改了但 8865 没重启；②前端兜底：缺键时保留页面中文、不再把键名写进页面 | 217 条全过（39+37+39+44+43+15）；重启后四标题正确、七接口 200、mic 自动重连（108473→111466） | **改服务端模块必须重启 8865**，只刷页面不够（Python 不热加载）；已加 `test_v117.py` 在线上校验注入表 |
| v1.18 | ①`/keys` 账户页整页中文 → 中英双语（35 个 `kp_*` 键；设置页「Set up」跳的就是这里）；②新增 `test_v118.py` 钉住页面双语 | 235 条全过（39+37+39+44+43+15+18）；`?lang=zh/en` 线上断言 + 浏览器渲染核对，英文页零中文 | 8865 已重启加载新文案；**`?lang=` 只影响静态注入，动态数据要真切配置才切** |
| v1.19 | 修分发包混入 `apps.json.bak-*` 真实配置（token / 私人目录 / 启动器）；staging 与成品 zip 双重拦截 | 打包隐私审计已过；后续包不再含配置备份 |
| v1.20 | 清理动作移到 `copy_dir` 之后（v1.19 只在复制前清，源码里的备份会被复制回来）+ 成品 zip 隐私审计兜底 | 47 MB 干净 zip 已交 LABOR |
| v1.21 | 手机端 AI 审批队列按 id 去重 + 按服务端状态剪枝（已决的会被重新弹出、重复项点了只 409）；新增 `test_v121` | 真机/自动化已验；v1.21 包已交 LABOR |
| v1.22 | `release.py` 补写包根 `VERSION`（连发三版后设置页版本仍显示 1.18） | 只动发版工具 + VERSION；未重打包 |
| v1.23 | 英文模式 i18n 三处：手机 Pro 授权区块漏键名 `lic_state_active` / `lic_rebind_left` / `lic_fp` 且整块中文；`/desktop` 标题硬编码「灵枢」；`lic_hint` 指向手机上不存在的购买按钮 | 真机英文截图复核；zip 6 片 + exe 4 片已全部上传 LABOR，抽查下载 sha256 一致 |
| v1.24 | 新增 promo3 / v123 上传集（语义化文件名 + 十片续传清单）、归档 v1.23 安装器 `.iss` | 只动上传工具与构建脚本；`v1.24` tag 已推 backup |
| v1.25 | README 进度表补 v1.19~v1.24；修正安装器脚本号、上传集列表、`/api/*/status` 鉴权口径；FAQ 加 watchdog 静默断 | 文档-only；tag 已推 backup；对外包仍 v1.23 |
| v1.26 | README 版本号改为指向 `VERSION` / git tag，不再硬编码 | 文档-only；tag 已推 backup；对外包仍 v1.23 |
| v1.27 | fix(release): 自动同步 README 版本表（用户要求版本文档不偷懒）；补 v1.25/v1.26 行 | 已提交 + tag；详见 CHANGELOG |
| v1.28 | docs(release): 权威发版文档去掉已废止的 F 后缀写法；写明 README 版本表与续开发注意必须同步 | 已提交 + tag；详见 CHANGELOG |
| v1.29 | fix(phone): Chrome91 不支持 100dvh 导致页面只有内容高、底部露黑；九宫格写死两行把 9 个图标挤到裁切；窗口底色对齐看板背景；APK 1.29 | 已提交 + tag；详见 CHANGELOG |
| v1.30 | ①手机端新增 **Play 构建变体**（`apk/build.py --play`：UA 带 `play/1`、摘掉站外付费入口、手工拼 base 模块 + bundletool 校验 + jarsigner 签名）；②`RELEASE.md` 新增「普通版 / Play 版」双版本纪律；③补记：v1.30~v1.32 三个**纯文档 tag 已撤销**（内容都在本版之前的提交里） | 已提交 + tag；AAB 与普通版 APK **同为 versionName 1.29 / versionCode 129**；对外包仍 v1.29（本次只新增 Play 变体、未重打包） |
| v1.34 | feat(hermes): 审批提示接进 DASH（只读通知）—— 新增 dashboard/hermes_approval_notify.py + tools/install_hermes_hook.py；HERMES 侧必须用 shell hooks（gateway hooks 不覆盖 Desktop）且非 TTY 要预写白名单；README 补 v1.34 续开发注意 | 已提交 + tag；详见 CHANGELOG |
| v1.35 | feat(hermes): 补「任务完成」通知（post_llm_call）—— L0 适配器只在会话结束时发，实测 27 个会话 ended_at 全空导致永不触发；hermes_notify.py 按 hook_event_name 分支，安装器同时注册两个事件并支持重写已有 hooks 段 | 已提交 + tag；详见 CHANGELOG |
| v1.36 | feat(hermes): 一键接入 —— 安装逻辑从 tools/ 挪进 dashboard/hermes_hook.py（tools 不进包，前两版外部用户拿不到），设置页新增「HERMES 通知」卡片（三态检测/接入/断开，写 config.yaml 前备份，没装 HERMES 整卡隐藏） | 已提交 + tag；详见 CHANGELOG |
| v1.37 | feat(tray): 托盘菜单全量走 i18n（11 项 + v2 的 15 项），语言唯一来源改为服务端 apps.json.lang，托盘内加中英切换（走 /api/config 带 X-Token），三边联动 | 已提交 + tag；详见 CHANGELOG |
| v1.38 | feat(phone-font): 字号三档（小/默认/大，写 apps.json），窄屏下限从 0.78 抬到 0.92/1.00，按视口宽度+screen 短边判设备；顺手修 #status 直开时 CFG TDZ 打断整段脚本的 bug | 已提交 + tag；详见 CHANGELOG |
| v1.39 | refactor(apk): 包名改 com.agentdash.app，同步构建/PC 组件名与测试路径；修测试记录脱敏 | 已提交 + tag；详见 CHANGELOG |
| v1.40 | feat(installer): Setup 静默内置 OBS 虚拟摄像头；VB-CABLE 改为自装指引 + EULA 三方署名 | 已提交 + tag；详见 CHANGELOG |
| v1.41 | feat(installer): VB-CABLE 官方原包静默融合，风险按用户决定接受并留痕 | 已提交 + tag；详见 CHANGELOG |
| v1.42 | docs(compliance): VB-CABLE 静默捆绑必须显式署名来源/donationware/捐助入口 | 已提交 + tag；详见 CHANGELOG |
| v1.43 | chore(release): v1.43 五单合一四件同号，补版本一致性闸门与合规说明 | 已提交 + tag；详见 CHANGELOG |
| v1.44 | feat(play): targetSdk 36, versionCode 144 (v1.44), AAB-only release | 已提交 + tag；详见 CHANGELOG |
| v1.45 | fix(mic): 单活跃连接防护，防双 APK 双路推流导致识别变差（v1.45） | 已提交 + tag；详见 CHANGELOG |
| v1.46 | feat(settings): 屏幕常亮做成设置项，默认开可关（v1.46） | 已提交 + tag；详见 CHANGELOG |
| v1.47 | fix(keep-screen): 不再在 onStop 清常亮标志，堵住 resume 空档并加日志（v1.47） | 已提交 + tag；详见 CHANGELOG |
| v1.48 | feat(play+installer): Play 版去掉应用内更新与安装权限；安装器升级自动停旧版不弹框 | 已提交 + tag；详见 CHANGELOG |
| v1.49 | fix(watchdog): 看门狗兼管托盘，消失自动拉起（BREAKAWAY 脱离作业对象 + 路径判据 + 30s cooldown） | 已提交 + tag；详见 CHANGELOG |
| v1.50 | fix(watchdog): 识别端口被系统保留(WinError 10013)时退避避免空转刷屏；新增管理员修复脚本+规范回写 | 已提交 + tag；详见 CHANGELOG |
| v1.51 | fix(tools): 端口修复脚本改双击自动提权 + 重启 winnat 免重启电脑；修正文档中重启才生效的错误表述 | 已提交 + tag；详见 CHANGELOG |
| v1.52 | feat(port): 8865 被系统保留段独占时自动让位，手机靠发现协议跟随（v1.52） | 已提交 + tag；详见 CHANGELOG |
| v1.53 | chore(pkg): 剔掉误装进随包 runtime 的 opencv，包体 91MB→45MB；打包加开发依赖硬闸门 | 已提交 + tag；详见 CHANGELOG |
| v1.54 | fix(pkg): 分发包补 tools/audio_route.py 与 fix_port_reserve.bat（这两个功能一直静默失效）；.port 不再进包 | 已提交 + tag；详见 CHANGELOG |
| v1.55 | fix(apk): 13+ 启用推流前申请通知权限；开机通知渠道 MIN→LOW（v1.55） | 已提交 + tag；详见 CHANGELOG |
| v1.56 | fix(apk): 电脑离线自动放弃屏幕常亮，重连后恢复（v1.56） | 已提交 + tag；详见 CHANGELOG |
| v1.57 | fix(apk): 改用原生 TCP 探活决定屏幕常亮，修掉 v1.56 缓存页不触发离线的问题（v1.57） | 已提交 + tag；详见 CHANGELOG |
| v1.58 | fix(apk): showOffline 不再抢常亮状态，探活唯一决定（v1.58） | 已提交 + tag；详见 CHANGELOG |
| v1.59 | perf(phone): 屏幕常亮改事件驱动，去掉 5 秒常驻轮询，熄屏后零新增开销（v1.59） | 已提交 + tag；详见 CHANGELOG |
| v1.60 | fix(pc): UDP 发现按请求来源链路回地址，修掉休眠恢复后必须手点 Windows USB 弹窗才能连上 (v1.60) | 已提交 + tag；详见 CHANGELOG |
| v1.61 | fix(security): 局域网配对鉴权加固 + cam/mic 桥 token 握手；检查更新显示更新说明 | 已提交 + tag；详见 CHANGELOG |
| v1.62 | fix(phone): 手机硬重启后自动连回电脑 —— 重连单入口+有限退避+RNDIS 事件源 (v1.62) | 已提交 + tag；详见 CHANGELOG |
| v1.63 | fix(security): 修掉 v1.61 三条必修 —— 配对批准一次性消费、/setup 不再认窗口、桥握手不吞老协议首帧（v1.63） | 已提交 + tag；详见 CHANGELOG |
| v1.64 | fix(mic+workbuddy): 麦克风退避态也吃 retryNow 修自愈卡死 + WorkBuddy 语音提示钩子（v1.64） | 已提交 + tag；详见 CHANGELOG |
| v1.65 | feat(workbuddy): 语音提示钩子通用化 —— 脚本随包、路径动态推导、设置页一键接入（v1.65） | 已提交 + tag；详见 CHANGELOG |
| v1.66 | fix(phone): 手机 fetchToken 带 cached token，修 pair_auth fail 累积锁死导致的黑屏重载死循环（v1.66） | 已提交 + tag；详见 CHANGELOG |
| v1.67 | fix(server): 图标请求 ?k= 优先于 _authed，修 v1.66 未覆盖的 pair_auth fail 自锁（v1.67） | 已提交 + tag；详见 CHANGELOG |
| v1.68 | fix(phone): 「正在寻找电脑」页按系统语言单语显示（中文/英文不再混排）（v1.68） | 已提交 + tag；详见 CHANGELOG |
| v1.69 | fix(rail): 摄像头关闭显示黄色关闭态而非异常 | 已提交 + tag；详见 CHANGELOG |
| v1.70 | fix(phone): 重连后优先 USB 网络共享（discover 优先 USB 网段响应 + 恢复在线重新选路） | 已提交 + tag；详见 CHANGELOG |
| r0.53 | 版本线统一到 r0.xx（弃用 1.xx）+ 修电脑开机后手机停留 WiFi（preferUsbAsync 有限重试 + applyFound 补触发） | 已提交 + tag rv0.53；详见 CHANGELOG |
| r0.54 | 出厂默认看板排版对齐用户本机最美观的 8 块（mem/net/top/cpu/gpu/quad/procs/log），ALL_BLOCKS 仍为设置页全量可选项 | 已提交 + tag rv0.54；详见 CHANGELOG |
| r0.55 | 桌面「小管家」+「连接」页、设置页瘦身、手机内存页一屏重排；`/api/conn/*` token 鉴权；i18n +46 键 | 已提交 + tag rv0.55；详见 CHANGELOG |
| r0.56 | 修 updater 升级后旧状态残留不校验 current（防降级）；接 Codex hooks（手机批准卡片+完成提醒+`/api/codex/*` token 鉴权）；i18n +24 键 | 已提交 + tag rv0.56；详见 CHANGELOG |
| r0.59 | 启动页 Dock 一键开关按钮（仅桌面 APP，随状态切换文案/高亮，与设置页同步）；i18n +2 键；版本 r0.59 / versionCode 178 | 已提交 + tag rv0.59；详见 CHANGELOG |
| r0.58 | 就地更新抗文件占用（按安装目录通用清理子进程/单文件失败不中断/兜底重启）；版本 r0.58 / versionCode 177 | 已提交 + tag rv0.58；详见 CHANGELOG |
| r0.57 | 原生 Rust Dock 栏（底部居中/图标大小/悬停放大/拖动排序/自动隐藏，图标同启动页）+ 桌面启动首帧优化（隐藏创建首帧再显示/关窗保温/托盘预热）+ 设置页「桌面体验」组；i18n +15 键 | 已提交 + tag rv0.57；详见 CHANGELOG |

| v1.31 | 🚨 **红线清理**：`FALLBACK_IP` 从开发机 WLAN 地址改成通用占位、`USB_FALLBACK` 清空；`aapt2` 改相对路径编译（原来把 `<项目根>\...` 记进 `resources.pb`）；新增 `tools/scan_private.py` 并接成构建闸门（命中不出包） | 已提交 + tag；APK 与 Play AAB 同为 **1.31 / 131**、扫描零命中；zip/exe 仍 v1.29（未重打包） |

| v1.32 | 关掉 WebView 的系统焦点高亮框 —— 用键盘/遥控器/adb input 操作时，整个 WebView 外圈会被系统画一圈绿边（用户报「APP 多了个绿色边框」）；`setDefaultFocusHighlightEnabled(false)` | 已提交 + tag；APK 与 Play AAB 同为 **1.32 / 132**、扫描零命中；zip/exe 仍 v1.29 |

| v1.33 | 🚨 分发包红线续：清掉 staging 遗留 pyc（嵌着 `用户目录`）、`extract_icons.py` 写死的用户目录、`make_readme.py` 里的开发机路径、注释里的 RNDIS 网段；扫描器加目录白名单；`build.py` 不再清空 `apk/dist`（会删掉上一版产物） | 已提交 + tag；四个产物同号 **1.33 / 133**，zip 与 exe 扫描零命中 |

### v1.13 续开发注意

- **AI 审批**：`dashboard/approval_core.py` 负责调 Worker，`server.py` 三条 `/api/approval/*` 是同源代理（手机不能直连，CORS 只放 `aivaultpro.com`）。只接受 `allow-once/allow-always/deny`，**绝不执行命令**。短信/弹窗都不要加"自动执行"路径。
- **AI 额度**：`dashboard/quota_core.py` 读 `apps.json` 的 `api_keys`。**key 绝不能出现在任何前端回包**（`/api/config` 只回 `api_keys_configured` 布尔），也不能进包（`package_pc.py` 有拦截）。用户自填，不设默认值、不做内置 key。
- **硬件数据**：`dashboard/hwdata.py` 的 `NOTES` 说明每项为什么读不到（本机 CPU 温度/风扇是 WMI 占位符）。新增指标前先在目标机 `psutil`/WMI 实测，读不到就留 `null` + 原因，**不许填估算值**。
- 新增块（`hw` / `quota`）都在 `ALL_BLOCKS` 里但**不在出厂 `blocks`**，默认不出现在看板。
- ⚠️ **改配置一律走 `POST /api/config`，别手改 `dashboard/apps.json`**：运行中的 server 把配置持在内存里，任何一次 `save_config` 都会把内存态整份写回磁盘，手改的内容会被覆盖回去。传空串即清除某项。
- ⚠️ **写测试时一定要重定向 `server.CONFIG_PATH`**：只要测试里调了 `server.apply_config()`，它内部就会 `save_config()` 写**真实**配置文件。`test_v113_quota.py` 就因为这个把假 key 塞进用户 `apps.json`，一度被误判成「server 内存覆盖磁盘」。v1.15 已修，照抄它的写法：`import server` 后立刻把 `CONFIG_PATH` 指向临时目录，测完还原，并断言跑测试前后真实文件 sha256 不变。
- ⚠️ **测试脚本不许覆盖人工取证**：`test_v113_*.py` 会写 `tools/v1xx-*-test-record.json`。凡是**真机点按、人工确认**这类不能再生的内容，都放在 `phone` / 人工段里，脚本重跑只能改写 `rows`、`summary` 这些机器可再生的字段（v1.14 踩过：`test_v113_approval.py` 每次重跑把 Pixel 真机取证冲成「待验证」，导致本地显示"未测"、交给 LABOR 的却是已测版本）。新增测试脚本时照这个规矩写。
- **跑测试用 `runtime/python/python.exe`**：系统 Python 没装 `psutil`，`test_v113_hw/approval/quota` 会直接 `ModuleNotFoundError`，别误判成测试坏了。

### v1.16 续开发注意

- ⚠️ **`hosts` 是 `volatile String[]`，主线程会整组替换，读它必须先快照**：`MicService` / `CamService` 的 `setHosts()` 在 `onStartCommand`（主线程）里执行，后台 `mic-send` / `cam-send` 线程同时在 `ensureSocket()` 里遍历。原来先读 `hosts.length` 再读 `hosts[i]`，两次读的是**不同数组**，电脑一推新地址就 `ArrayIndexOutOfBounds` 崩掉整个进程（v1.16 的真机堆栈）。**规矩**：任何遍历/取模/取 `[0]` 的地方，函数开头先 `String[] hs = hosts;`，之后只用 `hs`；`hostIdx` 要判 `0 <= i < hs.length`；`% hs.length` 前先判空。`addHost` 这类"读三次字段拼新数组"的写法一律改成读局部变量。
- **摄像头不自动开启（用户 2026-11-29 拍板）**：不加 `cam_auto`、不做电脑端摄像头看护、不写 `cam_wanted` 意图。只允许用户在手机上明确点开。**别为了"自愈"偷偷加自动拉起**，隐私红线。
- **设置页是分组卡片（`.setSec` / `.setSecHd`）**：新增设置项请放进对应卡片（模块 / 手机端 / 语言与显示 / 启动页按钮 / 网络 / 版本与更新 / 反馈与账户），别在列里平铺 `langRow`。窄屏靠 `@media (max-width:720px)` 叠单列，加控件时顺手在该断点下检查会不会溢出。
- **APK 版本跟 PC 版本对齐**：改 Java 就要同步 `apk/AndroidManifest.xml` 的 `versionCode`（= 版本号去掉小数点，如 1.16 → 116）与 `versionName`，再 `runtime/python/python.exe apk/build.py`。装完必须 `adb shell am start -n com.agentdash.app/.MainActivity` 把 App 拉起来，否则麦克风不会自己回来（`MicService` 要 MainActivity 启动）。

### v1.17 续开发注意

- ⚠️ **改了 `dashboard/` 下任何 `.py`（尤其 `i18n.py`）必须重启 8865，只刷页面没用**：HTML 是每次请求读盘，但 Python 模块只在进程启动时 `import` 一次，不会热加载。v1.17 就是这么翻的车——`i18n.py` 加了 4 个新键、服务没重启，页面上 4 个分组标题直接显示成 `set_sec_look`，用户看到的就是"乱码"。**判断方法**：`python tools/test_v117.py`，它会在线上抓一次首页校验注入表里有没有新键。
- **加文案的三步不能省**：①`dashboard/i18n.py` 的 `UI_ZH` 和 `UI_EN` 同时加；②跑 `check_parity()` 四项全空；③**重启 8865**。只做前两步，页面还是旧文案表。
- 前端现在有兜底：`applyI18n()` 遇到缺键会**保留 HTML 里的中文**、把键名收进 `MISSING_I18N` 并 `console.warn`，所以缺键时看到的是中文而不是键名——但**这是兜底不是解决方案**，控制台有警告就说明漏了。

### v1.18 续开发注意

- ⚠️ **新开一个 `.html` 页面，必须自己接上多语言，别只写中文**：`/keys` 就吃了这个亏——v1.13 单独写的页面没加 `__I18N__` 占位符、没有 `data-i18n`，英文模式下整页中文，用户点「Set up」直接撞上。**照抄 `dashboard/keys.html` 的写法**：①`<html data-theme="__AGENT_THEME__">`；②`let STR = {}; try { STR = __I18N__; } catch(_) {}` + `hasStr()` / `T()`；③所有文案 `data-i18n` / `data-i18n-ph` 并保留中文兜底；④`<script>` 里的提示语全部走 `T()`，不许硬编码中文。
  - 服务端注入对所有 `.html` 都生效（`server.py` 的 `do_GET` 里统一 replace），所以只要写了占位符就会自动被填。
- **测语言的正确姿势**：`?lang=en` 只影响**静态页面注入**；`/api/stats`、`/api/quota` 这些接口仍按 `apps.json` 的 `lang` 走。要验运行时长、电池状态这类**动态数据**的英文，必须真切 `lang` 再切回来，否则会误判成"英文没生效"（v1.18 踩过）。
- **两种语言都要跑**：`python tools/test_v117.py`（主看板注入表）+ `python tools/test_v118.py`（`/keys` 页双语）。加文案/加页面后这两个都得绿。

### v1.19~v1.24 续开发注意

- ⚠️ **打包清理必须在 `copy_dir` 之后再做一遍**（v1.19 踩过）：只在复制前清源码里的 `apps.json.bak-*`，复制动作又把它带回 staging。`package_pc.py` 现在 staging 与成品 zip 双重隐私审计，别绕过；包内不许有配置备份、真实 token、API key、私钥。
- **AI 审批队列要按 id 去重、按服务端状态剪枝**（v1.21）：已决定的请求会被重新弹出，队列堆重复项，点了只返回 409 卡死。改审批逻辑先看 `dashboard/approval_core.py` 与 `test_v121.py`。
- **包根 `VERSION` 由 `release.py` 写**（v1.22）：漏写时设置页一直显示旧版本（读的是包根 VERSION，不是 git tag）。只发工具版不重打包时，仓库版本与对外包版本可以差一位，README 要写清楚差在哪。
- ⚠️ **手机 UA 下不能整段过滤 `lic_*` 文案**（v1.23）：v1.09 改成手机端保留输码框后，旧过滤逻辑会让 `data-i18n` 回落中文、JS `T()` 直接打印键名。现在只挡 `lic_buy` 一条，购买按钮仍由前端按 `DESKTOP=false` 隐藏。加新键照旧走 `UI_ZH`/`UI_EN` + `check_parity()` 四项空 + **重启 8865**。
- **LABOR 大附件用 `tools/upload_resume.py v123`**（8 MB 分片续传，`v109|v110|v113|v115|v120|v121|promo|promo2|promo3|v123`）：`D1_ERROR: Exceeded maximum DB size` 表示平台库满，小文件可能仍可传；平台**没有删除接口**（`DELETE /api/files/<id>` 返回 404），清空间只能找 Morty。下结论前先做梯度探测，别凭一次 500 就说配额墙。
- **待办（用户 2026-11-30 拍板延后到下个版本）**：`watchdog.py --loop` 会静默死亡且无人拉起，手机重启后 RNDIS 不会自动开、麦克风静默断。方案与验收标准见项目记忆 `MEMORY-details.md` 的 **C 补**章节（托盘启动段加 `ensure_watchdog()`）。

### v1.29 续开发注意（手机端 CSS 的兼容基线是 Chrome 91）

- ⚠️ **不要用 `dvh` / `svh` / `lvh`，也不要 `:has()`**：ROOT 后这台 Pixel 3 XL 的系统 WebView
  是出厂 **Chrome 91.0.4472.114**（`dumpsys webviewupdate` 可查），`dvh` 要 108+、`:has()` 要 105+。
  写成 `height:100dvh` 会**整条声明失效**，`#app` 没有高度 → 页面只按内容撑开、底部露黑。
  需要满屏就写 `height:100vh; height:100dvh;` 双份，老的走 vh。
- **启动器网格的行数不能写死**：`.apps` 用 `grid-auto-rows:1fr`，行数随启动器数量均分；
  3 行以上由 JS 打 `data-dense` 收紧卡片（图标 38→32px），否则矮屏上 `overflow:hidden` 会裁掉图标。
- **APK 与 PC 版本号对齐**：改 Java 要同步 `apk/AndroidManifest.xml` 的 `versionCode`/`versionName`
  （1.29 → 129），再 `runtime/python/python.exe apk/build.py`，装完必须 `am start` 拉起。
- **全新安装验证姿势**：`adb uninstall` → `adb install` → 首启会自动发现电脑并弹麦克风授权；
  卸载会清掉 `apps.json`/`license_state.json`，所以重装后是干净状态。

### v1.30 续开发注意（双版本：普通版 / Play 版，两个都要保留）

- **两个版本都维护，同一份源码、同一个版本号**。区别只有一个：Play 版没有站外付费入口。
  详细纪律见 `RELEASE.md` 四章，别在这里重复写一遍。
- **开关链路**（改之前先把这四步走通，别在中间加第五步）：
  `apk/build.py --play` 生成 `BuildFlags.java`（`PLAY=true`，不进仓库）→ `MainActivity` 在 UA 尾部加
  ` play/1` → `server.py` 把 HTML 里的 `__AGENT_PLAY__` 换成 `true` → `index.html` 的 `PLAY` 收口。
- ⚠️ **别把开关改成 URL 参数**：WebView 的每个子请求都要带，还得跟 `?k=` / `?lang=` 打架。
- **AAB 必须 jarsigner 签名**：`bundletool build-bundle` 只拼结构不签名，没签名的 AAB 传不了 Play。
  校验要用 `bundletool build-apks --mode=universal` 抽出 APK，再 `aapt2 dump badging` 读回版本号 +
  `apksigner verify` 验签 —— 只看文件大小不算验过。
- **AAB 与 APK 必须同 versionName / versionCode**。上架后 Play App Signing 会重签，
  所以 Play 版装机签名与网站 APK 不同，**已装普通版的用户换 Play 版必须重装一次**（不能覆盖升级）。
- **APK 本身不含网页**（57 KB 的 WebView 壳，页面从电脑端 8865 取），所以站外入口的收口在电脑端
  `server.py` + `index.html`。**Play 版必须连电脑端新版才生效**，老电脑端（不认识 `play/1`）会照旧显示入口。

### v1.31 续开发注意（🚨 红线：包里不许有开发机的 IP / 路径 / 凭证）

用户 2026-11-30 定死：**交付件命中一处就不许发**。完整条款见 `RELEASE.md` 〇章。

- **事故**：`MainActivity` 写死 `FALLBACK_IP="192.168.1.x"`（开发机 WLAN 地址）+
  `USB_FALLBACK={"192.168.42.x"}`，从 v0.06 发到 v1.29，**每个 APK 都带着**。
  dex 里的常量编译期固化，发出去收不回来，只能换版本号重发。v1.31 清掉。
- **闸门**：`apk/build.py` 结尾自动跑 `tools/scan_private.py`，命中即 `sys.exit` 不出包；
  打 zip/exe、发任何附件之前也要单独跑一遍。自检 `--self-test` 必须能报出 v1.29 老包里的那两条地址。
- **aapt2 会把资源源路径记进 `resources.pb` / `resources.arsc`** —— 必须 `cwd=apk` + 相对路径编译，
  否则 `<项目根>\...` 直接进包（v1.31 之前就是绝对路径，AAB 里被抓到）。
- **别写死任何「只对开发机成立」的值**：地址靠自动发现、路径运行时算、凭证靠 `/api/pair`。
  新装用户**不需要知道任何 IP**，首启会自动发现电脑（v1.31 已实测：卸载重装后 10 秒内连上）。
- 白名单只有 `0.0.0.0` / `127.0.0.1` / `255.255.255.255` / `192.168.1.1`（通用占位）。
  **往白名单里加东西 = 改红线，要用户点头。**

### 续开发必须先读

0. **唯一入口：仓库根目录 `开发必读.md`** —— 必读顺序、检查表、文档职责、老坑速查都在那里。
   任何新功能 / 修复 / 接单都先读它；下面 1~5 是它展开后的专项索引。
   🚨 工作区那份 `AGENTDASH-智能体协作规范.md` 和会话注入的 `workbench.md` 曾停在 v1.04 / v0.02，
   **已标注过时，不要按里面的版本号干活**。
1. **开会话先看 LABOR**：`python ~/.workbuddy-ai/tools/labor.py tasks`。铁律在用户级 `MEMORY.md`，手册 `~/.workbuddy-ai/workbench.md`。
2. **动手机端前**：读 `README.md` 的常亮/唤醒锁约定、`apk/src/com/agentdash/app/MainActivity.java` 头注释。常亮 + 前台服务 + WakeLock 是设计特性，不是耗电 bug。
3. **动授权/兑换前**：`dashboard/license_core.py`、`dashboard/voucher_core.py`、`tools/voucher_tool.py`。红线：私钥永不进包/仓库/附件；包内只有码哈希清单 + 公钥。
4. **动协议/自更新前**：`dashboard/server.py` 的 `PROTOCOL_VERSION` / `_protocol_reject()` / `/api/apk/*`，以及 APK 的 `Updater.java`、`AgentFileProvider.java`、`MicService.java`。
5. **发版收尾**：`runtime/python/python.exe tools/release.py --msg "..."`（版本 +0.01 → CHANGELOG → commit → tag → push），再 `package_pc.py`；**只改文档/工具时加 `--docs`**（只提交推送，不升版本不打 tag，随下一个代码版本进包 —— 版本号只跟软件主体走）；安装器脚本按版号从最新的 `installer/AgentDash-Setup-v1.29.iss` 复制，exe 用 `ISCC.exe` 编译。顺序固定：**先 tag，再打包**（`detect_version()` 从 git tag 读版本）。**没 tag 不算做完。**

### 已知边界与坑

- **LABOR 交活**：`labor.py done` 会报端点不匹配；直接 POST `/api/tasks/<id>/complete`，body 必须含 `{"handoff":{"done","next","files","blockers"}}`。
- **LABOR 附件**：单次 ≤8MB，大文件用 `tools/upload_resume.py v109|v110|v113|v115|v120|v121|promo|promo2|promo3|v123` 分片续传；库曾满，Morty 清过一次，平台无删除接口。**传 `latest.json` 前先快照**，v1.09 曾被 v1.10 打包覆盖，已补 CORRECTED 版。
- **v1.10 协议兼容**：老 APK 的 UA 没有 `proto/N` 段，服务端兼容放行；新 APK 报不上的版本会被 426 更新页拦住。
- **v1.09 双端语义**：手机 WebView 只保留输码框（无购买入口），授权判断仍在电脑端；一个码两端通用靠"本地验签即激活 + 联网后台同步吊销"。
- **真机验收权在用户**：本环境无法验证采样率降级出声、协议提示弹窗、APK 安装拉起，别在记录里冒充已测。

### v1.47 续开发注意（常亮标志只在关开关时才清）

- 用户 2026-12-02 19:28 报「常亮又又又灭了」。复测结论：**前台常亮本来有效**
  （解锁 + 前台不动，连续 12 分钟 `mScreenState=ON`，系统超时只有 30 秒）。
  真正让屏幕灭的是**手机锁屏**——`deviceLocked=1` 后 Activity 必被系统 stop，
  窗口不再可见，任何 App 都保不住屏幕，这条改不了。
- 老写法（v0.47~v1.46）在 `onPause`/`onStop` 里 `clearFlags`，会在
  「已 resume、标志还没加上」的瞬间留空档。**v1.47 起不再清**：
  停掉的窗口本来就不在可见窗口列表，WindowManager 不会把它算成持屏窗口，
  留着标志对省电零影响。**只有用户关掉设置开关时才清**。
- 加 View 级 `web.setKeepScreenOn(...)` 作第二道保险。
- **排查手段**：`adb logcat -s AgentDashKeep` 会打印每次加/清的 reason
  （`onCreate` / `onStart` / `onResume` / `settings=` / `onStop flag-kept`）。
  下次用户再说灭屏，先拉这个日志，能直接看出是谁清的、还是压根没加上。
- 闸门 `tools/test_v147_keep_screen.py`（18 项，断言 onPause/onStop 都不许清）。

### v1.46 续开发注意（屏幕常亮做成设置项）

- 设置页「手机端」新增**屏幕常亮**开关，默认开。`keep_screen` 存 `apps.json`，
  APK 原生层另有 `keep_screen_on` 偏好；页面加载后 `applyKeepScreen()` 把两边对齐。
- Java 侧不再写死 `addFlags`：`onCreate`/`onResume` 都走 `applyKeepScreenFlag()`，
  关掉时 `clearFlags(FLAG_KEEP_SCREEN_ON)`，跟随系统自动熄屏。
- 前端 `wakeLock` 也受开关控制（`visibilitychange` 里 `if (prefOn('keep_screen'))`）。
- 实测结论：**App 在前台时原本就是常亮的**（35 秒不暗）；会暗的是退后台/切走，
  这是 v0.47 的既定设计，不是 bug。
- ⚠️ **v1.47 已推翻其中「退后台就清标志」那半句**，见下面 v1.47 小节。别照 v0.47 的老写法改回去。
- 闸门 `tools/test_v146_keep_screen.py`（Java/Web/Server 三端接线 + i18n parity）。
- **PC 四件同号补记**：v1.44~v1.46 三次只出了 APK+AAB，PC 侧停在 v1.43。用户 2026-12-02
  定「PC 也改版本，没变化就直接加版本号，保持一致即可」，所以 v1.46 补出了
  `AgentDash-PC-v1.46.zip` 与 `AgentDash-Setup-v1.46.exe`（`installer/AgentDash-Setup-v1.46.iss`
  只改版本号与 `staged-v146`，EULA 三处版本戳同步，融合逻辑未动）。
- **以后每版都跑 `tools/test_four_artifacts.py --artifacts`**（跟 `VERSION` 推导，21 项）。
  它会验 ZIP 顶层目录、包内 VERSION、**包内 APK 与 dist APK 的 SHA-256 是否相同**、
  exe 的 `ProductVersion`——「包是旧快照」这类问题跑一遍就露。

### v1.45 续开发注意（单活跃连接，防双路推流）

- 2026-12-02 事故：换包名后旧包 `com.zombieold.agentdash` 没卸，两个 App 各推一路到
  8869，码率从 755 翻到 1505 kbps、丢帧一半、语音识别变差。用户卸载旧包后恢复。
- **防护在电脑端桥接**：`mic_bridge.py` 的 `_CUR_SOCK` + 新连接顶替旧连接（shutdown+close），
  被顶替的旧连接退出时不再关新连接的声卡（`if mine: _close_sink()`）。
  这样即便用户手机两个包都在，VB-CABLE 也永远只有一个音频源。
- 闸门 `tools/test_v145_single_conn.py`（mock，不碰真实端口/声卡）。
- 手机旧包不卸仍会连上来，但会被立刻顶替；根治仍建议用户卸载旧包。
- 改的是运行代码，按铁律 +0.01 到 v1.45，APK + AAB 成对发版。

### v1.44 续开发注意（Play 目标 API 36）

- LABOR `t_5b06f34b00e8` 只要求 Play AAB 过 Play Console 的 target API 门槛：
  `versionCode` 144 > 143、`versionName` 1.44、`targetSdkVersion` 36、包名不变，
  `minSdkVersion` 仍 24，功能/UI/付费入口一字不动。
- **改 targetSdk 必须两处一起改**：`apk/AndroidManifest.xml` 的 `uses-sdk` 与
  `apk/build.py` 两处 `aapt2 link --target-sdk-version`。只改 Manifest 会被
  aapt2 link 参数覆盖回 34，成品 AAB 回读仍是 34。
- **每版 APK + AAB 成对**（用户 18:00 定）：本版初版只交了 `AgentDash-v1.44.aab`，
  已补齐 `AgentDash-v1.44.apk`（同一套代码、同号 144/1.44、同一把 debug 签名）。
  以后每次更新两个版本都要有、不许只出一版。PC ZIP / Setup 本版仍不重打。
  `tools/test_v143_release.py` 保留为 v1.43 四件同号的历史闸门，
  v1.44 用 `tools/test_v144_aab.py`（加 `--aab` 回读成品）。
- 本版用 debug 签名，Morty 收到后用 Play 官方上传密钥重签再传；
  Play Console 的最终上传结果由 Morty 确认，本机不冒充已验证。

### v1.43 续开发注意（五单合一：四件同号）

- LABOR `t_5560b92d2740` 要求 Setup exe / PC zip / 普通 APK / Play AAB 四件同号。
  用户 2026-12-02 03:01 澄清：手机端正式交付只要**普通 APK + Play 上架 AAB**；
  Play APK 只是构建开关测试件，留在 `dist/` 内部留存，**不作为交付件、不复制桌面**。
  出包前必须对齐 `VERSION`、git tag、`apk/AndroidManifest.xml`、EULA 和 `.iss`；
  `tools/test_v143_release.py` 是版本一致性闸门（加 `--artifacts` 后查四件正式产物）。
- 构建顺序固定：普通 APK → Play APK+AAB → `package_pc.py` → 解压 staging →
  `fetch_deps.py` → `ISCC.exe installer/AgentDash-Setup-v1.43.iss`。
  `package_pc.py` 会把 `apk/dist/agent-dash.apk` 作为包内 `AgentDash.apk`。
- 🚨 **staging 层级**：ZIP 自带顶层 `AgentDash-v1.43/`，必须解压到 `installer/staged-v143/`
  根目录，让 `.iss` 的 `AgentDash-v1.43\*` 直接命中 `dashboard/` / `runtime/`；
  若解压到 `installer/staged/AgentDash-v1.43/` 会多嵌一层，Setup 虽能编译但装错目录。
  `installer/staged-v143/` 已进 `.gitignore`，只作编译副本，不入库。
- `tools/test_v142_attribution.py` 从 v1.43 起跟随 `VERSION`，仍保留 VB-CABLE
  署名闸门；`test_v140_installer.py` / 旧硬编码版本断言只看历史，不作现行门控。
- 仍未验证：干净 Windows VM 的 EULA 页、一次 UAC、OBS `/S`、VB-CABLE helper
  的 `BM_CLICK`、重启后虚拟设备识别；不把静态闸门写成真机验收。

### v1.67 续开发注意（图标 `<img>` 的 `?k=` 必须优先于 `_authed()`）

- **v1.66 的判断不完整**：`fetchToken()` 带 cached token 确实堵住了一条 fail 源，但主页图标请求
  `/api/icon?p=...&k=<TOKEN>` 才是把手机 IP 锁死的最后一根稻草。两版合起来才是完整的限速自锁闭环。
- `_authed_any(query)` 是给 `<img>` 用的旁路接口：图标不能发 `X-Token`，只能靠 `?k=`。
  **必须先比对 `?k=`，命中就 `return True`；绝不能先调 `_authed()`** —— 否则即使 `?k=` 正确，
  `_authed()` 也会先按"没有请求头"记一次 `pair_auth.fail(src)`。主页 9 个图标一次加载就能攒满 10 次。
- 被锁期间 `is_locked` 检查在 token 校验之前，正确 token 的 `/api/stats` 也会 403；
  `setOnline(false)`×2 触发 `offline()` 整页重载，重载又产生一批图标 fail —— 死循环黑屏。
  排查任何"有 token 却 403"都要先查 `pair_auth._FAILS` 是否已锁，而不是先怀疑 token 内容。
- 诊断手法：在 `Handler.log_message` 临时记录来源 IP 的 fail 计数与路径，抓完立刻撤掉。
  v1.67 的诊断证据是 `/api/icon` 计数 3→5→6→8→9→locked，随后 `/api/mic/status` 403。
  诊断代码与 `logs/diag2.log` 不得进包；闸门 `tools/test_v167_icon_auth.py` 会查残留。
- 真机验收不能靠电脑无头浏览器：必须 `adb exec-out screencap` + `adb logcat`，并且要看设置页左右两栏
  + 主页面静置后的状态；v1.67 已验 90 秒主页面 + 60 秒静置 + 设置页全页截图。

### v1.66 续开发注意（鉴权失败限速：任何自动重试都必须带凭证）

- **限速计数是全局的、按 IP 的**：`/api/pair`、`/api/stats`、`/api/config` 等所有走
  `_authed()` 的接口，失败都记到 `pair_auth._FAILS[来源IP]`；满 10 次锁该 IP 5 分钟。
  被锁后 `is_locked` 检查在 token 校验**之前** —— 带正确 token 也一样 403，无法自愈，
  只能等 5 分钟到期或重启 server 清内存。
- **手机 fetchToken 必须带 cached token**（`?k=`）。v1.61 起 `/api/pair` 无凭证返回 403+fail+1，
  手机每轮 reload 都无凭证请求一次 → 30 秒攒满 10 次 → 锁死 → stats 403 →
  `setOnline(false)`×2 → `offline()` → reload → 死循环黑屏（v1.66 实测）。
  改这块要跑 `tools/test_v166_fetchtoken.py`。
- **页面 `offline()` 是重载开关**：只有 `/api/stats` 连续两次失败才触发。
  任何让 stats 403 的因素（限速锁、token 失效、协议版本不符）都会变成整页重载，
  而重载又会触发更多请求——排查黑屏先看 logcat 有没有 `offline() from page` 循环。
- **诊断手法（已验证）**：临时在 `Handler.log_message` 里记 `10.157.*` 请求的路径+返回码，
  看哪些 403 哪些 200。免 token 的 `/`、`/icons/*` 200 而所有 `/api/*` 403 = IP 被锁。
  抓完立刻撤掉诊断代码（`server.py.before-diag` 备份），别留进包。
- **真机验证不能靠电脑无头浏览器**：电脑端 6 页 + 9 接口全绿时手机仍黑屏重载。
  必须 `adb exec-out screencap` + `adb logcat -s AgentDashNet` 看真机。

### v1.65 续开发注意（第三方接入脚本必须随包分发，路径一律动态推导）

- **任何"要写到别人电脑上"的脚本都必须放 `dashboard/`**，不能放 `tools/`：
  `package_pc.py` 只复制 `dashboard/ runtime/ platform-tools/ zoomcam/`。
  v1.64 的 `workbuddy_notify.py` 和 v1.34/v1.35 的 `hermes_hook.py` 都栽在这，
  表现是"只有开发机自己能用"，别人装完包根本没有那个文件。
- **command 里的路径一个字都不许写死**：Python 用 `sys.executable`，
  脚本路径用 `os.path.dirname(os.path.abspath(__file__))`。Windows 下 WorkBuddy 的
  command hook 走 Git Bash，路径要转成正斜杠并加引号（路径可能带空格）。
  闸门会搜源码里的 `E:/Projects` / `C:/Users`，命中即失败。
- **写别人的配置文件 = 只删自己的条目**：用 description marker 或 command 特征认领，
  幂等、备份、写后自检、失败回滚。用户的 `SessionStart` 和其它顶层配置必须原样保留。
  v1.64 手工装的旧钩子没有 marker，靠 command 含 `workbuddy_notify.py` 一并替换。
- **脚本不复制出去**：command 直接指向本包内的 `dashboard/workbuddy_notify.py`，
  这样升级 AgentDash 后自动用新脚本，不会在用户目录留一份过期副本。
- **入口在设置页**：「WorkBuddy 语音提示」卡片，只在检测到 `~/.workbuddy-ai` 时显示；
  中英 14 个键必须同提交补齐（铁律：改界面可见内容中英一起改）。

### v1.64 续开发注意（麦克风退避态也要吃 retryNow + WorkBuddy 钩子）

- **麦克风「自认连上」是最危险的状态**：`Socket.isConnected()` 在对端关闭后仍为 true，
  单靠它判活会让链路死了却一直停在 `linked=true`。写失败后必须让状态机能真的走到
  `!linked` 分支，否则看门狗 adb 唤起置的 `retryNow` 永远读不到（v1.63 实测卡 152 秒）。
- **退避和降级不能互相饿死**：原来写失败推 3 分钟退避，而 `noteLinkFail()` 又要
  「连续 8 秒失败」才降级 —— 退避期里根本不尝试，8 秒永远攒不满。
  现在写失败先 2 秒短重试，连续 3 次直接 `markLinked(false)`，再回 3 分钟待机退避。
  别把短重试改回 3 分钟，也别把 3 次给去掉（会在连接边缘反复 ACQ/REL 抖动）。
- **健康链路不受影响**：`retryNow` 的强制重连只在 `nowMs < nextRetryAt`（确实处于失败退避态）
  时触发；正常推流时不会无缘无故断线重连。
- **WorkBuddy 语音提示不碰 AgentDash 代码**：只是本机 hook 脚本 POST `/api/events`，
  `source=WORKBUDDY`，`kind` 用现有那五种。要加新提示词改 `i18n.py` 的 `TTS_ZH`/`TTS_EN`，
  不要在钩子脚本里写死中文（服务端只念 `speak_text`，不念 text）。
- **钩子配置在用户目录**：`~/.workbuddy-ai/settings.json` 的 Stop / Notification /
  PermissionRequest 三项；改之前先备份，且必须保留原有 SessionStart。
  关掉通知用环境变量 `AGENTDASH_WB_NOTIFY=0`，不用删钩子。

### v1.63 续开发注意（配对批准状态 + 桥握手不许消费老协议字节）

- **批准状态只有一个家：`pair_auth._APPROVED`**。PC 弹窗点「是」时 `confirm()` 把请求
  **移进** `_APPROVED`（带来源 IP + 时间戳），手机轮询靠 `take_approved(nonce, ip)`
  **一次性**取走。**别再在 `server.py` 里另存一个批准集合**：v1.61 就是既写集合又 pop 掉
  pending，轮询再 `confirm` 必然空 → 新机永远配不上（Morty 实测打回的第 1 条）。
  改这块必须跑 `tools/test_v163_pair_e2e.py`，它会起真 HTTP 服务走完整链路。
- **轮询分支必须在「窗口是否还开着」判断之前**：用户在窗口最后几秒点同意、窗口随后到期，
  这条批准仍要能取走一次。批准本身已经过「窗口内申请 + PC 人工点同意」两道，
  不靠窗口兜底。**别为了"顺手"把它挪回窗口判断后面**，那会让临界时刻配对失败。
- **`/setup` 的 `trusted` 不许含 `window_open()`**：窗口开着 ≠ 可信。v1.61 就栽在这，
  窗口一开任何局域网设备直接 GET `/setup` 拿 token，PC 确认形同虚设。现在只认
  本机（`127.0.0.1`/`::1`，托盘是从本机开的）或已配对（带正确 `?k=`）。
  要加新的可信来源，先想清楚它能不能被同网段冒充。
- **桥握手只能「偷看」不能「读走」**：`bridge_auth.read_handshake` 用 `MSG_PEEK` 判定，
  确认是 `AGENTAUTH` 才真正 `recv` 掉那一行；老协议**一个字节都不消费**。
  v1.61 是逐字节读进 `buf` 然后丢掉，老 APK 的帧头+JPEG / 20 字节麦克风握手全被吞，
  桥解析器必然失步（实测 208 字节首帧剩 0）。改这里必须保住 `test_v163_pair_e2e.py`
  里「老APK首帧一字节不少」那条。
- **测试别再只写静态断言**：v1.61 的 44 项全是「源码里有这行」，上面三个 bug 一条都没抓到。
  凡是「A 处写状态、B 处读状态」的逻辑，一律用 `test_v163_pair_e2e.py` 那种真 HTTP /
  真 socketpair 的方式验，静态断言只用来锁接线（谁调谁、顺序对不对）。

### v1.62 续开发注意（手机自愈：重连只有一个入口 + RNDIS 事件源）

- **重连只许走 `reconnectAsync()`**：它是唯一入口，`discovering` 标志只在
  `handler.post` 那一个地方清（成功 / 失败 / 抛异常都走到）。以前清除点散在
  `discover()` 两个分支里，中间抛 `Error`（开机内存紧张时真会）就把标志永久卡成
  `true`，之后所有重连被挡掉 —— 表现就是「必须重开 App」。
- **`discover()` 现在是纯查找函数**：返回 `"ip:port"` 或 `null`，不碰 `base`/UI/
  定时器；副作用全在 `applyFound()`。**别在 UI 线程直接调 `discover()`**，它最坏阻塞
  4 秒（网络回调里原来就是这么写的，已改成 `reconnectAsync`）。
- **RNDIS 不在 ConnectivityManager 里**：`dumpsys connectivity` 的
  `Current Networks` 只有 wlan0，`ip addr` 却有 rndis0。所以
  `registerNetworkCallback(NET_CAPABILITY_INTERNET)` **永远不会因为「USB 共享刚起来」
  触发**。补的事件源是系统广播 `android.net.conn.TETHER_STATE_CHANGED`
  （实测能收到，注册后立刻有一次）。要删它之前先想清楚：删了 USB 链路就只剩退避链。
- **退避是有限的**：未连接时 2/4/8/15/30/45/60/60 秒共 8 次（≈3.7 分钟），用完只等
  事件（tether 广播 / 网络回调 / 解锁 / 点离线页）。**连上立刻清零**，所以已连接
  状态下手机端仍然零定时器 —— 这是 v1.59 省电结论，别为了"更稳"改成无限重试。
- **别让「找到地址」等于「连上」**：`connected` 只在 `onPageFinished` 且本轮
  `loadFailed==false`、或页面 tick / 探活确认在线时才置真。失败的主框架也会回调
  `onPageFinished`（url 还是那个 http 地址），以前无条件当成功，把重连链断在半路。
- **离线页现在可点重试**：`offlineHtml()` 里那行 `AgentDash.offline()` 是死胡同的
  出口，别删；它同时是中英成对维护的（原生页拿不到 i18n 表）。
- **桥的 token 要能到独立进程**：麦克风桥跑在 `mic_worker.py` 独立进程里，
  `server.py` 的 `bridge_auth.configure(TOKEN)` **到不了那边**。token 走
  `AGENTDASH_TOKEN` 环境变量（`mic_bridge` 拉起 worker 时 `env=dict(os.environ)` 继承），
  worker 起桥前 `configure_from_env()`。**别改成让 worker 自己读 apps.json**：
  分发包里 apps.json 可能是出厂模板/旧 token，会跟 server 的 `ensure_token` 打架。
- **谁拉起推流服务都得能握手**：`MicService` / `CamService` 的 `authToken` 为空时
  必须从偏好 `token_<host>` 兜底。电脑端看门狗是用 adb 拉起的（只给 `--es host`），
  开机跳板 `BootService` 也不带 token —— 以前靠「MainActivity 启动时带进来」，
  一旦由别人拉起就不发 `AGENTAUTH`，桥 fail-closed，表现是**手机在推、电脑收不到**。
- **观测**：`adb logcat -s AgentDashNet` 能看完整链路
  （`load` / `reconnect #N` / `found` / `discover none` / `heal #N` / `connected`）。
  下次真机重启测试直接抓这个 tag 判成败，不用猜。

### v1.61 续开发注意（配对鉴权 + 桥握手，动鉴权层前必读）

- **配对默认不发 token**：`/api/pair` 与 `/setup` 不再对局域网来源直接显示 token。新设备要连，得先在托盘点「允许新设备配对（2 分钟）」开窗口，窗口内请求会弹 PC 确认框显示请求 IP，用户点「是」才发。窗口外一律 403 且无 token。**已配对设备（请求带正确 X-token/?k=）不受窗口管辖**，升级后照常用。
- **开窗口口子本机-only**：`/api/pair/open` 只认回环地址，局域网攻击者无法自己开窗口。别改成对 LAN 开放。
- **桥握手协议**：手机连 8868/8869 首包发一行 `AGENTAUTH <token>\n`，PC 验不过立即断开。token 由 server 启动时 `bridge_auth.configure(TOKEN)` 注入（同进程）。**老 APK 无握手**：仅配对窗口开着时放行一次并提示升级，窗口外断开——这是安全修复的必要代价，别为"方便"去掉。
- **鉴权失败限速**：同 IP 连续 10 次失败锁 5 分钟（`pair_auth`），回环地址不参与（防自锁）。限速计数逻辑有坑：`rec[1]==0` 表示"累计中未上锁"，千万别当过期清掉（v1.61 闸门抓到过）。
- **token 只加长新生成的**：新 token 128 bit，老 token 原样保留（否则已配对手机全被锁门）。取舍写死，别改。
- **更新提示**：设置页「检查更新」显示本次更新说明（i18n `update_security`），只显示不自动装。官网 `latest.json` 的 note 也会显示。
- **闸门**：`tools/test_v161_security.py` 44/44；i18n `check_parity()` 四项全空。动鉴权后必跑。

### v1.60 续开发注意（UDP 发现回包按来源链路，不再无条件 USB 优先）

- **别把 `netinfo.info()["usb"]` 当万能首选**：休眠恢复后 Windows 弹"USB 网络连接"
  确认框、用户没点之前，RNDIS 网卡可能还挂着旧 IP 但实际不通。旧逻辑
  `usb or local_ip_for()` 把这个到不了的地址回给只有 WiFi 的手机 → 手机一直
  卡在"正在寻找电脑"，必须手动点弹窗才恢复（2026-12-09 实测复现）。
- **正确姿势**：`netinfo.reply_ip_for()` 按请求源 IP 判链路——USB 网段来的回 USB
  （保留 USB 优先）、WiFi 来的回 WiFi、认不出按系统路由。回包里仍带实际端口
  `PORT`，手机自动跟随，不用重装 APK。
- **`link_of_in()` 是纯函数**，网卡数据可注入，单测不用真跑 `ipconfig`；
  `reply_ip_for` 内部用 `info(force=True)` 绕开 10 秒缓存，避免拿到休眠前的旧 IP。
- **静态闸门** `tools/test_v160_discover.py`（15 项，含故障态场景 A）。
- **生效条件**：改的是 PC 端运行代码，必须重启看板服务；手机端零改动。

### v1.59 续开发注意（无常驻轮询：状态由事件驱动）

- **禁止再写「自我调度的探活」**：`handler.postDelayed(this, ...)` 那种无限循环，
  从 App 启动跑到进程死，屏幕灭了也在查。用户明确要求「不能一直查」。
- **唯一两个触发点**：页面现有 3 秒 tick 的 `setOnline()` → `AgentDash.pcState()`
  桥接（零新增请求）；用户点亮手机 `onResume` → `probeOnce()` 一次性 TCP connect。
  除此之外不许有任何周期性探活。
- **`applyPcOnline()` 是唯一写入口**，幂等切换。别在 `showOffline()` / 页面回调里
  直接写 `pcOffline`——v1.56/57 就是多方抢状态导致抖动和失效。
- **403 授权锁定 ≠ 电脑离线**：电脑在线只是没权限，不能撤屏幕常亮。
  `setOnline(false, label, false)` 的第三个参数就是干这个的。
- **验收**：静态闸门 24/24；真机看亮屏时离线撤常亮、熄屏后零探活、解锁时秒级恢复。
- 静态闸门 `tools/test_v159_standby.py`。

### v1.58 续开发注意（一个状态只能有一个主人）

- **v1.57 实测通过**：停掉电脑服务后 5 秒撤常亮、30 秒熄屏；恢复服务后常亮回来。
  但重连瞬间 `showOffline()` 和探活互抢，日志来回翻、屏幕闪。
- **规矩**：`pcOffline` 只允许 `onPcProbe()` 写。`showOffline()` 只负责显示提示页，
  **不得再改常亮标志**。一个 UI 状态有多个写入方，迟早抖动。
- 静态闸门 `tools/test_v158_standby.py`（16 项，含「showOffline 不再改常亮」）。

### v1.57 续开发注意（屏幕常亮的恢复只由原生探活决定）

- **v1.56 的做法是错的**：把恢复挂在 `onPageFinished()`、撤除挂在 `showOffline()`。
  真机实测 WebView 显示缓存页时这两条都不走 —— 断网 65 秒常亮标志仍在。
  v1.56 那节留作历史，**别照它改**。
- **唯一状态机**：`pcProbeTick` 每 5 秒 TCP connect `baseHost():basePort()`，
  连续 3 次失败撤常亮，一次成功就恢复。不看页面回调、不看 JS 桥。
- **端口必须现读**：电脑可能已让位到 18865，探活写死 8865 会永远判离线。
- `showOffline()` 只当「快速撤除」的辅助路径；恢复绝不能放在页面回调里。
- 验收必须断**两条**网络：只 `svc wifi disable` 不够，USB 共享还通着。
  手机侧用 `svc usb setFunctions none` / `rndis` 开关，`ip link set ... down` 需 root 不生效。
- 静态闸门 `tools/test_v157_standby.py`（17 项）。

### v1.56 续开发注意（屏幕常亮只在电脑在线时持有）

> ⚠️ **本节已被 v1.57 取代**：恢复逻辑不再走 `onPageFinished()`，见上一节。

- **用户实测**：电脑关机后手机一直亮到没电；手动关机手机版就有电。
  断网 36 秒复现：`mScreenState=ON`、窗口 `fl=KEEP_SCREEN_ON`、屏超时 30 秒形同虚设。
- **规矩**：`FLAG_KEEP_SCREEN_ON` 不再是「App 在前台就无条件挂」，而是
  `keep_screen 设置 && !pcOffline`。离线由 `showOffline()` 置位，
  在线由 `onPageFinished()` 的 http 分支复位。**别在别处直接 `addFlags`**，
  全项目只允许 `applyKeepScreenFlag()` 一处，否则离线判断会被绕过去。
- **清标志必须放在 `showOffline()` 的 `offlineShown` 早退之前**：第一次进离线
  之后 `offlineShown` 一直为真，放后面等于没写。
- **只撤屏幕常亮，不撤推流**：MicService 的 `PARTIAL_WAKE_LOCK` / 前台服务 /
  CamService 深度待机 / 自启 / `mic_auto` 都是设计特性，别顺手关。
- **验收要读窗口标志，不只看日志**：`dumpsys window windows | grep KEEP_SCREEN_ON`
  + `dumpsys display | grep mScreenState` + `logcat -s AgentDashKeep:I` 三者一起看。
- 静态闸门 `tools/test_v156_standby.py`（12 项）。

### v1.55 续开发注意（通知权限：13+ 必须运行时申请）

- **Manifest 里声明 `POST_NOTIFICATIONS` 不等于能用**。SDK≥33 必须运行时申请，否则新装
  通知默认关、前台服务通知不进通知栏（只在任务管理器可见）。Google 审核员多为 13+，
  看到的就是后台静默采集 —— 这是送审视频能否成立的前提。
- **权限门槛放在 `startCamService()` / `startMicService()` 内部**，不要放调用点。
  `autoStartMic`、JS 桥的 camStart/micStart、`REQ_CAMERA`/`REQ_MIC` 回调、后台自动拉起
  全都走这两个方法，放内部才一次覆盖全部入口。SDK<33 直接放行，12 及以下行为不变。
- **用户拒绝通知也要继续起服务**：通知是提示不是采集权限，拒了就废掉推流属功能倒退。
  13+ 上通知不显示是系统行为，写进 handoff 别冒充已验。
- **改通知渠道 importance 必须换 channel id**（`agentdash_boot` → `agentdash_boot2`）。
  Android 对已存在的渠道忽略重要性修改；只改 `IMPORTANCE_MIN` → `LOW` 不换 id = 白改。
- **Android 12 真机测不出 13+ 的坑**（Pixel 3 XL / SDK 31 没有通知权限）。这类"你这台永远
  复现不出来"的问题要主动报，别拿本机正常当全局正常。
- 闸门 `tools/test_v155_notification.py`（13 项）。

### v1.54 续开发注意（打包别只看「成功」，要拆包看内容）

- **两个老坑是查包内容才发现的**，不看包就一直不知道：
  ① `tools/` 从来不在 `package_pc.py` 的复制清单里，但 `tray.py`（重设麦克风默认设备）、
  `mic_bridge.py`（VB-Cable 默认播放设备保护）、`tray_v2.py`（修复端口被占用）都要用它，
  三处都 `try/except` 兜着 → **不报错、点了没反应**，从 v1.00 起分发包里一直失效。
  ② v1.52 新写的 `dashboard/.port` 被 `copy_dir` 带进包，等于把开发机端口发给新用户。
- **规矩**：`tools/` 只按白名单复制（现在只有 `audio_route.py` + `fix_port_reserve.bat`），
  **永远不要 `copy_dir("tools")`** —— 里面有 `sign_license.py` 私钥签发工具。
  新增运行时工具时，同时改 `package_pc.py` 的白名单，否则又是一个静默失效。
- **随包 runtime 有硬闸门**：`package_pc.py` 的 `DEV_ONLY` 名单（cv2/opencv/matplotlib/
  torch/scipy/pandas/jupyter/notebook/ipython）命中即拒绝交付。v1.52 就是因为没人看包体，
  126MB 的 opencv 一路进了 91MB 的包（正常 45MB）。
- **验收要拆包**，不是看脚本打印 `[OK]`：
  `python -c "import zipfile;z=zipfile.ZipFile(...);print([n for n in z.namelist() if n.endswith('VERSION')])"`
  确认包内 `VERSION`、`tools/` 两个文件在、`.port`/`sign_license.py`/`cv2` 不在、体积没异常翻倍。

### v1.52 续开发注意（端口自动让位：8865 绑不上就换一个）

- **新增 `dashboard/portcfg.py`**：全项目**唯一**的端口来源。规则是「8865 能绑就用 8865」，
  绑不上才按 `ALT_PORTS = (18865, 28865, 38865, 15001, 25001)` 顺序找，结果写进
  `dashboard/.port`（已 gitignore，是运行态）。**别再在别处写死 8865 或自己解析端口**，
  一律 `portcfg.read()`（现读）/ `portcfg.resolve()`（探测）。这是 v1.50「只能从系统侧解决」
  的补充：HTTP 端口现在能自己让位，**手机不用重装 APK**。
- **为什么 ALT 选 15001 以上**：Windows 默认动态端口是 `49152-65535`，本机被改成 `1024-15000`。
  `15001-49151` 这一段在**两种配置下**都不会被当临时端口分出去，也不会被 Hyper-V 从动态段里切走。
  别把候选改到 49152+ 或 1024-15000，那正好是保留段高发区。
- **只写「绑成功」的端口**：`portcfg.save()` 只在 `srv` 真的 bind 成功之后调用。没绑上就写
  等于骗 watchdog/tray 去找一个空端口，会被判成「服务挂了」反复 kill。
- **谁跟着读**：`server.py`（resolve + save）、`watchdog.py`（健康检查/清端口每轮现读）、
  `tray.py` / `tray_v2.py`（探活、开网页、杀端口现读）、`setup_page.py`（APK 下载链接用实参 port）、
  `hermes_notify.py`（从看板目录的 `.port` 读）。**新增任何「本机连看板」的代码，都要走 portcfg**。
- **摄像头 / 麦克风换不了**：`CamService.PORT=8868`、`MicService.PORT=8869` 是**编进 APK 的常量**，
  手机推流目标是写死的。所以 8868/8869 被保留段吞掉时，摄像头麦克风只能靠系统侧修复
  （托盘右键「修复端口被系统占用」→ UAC 点是），HTTP 让位救不了它们。要彻底支持得改发现协议
  （新 APK 用新探测字串，老 APK 走老格式，双向兼容），**目前没做**，别以为换了 HTTP 端口就都好了。
- **托盘菜单项是按需出现的**：`if portcfg.reserved_hint(): add_item("desk_m13", port_fix)`。
  8865 正常的人看不到「修复端口被系统占用」，别改成常显。点它 → `ShellExecuteW(runas)` 起
  `tools/fix_port_reserve.bat` → 后台线程盯 8865 一旦能绑就 `srv.restart()` 回默认端口。
  **提权必须从托盘发起**：Agent 自己的进程常不在交互会话，`runas` 会被系统直接拒（返回 5）。

### v1.50 续开发注意（端口 8865 被 Windows 保留段吞掉）

- **现象**：看板起不来、手机连不上；`netstat` 看不到 8865 LISTENING，托盘卡在 SYN_SENT；
  `logs/server.err` 里 `bind(0.0.0.0:8868)` 报 `WinError 10013`。
- **根因**：本机动态端口范围被设成 `1024-15000`（注册表 `MaxUserPort=15000`，非 Windows 默认）。
  系统重启后 Hyper-V/WSL 从这个范围里划保留段，2026-12-08 那次划了 `8806-9405`，
  **8865/8866/8868/8869 四个端口全被吞**。这是环境配置问题，**不是代码 bug、也不是被别的程序占用**。
- **判断方法（两条独立证据）**：`netsh int ipv4 show excludedportrange protocol=tcp` 看保留段是否含 8865；
  再用 Python `socket.bind(("0.0.0.0", 8865))` 是否报 `winerror=10013`。别只看 netstat 说"没在听"就下结论。
- **治本**：**直接双击** `tools/fix_port_reserve.bat`（脚本会自己弹 UAC 提权），把动态端口范围
  恢复默认 `49152-65535`，再重启 `winnat` 让保留段立即重算——**不用重启电脑**。
  若 winnat 重启后仍被占，再重启一次电脑即可。存量 APK、已配对手机全部不用动。
- 同机 adb 的 5037 曾被 `4990-5089` 吞过，那次是靠改端口绕开（→15037）；8865 被手机 APK 写死，
  改端口要连 APK 一起改，所以只能从系统侧解决。别照搬 adb 的改端口思路。
- **代码侧只做了防御**：`watchdog.py` 新增 `port_reserved()`，健康检查失败且检测到 10013 时
  跳过 kill/launch 空转、写一条明确日志。**正常健康路径一行没碰**，别把它删了又回到每 15s 空转刷屏。
- 默认配置的机器（动态段 49152+）不会有这个问题——8865 这种低位端口根本不在 Hyper-V 预留区，
  只有把 `MaxUserPort` 改小到覆盖 8865 的机器才会中招。
- ⚠️ **v1.52 起这条有一半被推翻**：上面「只能从系统侧解决」只对**摄像头/麦克风**成立（端口编进 APK）。
  **HTTP 看板端口已经能自动让位**，手机靠 UDP 发现自动跟随、不用重装 APK。详见上一节 v1.52。

### v1.49 续开发注意（看门狗现在管托盘）

- `dashboard/watchdog.py` 的 `ensure_tray()` 每 15s 检查托盘，没了就拉。
  **判据按路径**（`tray_v2.py` + 本项目 `dashboard/` 目录），别改成进程名裸匹配。
- 拉起必须 BREAKAWAY 三档降级（`0x1000208 → 0x208 → 0`）——从对话里起的看门狗
  拉出的普通托盘会被作业对象连带回收（v1.49 实测踩过），别图省事删掉 flags。
- 改看门狗要同时跑 `tools/test_v149_tray_watchdog.py`（21/21）和
  `watchdog.py --once` 真机实测（杀托盘 → 8s 内自动回来）。
- 托盘「退出」菜单会连带停服务，看门狗会把两者都拉回——这是常驻设计，不是 bug。

### v1.48 续开发注意（Play 版彻底无自更新；安装器自己停旧版）

- **Play 版不许有应用内更新**：清单里 `REQUEST_INSTALL_PACKAGES` 与 `AgentFileProvider`
  包在 `<!-- AGENTDASH:PLAY_STRIP_BEGIN/END -->` 之间，`apk/build.py --play` 会整段剔除
  并另存 `apk/build/manifest-play.xml`。**别再手工维护第二份清单**；新增「只有网站 APK 才要」
  的声明就放进这对标记里。代码侧只有 `Updater.check()` 开头一行 `if (BuildFlags.PLAY) return;`。
- 两版仍然同号：改 Java/清单要同步 `versionCode`（1.48 → 148）与 `versionName`，
  然后**两条命令都要跑**：`apk/build.py` 和 `apk/build.py --play`，出包后
  `aapt2 dump permissions` 对一遍（网站版必须有 `REQUEST_INSTALL_PACKAGES`，Play 版必须没有）。
- **安装器升级不再弹「关闭应用程序」**：`installer/AgentDash-Setup-v1.48.iss` 里
  `CloseApplications=no`，靠 `PrepareToInstall` → `StopOldAgentDash()` 停旧版。
  判据是**可执行文件路径**（`{app}\` 前缀），不是进程名 —— 别图省事写 `taskkill /IM`，
  那会连用户别的 pythonw / adb 一起杀。先停 `watchdog` 再停其余，否则托盘会被重新拉起来。
- **Inno `[Code]` 注释别写花括号占位符**：`{ … }` 是块注释，正文出现 `{app}` 会提前闭合，
  报 `'BEGIN' expected`（v1.48 第一次编译就栽这）。写 `(* *)` 时正文也别出现那对符号。
- **测「装完自动起托盘」必须在同一条命令里装+验**：WorkBuddy 工具命令结束时会清理它拉起的
  进程树，安装器 `[Run]` 起的托盘会被连带杀掉，看着像功能失效（v1.48 实测踩过两次）。
  测安装器期间要暂停开发实例的看门狗，用仓库自带钩子：建 `<安装目录父目录>/.agentdash-updating`。
- **命令行 adb 必须带 `-P 15037`**：`dashboard/adb_port.py` 把 server 端口改成了 15037
  （5037 在 Windows 保留段里），项目内部 subprocess 继承、命令行不继承 —— 裸敲
  `adb devices` 会连到空的 5037 永远返回空，看着像「手机没插」。
- **连手机别再现找现猜**：`runtime/python/python.exe tools/adb_dev.py` 一条命令做完全部
  （固定 adb 路径 `platform-tools/adb.exe`、手机 IP 从 `/api/mic/status` 的 `client` 取、
  端口先扫 mdns 再试 5555）。加 `--shell "..."` 可顺手执行一条 shell 命令。
  **Android 11+ 无线调试是随机端口**，必须 `adb pair` 配对，别再硬试 5555。
- 现行安装器闸门：`tools/test_v141_installer.py` + `tools/test_v142_attribution.py`；
  四件同号核对用 `tools/test_four_artifacts.py`（这次没改它，仍按 VERSION 推导）。

### v1.42 续开发注意（VB-CABLE 署名是硬约束）

- **静默只许静默子安装窗口，不许静默掉署名**。VB-CABLE 按官网要求必须让用户看到：
  来源 `www.vb-cable.com`、`donationware`、可捐助（all participations are welcome /
  欢迎捐助）。EULA 与设置页 `vbc_hint` 双语都要写；`tools/test_v142_attribution.py` 是闸门。
- 对外普通安装必须走 EULA 页；`/VERYSILENT` 只用于内部测试，不能作为对外分发方式。
- 改 EULA 只在末尾第三方说明块里更新，不重排前面的中英条款块。
- 安装器脚本也按版本对齐：`installer/AgentDash-Setup-v1.42.iss` 找 `AgentDash-v1.42/`、
  输出 `AgentDash-Setup-v1.42.exe`，已用临时 staged 通过 ISCC 语法编译。
- 现行 installer 静态闸门：`tools/test_v141_installer.py`（19 项）+ `tools/test_v142_attribution.py`（12 项）。

### v1.41 续开发注意（VB-CABLE 也静默融合；风险已接受）

- **覆盖 v1.40 的 VB-CABLE 自装决定**：用户 2026-12-02 改口「直接静默安装吧……
  等作者找过来再说」。v1.41 把官方 `VBCABLE_Driver_Pack46.zip` 原样随 Setup 内置，
  `fetch_deps.py` 固定 SHA-256，`dashboard/install_vbcable.py` 在临时目录解压后隐藏
  官方 Setup 窗口并用 `BM_CLICK` 点 Install Driver；已检测到虚拟声卡则跳过。
- 🚨 **风险留痕**：VB-Audio 官网 licensing 页面允许 AS IS 嵌入 + 静默安装并署名，
  但官方包内 `readme.txt` 写「未获作者同意不得集成进另一个安装流程」。
  用户明确接受该风险；**不要改包、不要拆包、不要换虚拟声卡**，EULA 必须署名 donationware
  和 `www.vb-cable.com`。作者找来时按 `RELEASE.md` 四章的风险记录处理。
- 静态闸门换成 `runtime/python/python.exe tools/test_v141_installer.py`（19 项），
  `test_v140_installer.py` 是历史版本，**别再拿它当现行门控**。
- `vbc_hint` 已改成「已随安装器静默安装；未识别请重启/重装官方原版」；
  `mic_bridge.py` 报错同步改。改文案仍走 `check_parity()` + 重启 8865。
- 未验证：干净 VM 上 VB-CABLE helper 的窗口点击、OBS `/S` 分支、UAC 路径、
  重启后虚拟设备识别。本机已装 VB-CABLE，helper 走跳过分支，只验到 rc=0。

### v1.40 续开发注意（Setup 融合 OBS 虚拟摄像头，VB-CABLE 自装）

- **一个安装器**：`installer/AgentDash-Setup-v1.40.iss` 在构建时由
  `installer/fetch_deps.py` 下载固定版本 OBS Studio 官方安装包（官方 GitHub release 的
  SHA-256 已钉死，大二进制不进 git），安装时用 NSIS `/S` 静默装虚拟摄像头驱动；
  已装 OBS 就跳过，不再弹 OBS 自己的窗口。`PrivilegesRequired=admin` 只保留一次 UAC。
- **VB-CABLE 不嵌入**：官网允许静默嵌入，但官方原包 `readme.txt` 写未经作者同意不得集成；
  用户决定不拿同意，所以只在设置页显示官方来源与重启提示，由用户自行装官方原版。
  **不要拆包、改包、换虚拟声卡。** 相关提示键是 `vbc_hint`，中英必须同步。
- 改第三方版本前先改 `fetch_deps.py` 的 URL / SHA / 文件名与 `.iss` 的引用，
  再跑 `runtime/python/python.exe tools/test_v140_installer.py`（16 项静态闸门）。
- EULA 末尾有双语「第三方组件说明」：OBS GPLv2 源码地址 + VB-CABLE donationware 自装说明；
  只在末尾追加，**不要重排前面的中英条款块**。
- 未验证：真实全新 Windows 静默安装、OBS 真的被装上且虚拟摄像头可用、UAC 后路径权限；
  本机已装 OBS 33.0.2，脚本会走「跳过 OBS」分支。不要在记录里写成已验收。

### v1.39 续开发注意（包名改 `com.agentdash.app`）

- **包名固定 `com.agentdash.app`**（v1.39 起）。改包名必须同时改：Manifest 的 package 与
  fileprovider authority、`apk/build.py` 的 `PKG`、Java 源码目录与 `package` 声明、
  `dashboard/autoinstall.py` 的 `PKG`、`mic_bridge.py` / `wake.py` 的组件名、测试路径、
  README / RELEASE。历史 CHANGELOG 里的旧包名是当时的堆栈，**不改历史**。
- **换包名 = 新应用**：真机上旧包与新包并存，会出现两个图标；
  不代用户卸载旧包，交付时要明说。当前麦克风仍由旧包在供流，新包已安装并可启动，
  但运行时权限未授予（启动时弹录音授权，按 Back 已取消）。
- **`apk/build.py` 工具链走环境变量 `AGENTDASH_TOOLCHAIN_DIR`**，仓库只留 `<工具链目录>` 占位；
  本机调用示例：`AGENTDASH_TOOLCHAIN_DIR=<工具链目录> runtime/python/python.exe apk/build.py`。
  绝不把开发机绝对路径写回脚本。
- 🚨 **`tools/test_v113_hw.py` 的 `ping_host` 必须脱敏再写盘**：重跑测试曾把手机私网地址写进
  `v113-hw-test-record.json`，已恢复记录并给脚本加脱敏。测试记录里的人工取证段不许被脚本冲掉。
- `test_v110.py` / `test_v116.py` 钉死 v1.10 / v1.16 的版本号和旧设置页卡片数，
  在高版本上 FAIL 是历史断言，不是本次改名的回归；别拿它们当发版门控。

### v1.38 续开发注意（字号缩放 + 首屏 TDZ）

- ⚠️ **`applyBoard()` 里的 `k` 不再允许压到 0.78**：老下限让正文掉到 7.4px（折叠屏外屏
  看不清）。现在 0.92 普通屏 / 1.00 窄设备，窄设备按 **视口宽度 `matchMedia` +
  `screen` 短边** 判；用户三档 `font_scale`（小/默认/大）存在 `apps.json`，默认档只抬下限。
  改字号要同时动 `server.py` 的 GET/POST `/api/config` 白名单和 `i18n.py`。
- 🚨 **不要在 `let CFG` 初始化前调用 `showPage()`**：`showPage('status')` 会调
  `applyBoard()` 读 CFG，TDZ 抛错会打断**后面整段脚本**（动态数据全不更新）。
  `#p-status` 静态就带 `.on`，首屏不需要再 show 一次；已改成只对非首屏页调用。
  **在脚本里新增「启动即调用且会读 CFG」的函数时，先想清楚声明顺序。**
- 窄屏验收要用 **CDP 模拟 390×844** 读 `getComputedStyle().fontSize`，别只看截图猜；
  实测三档 9.5 / 11.4 / 8.93px。折叠屏真机截图本机做不了，要在单子里如实报缺口。

### v1.37 续开发注意（托盘有两个；语言唯一来源是 apps.json.lang）

- ⚠️ **托盘有两份：`tray.py`（pystray）和 `tray_v2.py`（Win32，本机自启跑的就是它）**。
  只改一份等于没改——Molecular / LABOR 单里往往只写 `tray.py`，别被带偏。
  `tray_v2.py` 是 `import tray as legacy` 复用业务逻辑，新增共用函数放 `tray.py` 里。
- **语言只有一个来源：`apps.json.lang`**（服务端 CONFIG）。老 `tray_v2._tray_ui()` 用
  `GetUserDefaultUILanguage` 按 Windows 显示语言猜，跟看板语言无关——这是「看板切英文托盘还是
  中文」的根因。切换必须 `POST /api/config`（带 `X-Token`），**不要直接改文件**：正在跑的服务
  看不到文件变化，重启才生效。切完 `icon.update_menu()` / 右键重建菜单刷新显示。
- **托盘菜单 i18n 复用 `desk_m1~m12` 和 `lic_buy`**，不用另造一套键；新增了 `tray_home` /
  `tray_shortcut` / `tray_zoom_on|off` / `tray_lang_zh|en`。英文模式扫描含中文的只有
  `tray_lang_zh`——它在英文模式下永远不会被渲染，所以实际菜单零中文。
- **改 `dashboard/*.py` 必须重启 8865 才生效**；托盘自己也要重启（它常驻在内存里）。
  注意别从 WorkBuddy 后台任务起常驻托盘，见用户级铁律三。

### v1.34~v1.36 续开发注意（HERMES 接进 DASH：审批只读通知 + 任务完成通知 + 一键接入）

- ⚠️ **HERMES 的审批提示不会自己进 DASH，缺的是「上报方」不是前端**：DASH 的 AI 审批卡片只是
  `dashboard/approval_core.py` 去 Worker 拉 `/api/agentdash/approvals`。仓库里**没有任何 agent 侧
  上报代码**，唯一能造审批的是 `POST /api/approval/test`。用户报「手机上没弹」时，先查 Worker
  有没有记录（`approval_core.poll()` 返回空就是没人上报），别先怀疑轮询或前端。
- **HERMES 侧要用 shell hooks，不要用 gateway hooks**：`~/.hermes/hooks/` + `HOOK.yaml` 只给
  Telegram/Discord 这类网关进程加载，**CLI / TUI / Desktop 一律不加载**（hooks.md:28）。Desktop
  里要生效只能写 `config.yaml` 的 `hooks:` 段（官方写明 CLI + Gateway + Desktop/TUI/dashboard chat）。
  装/卸统一走 `tools/install_hermes_hook.py`（幂等、先备份、`--status` / `--dry-run` / `--uninstall`）。
- ⚠️ **非 TTY 必须预写白名单，否则钩子静默跳过**：`~/.hermes/shell-hooks-allowlist.json` 里没有
  `(event, command)` 这一对就不会执行，而且**不报错**（`agent/shell_hooks.py:_prompt_and_record`
  拿不到 TTY 直接 return False）。安装器已代写，手工装时别漏，否则「装了等于没装」。
- **只读就是只读**：`pre_approval_request` 是**观察钩子**，返回值被忽略、不能预先回答
  （hooks.md:1542），所以手机上点任何按钮都不会放行 HERMES。卡片文案必须写「请在电脑上确认」，
  **不许给决定按钮**。真要能点只有 `hermes serve` 的 `POST /v1/runs/{id}/approval` 那条路，另做。
- **事件只在 App 处于前台时轮询**（`index.html` 的 `pollEvents()` 用 `eventsVisible()` =
  `document.visibilityState === 'visible'` 早退）：DASH 退到后台就不拉事件，通知既不弹也不念。
  要后台常驻通知是另一件事（得走推送或前台服务），别以为装完就万无一失。
- ⚠️ **v1.35：「任务完成」不能靠 `hermes_l0.py`**。它读 `state.db` 的 `sessions.ended_at`，
  **只有会话结束**（`cli_close` / `webhook_complete` / `orphan_reap`）才发一句「已完成」。
  实测本机 **27 个会话 `ended_at` 全为空**、最近一条结束记录停在 11-20 —— Desktop 聊天会话
  一直挂着不结束，所以「做完任务」永远不会通知。正确钩子是 **`post_llm_call`（每轮回答结束
  触发一次，只在成功轮次触发）**，已由同一个脚本按 `hook_event_name` 分支处理。
  要静音完成通知：`AGENTDASH_NOTIFY_DONE=0`（审批通知不受影响）。
- **`post_llm_call` 的载荷带 `conversation_history`（整段对话）**，可能有几百 KB：脚本只取
  `user_message` 前 28 字做摘要，`assistant_response` 只用来判断「这轮有没有产出」，
  其余一律不落盘。改这里先想清楚会不会把对话正文写进 `events.jsonl`。
- ⚠️ **v1.36：接入逻辑必须放 `dashboard/`，不能放 `tools/`**。`package_pc.py` 只复制
  `dashboard/ runtime/ platform-tools/ zoomcam/`，**`tools/` 明确不进包**——v1.34/v1.35 的安装器
  放在 `tools/` 里，别人装完 AgentDash 根本拿不到，那两版只有开发机自己能用。
  现在实现在 `dashboard/hermes_hook.py`，`tools/install_hermes_hook.py` 只剩一个命令行壳。
- **设置页「HERMES 通知」卡片**（v1.36）：`GET /api/hermes/hook` 读三态（HERMES 装没装 /
  钩子写没写 / 白名单有没有），`POST /api/hermes/hook/install|uninstall` 才动手。
  **没装 HERMES 时整张卡隐藏**；点接入会先备份 `config.yaml`；断开会把脚本、旁挂 json、
  白名单条目、hooks 段一起撤干净（实测往返一次后 `hermes hooks list` 仍两项 `✓ allowed`）。
  加这类卡片记得中英双写 + `check_parity()` 四项空 + **重启 8865**（Python 模块不热加载）。
- **命令文本会进 `logs/events.jsonl`**：HERMES 文档提醒 command 可能含 secrets，所以
  `hermes_notify.py` 先脱敏（`sk-*` / Bearer / token= / 32 位以上 hex / 长 base64）再推，
  且只写本机、上限 500 行。改脱敏规则前先想清楚会不会把凭证写进日志。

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
> `/api/mic/status`、`/api/cam/status`、`/api/stats` **不检查 Pro 授权**（未激活也能看状态），
> 但仍需 `X-Token` 鉴权；`?k=` 只给图片类接口（如 `/api/cam/frame.jpg`）用。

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
- **兑换码**（v1.09 起）与付款激活同权，一个码手机/电脑两端通用；离线先激活，联网后台同步吊销。
- **APK 永久免费**：手机端没有购买入口；v1.09 起 WebView 保留一个输码框，但授权判断仍只在电脑端。
- **没有通用码 / 测试码 / 后门**。私钥只在仓库之外，`tools/sign_license.py` 也不进分发包。

在线发码服务：`https://license.aivaultpro.com`
（`/api/license/redeem`、`/rebind`、`/by-session`、`/api/stripe/webhook`）。

## 常见问题（都是实际踩过的）

| 现象 | 原因 / 处理 |
| ---- | ----------- |
| 双击快捷方式没反应 | 本机 COM 被安全策略拦，手写的 `.lnk` 可能丢参数；改用 `启动托盘v2.bat` |
| 看板起不来、手机连不上，8865 没在听 | 可能是端口被 Windows 保留段吞了（bind 报 10013）：v1.52 起看板会**自动换到 18865 等备选端口**，手机照样能连；想回 8865 就右键托盘「修复端口被系统占用」（需 UAC），或**双击** `tools/fix_port_reserve.bat`。见 v1.50 / v1.52 续开发注意 |
| 服务每 ~20 秒重启一次 | 同机装了第二份 AgentDash，旧版看门狗按 `server.py` 字样匹配会互杀；v0.48F 起按项目路径隔离 |
| 麦克风进程不起来，但 8869 在监听 | `mic_worker` 旧版互斥量是死名，两版抢同一把锁；v0.48F 起互斥量带端口 |
| 手机显示「待机中（电脑不在线，不录音）」 | 正常省电行为：连不上电脑就停采集、放唤醒锁，每 20 秒试连一次 |
| 看板能开但麦克风/摄像头锁着 | 试用到期或未激活，见「授权模型」 |
| 托盘图标在 Win11 看不到 | 被收进任务栏溢出区，点向上的小箭头 |
| 手机重启后麦克风静默断、不会自愈 | 只有 `watchdog.py --loop` 会自动下发 `svc usb setFunctions rndis`；它可能被会话回收且无人拉起（待修，见 v1.19~v1.24 续开发注意）。临时恢复：手工下发 rndis 并重启手机 App；根治方案已记录待下个版本 |

## 第三方

- **VB-Audio Virtual Cable** — 捐赠软件，来源 <https://www.vb-cable.com>。
  本项目仅**原样分发**其官方安装包，未做任何修改。欢迎支持作者。
- Python 运行时（PSF 许可证）
