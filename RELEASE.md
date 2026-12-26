# AgentDash 灵枢 产品版发版纪律（RELEASE）

> 这份文件是**产品版版本标签的唯一权威**。
> 2026-11-15 用户授权从自用版移植源码，版本定名 **v0.46F（FORMAL）**；
> 产品版 v0.03~v0.45 无 tag，一次跳到 v0.46F，与自用版 v0.46 对齐但以 F 后缀区分正式线。

> **2026-11-19 起：自用版退役，全项目单线。**
> 用户拍板「从现在开始，没有什么自用版了，都是正式版」。
> 唯一源码仓库 = `<项目根>`；本机日常也直接跑这个仓库
> （8865 + 授权门控 + 本机已激活授权），发布时才用 `package_pc.py` 出干净 zip。
> 老仓库 `<旧项目根>` **冻结归档、不删**，只作回退参考，不再改动。
> 版本号统一从 **v0.52** 起、**取消 F 后缀**（`tools/release.py --version vX.YZ` 可显式指定）。
> 下面第一节第 2 条（两库互不覆盖 / 只复制不反向写回）随之**废止**，其余条款继续有效。

## 〇、红线（用户 2026-11-30 定，优先级高于本文件其它所有条款）

**交付件里不许出现开发机自己的东西**：内网 IP、本机绝对路径、token、密钥、账号、私人目录。
不是「尽量别」，是**命中一处就不许发**。

这条红线是有真实事故的：`MainActivity` 里写死了

```java
private static final String FALLBACK_IP = "192.168.1.x";   // 开发机的 WLAN 地址
private static final String[] USB_FALLBACK = {"192.168.42.x"}; // 旧的 RNDIS 地址
```

从 **v0.06 一路发到 v1.29**，每一个发出去的 APK 里都有它们。**APK 里的常量是编译进 dex 的，
发出去就收不回来**，只能换版本号重发。v1.31 才清掉，并加了闸门。

### 必须做的三件事

1. **写常量之前先问一句**：这个值换成别人用会不会失效？会失效就说明它不该写死
   （地址靠自动发现、路径靠运行时算、凭证靠配对流程）。
2. **出包必过闸门**：`apk/build.py` 结尾已接 `tools/scan_private.py`，命中就 `sys.exit` 不出包。
   打 PC 包（zip/exe）和手动发任何附件之前，也要单独跑一遍：
   ```
   runtime\python\python.exe tools\scan_private.py dist\AgentDash-v1.31.aab dist\AgentDash-PC-v1.31.zip
   ```
   自检：`runtime\python\python.exe tools\scan_private.py --self-test`
   （拿 v1.29 老包跑，必须报出那两条地址，否则闸门是假的）。
3. **扫的是解压后的内容，不是文件大小**：apk/aab/zip 逐条目解压后按字节扫；
   只看「文件多大」等于没扫。

### 已踩过的坑（写进来防复发）

- `aapt2` 会把**资源源路径**记进 `resources.pb` / `resources.arsc`。用绝对路径编译就把
  `<项目根>\...` 打进包里了 —— 现在 `build.py` 的 `aapt2` 步骤统一 `cwd=apk` 目录 + 相对路径。
- **dex 里的字符串是编译期固化的**，改源码不影响已经发出去的包；想清掉只能出新版本。
- 白名单只有四个：`0.0.0.0`、`127.0.0.1`、`255.255.255.255`、`192.168.1.1`（通用占位）。
  往白名单里加东西 = 改红线，要用户点头。

## 〇·二、行为规范（用户 2026-11-30 追加：「有些是原则上的，别犯错」）

技术条款之外，这几条是**做事方式**上的硬要求，违反一次就是返工。

1. **动运行态之前先记，收工之前必恢复。**
   允许停手机 App、允许重启 8865，但**收工前必须亲手恢复并回读证据**，
   不许只丢一句「你自己点一下」。恢复清单（缺一项就是没恢复）：
   - 手机：`AgentDash` 在前台、`MicService` 前台服务在跑、页面停回用户原来那一页；
   - 电脑：`/api/cam/status` → `on:true` 且 `frames` 在涨；`/api/mic/status` → `sink_ok:true`；
   - **重装 APK 会丢摄像头权限**（麦克风会自己恢复、摄像头不会），必须重新授一次并确认推流；
   - 屏幕常亮保持开着（这是设计特性，见三章第 3 条）。
2. **只做增量，不动已经验收过的东西。** 每次改动都叠在上一版上，不改章节结构、
   不整份重写（曾经因为整份重写翻车全量回滚）。要退就退 tag，见五章。
3. **只复制，不删除。** 往桌面/别处交付只复制；确需清理先列清单等用户点头。
   **桌面只放最新版**（用户 2026-12-03 定）：出新版后，桌面上的旧版本交付夹/素材夹
   **送回收站**（不是直接删，随时能捞回来），别让两版并排摆着。
   本机没有现成回收站命令，用仓库的 `tools/recycle.py`（纯 ctypes 调 SHFileOperation，
   `.NET` 的 Add-Type 与 COM 在本机都被安全策略拦）。
   构建脚本**不许 `rmtree` 上一版产物**（`apk/build.py` 曾每次清空 `apk/dist`，
   导致 v1.29 的 APK 只剩 zip 里那一份，v1.33 已修）。
4. **不虚报。** 没验证过的不写「已验收」。哈希、版本号、帧率这类结论必须来自
   命令回读（`aapt2 dump badging` / `bundletool` / `/api/*`），不许凭印象填。
   **工具的否定结果 ≠ 事实**（用户 2026-12-03：「你这个错误犯了很多次了，下次注意」）：
   当天 `adb devices` 返回空，我据此断言「手机没插线」，实际手机插着、驱动正常
   （PnP 有 `VID_18D1&PID_4EE4` + `Android Composite ADB Interface` Status=OK），
   真因是 adb server 端口是 **15037**（`dashboard/adb_port.py`，5037 在 Windows 保留段），
   命令行手敲 adb 不继承环境变量。规则：
   · 断言「没有 / 失败 / 未连接」之前，**先验工具自己的配置**（端口、路径、版本、参数）；
   · **至少两条独立证据**（adb → 端口/PnP/进程；curl 超时 → 端口监听/进程/日志）；
   · 只有一条证据时，措辞必须是「**我这边没看到**」，绝不许说「**你没有**」。
   这条错用户点名「犯了很多次」，所以别再靠记性——靠上面三条。
5. **隐私与红线问题必须主动上报，不许内部消化。** 用户 2026-11-30 原话：
   「你刚才更新的内容和暴露的问题（隐私）你要和 MORTY 说清楚，让它抓紧处理」。
   上报要写清五件事：**泄漏了什么** / **影响哪些已发布版本** / **怎么清的** /
   **闸门在哪** / **还要对方做什么**（下架旧包、换版本号、重签等）。
6. **报「功能没生效」先查链路两端，别先改消费端。**（2026-12-02 起因：用户问
   「HERMES 的 AI permission 为什么没在 DASH 跳出来」，第一反应差点去查前端轮询）
   一个功能没反应，先问三句：**谁该生产这条数据** / **生产方真的在生产吗** / **通道通不通**。
   证据要来自命令回读，不许靠读代码猜：本次就是 `approval_core.poll()` 返回
   `ok:true, approvals:[]`、全仓库搜不到任何上报调用、HERMES 侧 `hooks/` 是空目录，
   三下就定位到「缺上报方」，而不是前端 BUG。**改之前先能把「哪一端断了」说清楚。**

## 一、两条铁律

1. **软件主体改动才升版本**（2026-11-30 用户拍板：「软件主体有小改动就 +0.01，其它文件打包发布时统一」）：
   - 改了**运行代码**（`dashboard/`、`apk/`、`zoomcam/`）→ 版本 +0.01 → CHANGELOG 加节 →
     commit `[vX.YZ]` → `git tag -a vX.YZ` → push。**没打 tag 不算做完**；
     tag 必须指向包含该改动的最后一个提交（打完又补提交就 `git tag -f` 移动）。
   - **纯文档/纯工具**（README、CHANGELOG、`installer/*.iss`、`tools/*`）→ 用
     `tools/release.py --msg "..." --docs`：只提交并推送，**不升版本、不打 tag**。
     这些改动随下一个代码版本一起进包。
   - 这样版本号只有一条线：**仓库 tag = 对外包版本**，不会再出现「仓库 v1.32 / 对外包 v1.29」并存。
   - **不打包也要照样升版本**（2026-12-02 用户定：「我们每次加 0.01 就是防止乱的」「这条规矩你记好了，
     以后就别问我了」）：只要改了运行代码就 +0.01 + 打 tag + 推，**不要因为「这次不发包」就问要不要
     跳过版本**。包落后代码是正常的（还没打），**但绝不允许两个不同内容共用一个版本号**。
   - **打包必须用当时最新的 tag**（`package_pc.py` 从 tag 读版本）：包出完那一刻，
     「仓库版本 = 包里版本」。打包前先 `git describe --tags --abbrev=0` 确认。
   - **旧包不清理**：`dist/` 里堆着历史 zip 是正常的，文件名自带版本号，一眼能分新旧；
     用户 2026-12-02 明确「旧 ZIP 不管他」。别自作主张删或挪。
   **版本文档同步**：升版本时 `VERSION` / `CHANGELOG.md` / `README.md` 进度表必须同时跟上
   （进度表由 `sync_readme_version()` 自动追加）；**新的坑要人工补 README 的「续开发注意」小节**。
2. **（v0.52 起废止）自用版与产品版互不覆盖**：两个仓库各有独立的 `backup` 裸仓库，
   只从自用版**复制**源码到产品版，绝不反向写回自用版 `<旧项目根>`。
   → 自用版已退役，现在只有 `<项目根>` 一个仓库；本条只作历史记录保留。

## 二、收尾六步（缺一不可）

```bash
# 1) 改代码（端口用 8865/8866/8868/8869，不要写回 876x）
# 2) CHANGELOG.md 追加一节：
#    ## v上一版 → v本版 · YYYY-MM-DD（改了什么 / 怎么验收 / 怎么回退）
# 3) 改了运行代码：一条命令完成提交+打 tag+推送：
runtime/python/python.exe tools/release.py --msg "fix(scope): 一句话"

#    只改文档/工具（不升版本、不打 tag）：
runtime/python/python.exe tools/release.py --msg "docs(scope): 一句话" --docs
```

- 裸仓库：`<裸仓库>`（remote 名 `backup`），**禁止推公网**。
- `tools/release.py` 的 `next_version()` 从最新 tag 自动推下一版；**当前线已取消 F 后缀**（v1.00 起正式版），
  只有读老 tag 时才兼容 `vX.YZF`。
- `package_pc.py` 的 `detect_version()` 从 git tag 读版本，无 git 时退读 CHANGELOG
  箭头右侧；老 F 格式只为兼容历史产物。**发版顺序：先 `release.py` 打 tag，再 `package_pc.py` 打包。**

### 第 6 步：回写规范（用户 2026-11-30：「规范和规矩也要慢慢更新」）

**每收一个版本，问自己一句：这一版踩的坑，下次怎么不踩？** 有坑就必须在同一个收尾里
把它写进规范，不许只写在聊天里。`release.py` 跑完会打印这条提醒，见到就当没写完。

三种归宿，按「这坑的适用范围」选一个（选错就等于没写）：

| 坑的性质 | 写在哪 | 例子 |
| --- | --- | --- |
| 会被**发出去**的（隐私 / 红线 / 包内容） | 本文件 **〇章** | 内网 IP 进了 dex、aapt2 把绝对路径写进 `resources.pb` |
| 做事**方式**上的（恢复运行态 / 虚报 / 乱删） | 本文件 **〇·二章** | 用完手机没恢复 DASH、扫到问题只写在聊天里 |
| 具体**模块的实现细节**（坐标、参数、兼容性） | 记忆 `MEMORY-details.md` 对应节 + README「续开发注意」 | 截屏 1080×520 要乘 2.74、WebView 是 Chrome 91 |

规矩：
- **只增不改**：新条目往后加，别重写老条目；真要改就写「vX.YZ 起改为…」并说明原因。
- **带日期和来源**：一条规矩后面写清「谁、什么时候、因为什么事故」，否则半年后没人知道它为什么在。
- **加完记一笔**：在下面「规范变更记录」追加一行，这样规范本身也有版本可回溯。

