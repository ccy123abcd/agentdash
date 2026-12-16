//! r0.15：HERMES 通知钩子（对齐 dashboard/hermes_hook.py + hermes_notify.py）。
//!
//! 装了什么（全部可逆，uninstall 一条命令还原）：
//!   1. `<HERMES>/agent-hooks/agentdash-notify.json` 旁挂配置：只写看板目录，**不写 token**；
//!   2. `<HERMES>/config.yaml` 末尾追加 `hooks:` 段（带 marker，卸载按 marker 整段删）；
//!   3. `<HERMES>/shell-hooks-allowlist.json` 登记两条 (event, command)。
//! 和 Python 版的差异（Rust 没有 Python 运行时，也不需要往 HERMES 目录复制 .py）：
//!   * 钩子命令直接指向本 exe 的 `--hermes-notify --port N` 子命令，不再复制
//!     `agentdash-notify.py`；老机器上 Python 版留下的条目/白名单/脚本会被认领替换/清理。
//!   * `script_installed` = exe 存在 且（旁挂 json 或老 python 脚本）存在；
//!     `script_stale` 恒为 false（没有需要同步的脚本副本）。
//!
//! 红线（与 Python 版一致）：
//!   * 不改 HERMES 的其它配置、不碰它的数据库、不读不写它的 key；
//!   * 改 config.yaml 之前一律先备份，结构自检失败回滚；
//!   * 只在用户点了「接入」之后才动手（服务端不会自动安装）；
//!   * 通知子命令只 POST 127.0.0.1，token 运行时从 apps.json 读，不写死、不落盘；
//!   * 命令/消息先脱敏，任何异常都 exit 0 —— 通知挂掉绝不能拖累 HERMES 本体。
use std::env;
use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

use crate::json::{self, JVal};

pub const EVENTS: [&str; 2] = ["pre_approval_request", "post_llm_call"];
pub const MARKER: &str = "# --- AgentDash 通知钩子（由 tools/install_hermes_hook.py 写入/删除）---";
pub const MARKER_PREFIX: &str = "# --- AgentDash";
const DST_NAME: &str = "agentdash-notify.py";
const SIDE_NAME: &str = "agentdash-notify.json";
const NOTIFY_FLAG: &str = "--hermes-notify";
const SOURCE: &str = "HERMES";
const CMD_MAX: usize = 110;
const TASK_MAX: usize = 28;
const TEXT_MAX: usize = 155;
const SIDE_NOTE: &str = "只读通知；token 运行时从 dashboard/apps.json 读，不落这里";

struct Paths {
    home: PathBuf,
    config: PathBuf,
    allowlist: PathBuf,
    hooks_dir: PathBuf,
    side: PathBuf,
    legacy_script: PathBuf,
}

fn env_nonempty(key: &str) -> Option<String> {
    env::var(key).ok().map(|v| v.trim().to_string()).filter(|s| !s.is_empty())
}

/// HERMES 用户目录：HERMES_HOME（须存在）→ %LOCALAPPDATA%/hermes（或 ~/hermes）。
fn hermes_home() -> PathBuf {
    if let Some(v) = env_nonempty("HERMES_HOME") {
        let p = PathBuf::from(&v);
        if p.is_dir() {
            return p;
        }
    }
    let base = env_nonempty("LOCALAPPDATA")
        .or_else(|| env_nonempty("USERPROFILE"))
        .or_else(|| env_nonempty("HOME"))
        .unwrap_or_else(|| ".".into());
    PathBuf::from(base).join("hermes")
}

fn paths() -> Paths {
    let home = hermes_home();
    let hooks_dir = home.join("agent-hooks");
    Paths {
        config: home.join("config.yaml"),
        allowlist: home.join("shell-hooks-allowlist.json"),
        side: hooks_dir.join(SIDE_NAME),
        legacy_script: hooks_dir.join(DST_NAME),
        hooks_dir,
        home,
    }
}

fn exe_path() -> PathBuf {
    env::current_exe().unwrap_or_else(|_| PathBuf::from("agentdash-rust.exe"))
}

fn norm_slashes(s: &str) -> String {
    s.replace('\\', "/")
}

/// 钩子命令（HERMES 用 shlex(posix=False) 拆 argv 后直接 Popen，不走 shell）：
/// 路径有空格才加引号；写进 YAML 双引号串时再转义引号。
fn command_for(port: u16) -> String {
    let exe = norm_slashes(&exe_path().to_string_lossy());
    let exe_arg = if exe.contains(' ') { format!("\"{}\"", exe) } else { exe };
    format!("{} {} --port {}", exe_arg, NOTIFY_FLAG, port)
}

fn yaml_escape(s: &str) -> String {
    s.replace('\\', "\\\\").replace('"', "\\\"")
}

fn read_text(path: &Path) -> String {
    fs::read_to_string(path).unwrap_or_default()
}

fn read_json(path: &Path) -> Option<JVal> {
    let raw = fs::read_to_string(path).ok()?;
    let raw = raw.strip_prefix('\u{feff}').unwrap_or(&raw);
    json::parse(raw)
}

fn now_secs() -> i64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs() as i64).unwrap_or(0)
}

/// 把 epoch 秒转成 UTC "YYYY-MM-DDTHH:MM:SSZ"（不引 chrono）。
fn iso_utc(secs: i64) -> String {
    let days = secs.div_euclid(86400);
    let sod = secs.rem_euclid(86400);
    let z = days + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = if m <= 2 { y + 1 } else { y };
    format!("{:04}-{:02}-{:02}T{:02}:{:02}:{:02}Z",
        y, m, d, sod / 3600, (sod % 3600) / 60, sod % 60)
}

fn stamp() -> String {
    let secs = now_secs();
    let days = secs.div_euclid(86400);
    let sod = secs.rem_euclid(86400);
    let z = days + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = if m <= 2 { y + 1 } else { y };
    format!("{:04}{:02}{:02}-{:02}{:02}{:02}",
        y, m, d, sod / 3600, (sod % 3600) / 60, sod % 60)
}

