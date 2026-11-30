# AgentDash v1.21 — Handoff

- 单号：`t_c5cfb1f481be`
- 仓库：`E:\Projects\agentdash`，HEAD `9620d1a [v1.21] fix(approval): 手机端审批队列按 id 去重 + 按服务端状态剪枝（已决的会被重新弹出、队列堆重复项，点了只 409 卡死）；新增 test_v121`，tag `v1.21`（== HEAD），已推裸仓库 `backup`
- 交付版本：**v1.21**
- 交接时间：2026-11-29 21:15:23

---

## done

1. **崩溃修复**：`hosts` 并发越界（`MicService.ensureSocket` 先读 length 再取下标，主线程整组替换数组）→ 进程死 → 唤醒后连不上。改为先快照 `String[] hs = hosts;`；`failover` 判空防除零；`CamService` 同修；`addHost` 加 `synchronized`。
2. **设置页重排**：7 张分组卡片；快捷启动行放大（图标 30px / 名称 12px / 箭头 17px）；应用选择器自适应列；`≤720px` 叠单列。
3. **i18n 热加载兜底**：设置页「乱码」实为旧进程没加载新文案表；重启 + 前端 `hasStr()` 缺键保留中文。
4. **`/keys` 双语**：18 处文本接 `data-i18n`，新增 35 个 `kp_*` 键，运行时字符串全走 `T()`。
5. **打包隐私修复**：`apps.json.bak-*` 混进 zip（真实 token/私人目录/启动器）；清理改到 `copy_dir()` 之后 + 成品 zip 审计 + `.gitignore`。token 已轮换。
6. **审批弹窗去重/剪枝**：已决项不再复弹，队列不再堆重复项。
7. **交付件**：zip / latest.json / APK / iss / exe（本机编译通过）+ 4 份文档。

## next

1. 等电脑自然睡眠→唤醒，验崩溃修复真实场景（唯一未验项）。
2. 平台恢复后补传 `AgentDash-Setup-v1.21.exe`。
3. `latest.json.download_url` 等 Morty 直链。
4. 用户在 `/keys` 填真实 key 并核对余额。

## files

| 文件 | 大小 | LABOR |
|---|---|---|
| `dist/AgentDash-PC-v1.21.zip` | 47.1 MB | 6 分卷 |
| `dist/latest.json` | 378B | 见上传 |
| `apk/dist/agent-dash.apk` | 56.5 KB | 见上传 |
| `installer/AgentDash-Setup-v1.21.iss` | 5.1 KB | 见上传 |
| `installer/output/AgentDash-Setup-v1.21.exe` | 31.3 MB | 见上传 |
| `dist/AgentDash-v1.21-CHANGELOG.txt` | 11.8 KB | 见上传 |
| `tools/v121-test-record.json` | 2.5 KB | 见上传 |
| `tools/v121-approval-evidence.json` | 3.2 KB | 见上传 |
| `tools/v121-handoff.md` | — | 本文件 |

## blockers

1. `AgentDash-Setup-v1.21.exe` 上传 503（Worker 资源超限，间歇性）；Morty 已定不拦关单。
2. 崩溃修复真实场景未验（等自然睡眠唤醒）。
3. `latest.json.download_url` 为空（等托管，填之前更新提示按设计隐藏）。
4. v1.15 的 part00 附件建议删除（token 已废，但私人路径/启动器清单仍在）。

## 口径

- 额度面板只看用户自填 key，不接 Labor 额度。
- 单内不贴真实 token。
- APK 无购买入口；授权判断只在电脑端。