### 规范变更记录

| 日期 | 加了什么 | 起因 |
| --- | --- | --- |
| 2026-11-30 | **〇章 红线**（内网 IP / 绝对路径 / token 一律不许进包，附闸门与白名单） | `MainActivity` 写死开发机 IP，v0.06~v1.29 每个 APK 都带 |
| 2026-12-03 | **四章 §9 看门狗监护全部常驻进程**（托盘按路径判据 + BREAKAWAY 脱离作业对象 + cooldown + 升级标记优先） | 用户报「托盘不见了」，看门狗唯独不管托盘 |
| 2026-12-03 | **〇·二 §4 工具否定结果≠事实**（两条独立证据 / 措辞「我这边没看到」） | 用空 adb 列表断言「手机没插」，被用户点名「犯了很多次」 |
| 2026-12-08 | **四章 §10 端口被系统保留的识别与治本**：8865 绑不上先查 `excludedportrange` + `bind` 是否 10013，别只凭 netstat 判「服务没起」就狂重启；治本双击 `tools/fix_port_reserve.bat`（自动提权 + 重启 winnat，免重启电脑）；不动代码端口；watchdog 的 `port_reserved()` 只走异常路径 | 系统重启后 Hyper-V 保留段 8806-9405 吞掉 AgentDash 四端口，看门狗每 15s kill/launch 空转；用户「连不上」，且强调「改太多反而不稳定」 |
| 2026-12-08 | **〇·二 §4 补充「别把沙箱限制说成用户环境问题」**：Agent 自身进程无管理员权限 ≠ 用户本机无权限；断言用户环境前先分清「我这边的限制」和「对方的配置」；修端口这类系统级操作，先读 README 里同类历史（adb 5037→15037 就是先例）再定方案 | 我把「沙箱进程没提权」说成「你本机没管理员权限」，被用户当场纠正「我本机就是管理员，你先查看项目 README」；同时我臆断「重启会重算保留段」，与 README 记录的「重启也无效」矛盾 |
| 2026-12-08 | **四章 §16 手机端不许有常驻轮询**：状态搭现有页面 tick 的便车 + 解锁时一次性探活；状态写入口唯一；403 不算离线；闸门逐项确认循环已删 | 用户「一直 5 秒查绝对不行」，v1.57/58 的 pcProbeTick 屏幕灭了还在跑，一晚上上万次连接 |
| 2026-12-08 | **四章 §15 补充「一个状态一个写入方」**：`pcOffline` 只由 `onPcProbe()` 写，`showOffline()` 不再改常亮 | v1.57 真机重连时 showOffline 与探活互抢，日志来回翻、屏幕闪 |
| 2026-12-08 | **四章 §15 原生探活闭环**：外设在线状态不能依赖 WebView 页面回调（缓存页是假在线），原生 5s 探活 / 3 次失败翻离线 / 端口从 base 现读；验收要同时断 WiFi 与 USB 共享 | v1.56 把恢复挂 onPageFinished、撤除挂 showOffline，真机断网 65 秒常亮仍在；且第一次复现用的 `ip link set rndis0 down` 需 root 未生效，证据不成立 |
| 2026-12-08 | **四章 §14 屏幕常亮让位省电**：前台常亮改为「设置开且电脑在线」，离线自动撤标志、恢复自动加；只允许一处 addFlags；验收读窗口标志与 mScreenState | 用户实测电脑关了手机亮到没电，断网 36 秒复现 KEEP_SCREEN_ON 仍在 |
| 2026-12-08 | **四章 §13 通知权限与渠道**：13+ 必须运行时申请 POST_NOTIFICATIONS（放 start*Service 内部）；拒绝通知也照常起服务；改 importance 必须换 channel id；13+ 无真机要注明未实测 | LABOR t_c1147cd711c6：App 声明却从不申请通知权限，13+ 审核员看到的是后台静默采集；Android 12 开发机永远复现不出来 |
| 2026-12-08 | **四章 §12 包内容要拆开看**：出包后核对包内 VERSION / tools 白名单 / 隐私文件 / 体积量级；`tools/` 只按白名单复制，禁止整目录；`DEV_ONLY` 硬闸门不许注释掉 | v1.52 包 91MB（126MB opencv 混进随包 runtime）；查包时又发现 `tools/` 从来没进过包，三个功能从 v1.00 起静默失效 |
| 2026-12-08 | **四章 §11 端口一律走 `portcfg`**：全项目唯一端口来源（现读 `read()` / 探测 `resolve()`）；候选只放 15001-49151；只记绑成功的端口；提权动作入口放托盘；验收要看到手机侧真实连接 | v1.50 只做了防御、没有出路，用户「连不上」仍未解决；实测 HTTP 端口可自动让位且手机靠发现协议自动跟随，无需重装 APK |
| 2026-11-30 | **〇·二章 行为规范**（恢复运行态 / 只增量 / 只复制 / 不虚报 / 隐私必上报） | 用完用户手机没恢复 DASH；隐私问题没主动告诉 Morty |
| 2026-11-30 | **五章 回滚**（增量纪律 / 源码 / 二进制 / 对外） | 用户要求「版本管理可以回滚」 |
| 2026-12-03 | **四章 §1 差异两处**（应用内更新按变体剔除，清单标记 + 唯一源文件） | Play Console 以 `REQUEST_INSTALL_PACKAGES` 拦 v1.44 |
| 2026-12-03 | **四章 §8 连手机一条命令**（adb 固定路径 / **命令行必须 `-P 15037`** / IP 从 mic status 取 / 无线别硬试 5555） | 用户：「ADB 为什么不一次修好？好几次都出问题了」；当天因用默认 5037 误判「手机没插」，被用户当场指出 |
| 2026-12-03 | **〇·二 §3 桌面只放最新版**（旧版交付夹/素材夹送回收站，用 `tools/recycle.py`） | 用户：「以后桌面只放最新版，老版本放回收站」 |
| 2026-12-03 | **四章 §7 安装器停旧版**（`CloseApplications=no` + 路径判据 + 先停看门狗 + Pascal 注释坑 + 测试作业清理坑） | 升级时弹「请关闭 adb / Python」，用户不敢点 |
| 2026-11-30 | **二章第 6 步 回写规范**（本条） | 用户要求「规范和规矩也要慢慢更新」 |
| 2026-12-02 | **〇·二章第 6 条 报障先查链路两端**（谁生产 / 在生产吗 / 通道通不通） | 「HERMES 审批没在 DASH 弹出」实为缺上报方，不是前端 BUG |
| 2026-12-02 | **一章「不打包也照样 +0.01、别问、打包用最新 tag、旧包不清理」** | 用户：「我们每次加 0.01 就是防止乱的」「以后就别问我了」 |
| 2026-12-02 | **四章「包名固定 `com.agentdash.app` + 换包名要同步 9 处 + 旧包并存不代卸载」；`build.py` 工具链走 `AGENTDASH_TOOLCHAIN_DIR` 环境变量** | Play Console 看到旧包名；本机路径不许进仓库 |
| 2026-12-02 | **测试记录红线**：`test_v113_hw.py` 写盘前必须脱敏 `ping_host` | 重跑测试把手机私网 IP 写进了 `v113-hw-test-record.json` |
| 2026-12-02 | **四章「第三方依赖随 Setup 融合」**：OBS 官方包构建时下载 + SHA 校验 + NSIS `/S` 静默装；VB-CABLE 因授权冲突不嵌，只给自装指引 | 用户要求一次装齐、不要多个软件弹窗，但 VB-CABLE 官方许可自相矛盾 |
| 2026-12-02 | **四章改为 v1.41「VB-CABLE 静默捆绑，风险由用户接受」**：官方原包不改不拆，helper 隐藏窗口点 Install Driver；必须 EULA 署名并留风险记录 | 用户改口：「先不管了，直接静默安装吧……等作者找过来再说」 |
| 2026-12-02 | **四章「合规底线」**：静默只许静默子安装窗口，EULA + 应用提示必须明示 VB-CABLE 来源、donationware、可捐助；对外安装不得用 `/VERYSILENT` 跳 EULA | 用户指出「完全静默不提来源和 donationware 会落入未授权再分发」 |
| 2026-12-02 | **三章「四件同号」**：Setup exe / PC zip / APK / AAB 与 tag、Manifest、EULA 全部同号；`tools/test_v143_release.py` 为闸门 | LABOR 五单合一验收要求四件版本号一致；v1.42 时出现仓库号与 APK 号不一致 |
| 2026-12-02 | **README v1.43「staging 层级」**：ZIP 顶层目录自带 `AgentDash-v1.43/`，要解压到 `staged-v143/` 根；编译副本目录进 `.gitignore` | 解压进 `staged/AgentDash-v1.43/` 多嵌一层，ISCC 能编过但文件落到错误安装目录 |
| 2026-12-02 | **四章「targetSdk 两处改」**：`apk/AndroidManifest.xml` 的 `uses-sdk` 和 `apk/build.py` 两处 `aapt2 link --target-sdk-version` 必须同步升，minSdk 与包名不动；`tools/test_v144_aab.py` 回读成品 AAB 为闸门 | LABOR Play Console 拦 v1.43（target 34 < 36）；只改 Manifest 会被 aapt2 link 参数覆盖回 34 |
| 2026-12-02 | **三章「每版 APK + AAB 成对」**：普通版 APK 与 Play AAB 每次更新都必须同版本成对交付，缺一不可 | v1.44 只补了 AAB、漏普通 APK，用户 18:00 明确「以后 APK 和 PLAY 两个版本每次更新都要有」 |
| 2026-12-02 | **四章「单活跃连接」**：`mic_bridge._CUR_SOCK` 记录当前连接，新连接顶替旧连接；被顶替者退出不得关新连接的 sink；`tools/test_v145_single_conn.py` 为闸门 | 换包名后旧包未卸，两个 App 双路推流到 8869 → 码率翻倍、丢帧一半、语音识别变差 |
| 2026-12-02 | **四章 §6「屏幕常亮是设置项」**：`keep_screen` 存 config + APK 偏好；Java 走 `applyKeepScreenFlag()` 不再写死；前端 wakeLock 同受控；`tools/test_v146_keep_screen.py` 为闸门 | 用户反馈「过一段时间屏幕就暗」，要求加进设置；实测前台本来常亮，退后台才暗 |
| 2026-12-02 | **三章「PC 侧也要跟版本号走」**：`VERSION` 一动，PC 侧 Setup exe / PC zip 必须同版重出，即使代码零改动；闸门换成跟 `VERSION` 推导的 `tools/test_four_artifacts.py`（原 `test_v143_release.py` 写死 1.43，保留作历史） | v1.44~v1.46 只出手机端两件，PC 停在 v1.43，四件长期不同号；用户：「PC 也改版本就好了呀，没变化就直接加版本号，保持一致即可」 |
| 2026-12-02 | **四章「EULA 版本戳也是四件同号的一部分」**：`installer/EULA.txt` 三处戳（标题 / 英文第三方 / 中文第三方）必须与 `VERSION` 同步，改完要**重编 Setup exe**，否则 exe 里嵌的是旧版 EULA | v1.46 补打 PC 时只改了 iss 忘了 EULA，编译出来的 exe 里 EULA 还写 v1.43，只能废弃重编 |
| 2026-12-10 | **四章 §18 鉴权不能默认信任局域网**：配对默认不发 token、要用户确认（配对窗口 + PC 弹窗）、桥握手验 token fail-closed、失败限速、token 128 bit 但老 token 保留；闸门 `test_v161_security.py` | Morty 审计 v1.60：局域网任何设备三步（pair→config→launch）即可在用户电脑任意启动程序；cam/mic 桥无鉴权可推假画面冒充手机 |
| 2026-12-09 | **四章 §3 废止「对外包可低一位」，改为「发布版一律四件同号」**：PC zip / 普通 APK / Play APK / AAB 全部同版本，手机端零改动也要升号重打 | 用户：「以后我说发布版，都要全部一起提交，你这几个版本统一起来」——我曾给「手机差一位也行」的错误选项 |

## 三、产品版专属边界

### 1. 端口与单实例锁