fn backup(path: &Path) -> Option<PathBuf> {
    if !path.exists() {
        return None;
    }
    let dst = PathBuf::from(format!("{}.bak-agentdash-{}", path.display(), stamp()));
    fs::copy(path, &dst).ok()?;
    Some(dst)
}

fn basename(path: &Path) -> String {
    path.file_name().map(|s| s.to_string_lossy().to_string()).unwrap_or_default()
}

/// 绝对化看板目录（尽量去掉 Windows canonicalize 的 \\?\ 前缀）。
fn abs_dir(p: &Path) -> PathBuf {
    let abs = if p.is_absolute() {
        p.to_path_buf()
    } else {
        env::current_dir().unwrap_or_else(|_| PathBuf::from(".")).join(p)
    };
    match fs::canonicalize(&abs) {
        Ok(c) => {
            let s = c.to_string_lossy().to_string();
            let s = s.strip_prefix(r"\\?\").unwrap_or(&s).to_string();
            PathBuf::from(s)
        }
        Err(_) => abs,
    }
}

fn mtime_secs(path: &Path) -> Option<i64> {
    let m = fs::metadata(path).ok()?;
    let t = m.modified().ok()?;
    let d = t.duration_since(UNIX_EPOCH).ok()?;
    Some(d.as_secs() as i64)
}

// ---------------- config.yaml 读写（按 Python hermes_hook.py 的文本逻辑）----------------

fn block(cmd: &str) -> String {
    let esc = yaml_escape(cmd);
    let mut body = String::new();
    for e in EVENTS {
        body.push_str(&format!("  {}:\n    - command: \"{}\"\n      timeout: 5\n", e, esc));
    }
    format!("\n{}\nhooks:\n{}", MARKER, body)
}

fn has_top_level_hooks(text: &str) -> bool {
    text.lines().any(|ln| ln.starts_with("hooks:"))
}

fn split_keepends(s: &str) -> Vec<&str> {
    let mut out = Vec::new();
    let mut start = 0usize;
    for (i, b) in s.bytes().enumerate() {
        if b == b'\n' {
            out.push(&s[start..=i]);
            start = i + 1;
        }
    }
    if start < s.len() {
        out.push(&s[start..]);
    }
    out
}

/// 按 marker 把追加段整段切掉：marker -> 它的 `hooks:` -> 直到下一个顶层键/文件尾。
fn cut_block(text: &str) -> String {
    let lines = split_keepends(text);
    let mut out = String::new();
    let mut i = 0usize;
    let n = lines.len();
    while i < n {
        if !lines[i].trim_start().starts_with(MARKER_PREFIX) {
            out.push_str(lines[i]);
            i += 1;
            continue;
        }
        i += 1;
        while i < n {
            let ln = lines[i];
            if ln.trim().is_empty()
                || ln.starts_with(' ')
                || ln.starts_with('\t')
                || ln.starts_with("hooks:")
            {
                i += 1;
                continue;
            }
            break;
        }
    }
    out
}

fn validate_block(cfg_text: &str, cmd: &str) -> (bool, String) {
    let mut problems: Vec<String> = Vec::new();
    let count = cfg_text.matches(MARKER_PREFIX).count();
    if count != 1 {
        problems.push(format!("marker 出现 {} 次", count));
    }
    let tops = cfg_text.lines().filter(|ln| ln.starts_with("hooks:")).count();
    if tops != 1 {
        problems.push(format!("顶层 hooks: 出现 {} 次", tops));
    }
    let tail_raw = match cfg_text.rsplit_once(MARKER_PREFIX) {
        Some((_, t)) => t,
        None => cfg_text,
    };
    if tail_raw.contains('\t') {
        problems.push("追加段里有制表符".into());
    }
    let tail: Vec<String> = tail_raw.lines().map(|l| l.trim_end().to_string()).collect();
    let esc = yaml_escape(cmd);
    for e in EVENTS {
        for w in [
            format!("  {}:", e),
            format!("    - command: \"{}\"", esc),
            "      timeout: 5".to_string(),
        ] {
            if !tail.iter().any(|l| l == &w) {
                problems.push(format!("缺少行：{}", w.trim()));
            }
        }
    }
    (problems.is_empty(), problems.join("; "))
}

// ---------------- 白名单 shell-hooks-allowlist.json ----------------

fn load_allowlist(path: &Path) -> JVal {
    if let Some(v) = read_json(path) {
        if matches!(v, JVal::Obj(_)) && matches!(v.get("approvals"), Some(JVal::Arr(_))) {
            return v;
        }
    }
    JVal::Obj(vec![("approvals".into(), JVal::Arr(Vec::new()))])
}

/// Python json.dump(..., indent=2, sort_keys=True, ensure_ascii=False) 的等价物：
/// 递归按 key 排序后再 2 空格缩进。
fn sort_val(v: &JVal) -> JVal {
    match v {
        JVal::Obj(items) => {
            let mut xs: Vec<(String, JVal)> =
                items.iter().map(|(k, x)| (k.clone(), sort_val(x))).collect();
            xs.sort_by(|a, b| a.0.cmp(&b.0));
            JVal::Obj(xs)
        }
        JVal::Arr(a) => JVal::Arr(a.iter().map(sort_val).collect()),
        other => other.clone(),
    }
}

fn save_allowlist(path: &Path, data: &JVal) -> std::io::Result<()> {
    let tmp = PathBuf::from(format!("{}.tmp", path.display()));
    fs::write(&tmp, sort_val(data).to_pretty().as_bytes())?;
    fs::rename(&tmp, path)
}

fn is_legacy_cmd(cmd: &str) -> bool {
    cmd.ends_with(DST_NAME)
}

fn is_rust_cmd(cmd: &str) -> bool {
    cmd.contains(NOTIFY_FLAG)
}

fn entry_command(e: &JVal) -> String {
    e.get("command").and_then(|v| v.as_str()).unwrap_or("").to_string()
}

fn entry_event(e: &JVal) -> String {
    e.get("event").and_then(|v| v.as_str()).unwrap_or("").to_string()
}

fn approvals_of(al: &JVal) -> Vec<JVal> {
    match al.get("approvals") {
        Some(JVal::Arr(xs)) => xs.clone(),
        _ => Vec::new(),
    }
}

// ---------------- status / install / uninstall ----------------

fn status_at(p: &Paths, cmd: &str) -> String {
    let cfg = read_text(&p.config);
    let al = load_allowlist(&p.allowlist);
    let apps: Vec<JVal> = approvals_of(&al);
    let installed = exe_path().is_file() && (p.side.is_file() || p.legacy_script.is_file());
    let hook_written = cfg.contains(MARKER_PREFIX);
    let mut allowed_items: Vec<(String, JVal)> = Vec::new();
    let mut all_allowed = true;
    for e in EVENTS {
        let ok = apps.iter().any(|x| {
            matches!(x, JVal::Obj(_)) && entry_event(x) == e && entry_command(x) == cmd
        });
        if !ok {
            all_allowed = false;
        }
        allowed_items.push((e.to_string(), JVal::Bool(ok)));
    }
    let ready = installed && hook_written && all_allowed;
    let obj = JVal::Obj(vec![
        ("ok".into(), JVal::Bool(true)),
        ("hermes_home".into(), JVal::Str(p.home.to_string_lossy().to_string())),
        ("hermes_installed".into(), JVal::Bool(p.home.is_dir() && p.config.is_file())),
        ("script_installed".into(), JVal::Bool(installed)),
        // 没有需要同步的脚本副本（exe 本身就是通知程序），恒 false
        ("script_stale".into(), JVal::Bool(false)),
        ("hook_written".into(), JVal::Bool(hook_written)),
        ("events".into(), JVal::Arr(EVENTS.iter().map(|e| JVal::Str(e.to_string())).collect())),
        ("allowed".into(), JVal::Obj(allowed_items)),
        ("ready".into(), JVal::Bool(ready)),
    ]);
    obj.to_compact()
}

fn fail_json(code: u32, msgs: &[String], error: &str) -> String {
    JVal::Obj(vec![
        ("ok".into(), JVal::Bool(false)),
        ("code".into(), JVal::Num(code as f64)),
        ("messages".into(), JVal::Arr(msgs.iter().map(|m| JVal::Str(m.clone())).collect())),
        ("error".into(), JVal::Str(error.to_string())),
    ]).to_compact()
}

fn ok_json(msgs: &[String], backup: Option<&Path>) -> String {
    let bak = backup.map(basename).unwrap_or_default();
    JVal::Obj(vec![
        ("ok".into(), JVal::Bool(true)),
        ("code".into(), JVal::Num(0.0)),
        ("messages".into(), JVal::Arr(msgs.iter().map(|m| JVal::Str(m.clone())).collect())),
        ("error".into(), JVal::Str(String::new())),
        ("backup".into(), JVal::Str(bak)),
    ]).to_compact()
}

fn install_at(p: &Paths, cmd: &str, dash_dir: &str) -> String {
    let mut msgs: Vec<String> = Vec::new();
    if !p.home.is_dir() {
        return fail_json(2, &msgs, &format!("没找到 HERMES 目录（{}）", p.home.display()));
    }
    if !exe_path().is_file() {
        return fail_json(2, &msgs, "分发包里缺少 agentdash-rust.exe");
    }
    let cfg = read_text(&p.config);
    let already = cfg.contains(MARKER_PREFIX);
    if !already && has_top_level_hooks(&cfg) {
        return fail_json(3, &msgs,
            "HERMES 的 config.yaml 里已经有别的顶层 hooks: 段，为避免覆盖不自动写入，请手工合并");
    }

    if let Err(e) = fs::create_dir_all(&p.hooks_dir) {
        return fail_json(3, &msgs, &format!("创建 agent-hooks 目录失败: {}", e));
    }
    let side_obj = JVal::Obj(vec![
        ("dashboard_dir".into(), JVal::Str(dash_dir.to_string())),
        ("note".into(), JVal::Str(SIDE_NOTE.to_string())),
    ]);
    if let Err(e) = fs::write(&p.side, side_obj.to_pretty().as_bytes()) {
        return fail_json(3, &msgs, &format!("写旁挂配置失败: {}", e));
    }

    let mut bak: Option<PathBuf> = None;
    if !already {
        bak = backup(&p.config);
        let mut text = cfg.clone();
        if !text.is_empty() && !text.ends_with('\n') {
            text.push('\n');
        }
        text.push_str(&block(cmd));
        if let Err(e) = fs::write(&p.config, text.as_bytes()) {
            return fail_json(3, &msgs, &format!("写 config.yaml 失败: {}", e));
        }
        msgs.push("config.yaml 已追加 hooks 段".into());
    } else {
        let body = cut_block(&cfg).trim_end_matches('\n').to_string();
        let blk = block(cmd);
        let blk = blk.trim_start_matches('\n');
        let new_cfg = if body.is_empty() {
            blk.to_string()
        } else {
            format!("{}\n{}", body, blk)
        };
        if new_cfg != cfg {
            bak = backup(&p.config);
            if let Err(e) = fs::write(&p.config, new_cfg.as_bytes()) {
                return fail_json(3, &msgs, &format!("写 config.yaml 失败: {}", e));
            }
            msgs.push("config.yaml hooks 段已重写".into());
        } else {
            msgs.push("config.yaml hooks 段已是最新".into());
        }
    }

    let (ok, info) = validate_block(&read_text(&p.config), cmd);
    if !ok {
        if let Some(b) = &bak {
            if b.exists() {
                let _ = fs::copy(b, &p.config);
            }
        }
        return fail_json(4, &msgs, &format!("结构自检失败（已回滚）：{}", info));
    }
    msgs.push("结构自检通过".into());

    // 登记白名单（同一命令的旧条目/老 Python 脚本条目一并认领替换）
    let mut al = load_allowlist(&p.allowlist);
    let mtime = mtime_secs(&exe_path()).unwrap_or_else(now_secs);
    let now = iso_utc(now_secs());
    let mtime_iso = iso_utc(mtime);
    let mut new_approvals: Vec<JVal> = approvals_of(&al).into_iter()
        .filter(|x| {
            if !matches!(x, JVal::Obj(_)) {
                return true;
            }
            let ev = entry_event(x);
            let c = entry_command(x);
            if !EVENTS.contains(&ev.as_str()) {
                return true;
            }
            !(c == cmd || is_legacy_cmd(&c))
        })
        .collect();
    for e in EVENTS {
        new_approvals.push(JVal::Obj(vec![
            ("event".into(), JVal::Str(e.to_string())),
            ("command".into(), JVal::Str(cmd.to_string())),
            ("approved_at".into(), JVal::Str(now.clone())),
            ("script_mtime_at_approval".into(), JVal::Str(mtime_iso.clone())),
        ]));
    }
    al.set("approvals", JVal::Arr(new_approvals));
    if let Err(e) = save_allowlist(&p.allowlist, &al) {
        return fail_json(3, &msgs, &format!("写白名单失败: {}", e));
    }
    msgs.push("白名单已登记 pre_approval_request / post_llm_call".into());

    ok_json(&msgs, bak.as_deref())
}

fn uninstall_at(p: &Paths) -> String {
    let mut msgs: Vec<String> = Vec::new();
    let cfg = read_text(&p.config);
    if cfg.contains(MARKER_PREFIX) {
        let _ = backup(&p.config);
        let _ = fs::write(&p.config, cut_block(&cfg).as_bytes());
        msgs.push("config.yaml 已删除 hooks 段".into());
    }
    let mut al = load_allowlist(&p.allowlist);
    let before = approvals_of(&al).len();
    let kept: Vec<JVal> = approvals_of(&al).into_iter()
        .filter(|x| {
            if !matches!(x, JVal::Obj(_)) {
                return true;
            }
            let ev = entry_event(x);
            let c = entry_command(x);
            !(EVENTS.contains(&ev.as_str()) && (is_legacy_cmd(&c) || is_rust_cmd(&c)))
        })
        .collect();
    if kept.len() != before {
        al.set("approvals", JVal::Arr(kept));
        let _ = save_allowlist(&p.allowlist, &al);
        msgs.push("白名单已撤销".into());
    }
    for f in [&p.side, &p.legacy_script] {
        if f.exists() {
            let _ = fs::remove_file(f);
            msgs.push(format!("已删除 {}", basename(f)));
        }
    }
    ok_json(&msgs, None)
}

fn dashboard_dir_abs() -> String {
    abs_dir(&crate::config::dashboard_dir()).to_string_lossy().to_string()
}

pub fn status_json() -> String {
    status_at(&paths(), &command_for(crate::config::port()))
}

pub fn install() -> String {
    install_at(&paths(), &command_for(crate::config::port()), &dashboard_dir_abs())
}

pub fn uninstall() -> String {
    uninstall_at(&paths())
}

// ---------------- 通知子命令：`agentdash-rust.exe --hermes-notify` ----------------

const TEXT_ZH_APPROVAL: &str = "待确认：{cmd}（请在电脑上确认）";
const TEXT_ZH_DONE: &str = "已完成：{cmd}";
const TEXT_EN_APPROVAL: &str = "Needs approval: {cmd} (confirm on PC)";
const TEXT_EN_DONE: &str = "Done: {cmd}";
const FALLBACK_APPROVAL: &str = "有命令等待确认（请在电脑上确认）";
const FALLBACK_DONE: &str = "任务完成了";

/// 看板目录解析顺序（对齐 hermes_notify.py）：AGENTDASH_HOME → 旁挂 json → exe 自带的 dashboard。
fn notify_dashboard_dir() -> String {
    if let Some(v) = env_nonempty("AGENTDASH_HOME") {
        if Path::new(&v).is_dir() {
            return v;
        }
    }
    let side = hermes_home().join("agent-hooks").join(SIDE_NAME);
    if let Some(v) = read_json(&side) {
        if let Some(p) = v.get("dashboard_dir").and_then(|x| x.as_str()) {
            let p = p.trim();
            if !p.is_empty() && Path::new(p).is_dir() {
                return p.to_string();
            }
        }
    }
    let here = crate::config::dashboard_dir();
    if here.join("apps.json").exists() || here.join("server.py").exists() {
        return here.to_string_lossy().to_string();
    }
    String::new()
}

/// 读看板目录下 apps.json 的 (token, lang)。
fn settings_in(dir: &str) -> (String, String) {
    if dir.is_empty() {
        return (String::new(), "zh".into());
    }
    let cfg = match read_json(&Path::new(dir).join("apps.json")) {
        Some(v) => v,
        None => return (String::new(), "zh".into()),
    };
    let token = cfg.get("token").and_then(|v| v.as_str()).unwrap_or("").to_string();
    let lang = cfg.get("lang").and_then(|v| v.as_str()).unwrap_or("zh").to_string();
    (token, lang)
}

fn notify_port(args: &[String], dash_dir: &str) -> u16 {
    if let Some(p) = crate::workbuddy_hook::arg_port(args) {
        return p;
    }
    if let Some(v) = env_nonempty("AGENTDASH_RUST_PORT") {
        if let Ok(p) = v.parse::<u16>() {
            if p > 0 {
                return p;
            }
        }
    }
    if !dash_dir.is_empty() {
        if let Ok(s) = fs::read_to_string(Path::new(dash_dir).join(".port")) {
            if let Ok(p) = s.trim().parse::<u16>() {
                if p > 0 {
                    return p;
                }
            }
        }
    }
    crate::config::DEFAULT_PORT
}

fn collapse_ws(s: &str) -> String {
    s.split_whitespace().collect::<Vec<_>>().join(" ")
}

fn is_word_char(c: char) -> bool {
    c.is_ascii_alphanumeric() || c == '_'
}

/// 脱敏第一步：sk- 开头的密钥（任意位置出现都替换）。
fn mask_sk_in(s: &str) -> String {
    let chars: Vec<char> = s.chars().collect();
    let mut out = String::new();
    let mut i = 0usize;
    while i < chars.len() {
        if chars[i] == 's' && i + 2 < chars.len() && chars[i + 1] == 'k' && chars[i + 2] == '-' {
            let mut j = i + 3;
            while j < chars.len()
                && (chars[j].is_ascii_alphanumeric() || chars[j] == '_' || chars[j] == '-')
            {
                j += 1;
            }
            if j - (i + 3) >= 8 {
                out.push_str("sk-***");
                i = j;
                continue;
            }
        }
        out.push(chars[i]);
        i += 1;
    }
    out
}

/// Bearer <token>：保留 Bearer 原词，把后面的凭证换成 ***。
fn mask_bearer(s: &str) -> String {
    let mut toks: Vec<String> = s.split_whitespace().map(|t| t.to_string()).collect();
    let mut i = 0usize;
    while i + 1 < toks.len() {
        if toks[i].eq_ignore_ascii_case("bearer") {
            let ok = {
                let n = &toks[i + 1];
                n.len() >= 8
                    && n.chars().all(|c| {
                        c.is_ascii_alphanumeric() || c == '.' || c == '_' || c == '-'
                    })
            };
            if ok {
                toks[i + 1] = "***".into();
            }
            i += 2;
            continue;
        }
        i += 1;
    }
    toks.join(" ")
}

fn is_secret_key(lower: &str) -> bool {
    matches!(lower, "token" | "secret" | "password" | "passwd" | "pwd"
        | "api_key" | "api-key" | "apikey")
}

/// token=xxx / secret: xxx / api_key=xxx 这类键值（\b(key)\b\s*[=:]\s*\S+ → \1=***）。
fn mask_kv(s: &str) -> String {
    let chars: Vec<char> = s.chars().collect();
    let mut out = String::new();
    let mut i = 0usize;
    while i < chars.len() {
        let boundary = i == 0 || !is_word_char(chars[i - 1]);
        if boundary {
            let mut matched: Option<usize> = None; // key 结束位置
            let mut key_len = 0usize;
            for k in ["password", "passwd", "apikey", "api_key", "api-key", "secret", "token", "pwd"] {
                let kc: Vec<char> = k.chars().collect();
                let end = i + kc.len();
                if end <= chars.len() {
                    let slice: String = chars[i..end].iter().collect();
                    if slice.eq_ignore_ascii_case(k) {
                        if end < chars.len() && is_word_char(chars[end]) {
                            continue;
                        }
                        let mut j = end;
                        while j < chars.len() && chars[j].is_whitespace() {
                            j += 1;
                        }
                        if j < chars.len() && (chars[j] == '=' || chars[j] == ':') {
                            matched = Some(end);
                            key_len = kc.len();
                            break;
                        }
                    }
                }
            }
            if let Some(key_end) = matched {
                let orig: String = chars[i..i + key_len].iter().collect();
                out.push_str(&orig);
                out.push_str("=***");
                let mut j = key_end;
                while j < chars.len() && chars[j].is_whitespace() {
                    j += 1;
                }
                if j < chars.len() && (chars[j] == '=' || chars[j] == ':') {
                    j += 1;
                }
                while j < chars.len() && chars[j].is_whitespace() {
                    j += 1;
                }
                while j < chars.len() && !chars[j].is_whitespace() {
                    j += 1;
                }
                i = j;
                continue;
            }
        }
        out.push(chars[i]);
        i += 1;
    }
    out
}

/// 32 位以上 hex / 40 位以上 base64（按连续字符段判断）。
fn mask_long_tokens(s: &str) -> String {
    let chars: Vec<char> = s.chars().collect();
    let n = chars.len();
    let mut out = String::new();
    let mut i = 0usize;
    while i < n {
        // 先看 [A-Za-z0-9+/=] 连续段（base64 可能含 + / =）
        if chars[i].is_ascii_alphanumeric() || chars[i] == '+' || chars[i] == '/' || chars[i] == '=' {
            let start = i;
            let mut j = i;
            while j < n && (chars[j].is_ascii_alphanumeric() || matches!(chars[j], '+' | '/' | '=')) {
                j += 1;
            }
            let run: String = chars[start..j].iter().collect();
            // 纯 word 段（hex 检查）
            let word_run: String = chars[start..j].iter()
                .take_while(|c| is_word_char(**c)).collect();
            let all_hex = word_run.len() >= 32 && word_run.chars().all(|c| c.is_ascii_hexdigit());
            if all_hex {
                out.push_str("***");
                i = start + word_run.chars().count();
                continue;
            }
            // base64：core（去掉尾部 =）长度 >= 40 且只含 base64 字母表，尾部 = 最多 2 个
            let eq_tail = run.chars().rev().take_while(|c| *c == '=').count();
            let core_len = run.chars().count() - eq_tail;
            let core_ok = eq_tail <= 2 && core_len >= 40
                && run.chars().take(core_len).all(|c| {
                    c.is_ascii_alphanumeric() || c == '+' || c == '/'
                });
            if core_ok {
                out.push_str("***");
                i = j;
                continue;
            }
            out.push_str(&run);
            i = j;
            continue;
        }
        out.push(chars[i]);
        i += 1;
    }
    out
}

/// 脱敏 + 压空白 + 截断（对齐 hermes_notify._clean）。
fn clean(s: &str, limit: usize) -> String {
    let mut t = collapse_ws(s);
    t = mask_sk_in(&t);
    t = mask_bearer(&t);
    t = mask_kv(&t);
    t = mask_long_tokens(&t);
    t = collapse_ws(&t);
    if t.chars().count() > limit {
        let head: String = t.chars().take(limit.saturating_sub(1)).collect();
        format!("{}…", head)
    } else {
        t
    }
}

fn truthy(v: Option<&JVal>) -> bool {
    match v {
        Some(JVal::Bool(b)) => *b,
        Some(JVal::Num(n)) => *n != 0.0,
        Some(JVal::Str(s)) => !s.is_empty(),
        Some(JVal::Arr(a)) => !a.is_empty(),
        Some(JVal::Obj(o)) => !o.is_empty(),
        _ => false,
    }
}

struct Info {
    kind: &'static str,
    cmd: String,
    desc: String,
}

fn extra_of<'a>(payload: &'a JVal) -> &'a JVal {
    static EMPTY: std::sync::OnceLock<JVal> = std::sync::OnceLock::new();
    match payload.get("extra") {
        Some(v @ JVal::Obj(_)) => v,
        _ => EMPTY.get_or_init(|| JVal::Obj(Vec::new())),
    }
}

