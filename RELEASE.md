# AgentDash 灵枢 产品版发版纪律（RELEASE）

> 这份文件是**产品版版本标签的唯一权威**。
> 2026-11-15 用户授权从自用版移植源码，版本定名 **v0.46F（FORMAL）**；
> 产品版 v0.03~v0.45 无 tag，一次跳到 v0.46F，与自用版 v0.46 对齐但以 F 后缀区分正式线。

> **2026-11-19 起：自用版退役，全项目单线。**
> 用户拍板「从现在开始，没有什么自用版了，都是正式版」。
> 唯一源码仓库 = `E:/Projects/agentdash`；本机日常也直接跑这个仓库
> （8865 + 授权门控 + 本机已激活授权），发布时才用 `package_pc.py` 出干净 zip。
> 老仓库 `E:/Projects/agent-dashboard` **冻结归档、不删**，只作回退参考，不再改动。
> 版本号统一从 **v0.52** 起、**取消 F 后缀**（`tools/release.py --version vX.YZ` 可显式指定）。
> 下面第一节第 2 条（两库互不覆盖 / 只复制不反向写回）随之**废止**，其余条款继续有效。

## 一、两条铁律

1. **软件主体改动才升版本**（2026-11-30 用户拍板：「软件主体有小改动就 +0.01，其它文件打包发布时统一」）：
   - 改了**运行代码**（`dashboard/`、`apk/`、`zoomcam/`）→ 版本 +0.01 → CHANGELOG 加节 →
     commit `[vX.YZ]` → `git tag -a vX.YZ` → push。**没打 tag 不算做完**；
     tag 必须指向包含该改动的最后一个提交（打完又补提交就 `git tag -f` 移动）。
   - **纯文档/纯工具**（README、CHANGELOG、`installer/*.iss`、`tools/*`）→ 用
     `tools/release.py --msg "..." --docs`：只提交并推送，**不升版本、不打 tag**。
     这些改动随下一个代码版本一起进包。
   - 这样版本号只有一条线：**仓库 tag = 对外包版本**，不会再出现「仓库 v1.32 / 对外包 v1.29」并存。
   **版本文档同步**：升版本时 `VERSION` / `CHANGELOG.md` / `README.md` 进度表必须同时跟上
   （进度表由 `sync_readme_version()` 自动追加）；**新的坑要人工补 README 的「续开发注意」小节**。
2. **（v0.52 起废止）自用版与产品版互不覆盖**：两个仓库各有独立的 `backup` 裸仓库，
   只从自用版**复制**源码到产品版，绝不反向写回自用版 `E:/Projects/agent-dashboard`。
   → 自用版已退役，现在只有 `E:/Projects/agentdash` 一个仓库；本条只作历史记录保留。

## 二、收尾五步（缺一不可）

```bash
# 1) 改代码（端口用 8865/8866/8868/8869，不要写回 876x）
# 2) CHANGELOG.md 追加一节：
#    ## v上一版 → v本版 · YYYY-MM-DD（改了什么 / 怎么验收 / 怎么回退）
# 3) 改了运行代码：一条命令完成提交+打 tag+推送：
runtime/python/python.exe tools/release.py --msg "fix(scope): 一句话"

#    只改文档/工具（不升版本、不打 tag）：
runtime/python/python.exe tools/release.py --msg "docs(scope): 一句话" --docs
```

- 裸仓库：`E:/Projects/_backup/agentdash.git`（remote 名 `backup`），**禁止推公网**。
- `tools/release.py` 的 `next_version()` 从最新 tag 自动推下一版；**当前线已取消 F 后缀**（v1.00 起正式版），
  只有读老 tag 时才兼容 `vX.YZF`。
- `package_pc.py` 的 `detect_version()` 从 git tag 读版本，无 git 时退读 CHANGELOG
  箭头右侧；老 F 格式只为兼容历史产物。**发版顺序：先 `release.py` 打 tag，再 `package_pc.py` 打包。**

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

## 四、验收

- 静态：全量 `py_compile`、i18n `check_parity()` 四项全空、
  敏感信息与端口残留扫描、APK 用 JDK17 编译通过。
- 真机：产品版尚未验收；端口错开后两套可同时运行，
  但共用 adb server（15037），`adb forward` 规则会冲突，建议不要同时跑。
- 动运行态（重启服务、改 USB 共享）前确认手机 cam/mic 是否在推；
  收工前必须亲手恢复，不能只丢一句"你自己点一下"。