| 用途 | 自用版 | 产品版 |
| ---- | ----- | ------ |
| HTTP 看板 | 8765 | 8865 |
| UDP 发现 | 8766 | 8866 |
| 摄像头 TCP | 8768 | 8868 |
| 麦克风 TCP | 8769 | 8869 |
| 托盘锁 | 38997/38998 | 38995/38996 |

`dashboard/_vendor/segno/consts.py:267` 的 `8768` 是 QR 纠错码参数，不是端口，别替换。

### 2. 出厂身份

- `dashboard/apps.json` 出厂 token **留空**，首启每机随机 + `/api/pair` 自动配对；
  绝不带入自用机的 token、私人启动器、私人 IP。
- 私钥不进仓库、不进包、不进 APK、不进日志；只有 `tools/sign_license.py` 随源码走。
- 产品版 legacy 兜底 token 与自用版不同（见 `产品规划.md` §15.3），
  新版电脑端不认它，不构成共享密钥后门。

### 3. 常亮 / 唤醒锁是设计特性，不是 bug

`stay_on_while_plugged_in=7`、`FLAG_KEEP_SCREEN_ON`、`navigator.wakeLock`、
`MicService` 的 `PARTIAL_WAKE_LOCK` + `START_STICKY` + `URGENT_AUDIO`
都是低延迟链路的必要条件。2026-11-15 曾误当耗电问题改掉并全量回滚。
动手机端前先读 `dashboard/README.txt` 第五章 + `MainActivity` 头注释
（详见 `产品规划.md` §15.4）。

### 4. 不进仓库的资产

`runtime/`（137 MB）、`dist/`（683 MB）、`platform-tools/`、VB-CABLE 驱动包、
私钥、任何 `*.log` / `*.pid` / `*.bak` / `license_state.json*` / `device_id.json*`。

### 5. 自动更新永久不做

`/desktop` 只读官网 `latest.json` 比版本，给跳转按钮，
**不下载、不替换、不停进程**。桌面只放一个 zip，包内 `CHANGELOG.txt` 自包含。

## 四、普通版 / Play 版（同一份源码，一个开关）

Google Play 不许应用里出现站外购买入口（内购必须走 Play Billing），所以出两个构建变体。
**两个版本都要保留、都要维护**：同一份源码、同一条版本号、同一批交付。

| | 普通版（网站下载） | Play 版（Google Play） |
|---|---|---|
| 构建命令 | `python apk/build.py` | `python apk/build.py --play` |
| 产物 | `apk/dist/agent-dash.apk` | `apk/dist/agent-dash-play.apk` + `dist/AgentDash-vX.YZ.aab` |
| 站外付费入口 | 有（Buy Pro Stripe 外链、「在电脑上开通」） | **无**，连 DOM 节点都不留 |
| 应用内更新（v1.48 起分开） | **有**：`REQUEST_INSTALL_PACKAGES` + `AgentFileProvider` + `Updater.check()` 照常跑 | **无**：清单里两项都删、`Updater.check()` 开头 `if (BuildFlags.PLAY) return;` |
| 兑换码 / 试用 / 功能 / 界面 | 完全一致 | 完全一致 |
| 签名 | 本机 debug 证书 | 上传时同一把证书，**上架后由 Google App Signing 重签** |

包名从 v1.39 起固定为 **`com.agentdash.app`**（旧包名只留在历史 CHANGELOG 的堆栈记录里，
**不改历史**）。改包名不是只改 Manifest：必须同步
`AndroidManifest.xml` 的 package / fileprovider authority、`apk/build.py` 的 `PKG`、
`apk/src/...` 的 Java 目录和 `package` 声明、`dashboard/autoinstall.py` 的 `PKG`、
`dashboard/mic_bridge.py` / `dashboard/wake.py` 的组件名、测试脚本路径和本文档。
**换包名等于新应用**：手机上会与旧包并存，不代用户卸载旧包，交付时要明说。

`apk/build.py` 的工具链根目录可用环境变量 `AGENTDASH_TOOLCHAIN_DIR` 覆盖；
仓库里只留 `<工具链目录>` 占位符，**不许把开发机绝对路径写回脚本**。

### 1. 差异只有一个开关，禁止两份代码（v1.48 起开关管两件事）

1. `apk/build.py --play` 生成 `apk/build/gen/com/agentdash/app/BuildFlags.java`，
   里面只有一行 `public static final boolean PLAY = true;`。
   **这个文件不进仓库**（在 `apk/build/` 下，已被 gitignore），每次编译按变体重写。
2. `MainActivity` 在 UA 末尾追加 ` play/1`（普通版什么都不加）。
3. `dashboard/server.py` 发现 UA 里有 `play/1`，把 HTML 里的 `__AGENT_PLAY__` 换成 `true`。
4. `dashboard/index.html` 的 `PLAY` 开关据此收口：
   `#licBuy` / `#upsellBtn` 两个节点直接从 DOM 摘掉，`licBuy()` / `openBuyOnPc()` 直接 return，
   `renderProGate()` 只输出一句「去设置里输激活码/兑换码」，不生成任何按钮。

⚠️ **禁止手改两份代码、禁止拉分支分叉、禁止两个版本各写一套。** 新功能只写一遍，两版自动同步。
5. **v1.48 起第二处差异：应用内更新**。清单里用成对标记圈出「只有网站 APK 才要」的声明：
   `<!-- AGENTDASH:PLAY_STRIP_BEGIN -->` … `<!-- AGENTDASH:PLAY_STRIP_END -->`；
   `apk/build.py` 在 `--play` 时把标记内整段删掉，另存 `apk/build/manifest-play.xml` 交给 aapt2。
   **清单仍然只有一份源文件**；产物写 `build/` 下、按**相对路径**传给 aapt2
   （绝对路径会被记进资源表，撞 v1.31 那条红线）。
   代码侧只加一行 `if (BuildFlags.PLAY) return;` 在 `Updater.check()` 开头，不复制文件、不删类。
⚠️ **开关不要走 URL 参数**（`?play=1` 之类）：WebView 的每个子请求都得带，还会跟 `?k=` / `?lang=` 打架；
UA 天然每个请求都带，所以选 UA。判断用 `"play/1" in ua`（UA 已 lowercase）。

### 2. AAB 怎么打（本机没有 Gradle）

本机只有 `build-tools;34.0.0`（aapt2/d8/zipalign/apksigner）+ JDK 17，**没有 Gradle**，
所以 `apk/build.py --play` 手工拼 base 模块再交给 bundletool：

1. `aapt2 link --proto-format` 另出一份 proto 清单 + `resources.pb`（普通 APK 用不上这份）；
2. 拼模块 zip：`manifest/AndroidManifest.xml`、`resources.pb`、`res/...`、`dex/classes.dex`；
3. `java -jar <工具链目录>\bundletool\bundletool.jar build-bundle --modules base-module.zip --output x.aab`
   —— BundleConfig.pb 由 bundletool 补，**不要手写 protobuf**；
4. `bundletool validate --bundle=x.aab` 真解析一遍；
5. `jarsigner` 给 AAB 签名（bundletool 只管结构不管签名，**没签名的 AAB 传不了 Play**）。

校验姿势（别只看文件大小）：`bundletool build-apks --mode=universal` 抽出 `universal.apk`，
`aapt2 dump badging` 读回 versionName/versionCode，`apksigner verify` 验签 ——
versionName/versionCode 必须与同批普通版 APK 完全一致。

### 3. 版本号政策（两版同号；v1.43 起四件同号）

- **AAB 与 APK 用同一个 versionName、同一个 versionCode**，不许两边各定各的。
- 改 `apk/AndroidManifest.xml` 的 `versionCode`/`versionName` 后，两版都要重编。
- **每版必成对（用户 2026-12-02 18:00 定）：普通版 `AgentDash-vX.YZ.apk` 与 Play 版
  `AgentDash-vX.YZ.aab` 每次更新都要有，两个同版本号，缺一不可 —— 不许只出一版。**
  普通 APK 走 `apk/build.py`，Play AAB 走 `apk/build.py --play`；即便某一版只派了单页
  交付（如 v1.44 最初只交 AAB），也要主动补齐另一版，别等用户发现。
- v1.43 起 LABOR 五单合一发版要求 **Setup exe / PC zip / 普通 APK / Play AAB 四件同号**；
  Manifest 也必须跟仓库 tag 同号，不许再出现「仓库 v1.42 / APK v1.39」。
- **PC 侧也要跟版本号走（用户 2026-12-02 定）**：`VERSION` 一动，就算 PC 代码零改动，
  也要按新号重出 `AgentDash-PC-vX.YZ.zip` 与 `AgentDash-Setup-vX.YZ.exe`——
  照上一版 iss 复制，只改 `MyAppVersion` / `OutputBaseFilename` / `MyExeName` /
  `SourceDir` / 文件源路径，并把 `installer/EULA.txt` 三处版本戳同步，然后重编 exe。
  用户原话：「PC 也改版本就好了呀，没变化就直接加版本号，保持一致即可」。
- **闸门用 `tools/test_four_artifacts.py --artifacts`**（跟 `VERSION` 推导，不再写死版本）：
  查 tag / Manifest / EULA 三戳 / iss / i18n parity，加 `--artifacts` 再查四件存在性、
  ZIP 顶层目录、包内 `VERSION`、**包内 APK 与 dist APK 的 SHA-256 是否相同**、
  exe 的 `ProductVersion`。「包是旧快照」「exe 版本没跟上」跑一遍就露。
  `tools/test_v143_release.py` 保留作 v1.43 历史闸门，不再改。
- 只改文档/工具：`release.py --docs`，不升版本、不打 tag。
- ~~对外包版本可以比仓库 tag 低一位（例如仓库 v1.30 只为新增 Play 变体，对外包仍是 v1.29），
  但必须在 README 进度表的状态列写明原因。~~
  **（v1.60 起废止，见下条）**
- **发布版一律四件同号（用户 2026-12-09 定：「以后我说发布版，都要全部一起提交，
  你这几个版本统一起来」）：** 只要是对外发布，PC zip / 普通 APK / Play APK / Play AAB
  **全部升到同一版本**，不许再说「手机端没改就差一位」——那是我给的错误选项，被当场纠正。
  哪怕手机端源码零改动，也要把 `versionCode`/`versionName` 升号重打包、四件同号一起交。
  **上一条「对外包可低一位」就此废止**，别再拿它当借口。

### 4. 第三方依赖随 Setup 融合（v1.41 起）

- **OBS 虚拟摄像头**：`installer/fetch_deps.py` 在**构建时**从官方 CDN 下载固定版本
  OBS Studio Windows 安装包，按官方 GitHub release 的 SHA-256 校验；大二进制不进 git。
  `.iss` 把它解到 `{tmp}`，用 NSIS `/S` 静默安装，已装 OBS 就跳过；用户只看得到
  AgentDash 自己的安装界面（外加一次 UAC），不再弹 OBS 自己的窗口。
- **VB-CABLE 自 v1.41 起静默捆绑**：官网 licensing 页面允许官方包 AS IS 嵌入并静默安装，
  条件是明确署名 donationware 与来源；**但官方包内 `readme.txt` 写得更严**
  （「未获作者同意不得集成进另一个安装流程」）。用户 2026-12-02 明确说
  「先不管了，直接静默安装吧……等作者找过来再说」，风险由用户接受，必须在这里留痕。
  实现上只把官方原版 zip 解到临时目录，**不改、不重打包**；`dashboard/install_vbcable.py`
  隐藏 Setup 窗口并用 Win32 消息点 Install Driver，已装则跳过。
- **合规底线（用户 02:10 确认）**：静默只允许用于「子安装窗口不弹」，**不允许静默到没有署名**。
  EULA 与设置页提示必须同时写明 VB-CABLE 来源 `www.vb-cable.com`、donationware、
  “all participations are welcome / 欢迎捐助”；终端用户正常安装必须看到 EULA 页，
  `/VERYSILENT` 只用于内部测试，不作为对外安装方式。
- 第三方组件必须在 EULA 里双语署名：OBS GPLv2 + 源码地址；VB-CABLE donationware +
  `www.vb-cable.com` + licensing 页面。
- 要改第三方版本，先改 `fetch_deps.py` 的版本 / URL / SHA-256 和 `.iss` 的文件名，
  再跑 `tools/test_v141_installer.py`；**没有校验过的安装包不许进 Setup**。