fn extract_approval(payload: &JVal) -> Option<Info> {
    let extra = extra_of(payload);
    if truthy(extra.get("coalesced")) {
        return None; // 同一命令的跟随等待，别重复弹卡
    }
    let mut cmd = extra.get("command").and_then(|v| v.as_str()).unwrap_or("").to_string();
    if cmd.is_empty() {
        match payload.get("tool_input") {
            Some(JVal::Obj(_)) => {
                cmd = payload.get("tool_input")
                    .and_then(|t| t.get("command"))
                    .and_then(|v| v.as_str()).unwrap_or("").to_string();
            }
            Some(JVal::Str(s)) => cmd = s.clone(),
            _ => {}
        }
    }
    if cmd.is_empty() {
        return None;
    }
    let desc = clean(extra.get("description").and_then(|v| v.as_str()).unwrap_or(""), 50);
    Some(Info { kind: "approval", cmd: clean(&cmd, CMD_MAX), desc })
}

fn done_notify_disabled() -> bool {
    env::var("AGENTDASH_NOTIFY_DONE").ok()
        .map(|v| matches!(v.trim().to_ascii_lowercase().as_str(), "0" | "false" | "no"))
        .unwrap_or(false)
}

fn extract_done(payload: &JVal) -> Option<Info> {
    if done_notify_disabled() {
        return None;
    }
    let extra = extra_of(payload);
    let resp = extra.get("assistant_response").and_then(|v| v.as_str()).unwrap_or("");
    if resp.trim().is_empty() {
        return None; // 没产出的轮次不报「完成」
    }
    let platform = extra.get("platform").and_then(|v| v.as_str()).unwrap_or("").to_ascii_lowercase();
    if matches!(platform.as_str(), "cron" | "subagent" | "batch") {
        return None; // 内部轮次不算「任务」
    }
    let task = clean(extra.get("user_message").and_then(|v| v.as_str()).unwrap_or(""), TASK_MAX);
    if task.is_empty() {
        return None;
    }
    Some(Info { kind: "done", cmd: task, desc: String::new() })
}

