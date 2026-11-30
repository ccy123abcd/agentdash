# AgentDash v1.20 — Handoff

- 单号：`t_c5cfb1f481be`（标题已由 Morty 改为 v1.20）
- 仓库：`E:/Projects/agentdash`，HEAD `73435ba [v1.20]`，tag `v1.20`（== HEAD），已推裸仓库 `backup`
- 交付版本：**v1.20**（不是标题早期的 v1.13 / v1.15）
- 交接时间：2026-11-29

---

## done（做完的）

### 1. 崩溃修复 —— 「电脑重启/唤醒后手机连不上」的真因
- 证据：`logcat` 抓到 `FATAL EXCEPTION: mic-send` → `ArrayIndexOutOfBoundsException: length=1; index=1 @ MicService.ensureSocket`。
- 真因：`hosts` 是 `volatile String[]`，主线程 `setHosts()` 整组替换数组，后台 `mic-send` / `cam-send` 线程在「读 length」和「取下标」之间被换掉 → 越界 → 进程死 → 摄像头和麦克风一起没。电脑偏偏是「连不上才推地址」，所以每次唤醒几乎必撞。
- 修法：`ensureSocket()` 先快照 `String[] hs = hosts;` 全程只用快照；`hostIdx` 越界兜底；`failover` 先判空再取模（原来可能除零）；`CamService` 同一 bug 一并修；`addHost` 加 `synchronized`。
- 版本：v1.16，APK `versionCode 116 / versionName 1.16`。

### 2. 设置页重排（用户报「内容挤在一起、快捷启动太小」）
- 7 张分组卡片：状态页模块 / 手机端 / 语言与显示 ｜ 启动页按钮 / 网络 / 版本与更新 / 反馈与账户。
- 快捷启动行放大：图标 30px、名称 12px、箭头 17px；输入框与按钮同步放大；应用选择器改自适应列（`minmax(158px,1fr)`）。
- `≤720px` 叠单列、可点区域再放大。

### 3. 设置页「乱码」= 文案表没热加载
- 不是编码问题（`charset=utf-8`、U+FFFD 计数 0）。
- 真因：`dashboard/i18n.py` 改了但 8865 是旧进程，**Python 不热加载** → `applyI18n()` 拿不到键，把键名写进页面。
- 修法：重启 8865；前端加 `hasStr()` 兜底，缺键保留页内中文 + `console.warn`，不再显示键名。

### 4. `/keys` 账户页双语
- 原来整页 0 个 `data-i18n`、0 个 `__I18N__`，英文模式点「Set up」进去是整页中文。
- 改为全量双语：18 处文本挂 `data-i18n`，新增 35 个 `kp_*` 键（zh/en 各 35），运行时字符串全走 `T()`。
- 线上 `?lang=zh` / `?lang=en` 均验通；英文页可见文本零中文。

### 5. 分发包隐私修复（安全事件，v1.19 → v1.20）
- 现象：zip 混进 `dashboard/apps.json.bak-*`，含真实 token、私人目录、9 个私人启动器。
- 根因两层：清理只匹配 `endswith(".bak")`；且清理跑在 `copy_dir()` **之前**，源码里的文件每次复制都会带回来。
- 修法：`sweep_private_files()` 在复制之后跑；规则扩到 `apps.json*` 非主体 + `.bak-` / `.bak.`；`.gitignore` 同步。
- 兜底：成品 zip 审计（重开 zip 扫配置备份 + 包内 `apps.json` 的 token/api_key），不过就 `SystemExit`。
- 处置：token 已轮换（旧值 403），本机删掉 v1.15 / v1.18 / v1.19 三个污染包。

### 6. 交付件
- `dist/AgentDash-PC-v1.20.zip` 47.1MB，审计通过。
- `dist/latest.json`（`download_url` 仍空）。
- APK 1.16（v1.17~v1.20 未改 Java，沿用）。
- `installer/AgentDash-Setup-v1.20.iss` + `output/AgentDash-Setup-v1.20.exe`（32.8MB，本机编译通过，上传被 503 挡）。

### 7. 审批取证
- `allow-always` 与 `deny` 各一次，经 PC 同源代理发起、中继服务端回读确认 `status=decided` + `decided_at` 有值。
- 证据：`tools/v120-approval-evidence.json`。

---

## next（下一步）

1. **等电脑自然睡眠→唤醒**验崩溃修复的真实场景（当前唯一未验项）。
2. 平台恢复后补传 `AgentDash-Setup-v1.20.exe`（4 个分卷）。
3. `latest.json` 的 `download_url` 等 Morty 托管直链后填入。
4. 用户自己在 `/keys` 填真实 API key 并核对余额（现在 `api_keys={}`）。

---

## files（全路径）

| 文件 | 大小 | LABOR fid |
|---|---|---|
| `dist/AgentDash-PC-v1.20.zip` | 47.1MB | 6 分卷：f_71c3f5n2l3d4 / f_234b471y5ky2 / f_6bu4t6o86o4b / f_4b5w1eg2y5jj / f_3t48676p3d3z / f_506c2q1v7333 |
| `dist/latest.json` | 378B | f_62272s7h4f3a |
| `apk/dist/agent-dash.apk` | 57.8KB | f_725e4m1m3r6p |
| `installer/AgentDash-Setup-v1.20.iss` | 5.2KB | f_5k5o2k6c4w5l |
| `installer/output/AgentDash-Setup-v1.20.exe` | 32.8MB | **未上传（503）** |
| `dist/AgentDash-v1.20-CHANGELOG.txt` | 10.9KB | f_1e1p3d19252f |
| `tools/v120-test-record.json` | 2.6KB | f_e5y3e1869c4x |
| `tools/v120-approval-evidence.json` | 2.7KB | f_26416u243s2q |
| `tools/v120-handoff.md` | 5.7KB | 本文件 |

---

## blockers（卡住的）

1. **`AgentDash-Setup-v1.20.exe` 上传 503**：`Error 1102: Worker exceeded resource limits`。同一个 8MB 分卷，zip 的 6 片全过、exe 的 part00 连挂两次 → 不是体积问题，是 Worker CPU/内存间歇超限。Morty 已定不作为关单条件。
2. **崩溃修复真实场景未验**：需等下一次自然睡眠唤醒。判据：唤醒后手机进程不重启、`/api/mic/status` 自愈、`dumpsys dropbox --print data_app_crash` 无新 `ArrayIndexOutOfBounds`。
3. **`latest.json.download_url` 为空**：等 Morty 的直链，填之前客户端 `manifest()` 校验失败、更新提示保持隐藏（这是设计，不是 bug）。
4. **v1.15 的 part00 附件建议删除**：token 已废，但私人目录路径与启动器清单不会因换 token 失效。

---

## 口径备忘

- 额度面板只看**用户自填 key**，不接 Labor 额度（Morty 2026-11-29 定）。
- 单内不再贴真实 token。
- APK 里没有任何购买入口（Play 政策红线）；授权判断只在电脑端。