- 静态闸门**不等于**干净 VM 实测：必须另做一次真机/VM 安装，确认 OBS `/S`、
  VB-CABLE helper 的窗口消息点击、UAC 路径和重启后虚拟设备都正常。

### 5. 麦克风只许一个活跃连接（v1.45 起）

- **VB-CABLE 永远只能有一个音频源**：`mic_bridge._CUR_SOCK` 记当前连接，新连接握手成功后
  必须 `shutdown` + `close` 上一条；被顶替的旧连接退出时**不得** `_close_sink()`
  （只在 `mine` 即自己仍是当前连接时才关），否则会把新连接正在用的声卡流关掉。
- 起因：换包名后旧包未卸，手机两个 App 各推一路到 8869 → 码率 755→1505 kbps、
  丢帧一半、语音识别变差（2026-12-02 用户实测）。卸载旧包是根治，桥接顶替是兜底。
- 闸门 `tools/test_v145_single_conn.py` 用 mock 两条连接验证顶替与 sink 不被误关，
  不碰真实端口和声卡。改 `mic_bridge.py` 连接管理必须跑它。

### 6. 屏幕常亮是设置项（v1.46 起）

- **默认开**：App 在前台时加 `FLAG_KEEP_SCREEN_ON`，与 v0.47 以来行为一致。
- **关掉**：`clearFlags(FLAG_KEEP_SCREEN_ON)`，跟随系统自动熄屏；前端 `wakeLock` 同时放开。
- 配置两处：电脑端 `apps.json` 的 `keep_screen`（换手机/重装仍保留）+ APK 本地
  `keep_screen_on` 偏好（离线也能立刻生效）；页面加载后 `applyKeepScreen()` 对齐两边。
- Java 侧**不许写死** `addFlags`：`onCreate`/`onResume` 一律走 `applyKeepScreenFlag()`，
  否则设置项会被覆盖。
- 别把 `onPause` 清 flag 当 bug：v0.47 定的是「只在前台常亮」，退后台/切走就该跟随系统。
- 闸门 `tools/test_v146_keep_screen.py`，改这三端任一必须跑。

### 7. 安装器升级必须自己停旧版（v1.48 起）

- **不许让 Inno 弹「关闭应用程序」框**。默认 `CloseApplications=yes` 时，文件被占用会弹
  Restart Manager 提示（「以下应用程序正在使用需要更新的文件…」），用户看不懂、不敢点。
  v1.48 起 `.iss` 里写死 `CloseApplications=no` + `RestartApplications=no`，
  由 `PrepareToInstall` → `StopOldAgentDash()` 自己停进程，停完文件不占用。