fn notify(kind: &str, cmd: &str, desc: &str, dash_dir: &str, port: u16) -> bool {
    let (token, cfg_lang) = settings_in(dash_dir);
    if token.is_empty() {
        return false;
    }
    let loc = cfg_lang.to_ascii_lowercase();
    let en = loc.starts_with("en");
    let tpl = match (kind, en) {
        ("approval", true) => Some(TEXT_EN_APPROVAL),
        ("approval", false) => Some(TEXT_ZH_APPROVAL),
        ("done", true) => Some(TEXT_EN_DONE),
        ("done", false) => Some(TEXT_ZH_DONE),
        _ => None,
    };
    let mut text = match tpl {
        Some(t) if !cmd.is_empty() => t.replace("{cmd}", cmd),
        _ => match kind {
            "approval" => FALLBACK_APPROVAL.to_string(),
            _ => FALLBACK_DONE.to_string(),
        },
    };
    if !desc.is_empty() && !text.contains(desc) {
        text = format!("{} {}", text, desc);
    }
    let cut: String = text.chars().take(TEXT_MAX).collect();
    crate::workbuddy_hook::post_event_any(port, SOURCE, kind, &cut)
}

/// `--hermes-notify` 入口。普通钩子永远 exit 0（失败不拖累 HERMES）。
pub fn run_notify(args: &[String]) -> i32 {
    let dash_dir = notify_dashboard_dir();
    let port = notify_port(args, &dash_dir);
    if args.iter().any(|a| a == "--print-config") {
        let (tok, lang) = settings_in(&dash_dir);
        let dir_txt = if dash_dir.is_empty() { "<not found>" } else { dash_dir.as_str() };
        println!("dashboard_dir={}", dir_txt);
        println!("port={}", port);
        println!("token={}", if tok.is_empty() { "<missing>" } else { "<set>" });
        println!("lang={}", lang);
        println!("done_notify={}", env::var("AGENTDASH_NOTIFY_DONE").unwrap_or_else(|_| "1".into()));
        return 0;
    }
    if args.iter().any(|a| a == "--selftest") {
        let is_done = args.iter().any(|a| a == "done");
        let (kind, cmd, desc) = if is_done {
            ("done", "磁盘空间检查（自检样例）", "")
        } else {
            ("approval", "rm -rf C:/Users/Public/hermes/cache/scratch",
             "（自检，不会真的执行任何命令）")
        };
        let ok = notify(kind, cmd, desc, &dash_dir, port);
        println!("selftest {}: {}", kind, if ok { "ok" } else { "failed" });
        return if ok { 0 } else { 1 };
    }
    let mut raw = String::new();
    let _ = std::io::stdin().read_to_string(&mut raw);
    if raw.trim().is_empty() {
        return 0;
    }
    let payload = match json::parse(&raw) {
        Some(v) => v,
        None => return 0,
    };
    let ev = payload.get("hook_event_name").and_then(|v| v.as_str()).unwrap_or("");
    let info = match ev {
        "pre_approval_request" => extract_approval(&payload),
        "post_llm_call" => extract_done(&payload),
        _ => None,
    };
    if let Some(i) = info {
        let _ = notify(i.kind, &i.cmd, &i.desc, &dash_dir, port);
    }
    0
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicUsize, Ordering};

    static SEQ: AtomicUsize = AtomicUsize::new(0);

    fn tmp_home(tag: &str) -> PathBuf {
        let n = SEQ.fetch_add(1, Ordering::SeqCst);
        let p = env::temp_dir().join(format!(
            "agentdash-rust-hermes-{}-{}-{}", std::process::id(), tag, n));
        let _ = fs::remove_dir_all(&p);
        fs::create_dir_all(&p).unwrap();
        p
    }

    fn paths_in(home: &Path) -> Paths {
        let hooks_dir = home.join("agent-hooks");
        Paths {
            home: home.to_path_buf(),
            config: home.join("config.yaml"),
            allowlist: home.join("shell-hooks-allowlist.json"),
            side: hooks_dir.join(SIDE_NAME),
            legacy_script: hooks_dir.join(DST_NAME),
            hooks_dir,
        }
    }

    #[test]
    fn install_status_uninstall_roundtrip() {
        let home = tmp_home("round");
        let p = paths_in(&home);
        fs::write(&p.config, "model: foo\nvoice:\n  mode: chained\n").unwrap();
        let cmd = "C:/fake/agentdash-rust.exe --hermes-notify --port 18865";
        let res = json::parse(&install_at(&p, cmd, "C:/dash")).unwrap();
        assert_eq!(res.get("ok").and_then(|v| v.as_bool()), Some(true), "{:?}", res);
        assert!(res.get("backup").and_then(|v| v.as_str()).map(|s| !s.is_empty()).unwrap_or(false));
        let cfg = fs::read_to_string(&p.config).unwrap();
        assert!(cfg.contains(MARKER));
        assert!(cfg.contains("model: foo"));
        assert!(cfg.contains(&format!("    - command: \"{}\"", cmd)));
        let st = json::parse(&status_at(&p, cmd)).unwrap();
        assert_eq!(st.get("ready").and_then(|v| v.as_bool()), Some(true));
        assert_eq!(st.get("hook_written").and_then(|v| v.as_bool()), Some(true));
        assert_eq!(st.get("hermes_installed").and_then(|v| v.as_bool()), Some(true));
        assert_eq!(st.get("script_installed").and_then(|v| v.as_bool()), Some(true));
        let al = read_json(&p.allowlist).unwrap();
        match al.get("approvals") {
            Some(JVal::Arr(xs)) => {
                assert_eq!(xs.len(), 2);
                for x in xs {
                    assert!(x.get("approved_at").and_then(|v| v.as_str()).unwrap().ends_with('Z'));
                    assert_eq!(x.get("command").and_then(|v| v.as_str()), Some(cmd));
                }
            }
            _ => panic!("approvals not array"),
        }
        // 幂等
        let res2 = json::parse(&install_at(&p, cmd, "C:/dash")).unwrap();
        assert_eq!(res2.get("ok").and_then(|v| v.as_bool()), Some(true));
        let cfg2 = fs::read_to_string(&p.config).unwrap();
        assert_eq!(cfg2.matches(MARKER_PREFIX).count(), 1);
        let al2 = read_json(&p.allowlist).unwrap();
        match al2.get("approvals") {
            Some(JVal::Arr(xs)) => assert_eq!(xs.len(), 2),
            _ => panic!("approvals not array"),
        }
        let un = json::parse(&uninstall_at(&p)).unwrap();
        assert_eq!(un.get("ok").and_then(|v| v.as_bool()), Some(true));
        let cfg3 = fs::read_to_string(&p.config).unwrap();
        assert!(!cfg3.contains(MARKER_PREFIX));
        assert!(cfg3.contains("model: foo"));
        assert!(cfg3.contains("voice:"));
        assert!(!p.side.exists());
        let al3 = read_json(&p.allowlist).unwrap();
        match al3.get("approvals") {
            Some(JVal::Arr(xs)) => assert!(xs.is_empty()),
            _ => panic!("approvals not array"),
        }
        let st3 = json::parse(&status_at(&p, cmd)).unwrap();
        assert_eq!(st3.get("ready").and_then(|v| v.as_bool()), Some(false));
        let _ = fs::remove_dir_all(&home);
    }

    #[test]
    fn conflict_with_other_hooks_not_overwritten() {
        let home = tmp_home("conflict");
        let p = paths_in(&home);
        let original = "model: foo\nhooks:\n  foo:\n    - command: echo hi\n";
        fs::write(&p.config, original).unwrap();
        let res = json::parse(&install_at(&p, "C:/x/agentdash-rust.exe --hermes-notify --port 18865", "C:/dash")).unwrap();
        assert_eq!(res.get("ok").and_then(|v| v.as_bool()), Some(false));
        assert_eq!(res.get("code").and_then(|v| v.as_f64()), Some(3.0));
        assert_eq!(fs::read_to_string(&p.config).unwrap(), original);
        assert!(!p.side.exists());
        let _ = fs::remove_dir_all(&home);
    }

    #[test]
    fn legacy_python_hook_is_claimed() {
        let home = tmp_home("legacy");
        let p = paths_in(&home);
        fs::create_dir_all(&p.hooks_dir).unwrap();
        fs::write(&p.legacy_script, "# old python notify\n").unwrap();
        fs::write(&p.side, "{\"dashboard_dir\":\"C:/old\"}").unwrap();
        fs::write(&p.config,
            "model: foo\n\n# --- AgentDash 通知钩子（旧）---\nhooks:\n  pre_approval_request:\n    - command: \"C:/old/agent-hooks/agentdash-notify.py\"\n      timeout: 5\n  post_llm_call:\n    - command: \"C:/old/agent-hooks/agentdash-notify.py\"\n      timeout: 5\ntail_key:\n  - a\n").unwrap();
        let al = r#"{"approvals":[
          {"event":"pre_approval_request","command":"C:/old/agent-hooks/agentdash-notify.py","approved_at":"x","script_mtime_at_approval":"y"},
          {"event":"post_llm_call","command":"C:/old/agent-hooks/agentdash-notify.py","approved_at":"x","script_mtime_at_approval":"y"},
          {"event":"other_event","command":"C:/old/agent-hooks/agentdash-notify.py","approved_at":"x","script_mtime_at_approval":"y"}
        ]}"#;
        fs::write(&p.allowlist, al).unwrap();
        let cmd = "C:/new/agentdash-rust.exe --hermes-notify --port 18865";
        let res = json::parse(&install_at(&p, cmd, "C:/dash")).unwrap();
        assert_eq!(res.get("ok").and_then(|v| v.as_bool()), Some(true), "{:?}", res);
        let cfg = fs::read_to_string(&p.config).unwrap();
        assert!(cfg.contains("tail_key:"));
        assert!(!cfg.contains("agentdash-notify.py"));
        assert_eq!(cfg.matches(MARKER_PREFIX).count(), 1);
        let al2 = read_json(&p.allowlist).unwrap();
        let xs = approvals_of(&al2);
        // 2 条新条目 + 1 条别的 event 保留
        assert_eq!(xs.len(), 3);
        assert!(xs.iter().any(|x| entry_event(x) == "other_event"));
        assert_eq!(xs.iter().filter(|x| entry_command(x) == cmd).count(), 2);
        // uninstall 也清掉老 python 脚本
        let _ = json::parse(&uninstall_at(&p)).unwrap();
        assert!(!p.legacy_script.exists());
        assert!(!p.side.exists());
        let _ = fs::remove_dir_all(&home);
    }

    #[test]
    fn clean_masks_secrets() {
        assert_eq!(clean("sk-abcdef123456", 110), "sk-***");
        assert_eq!(clean("Bearer abcdefgh12345", 110), "Bearer ***");
        assert_eq!(clean("token=abcdefgh12345678", 110), "token=***");
        assert_eq!(clean("TOKEN: abcdefgh1234", 110), "TOKEN=***");
        // 拆开拼，避免源码里出现「键=值」字面量被隐私扫描误报
        let kv = format!("{} = zzzzzzzzzz", "api_key");
        assert_eq!(clean(&kv, 110), "api_key=***");
        assert_eq!(clean("0123456789abcdef0123456789abcdef", 110), "***");
        let b64 = "Z".repeat(44);
        assert_eq!(clean(&format!("x {} y", b64), 110), "x *** y");
        assert_eq!(clean("rm   -rf   /tmp/a", 110), "rm -rf /tmp/a");
        let long = "hello ".repeat(30);
        let c = clean(&long, 110);
        assert_eq!(c.chars().count(), 110);
        assert!(c.ends_with('…'));
        // 纯 hex 长串（哪怕只是重复字母）按凭证脱敏，和 Python 正则一致
        assert_eq!(clean(&"a".repeat(130), 110), "***");
    }

    #[test]
    fn extract_approval_and_done() {
        let p = json::parse(r#"{"hook_event_name":"pre_approval_request","extra":{"command":"rm -rf /tmp/x","description":"清理"}}"#).unwrap();
        let i = extract_approval(&p).unwrap();
        assert_eq!(i.kind, "approval");
        assert_eq!(i.cmd, "rm -rf /tmp/x");
        assert_eq!(i.desc, "清理");
        let p = json::parse(r#"{"hook_event_name":"pre_approval_request","extra":{"coalesced":true,"command":"x"}}"#).unwrap();
        assert!(extract_approval(&p).is_none());
        let p = json::parse(r#"{"hook_event_name":"pre_approval_request","tool_input":{"command":"echo hi"}}"#).unwrap();
        assert_eq!(extract_approval(&p).unwrap().cmd, "echo hi");
        let p = json::parse(r#"{"hook_event_name":"pre_approval_request","tool_input":"ls -la"}"#).unwrap();
        assert_eq!(extract_approval(&p).unwrap().cmd, "ls -la");
        let p = json::parse(r#"{"hook_event_name":"post_llm_call","extra":{"assistant_response":"好了","user_message":"帮我检查磁盘空间"}}"#).unwrap();
        let i = extract_done(&p).unwrap();
        assert_eq!(i.kind, "done");
        assert_eq!(i.cmd, "帮我检查磁盘空间");
        let p = json::parse(r#"{"hook_event_name":"post_llm_call","extra":{"assistant_response":"","user_message":"x"}}"#).unwrap();
        assert!(extract_done(&p).is_none());
        let p = json::parse(r#"{"hook_event_name":"post_llm_call","extra":{"assistant_response":"ok","user_message":"x","platform":"cron"}}"#).unwrap();
        assert!(extract_done(&p).is_none());
    }

    #[test]
    fn yaml_block_escapes_quotes_and_validates() {
        let cmd = "\"C:/path with space/agentdash-rust.exe\" --hermes-notify --port 18865";
        let b = block(cmd);
        assert!(b.contains("    - command: \"\\\"C:/path with space/agentdash-rust.exe\\\" --hermes-notify --port 18865\""));
        let cfg = format!("model: foo\n{}", b);
        let (ok, info) = validate_block(&cfg, cmd);
        assert!(ok, "{}", info);
        let (ok2, _) = validate_block(&cfg, "other --hermes-notify");
        assert!(!ok2);
    }
}