- **判据只认可执行文件路径**：`ExecutablePath` 必须以 `{app}\` 开头才杀。
  **绝不用进程名** —— 用户机器上别的 `pythonw.exe`（别的工具）、别的 `adb.exe`
  （调其它安卓设备）一个都不许碰，这是单子里写明的边界。
- **先停看门狗再停其余**：看门狗 15 秒一轮，先杀托盘它会把托盘重新拉起来、文件又锁上。
  脚本里先按 `CommandLine -match 'watchdog'` 停，再停全部，最后轮询确认清空（24×250ms）。
- **装完自动起托盘**：`[Run]` 里 `Flags: nowait runasoriginaluser`，
  必须 `runasoriginaluser` —— 托盘要跑在普通用户身份下（HKCU 配置、托盘图标、8865 端口）。
- **Pascal 注释的坑**：Inno 的 `[Code]` 段里 `{ … }` 是块注释，正文出现 `{app}` 这种占位符
  会**提前闭合注释**，编译器报 `'BEGIN' expected`；注释里写 `(* *)` 也不行，
  正文提到那对符号同样会嵌套。写注释时**不要出现花括号占位符和注释符号本身**。
- **测安装器的坑（WorkBuddy 侧）**：工具命令结束时作业对象会清理它拉起的进程树，
  安装器 `[Run]` 起出来的托盘会被连带杀掉，看起来像「自动启动没生效」。
  验证必须**在同一条命令里**完成「装 → 等 → 查进程/HTTP」；
  真实用户从资源管理器双击安装不受影响。
- 测安装器时别去杀用户的看门狗：仓库自带升级钩子 ——
  `watchdog.once()` 看到 `<安装目录的父目录>/.agentdash-updating` 就整轮跳过，
  建这个标记即可让看门狗暂停，测完删掉它就会自动把开发实例拉回来。

### 8. 连手机只跑一条命令（v1.48 起）

用户 2026-12-03 原话：「ADB 为什么不一次修好？好几次都出问题了」。
根因不是 adb 坏了，是每次都在重复猜三件事。全部固化进 `tools/adb_dev.py`：

```
runtime/python/python.exe tools/adb_dev.py                       # 自检 + 自动接入
runtime/python/python.exe tools/adb_dev.py --shell "dumpsys package com.agentdash.app | grep versionName"
```

- **端口是 15037，不是 5037**（最容易栽的一条，2026-12-03 栽了整整一轮）：
  `dashboard/adb_port.py` 把 `ANDROID_ADB_SERVER_PORT` 设成 **15037**，因为 5037 落在
  Windows 保留端口段里（Hyper-V/WinNAT），起 server 会失败。托盘 / `mic_bridge` /
  `autoinstall` / `wake` 全都继承这个值 —— **只有从命令行手敲 `adb` 时不会继承**。
  所以手敲 `adb devices` 会连到一个空的 5037 server，永远返回空列表，
  **看起来像「手机没插」，实际设备好好的**。命令行一律：
  `adb -P 15037 devices`（或先 `set ANDROID_ADB_SERVER_PORT=15037`）。
  `tools/adb_dev.py` 已自动从 `adb_port.py` 读端口，别再手敲裸 adb。
- **adb 路径只有一处**：仓库根 `platform-tools/adb.exe`。
  **不要去 `E:/AndroidDev` 找**（那是 sdk/jdk/bundletool，没有 platform-tools），
  `runtime/` 下也没有；`dist/`、`installer/staged*/` 里那些是给安装包用的副本，别调。
- **判断「手机在不在」别只看 `adb devices`**：设备没被当前端口的 server 认领时也是空。
  先在 Windows 侧看 PnP：`Get-PnpDevice -PresentOnly | ? { $_.InstanceId -match 'VID_18D1' }`
  —— 有 `AndroidUsbDeviceClass / Android Composite ADB Interface` 且 Status=OK，
  就说明线和驱动都没问题，问题在端口/授权。
- **手机 IP 不用问用户**：8865 的 `/api/mic/status` 里 `client` 就是手机地址
  （麦克风常开，所以基本总能拿到）。脚本自己取。
- **端口别再硬试 5555**：那是老式 `adb tcpip 5555` 的默认值。Android 11+ 的
  「无线调试」是**随机端口**，必须 `adb pair <ip>:<配对端口>` 配对后才出现在
  `adb mdns services` 里（`_adb-tls-connect._tcp`）。脚本先扫 mdns、再试 5555 兜底。
- **USB 优先**：插线最快。`unauthorized` 状态说明手机上的「允许 USB 调试」没点。
- `adb shell` 传路径必须 `MSYS_NO_PATHCONV=1`，否则 Git Bash 把 `/sdcard/x` 改写成 `C:/...`。
- Pixel 唤醒用 `input keyevent 26`（`KEYCODE_WAKEUP` 叫不醒），解锁 PIN 存在
  `~/.workbuddy-ai/memory/device-pin.md`（**不进仓库**）。
- 脚本退出码：0 = 有设备；1 = 没有（已打印人要做的那一步）。

### 9. 看门狗必须监护全部三个常驻进程（v1.49 起）

- 常驻进程有四个：`server.py` / `tray_v2.py`（托盘）/ `mic_worker.py` / `zoomcam.py`。
  v1.48 之前看门狗只盯 server（mic/zoomcam 由 server 拉起），**唯独托盘没人管**——
  托盘被作业对象回收、崩溃、用户误关后就再也不回来（HKCU Run 只在登录时生效）。
  v1.49 起 `ensure_tray()` 每 15s 一轮补上。
- **托盘判据必须按路径**：命令行含 `tray_v2.py` **且**路径在本项目 `dashboard/` 下，
  绝不靠进程名裸匹配（用户机器上别的 pythonw 一个不许碰）。
- **拉起必须 BREAKAWAY**：看门狗自己可能是从 WorkBuddy 对话里起的（挂在作业对象下），
  普通 Popen 出来的托盘会跟着被回收——实测 21:09 那次就是起来又没了。
  复用 `launch_server()` 的三档降级：`0x1000208 → 0x208 → 0`。
- **30 秒 cooldown**：拉起失败时别每 15s 狂拉，日志会刷屏。
- **升级暂停标记优先**：`.agentdash-updating` 存在时整轮跳过（包括托盘），不干扰安装器切目录。
- **用户点托盘菜单「退出」会连带停服务**，看门狗按既有逻辑重启服务时也会把托盘拉回——
  这是「托盘=常驻」的设计，不是 bug；要彻底退出得连看门狗一起停。

### 10. 端口绑不上先查「系统保留」，别狂重启（v1.50 起）

- **现象**：8865 没有 LISTENING、托盘卡在 SYN_SENT、看门狗每 15s kill/launch 空转，
  `logs/server.err` 里 `bind(0.0.0.0:8868)` 报 `PermissionError WinError 10013`。
- **判定（两条独立证据，别只凭 netstat 说「服务没起」）**：
  ① `netsh int ipv4 show excludedportrange protocol=tcp` 看保留段是否含 8865-8869；
  ② Python `socket.bind(("0.0.0.0", 8865))` 是否 `winerror=10013`。
  WinError 10013 = **系统权限层面的保留**，不是「被别的程序占用」（那种是 10048）。
- **根因**：注册表 `MaxUserPort=15000` 把动态端口范围压到 1024-15000，系统重启后
  Hyper-V/WSL 从中划保留段（实测 8806-9405），正好吞掉 AgentDash 四个端口。
  默认配置（49152-65535）的机器不会有这个问题。
- **治本**：**双击** `tools/fix_port_reserve.bat`（脚本自动弹 UAC 提权）恢复动态端口默认范围，
  并重启 `winnat` 让保留段立即重算，**不用重启电脑**；winnat 无效时再重启一次电脑。
  不要改代码里的端口常量（手机 APK 写死 8865，改了手机就连不上），
  也不要去停 Hyper-V/WSL 系统服务（会动用户环境，违背「稳定性优先」）。
- **代码侧只加防御**：`watchdog.py` 的 `port_reserved()` 只在健康检查失败时探测一次，
  识别到 10013 就跳过 kill/launch、写明确日志退避。**健康路径一行没碰**。

### 11. 端口一律走 `portcfg`，别在任何地方写死 8865（v1.52 起）

- **背景**：§10 的结论「只能从系统侧解决」只对**摄像头/麦克风**成立（端口编进 APK）。
  HTTP 看板端口完全可以自己让位——UDP 发现协议本来就回 `AGENTDASH!ip:<端口>`，
  手机拿到什么就连什么，换端口不用重装 APK。v1.52 已实装。
- **规矩**：`dashboard/portcfg.py` 是全项目**唯一**的端口来源。
  现读用 `portcfg.read()`，探测选端口用 `portcfg.resolve()`。
  **新增任何「本机连看板」的代码（脚本、hook、页面、工具）都必须走它**，
  不许再出现 `8865` 字面量参与实际寻址（注释/文档里写 8865 没关系）。
- **候选端口只放 15001-49151**：这段在任何 `MaxUserPort` 配置下都不是动态端口段，
  也就不会被 Hyper-V 划进保留段。放到 49152+ 或 1024-15000 等于自己往枪口上撞。
- **只记绑成功的端口**：`portcfg.save()` 必须在 `srv` 真正 bind 成功之后调用。
  先写后绑 = 骗 watchdog/tray 去敲一个空端口，会被判「服务挂了」然后反复 kill。
- **提权必须从托盘发起**：`ShellExecuteW(runas)` 在非交互会话里直接被拒（返回 5）。
  修端口这类要 UAC 的动作，入口放托盘菜单（`desk_m13`，仅 `reserved_hint()` 为真时出现），
  由用户点「是」完成，**不要试图从 Agent 进程里绕过 UAC**。
- **验收标准**（本次实测）：`/api/ping` 在备选端口回 200 + `dashboard/.port` 内容与实绑端口一致
  + 手机 `/proc/net/tcp` 里能看到 `<手机IP> → <PC IP>:<备选端口 hex>` 的连接 + 手机屏幕实时刷新。
  光有「服务起来了」不算验收。

### 12. 包内容要拆开看，别信「打包成功」（v1.54 起）

- **`[OK] xxx.zip 45.0 MB` 只说明 zip 写出来了，不说明里面是对的。**
  v1.00~v1.53 的分发包里 `tools/` 一直是空的，导致「重设麦克风默认设备」「VB-Cable 默认
  播放设备保护」「修复端口被系统占用」三个功能**静默失效**（都 `try/except` 兜着，
  不报错，只是点了没反应），历时几十个版本没人发现。
- **出包后必须拆包核对四件事**：
  ① 包内 `VERSION` 与 tag 一致；
  ② 运行时要用的 `tools/` 文件在（白名单，见下）；
  ③ `.port` / `apps.json` 备份 / `sign_license.py` / `.key` 不在；
  ④ 体积跟上一版同一量级（翻倍就要查 `site-packages`，v1.52 就是 126MB opencv 混进来）。
- **`tools/` 只按白名单复制**，禁止 `copy_dir("tools")` —— 里面有私钥签发工具。
  新增运行时工具要同步改 `package_pc.py` 白名单，漏了就是又一个静默失效。
- **`package_pc.py` 已有两道硬闸门**：`DEV_ONLY`（开发用重依赖）+ 隐私审计。
  闸门命中是 `SystemExit`，别为了发版把它注释掉；要放行就显式改名单并写进 CHANGELOG。

### 13. 通知权限与通知渠道（v1.55 起）

- **Manifest 声明 ≠ 运行时有权限**：`POST_NOTIFICATIONS` 自 Android 13 起是运行时权限。
  没申请就新装默认关闭，前台服务通知**不进通知栏、只在任务管理器可见**。
  这类问题在 Android 12 开发机上**永远复现不出来**（没有该权限、通知默认通）——
  遇到"本机的边界不像全局"的坑，按 〇·二 §4 主动上报，别拿本机正常当验收。
- **申请位置**：放 `startCamService()` / `startMicService()` **内部**，不要放调用点。
  所有入口（按钮、autoStartMic、权限回调、后台拉起）都经过这两个方法，改一处全覆盖。
- **拒绝也要继续**：用户拒通知时照常起服务。通知是提示不是采集权限，拒了就废掉推流是功能倒退。
- **改渠道重要性必须换 channel id**：Android 对已存在的渠道忽略 importance 修改。
  `MIN → LOW` 这类调整若只改常量不换 id，等于没改（v1.55 用 `agentdash_boot2`）。
- **验收**：跑 `tools/test_v155_notification.py`（13 项静态）+ 真机拉下通知栏截图；
  13+ 无真机就在 handoff 里写明未实测，不许写"已验"。

### 14. 屏幕常亮要让位给「电脑离线」的省电（v1.56 起）

- **「App 在前台就常亮」是有条件的**：电脑关机 / 休眠 / 关掉看板后必须自动放弃
  常亮，让系统 30 秒熄屏。用户实测过「不关手机第二天没电、关了就有电」，
  这不是采集的锅——麦克风待机放锁（v0.49）与相机深度待机（v1.05）一直正常。
- **唯一入口**：`FLAG_KEEP_SCREEN_ON` 只允许在 `applyKeepScreenFlag()` 一处
  add/clear，判断条件是 `keep_screen 设置 && !pcOffline`。别处直接加标志会绕过
  离线判断，等于把省电又关掉。
- **状态翻转点固定**：进 `showOffline()` 置 `pcOffline=true`（必须在 `offlineShown`
  早退**之前**）；`onPageFinished()` 的 `url.startsWith("http")` 分支清回 false。
  不要用 `load()` 重试当「已连上」，那会在还没连上时提前恢复常亮。
- **省电只省屏幕**：前台服务 / `PARTIAL_WAKE_LOCK` / `START_STICKY` / `mic_auto`
  是设计特性，不跟着一起关（11-15 有过整组误关全量回滚的事故）。
- **验收**：在线与离线各读一次 `dumpsys window windows` 的 `KEEP_SCREEN_ON`、
  `dumpsys display` 的 `mScreenState`，等过 30 秒超时；日志只能当辅助证据。

### 15. 屏幕常亮的状态机要在原生层自己闭环（v1.57 起）

- **v1.56 的教训**：把「撤常亮」挂 `showOffline()`、「恢复」挂 `onPageFinished()`
  是错的。WebView 一直显示缓存页时，JS 轮询失败只走重连，**页面回调一个都不来**：
  真机断网 65 秒标志仍在。`RELEASE.md` §14 的翻转点描述以本节为准。
- **规矩**：涉及「外设在不在线」的 UI 状态（常亮、提示、省电），**必须在原生层用
  自己的探活闭环**，不能依赖 WebView 页面是否重载——缓存页是最常见的假在线。
- **探活三要素**：周期 5 秒 / 连续 3 次失败才翻离线 / 一次成功立刻翻回。
  端口从当前 `base` 现读（`basePort()`），写死常量会在端口让位时永远误判离线。
- **v1.58 补充：一个状态只能有一个写入方**。`showOffline()` 曾和探活同时写
  `pcOffline`，重连时来回抖动、屏幕闪。现在 `pcOffline` 只允许 `onPcProbe()` 写，
  提示页只管显示，不参与状态机。加新触发点前先问「谁拥有这个状态」。
- **断网验收要断两条路**：WiFi + USB 网络共享。手机侧命令是
  `svc wifi disable` + `svc usb setFunctions none`，收工用 `svc wifi enable` +
  `svc usb setFunctions rndis` 原样恢复。`ip link set rndis0 down` 要 root，
  adb shell 下静默失败，会得出「已离线」的假证据。

### 16. 手机端不许有「永远在查」的循环（v1.59 起）

- **用户原话**：「不能一直查呀，一直 5 秒查绝对是不行的」。v1.57/58 的
  `pcProbeTick` 就是这种循环——自我调度、屏幕灭了也不停、一晚上上万次连接。
  **这类「为了状态正确而常驻轮询」的设计一律不许再用**。
- **正确姿势**：找系统里**本来就在跑的事件**搭便车。本项目是页面原有的 3 秒
  `/api/stats` 轮询——把它的成功/失败结果经 JS 桥报给原生，零新增请求；
  再在用户点亮手机（`onResume`）时做**一次性**探活兜底。熄屏后零开销。
- **状态写入口只能有一个**：`applyPcOnline()` 幂等切换。多个地方写同一个 UI
  状态必然抖动（v1.57 的 showOffline 与探活互抢就是实例）。
- **区分「离线」和「无权限」**：HTTP 403 说明电脑在线只是授权锁定，
  不能当成电脑关机去撤常亮。
- **静态闸门** `tools/test_v159_standby.py` 必须包含「轮询确已删除」的逐项检查
  （`PC_PROBE_MS` / `postDelayed(this` / `onCreate` 不启动周期任务等），
  防止以后有人把循环又加回来。

### 17. 多网卡回包要按"来源链路"，别无条件优先某一个（v1.60 起）

- **事故**：休眠恢复后 Windows 弹"USB 网络连接"确认框，用户没点之前 RNDIS
  网段实际不通、但网卡还挂着旧 IP。`server.py` 的 `discover_loop()` 旧逻辑
  `netinfo.info()["usb"] or local_ip_for(src)` 无条件 USB 优先，把这个到不了的
  地址回给只有 WiFi 的手机 → 手机一直卡在"正在寻找电脑"，必须手动点弹窗才连上。
- **规矩**：PC 有多个网卡（USB / WiFi / VPN）时，**回给客户端的地址要按请求来源
  链路选**：从哪条链路收到就回哪条链路的地址，认不出来源再按系统路由选，最后
  才兜底。别因为"某条链路通常更稳"就无条件优先它——它不通的时候就坑人。
- **落地**：`netinfo.reply_ip_for()` + 纯函数 `link_of_in()`（可注入网卡数据单测）；
  `info(force=True)` 绕开 10 秒缓存拿不到旧 IP；静态闸门 `tools/test_v160_discover.py`
  必须包含"PC 挂旧 USB IP、手机只有 WiFi → 回 WiFi"这个故障态场景。

### 18. 鉴权不能"默认信任局域网"，配对要用户确认（v1.61 起）

- **事故**：Morty 审计 v1.60 发现高危洞——`/api/pair` 对任何局域网来源直接发
  token，`/setup` 同样显示；拿到 token 后 `POST /api/config` 可写 apps、
  `POST /api/launch` 执行 `os.startfile`，同一 WiFi 任何设备三步即可在用户电脑
  上任意启动程序，每机随机 token 被完全绕过。cam/mic 桥（8868/8869）accept
  后只查 license 不验 token，任何人可推假画面/假音频冒充手机。
- **规矩**：**"在局域网里"不等于"被授权"**。凡是发凭证、改配置、执行程序的
  接口，一律不能只凭来源 IP 判定；要么校验已持有的凭证，要么走一次用户确认。
  配对类接口默认收紧（不发凭证），需要时用**配对窗口 + 用户显式确认**放开；
  流媒体之类的长连接要在**握手阶段验凭证**，验不过 fail-closed 立即断开。
- **落地**：`pair_auth.py`（窗口/确认/失败限速）+ `bridge_auth.py`（桥握手），
  开窗口口 `/api/pair/open` 只认回环地址（局域网攻击者不能自开窗口）；
  已配对设备带凭证直接放行（升级不锁门）；老客户端无凭证仅在窗口内放行一次
  并提示升级。静态闸门 `tools/test_v161_security.py` 必须覆盖三条攻击链、
  桥握手正确/错误/老客户端、失败限速、中英 parity。
- **取舍记录**：新 token 128 bit，但**老 token 原样保留**——加长只对新生成的
  生效，否则已配对设备全被锁门外。失败限速计数里 `rec[1]==0` 表示"累计中
  未上锁"，不能当过期清掉（v1.61 闸门实测抓出过这个 bug）。

### 19. 手机端「自愈」必须只有一个入口，且标志一定要在异常路径清掉（v1.62 起）

- **事故**：手机 watchdog 硬重启后 App 自启了却连不回电脑，用户必须手动重开。
  真机取证四条：① USB 共享每次开启都随机换 `10.x/24` 网段，缓存 `last_ip` 必然过期；
  ② 开机约 45 秒就 `onResume` 重发现，此刻 rndis0 还没 IPv4；
  ③ RNDIS 不在 `ConnectivityManager` 的 Network 列表里（`dumpsys connectivity` 只有
  wlan0），`NET_CAPABILITY_INTERNET` 回调永远不为它触发；
  ④ 离线页没有一行 JS，重连只有「load 失败 → discover → 失败 → load」这一条链，
  而 `discovering` 只在 `discover()` 两个分支里清 —— 中间抛 `Error`（开机内存紧张时
  真会发生）就永久卡死，只能重开 App。
- **规矩**：
  1. **重连只许有一个入口**（`reconnectAsync()`），并发标志的清除点也只能有一处，
     且必须在 `try/finally` 或 `handler.post` 的收尾里 —— **异常路径也要清**。
     分散清除 = 迟早有一条路径漏掉，表现就是"永久卡死"。
  2. **"找到地址"不等于"连上"**：只有页面真的加载成功（且本轮没报错）才置 `connected`。
     失败的主框架也会回调 `onPageFinished`，别无条件当成功。
  3. **查不到事件源时，退避重试要有限且只跑在"未连接"期间**：连上立刻清零，
     用完只等事件。这样既能自愈，又不会整夜空转耗电（v1.59 的"熄屏零轮询"不能破）。
  4. **接口不在 `ConnectivityManager` 里就找系统广播**：USB 共享/RNDIS 用
     `android.net.conn.TETHER_STATE_CHANGED`（实测能收到），别指望网络回调。
  5. **给下一个人留观测手段**：连接层统一打一个 tag（`AgentDashNet`），
     把 `load / reconnect #N / found / discover none / heal #N / connected` 打全，
     真机重启后一条 `adb logcat -s AgentDashNet` 就能判成败。
- **落地**：`MainActivity` 的 `reconnectAsync / scheduleHeal / applyFound /
  markConnected / registerTetherReceiver`；离线页加 `AgentDash.offline()` 可点重试。
  验收：把缓存地址改成死地址 → 0.4 秒自愈；`iptables` 丢弃 UDP 8866 模拟"网络晚到"
  → 放行后下一轮自动连回，全程零手动。
- **补一条（v1.61 回归，2026-12-11 真机联调抓出）**：**凭证注入要跟着进程边界走**。
  `bridge_auth.configure(TOKEN)` 只作用于看板进程，麦克风桥在 `mic_worker.py`
  独立进程里，token 为空 → 新 APK 的 `AGENTAUTH` 握手全部 fail-closed，
  现象是「手机在推、电脑 frames=0」。改法是 server 把 token 写进 `AGENTDASH_TOKEN`
  环境变量、worker 起桥前 `configure_from_env()`；**不要在 worker 里另读 apps.json**
  （分发包里可能是出厂模板/旧 token）。同理：服务可能被 App / 开机跳板 / adb 看门狗
  任一方拉起，**token 必须能从本地偏好兜底取到**，不能只依赖某一个调用方传参。

### 20. 「A 处写状态、B 处读状态」的链路，必须做端到端测试（v1.63 起）

- **事故**：v1.61 安全修复交上去，Morty 实测打回 3 条必修 —— 而 v1.61 自带的
  `test_v161_security.py` **44 项全过**。原因是那 44 项全是静态断言（「源码里有这一行」），
  三条 bug 都属于「代码写着对、跑起来错」：
  ① `_pair_prompt` 点同意时既写 `_PAIR_APPROVED` 又把 pending `pop` 掉，轮询再 `confirm`
  必然空 → 新机永远配不上；② `/setup` 的 `trusted` 带了 `window_open()`，窗口一开
  任何局域网设备直接拿 token；③ `read_handshake` 逐字节读进 `buf` 后丢掉，
  老 APK 首帧被吞光（实测 208 字节剩 0）。
- **规矩**：
  1. **凡是「A 处写状态、B 处读状态」的逻辑，静态断言不算验证**。批准状态、连接标志、
     队列消费这类跨函数/跨请求的状态，一律用端到端方式验：真 HTTP 打真 `Handler`
     （见 `tools/test_v163_pair_e2e.py`）、真 `socketpair` 按字节核对。
  2. **静态断言只用来锁接线**：谁调谁、调用顺序对不对、旧实现有没有残留。
     它可以和端到端测试并存，但不能替代。
  3. **一次性消费的状态要能被重复读验出来**：写「只能取一次」就一定要测第二次失败，
     否则等于没写。
  4. **别让「窗口开着」等于「可信」**。临时授权窗口只约束"能不能发起申请"，
     不能顺带把"已授权"也给了 —— 那等于把人工确认架空。
  5. **鉴权/握手类改动，只许"偷看"不许"读走"**：老协议的字节要原样留给解析器，
     宁可多一次 `MSG_PEEK` 判定，也不能先读后丢。
- **落地**：`pair_auth.take_approved()`（一次性、带 IP 校验与过期）、
  `server.py` 删除独立批准集合、`/setup` 只认本机或已配对、
  `bridge_auth.read_handshake()` 改 `MSG_PEEK`。
  验收：`tools/test_v163_pair_e2e.py` 34 项全过，且其中「点同意后轮询拿到 token」
  「老APK首帧一字节不少」两条在修复前必须是红的（改回去能复现失败）。


### 21. 链路"自认为连着"比断线更危险；退避和降级不能互相饿死（v1.64 起）

- **事故**：v1.63 实测杀掉电脑端 mic_worker 后，手机连续 152 秒 `on=false`，
  看门狗每 20 秒用 adb 重发启动信号都无效；必须手动 stop/start。
  根因是 4 层叠加：`Socket.isConnected()` 对端关闭后仍为 true → 坏 socket 被当成正常；
  写失败把 `nextRetryAt` 推到 3 分钟；`noteLinkFail()` 要「连续 8 秒失败」才降级，
  可退避期里循环直接 continue、根本不尝试，8 秒永远攒不满 → `linked` 卡在 true；
  而 `retryNow`（看门狗唤起时置位）**只在 `!linked` 分支被读取**，完全失效。
- **规矩**：
  1. **不要只用 `isConnected()` 判活**，它只表示"曾经连上过"。必须有写失败/读超时的
     主动降级路径，且这条路径要能真正走到"未连接"状态。
  2. **退避不能把降级条件饿死**：若降级要求"连续 N 次/ N 秒失败"，退避期间必须仍做
     最少次数的尝试（本例：写失败 2 秒短重试、连续 3 次直接降级），
     否则状态机永远停在中间态。
  3. **外部唤醒信号要在所有相关分支被读取**：`retryNow` 这类置位信号只在一条分支检查，
     另一条分支卡住时就成了摆设。加信号时先画清楚状态机再落代码。
  4. **修这类状态的闸门不能只做静态断言**：要有"杀掉对端 → 观察自动恢复"的真机证据，
     静态闸门只负责锁住"新老行为都在"。



### 22. 要写到别人电脑上的脚本，必须随包分发 + 路径动态推导（v1.65 起）

- **事故**：v1.64 给 WorkBuddy 做的语音提示钩子，脚本放 `tools/`（不进分发包）、
  command 写死开发机 `E:/Projects/agentdash/...`、注册只在我本机 settings.json。
  结果：别人装了 v1.64 完全没有这个功能。这和 v1.34/v1.35 的 `hermes_hook.py`
  是同一个坑 —— 那个当时已记进本规范，v1.65 又踩了一次。
- **规矩**：
  1. **脚本放 `dashboard/`**，不放 `tools/`（后者只有两个白名单文件进包）。
  2. **路径零硬编码**：`sys.executable` + `__file__` 推导；Windows/Git Bash 转正斜杠加引号。
  3. **写别人配置只认自己的条目**，幂等、备份、自检、失败回滚，别的配置一字不动；
     老版本手工装的条目也要能被认领替换（用 command 特征兜底）。
  4. **脚本本体不复制到用户目录**，command 指向包内文件，升级自动生效、不留旧副本。
  5. **闸门必须模拟异机**：换 HOME、预置别人的钩子，验安装/幂等/卸载/不覆盖，
     不能只在开发机上跑通就交付。
- **落地**：`dashboard/workbuddy_hook.py`、`tools/test_v165_workbuddy_portable.py` 40/40。



### 23. 鉴权失败限速不能被自己的自动重试喂饱（v1.66 起）

- **事故**：v1.66 前手机每轮重载都无凭证 GET `/api/pair` → `pair_auth.fail()` +1，
  约 30 秒攒满 10 次把**自己 IP 锁 5 分钟**；被锁后连 `/api/stats` 都 403，
  页面 `setOnline(false)`×2 → `offline()` → 重载 → 再失败 → 死循环黑屏，用户完全无法使用。
- **规矩**：
  1. **任何自动重试 / 定时请求都必须带凭证**，不能依赖"反正上次带过了"。
     新设备第一次没有凭证要走明确的配对流程，不能默默 fail。
  2. **失败限速的检查顺序要知道**：`is_locked` 在 token 校验之前，被锁期间正确 token 也无效。
     设计自愈路径时必须考虑"锁定期内怎么办"，否则自愈触发源会变成锁的燃料。
  3. **前端重载不是万能药**：403/426 是鉴权问题，重载页面解决不了，反而放大。
     `offline()` 这类"整页重载"只该用于真网络故障，不该由鉴权失败触发。
  4. **诊断要有真机证据**：这类 bug 电脑无头浏览器全绿。用 adb 抓图 + logcat +
     临时访问日志（抓完即撤）看到 403 序列，才能定根因，不能靠猜。


### 24. 带 `?k=` 的旁路请求不许先喂失败计数（v1.67 起）

- **事故**：v1.66 只修了 `fetchToken()`，主页 `<img>` 图标仍走 `_authed_any()`；
  原实现先调 `_authed()`，没有 `X-Token` 就先 `pair_auth.fail()` +1，
  再用 `?k=<TOKEN>` 放行 —— 计数已经记上了。9 个图标一次加载攒满 `FAIL_LIMIT=10`，
  手机 IP 被锁，stats 403 → `offline()` → 重载 → 再攒 fail，用户主页面黑屏、设置页不可用。
- **规矩**：凡是为 `<img>` / 下载链接等"带不了请求头"的场景开的 query-token 旁路，
  **必须先比对 token，命中就直接返回成功**；只有没带或带错时才回退到常规 `_authed()`。
  任何"先记失败、后补成功"的顺序都算缺陷，失败计数是不可逆的燃料。
- **排障口径**：出现"带正确 token 仍 403"先查 `pair_auth.is_locked(src)` 与 `_FAILS`，
  再查 token；不能只盯着 token 字符串。被锁期间 `is_locked` 在 token 校验之前，正确 token 也无效。
- **诊断收尾**：临时 `Handler.log_message` 访问日志、`logs/diag*.log` 抓完即撤；
  `tools/test_v167_icon_auth.py` 会检查代码里没有诊断残留。
- **落地**：`dashboard/server.py` 的 `_authed_any()` 先查 `?k=`；闸门 `tools/test_v167_icon_auth.py`。
- **真机证据**：adb 抓图 + logcat 确认主页面 90 秒、静置 60 秒、设置页左右两栏全页无黑屏/错位。


## 五、回滚（每个版本都要能退回去）

用户 2026-11-30 交代：「每次改动都要在之前基础上改动，而且做好版本管理可以回滚」。
所以每版都必须同时留下**两条**回滚路径：源码能退、二进制也能退。

### 1. 只做增量，不改历史

- 每版都是在**上一个 tag 之上**加一个小 diff，不重写文件、不 `--amend`、不 `push --force`。
  看增量：`git show --stat v1.32`，插入行数应该是几十到两三百，出现「整篇重写」就是出事了。
- **CHANGELOG 只追加，不改旧小节**。要撤销某一版，就在旧小节标题下加一行「本小节已撤销 + 原因」，
  不删原文。
- 撤销 tag 属于改历史：**必须先得到用户点头**，并且要确认 `git diff 上一版 该tag -- dashboard apk` 为空
  （即那一版确实没有运行代码改动）。

### 2. 源码回滚

```bash
git log --oneline -10              # 先看清楚要退到哪
git show --stat v1.31              # 看那一版改了什么
git reset --hard v1.31             # 整个工作区退到那一版（会丢未提交改动，先 git stash）
# 或者只退某些文件：
git checkout v1.31 -- dashboard/ apk/
```

tag 在本地和裸仓库 `backup` 上都有：`git ls-remote --tags backup` 可核对。

### 3. 二进制回滚（别只退代码，包也要退）

| 文件 | 位置 |
|---|---|
| 手机端 APK / AAB | `dist/AgentDash-vX.YZ.apk`、`dist/AgentDash-vX.YZ.aab` |
| Play 版自测 APK | `dist/_archive/AgentDash-vX.YZ-play.apk` |
| PC 绿色版 / 安装器 | `dist/AgentDash-PC-vX.YZ.zip`、`installer/output/AgentDash-Setup-vX.YZ.exe` |
| 早期只有 zip 的版本 | APK 在 zip 里：`AgentDash-vX.YZ/AgentDash.apk`（v1.29 就是这么补回 `dist/` 的） |
| 已交 LABOR 的件 | 按 fid 从平台取回，`GET /api/files/<fid>` |

⚠️ **回滚代码不会回滚已经发出去的包**：APK 里的常量是编译期固化进 dex 的，
旧包里带着什么（比如 v1.29 的开发机内网地址）退回源码也消不掉，只能发新版本覆盖。

### 4. 对外回滚

`dist/latest.json` 的 `version` / `download_url` 由 Morty 侧更新；回滚要同时改下载页与
`latest.json`，否则用户下的还是新版。

## 六、验收


- 静态：全量 `py_compile`、i18n `check_parity()` 四项全空、
  敏感信息与端口残留扫描、APK 用 JDK17 编译通过。
- **界面改动 = 多语言改动，一次做完，不许只做中文**（用户 2026-12-02 定：
  「以后你改任何界面相关的内容，比如这次的设置里面的常亮按钮，你要记得其它语言也要改好」）：
  凡是**用户看得见**的东西——按钮、标签、设置项、提示语、错误文案、托盘菜单、安装器页面——
  在同一个提交里必须同时补齐 `dashboard/i18n.py` 的 `UI_ZH` / `UI_EN`（TTS 文案补
  `TTS_ZH` / `TTS_EN`），前端一律走 `data-i18n` 或 `t()`，**禁止在 HTML/JS 里直接写中文**。
  验收四条一起看：①`check_parity()` 四项全空；②新增键在 ZH/EN **两边都有**；
  ③界面里搜不到裸中文（注释除外）；④**改完重启服务，并在真机英文界面截图确认**。
  只加中文就发版 = 英文用户看到空白或中文，算缺陷不算遗漏。
- **`i18n.py` 改完必须重启服务才算生效**（2026-12-02 踩坑）：文案表是服务进程启动时
  读进内存的，进程不重启，页面下发的还是旧表，缺键就退回 HTML 里的中文兜底。
  v1.46 就栽在这：`UI_EN["keep_screen_label"]` 明明写了，`check_parity()` 也是空的，
  但 PC 端跑着当天 12:46 的旧进程，英文界面里「屏幕常亮」一直显示中文，
  看起来像「漏了英文」其实是**没部署**。
  所以「跑测试通过」不等于「用户看到对」——**验收必须看真机英文界面**。
  排查手段：`curl 'http://127.0.0.1:8865/?k=<token>' | grep -c 'Keep screen on'`，
  下发页面里没有目标英文就说明进程是旧的。
- 真机：产品版尚未验收；端口错开后两套可同时运行，
  但共用 adb server（15037），`adb forward` 规则会冲突，建议不要同时跑。
- 动运行态（重启服务、改 USB 共享）前确认手机 cam/mic 是否在推；
  收工前必须亲手恢复，不能只丢一句"你自己点一下"。
| 2026-12-02 | **四章 §6 修订「常亮标志只在关开关时清」**：`onPause`/`onStop` 都不许 `clearFlags`，停掉的窗口不在可见列表里、留着对省电零影响；清掉只会在 resume 瞬间留空档；`tools/test_v147_keep_screen.py` 为闸门；排查用 `adb logcat -s AgentDashKeep` | 用户报「常亮又灭了」，实测前台本来有效，老写法在 onPause 清标志留空档 |
| 2026-12-02 | **六章「界面改动 = 多语言改动」**：任何用户可见文案（按钮/设置项/提示/错误/托盘/安装器）必须在同一提交里补齐 `UI_ZH`+`UI_EN`（TTS 补 `TTS_ZH`+`TTS_EN`），前端走 `data-i18n`/`t()`，禁止 HTML/JS 里写裸中文；验收看 `check_parity()` 四项全空 + 新键两边都有 + 界面搜不到裸中文 | 用户 2026-12-02：「以后你改任何界面相关的内容，比如这次的设置里面的常亮按钮，你要记得其它语言也要改好」。`check_parity()` 只查键对齐，查不出「新界面文字压根没走 i18n」 |
| 2026-12-02 | **六章补「i18n 改完必须重启服务 + 真机英文界面验收」**：文案表是进程启动时读进内存的，不重启则缺键退回 HTML 中文兜底；验收不能只看 `check_parity()`，要在真机英文界面截图确认；排查用抓 `/` 页面 grep 目标英文 | v1.46 的 `keep_screen_label` 英文早就写了、parity 也空，但 PC 端跑着 12:46 的旧进程，英文界面一直显示「屏幕常亮」，被当成「漏了英文」，绕了一大圈才发现是没部署 |
| 2026-12-11 | **四章 §23 限速不能被自己重试喂饱**：自动重试必须带凭证；is_locked 在 token 校验前，锁定期正确 token 也无效；403 不该触发整页重载；手机 bug 必须 adb 真机取证 | v1.66 手机 fetchToken 无凭证每轮 fail+1 攒满锁死，stats 403 → offline 死循环黑屏 |
| 2026-12-11 | **四章 §22 第三方接入脚本随包 + 路径零硬编码**：脚本进 dashboard/；command 动态推导；写用户配置幂等/备份/只删自己条目；闸门模拟异机 | v1.64 的 WorkBuddy 钩子放 tools/ 不进包且写死开发机路径，别人装了没有 |
| 2026-12-11 | **四章 §21 退避不能饿死降级**：isConnected() 不等于活着；外部唤醒信号要在所有相关分支检查；修状态机必须给真机恢复证据 | v1.63 杀 mic_worker 后手机静默 152 秒，看门狗 adb 唤起全被吞 |
| 2026-12-11 | **四章 §20 跨函数状态必须端到端验**：静态断言不算验证；一次性消费要测第二次失败；授权窗口≠可信；鉴权握手只许 peek 不许读走 | v1.61 的 44 项静态闸门全过，却被 Morty 实测打回 3 条（配对批准被 pop、`/setup` 窗口绕过确认、老 APK 首帧被握手吞掉） |
| 2026-12-11 | **四章 §19 自愈链路单入口 + 异常路径必清标志 + 有限退避 + 事件源**：手机端重连收口到 `reconnectAsync()`、`discovering` 只在 post 收尾清、`connected` 只认页面真加载成功、未连接时有限退避（8 次≈3.7 分钟）用完等事件、USB 共享用 `TETHER_STATE_CHANGED` 系统广播、连接层统一 `AgentDashNet` 日志 | 手机 watchdog 硬重启后 App 自启却连不回电脑，必须手动重开；诊断发现 RNDIS 不在 ConnectivityManager 里、离线页无 JS、`discovering` 异常路径漏清 |
| 2026-12-11 | **四章 §24 带 `?k=` 的旁路请求不许先喂失败计数**：query-token 旁路必须先比对 token 命中即返回；"先 fail 后成功"顺序算缺陷；带正确 token 仍 403 先查 `_FAILS` 锁定 | v1.66 只修 `fetchToken()`，主页图标 `/api/icon` 仍因 `_authed_any()` 先调 `_authed()` 攒满 fail 锁死手机 IP，用户主页面黑屏/设置页不可用 |
| 2026-12-19 | **Rust 线窗口管家记忆不许点菜单时现读 GetForegroundWindow**：点托盘菜单那一刻前台已变 shell/菜单（explorer 黑名单）→ 旧实现永远 None 不保存；改后台线程 150ms 记最近可记忆前台窗口快照（FocusSnap，300s 有效），记忆/不再记忆用快照；写盘失败必须回滚内存表并明确返回失败（不许 `if save() { Some } else { Some }`）；闸门 `tools/test_rust_v039.py` + ignored 真机联调 `live_capture_remember_restore` | 用户 2026-12-19 01:52 真机「点了记忆没反应也没保存」；根因是 r0.35 的 remember_foreground 取前台窗口时机错误 + save 失败被掩盖 |
| 2026-12-20 | **Rust 线自动更新必须就地覆盖旧安装目录，不许装到新版本目录**：新目录 exe 路径变了 → Windows 防火墙按路径绑定的放行规则失效、弹窗取消即生成阻止规则 → 手机断连；就地更新保留 `dashboard\apps.json`/`license_state.json`/`window-keeper.json`（更新前后哈希不变）、Run 键/快捷方式不动；安装/更新时调 `tools/ensure_firewall.ps1` 预置端口放行（TCP 18865/8868/8869 + UDP 8866，缺才 UAC 提权 netsh）；闸门 `tools/test_rust_v042.py` + `test_rust_v028.py` 就地语义 | 2026-12-20 r0.41 联网更新实测：新目录丢 window-keeper.json + 防火墙阻止致手机断连；长生天尊经 LABOR t_a6a927394360 批准 r0.42 就地更新 |
| 2026-12-21 | **Rust 线内存清理只许安全修剪后台工作集**：`EmptyWorkingSet` 句柄必须 `PROCESS_QUERY_LIMITED_INFORMATION` + `PROCESS_SET_QUOTA`（0x1000 + 0x0100），误用 `PROCESS_VM_OPERATION`（0x0008）会静默 0 处理；自动清理默认关、阈值/最小释放后端 clamp、深度清理才一次性 runas 提权；跳过前台/系统/安全进程、不杀进程；闸门 `tools/test_rust_v043.py` | 2026-12-21 r0.43 首轮实测 `processed=0`、可用内存没变，查微软文档确认权限组合错误；LABOR t_3693fef98ee4f352 要求真实前后数值 |
| 2026-12-21 | **Rust 线查到新版必须给可点的更新入口 + 明确「是/否」**：`check_json()` 每次检查（成功/失败分支）都要清 `percent/file/downloaded/size`，否则上一版遗留的 `downloaded/100%/旧包` 会污染新版本的 `available` 状态；前端更新按钮在 `available/downloaded/error` 都要显示，检查发现新版立即弹确认，确认才下载、下载完再确认才安装，不许静默安装；闸门 `tools/test_rust_v044.py` | 2026-12-21 用户真机：r0.42 检测出 r0.43 却点不到更新；`/api/update/status` 显示 `available + 100% + r0.41.zip`，磁盘只有旧包，前端按钮只在 `downloaded` 显示 |
| 2026-12-21 | **Rust 线留在安装目录的 bat 必须自隐藏 + 安装器必须让用户选目录**：`启动AgentDash.bat`/`start-rust-test.bat` 双击入口开头要判 `%~1`，非 hidden 参数一律转发 `start-hidden.vbs` 后 `exit /b 0`，只有 vbs 传来的 hidden 才跑主流程（原末尾 pause 条件保留）；Inno `DisableDirPage` 默认 `auto` 会在检测到旧安装时跳过选择页，必须显式 `no` 才每次让用户选盘符/目录；就地更新走 `{app}` 变量跟随所选目录、防火墙规则按端口不按路径；闸门 `tools/test_rust_v045.py` | 2026-12-21 用户真机：截图弹 `启动AgentDash.bat` 黑色控制台（快捷方式/Setup/自启都指向无窗口 vbs，是双击 bat 这条入口没自隐藏）；安装包默认落 C 盘 `%LOCALAPPDATA%` 没给选 |
| 2026-12-21 | **Rust 线内存释放提示必须标「可用/已用」+ 立即刷新顶部卡片 + 差值带符号**：`mem_tip_free`/`mem_status` 不许只写「内存」；结果 JSON 必带 `delta_mb`（带符号），不许用 `saturating_sub` 把回落截成 0；前端点完一键/深度释放立即 `tick()` 回读顶部卡片，不能只刷设置页文字；安全修剪后进程重新取回内存导致数字回升属正常，文案要写明，不承诺永久降低；闸门 `tools/test_rust_v046.py` | 2026-12-21 用户真机：「越释放内存越多」。实测释放有效（可用 8.8→10.4 GB / 已用 7.2→5.5 GB，CIM/PDH 交叉一致），但提示把可用写成「内存」且顶部卡片等 3 秒轮询，负差值又被截成 +0 MB，造成假象 |
| 2026-12-21 | **r0.47 Rust 线更新失败必须明确报错 + 说明页 ips 契约对齐**：`/api/update/status`、`/download`、`/install` 的 403/失败不许被前端 `.catch(()=> ({}))` 静默吞掉，必须显示 `upd_err_auth`（刷新/重开看板）或对应失败文案；更新按钮按 available/downloaded/error 换文案并高亮；`pages.rs` 给 `render_page.py` 的 `ips` 只传纯 IP 字符串数组，不许传 `[名称, IP]` 二元组；闸门 `tools/test_rust_v047.py` | 2026-12-21 用户真机：能看到有新版但点更新没反应（旧 token 致 status/download 403 被吞）；托盘「打开看板」是裸兜底页（ips 传二元组致 /setup 崩 + 工具沙箱内起的生产进程子进程被拒） |
| 2026-12-22 | **Rust 线内存整理只跳过「有可见窗口」的进程，不再连坐同应用子进程/同名进程；界面主显示「已用 / 全部」**：`free_up_safe()` 用 `EnumWindows` + `IsWindowVisible` 收集可见顶层窗口 PID，仅跳过 `is_protected`（系统/安全/前台/自身）+ 这些 PID，其余后台工作集照常 `EmptyWorkingSet`；权限组合 `0x1000\|0x0100` 不变、不杀进程；`mem_status` 主显「已用 {used} / {total} GB（可用 …）」，「释放」统一改「整理」并注明回升/短时反超属正常；闸门 `tools/test_rust_v048.py` | 2026-12-22 用户：r0.46 后过狠版一键只剩 4–5 个进程、~88 MB，反馈「点击清理都没有用了」；放宽后修剪 1871 MB / 39 个，60 秒无回涨尖峰；用户要求直接看「已占用 / 全部」 |
| 2026-12-23 | **Rust 线更新给三档模式 + 确认一次后静默安装，托盘更新行改为打开看板**：`update_mode` ∈ manual/download/full（旧 `auto_update=true` 兼容 download），download 只自动下载校验，full 下载完成后自动静默就地安装重启；手动模式不后台联网；托盘 `ID_UPDATE` 点击改为打开看板、不再发托盘气泡（只在界面显示状态）；看板 `beginUpdateFlow()` 一次确认（`upd_confirm_update`）后直接下载+安装，不再二次确认；闸门 `tools/test_rust_v049.py` | 2026-12-23 用户：托盘那行「r0.46 · 有更新可用 r0.48」点了没反应（只发气泡）；要求跟常见软件一样三档更新方式、点一次确认后静默装完、不要托盘气泡 |
| 2026-12-23 | **Rust 线桌面端要有正式原生窗口，看板/设置/窗口管家/内存/更新合进同一个窗口**：`--desktop-app` 子进程用 tao + wry/WebView2 开窗加载 `/?app=1`（`__AGENT_APP__` 注入），托盘左键双击/「打开桌面窗口」拉起窗口（单实例事件 `Local\AgentDashDesktopFocus` 已开则提前台），右键「打开看板」仍走浏览器；WebView2 用户数据目录必须放 `%LOCALAPPDATA%\AgentDashRust\WebView2`（不能放安装目录，Program Files 不可写）；`/api/wk/*` 读写窗口管家配置（只回进程名/矩形）；APP 外壳宽侧栏 + 顶部快捷条（一键整理内存/更新）+ 窗口管家页；闸门 `tools/test_rust_v050.py`（真实开窗验证必须在沙箱外，沙箱内 WebView2 渲染器起不来会白屏） | 2026-12-23 用户：电脑端分看板页和设置页都在浏览器打开太 low，要 Rust 桌面窗口，把看板、固定窗口小工具、一键整理内存、更新都整合在同一个框里；左键双击直接开桌面窗口 |
| 2026-12-23 | **手机端重连必须优先 USB 网络共享，不许被 WiFi 首包抢走**：`discover()` 收集 UDP 响应时优先采用 USB 共享网段（`rndis`/`usb` 网卡前缀）返回的电脑地址，同一轮里再等一会儿 USB 那条，没有 USB 响应才用第一个（WiFi 兜底）；`preferUsbAsync()` 改走 `discover()`+`applyFound()`（旧 TCP `.1/.168` 找不到 DHCP 分配的电脑地址）；页面从离线恢复在线时重新选路；`applyFound` 记住 `last_usb_ip` 给 TCP 兜底优先试；闸门 `tools/test_v170_usb_prefer.py` | 2026-12-23 用户：电脑重启/重连后手机一直挂在 WiFi，USB 明明插着；实测新 APK 启动 last_ip=WiFi 时 logcat `found 10.157.26.65:18865` 立即切 USB，麦克风 `link=usb` |
| 2026-12-23 | **r0.51 启动页双端可编辑 + 手机端窗口管家并入内存页 + 日志双端适配 + 内存整理 Wise 风格动画弹窗**：启动页编辑态（改名/左右移/删除/添加网址补 https 默认名取域名/从文件夹选）统一走 `POST /api/config {apps}` 回写归一化结果，双端共用 apps.json 3 秒同步、布局同 3 列；手机端非 APP 窗口该 tab 标题「内存」+ 芯片图标 + 页首内存块与一键整理（APP 下隐藏走顶栏），`renderWk()` 去掉 `if (!APP) return` 且非 APP 也 wireWk/5 秒刷新；日志页 `#logWrap` 桌面两栏/手机单列、事件结构化行最多 30 条带计数、用量结构化行；内存整理弹窗 `#memModal` 圆环进度+扫描动画→已整理 MB/前后已用可用/明细/备注，仅结果态可关，`memTidyModal` 最短约 1.4 秒、三处入口共用、保留 `tick(); // r0.46`；闸门 `tools/test_rust_v051.py` | 2026-12-23 用户：启动页要能直接调节、和手机同步、两边都能设、布局手机怎样电脑就怎样；手机端窗口管家和内存融一起、多显示内存并一键整理；AI CODING 日志两端都要适配；内存整理点完弹 Wise Memory Cleaner 风格清理动画、显示清理多少与当前内存状态、确认关闭 |
| 2026-12-23 | **r0.52 修 Rust 线 /api/icon 404（快捷方式无图标）**：`http::query_param` 不解码，前端 `quote_url` 传来的 `p`（`%3A`、中文 `%XX`）直接给 `fs::metadata` → 全部 404 no icon（带 `icon` 静态字段的 exe 不受影响）；`hardware.rs` 加 `url_decode()`，`api.rs` `/api/icon` 先解码；`icon.rs` `lnk_candidates` 补 ANSI/GBK 扫描（`MultiByteToWideChar` CP_ACP）修夸克类只存 ANSI 路径的 .lnk，`build_pixels` 取图标前 `/` 转 `\`；闸门 `tools/test_rust_v052.py` | 2026-12-23 用户：恢复的 YouTube / Reddit / X / 抖音 / 夸克只显示首字没图标，Hermes/OBS/Zoom 正常；实测 `/api/icon` 对 ico/exe/lnk 全 404，解码后逐个返回正确图标 |
| 2026-12-24 | **r0.53 版本线统一 + 手机开机 USB 优先重连**：用户拍板后续只用 Rust 线，弃用 1.xx，根 `VERSION` / `rust/VERSION` / APK `versionName` 全统一 `r0.53`，一次改动两端同步 +0.01，APK `versionCode` 单调递增 172（不回退）；手机 `preferUsbAsync()` 有界重试 10×3s + `hasUsbTetherIface()` + `applyFound()` 补触发，修电脑开机后 WiFi 先通、RNDIS 晚就绪停留 WiFi；闸门 `tools/test_v171_usb_retry.py` 跟随 r0.53 | 2026-12-24 用户：全项目统一 r0.53 一条进度、两端同步；单修开机后 USB 仍显示 WiFi |
| 2026-12-24 | **r0.54 出厂默认看板排版对齐用户本机最美观的 8 块**：`config_store.rs` + `dashboard/server.py` 新增 `DEFAULT_BLOCKS`（mem/net/top/cpu/gpu/quad/procs/log），`summary_of()` / `BLOCKS` 空配置回退到它；`ALL_BLOCKS`（13 块）保留为设置页全量可选项，用户可自行加回；版本线同步 +0.01（r0.54 / versionCode 173），「小管家与连接页」规划顺延到 r0.55；闸门 `tools/test_rust_v054.py`（空配置默认 8 块 / all_blocks 13 块 / 自定义持久化 / 空 blocks 拒绝不污染） | 2026-12-24 用户：看板默认按自己本机排的「内存 GPU 四合一这些」来，最美观 |
| 2026-12-24 | **r0.55 桌面「小管家」+「连接」页、设置页瘦身、手机内存页一屏重排**：桌面 `#p-wk` 升级「小管家」（内存圆环+一键/深度整理+自动整理滑块/开关+窗口管家，设置页内存块移入，保留旧 ID 兼容 v043~v051 闸门）；新增桌面专属 `#p-conn` 与 `src/conn_ops.rs` `/api/conn/*`（status + 11 POST，全部 token 鉴权，复用 tray.rs 函数不改其行为）；桌面设置页隐藏手机端偏好组；手机 `#wkPhone` 两栏一屏不滚动、双整理大按钮 + 窗口管家三按钮、不显示已记忆列表与自动设置；托盘右键菜单与手机导航完全不动；i18n 中英 +46 键（573→619）、版本统一 r0.55 / versionCode 174；闸门 `tools/test_rust_v055.py` + 无头 Chrome CDP 15/15 | 2026-12-24 用户拍板、要求把昨晚沟通的方案落地（规划 `docs/规划-r0.55-小管家与连接页.md`） |
| 2026-12-24 | **r0.56 修 updater 升级后旧状态残留 + 接 Codex hooks（LABOR t_99494dca76ba629e）**：updater `load_state()` 磁盘 current 与当前版本不一致时整段作废回 idle，`state_is_fresh_and_newer()` 在 state_json/start_download/staged_path 二次校验杜绝显示「有更新可用 <旧版>」或降级安装；新增 `src/codex_hook.rs` 接 Codex hooks（`~/.codex/hooks.json` 一键安装/卸载、备份只追加、MARKER 识别、自检回滚；`--codex-hook` 子进程 PermissionRequest 同步决策 stdout 输出 Codex allow/deny 决策格式、超时不输出交回终端绝不自动放行、Stop 上报完成事件；`/api/codex/*` 全部 token 鉴权、批准卡片含完整命令+cwd 防误点）；前端 `#cxAppr` 批准卡片 + Vibe Coding 会话状态 chip + 桌面连接页一键接入卡；i18n +24 键（619→643）；版本统一 r0.56 / versionCode 175；闸门 `tools/test_rust_v056.py`。按用户要求本机生产暂不升级、先不上传，打包齐全放桌面交付夹由用户自行上传并测试自带更新 | 2026-12-24 用户：修 updater 疑点 + 接 Codex Hook，做完只加版本号先不上传、全放同一桌面文件夹 |
| 2026-12-25 | **r0.57 原生 Rust Dock + 桌面启动首帧**：桌面窗口隐藏创建、前端首帧 IPC 后再显示（页面加载完成 + 2.5s 总超时兜底）；关窗隐藏保温，`open_desktop()` 优先 `focus_existing()` 唤醒已有子进程，主进程退出 `desktop::terminate()` + 子进程 `/api/ping` 探活防孤儿；托盘延迟 3s 预热 `--desktop-app --hidden`（`desktop_prewarm` 默认 true 可关）；Dock 全原生 Rust（`src/dock.rs` 分层窗口自绘，底部居中、图标大小 36~96、悬停放大 1.2~1.6、拖动排序经 `reorder_apps` 原子写回只改顺序、可选自动隐藏），图标/顺序同启动页 `apps.json`；配置写入与 `/api/config` 共用 `WRITE_LOCK`；`AGENTDASH_RUST_DOCK=off` / `AGENTDASH_RUST_PREWARM=off` 闸门开关；闸门 `tools/test_rust_v057.py` | 2026-12-24 用户：加一个像 BitDock 的居中 Dock 开关，图标大小可调/移动/悬停放大即可；双击桌面端白屏 1~2 秒要解决首帧；不整体重写 WebView，但 Dock 要全 Rust。`.appOnly{display:inline}` 会覆盖 `#desktopSec{display:flex}`，必须显式写 `html[data-app="1"] #desktopSec{display:flex}` |
| 2026-12-25 | **r0.58 就地更新抗文件占用（通用）**：updater `build_install_ps1` 覆盖前按 `ExecutablePath` 位于旧安装目录通用清理所有子进程（adb/zoomcam python/WebView2 等，斜杠规范化、最多 3 轮，不靠进程名白名单）；单文件覆盖失败只记 `install-failed.log` 不中断；末尾无论如何兜底重启，杜绝「主进程被 taskkill 杀掉、子进程锁文件致安装中断、服务停摆、目录半新半旧」；cargo test 170 passed/1 ignored + 隔离模拟双场景实测 | 2026-12-25 用户点 r0.55→r0.57 更新报 adb.exe 被占用卡死，并指出「更新不能只顾本机，要考虑其它人电脑环境」 |
| 2026-12-25 | **r0.59 启动页 Dock 一键开关**：启动页 `.ticker` 新增 `#launchDockBtn`（仅桌面 APP），随 `CFG.dock_enabled` 切换「打开 Dock / 关闭 Dock」+ 绿色高亮，点击 `saveCfg({dock_enabled})` 并同步设置页 `#dockEnabledGrid`；i18n +2 键（658→660）；版本 r0.59 / versionCode 178；无头 CDP 10/10 | 2026-12-25 用户：要在「启动」页直接加一个打开/关闭 Dock 的按钮，不是藏在设置里 |
