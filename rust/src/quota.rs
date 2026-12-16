//! AI 额度面板（r0.17，对齐 Python dashboard/quota_core.py）。
//! key 只存在本机 apps.json 运行态（api_keys.deepseek / api_keys.openrouter），
//! 由服务端代理查询，绝不下发手机前端、不写日志、不拼到命令行（走 curl -K stdin 传头）。
//! 查不到 / 未配置 / 报错都如实返回，不编造额度数字。
use std::io::Write;
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::Mutex;
use std::time::Duration;

use crate::json::{self, JVal};

const REFRESH_SEC: u64 = 300;
const UA: &str = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36";

static CACHE: Mutex<Option<String>> = Mutex::new(None);

fn now_secs() -> u64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0)
}

fn curl_bin() -> String {
    if let Ok(p) = std::env::var("AGENTDASH_RUST_CURL") {
        if !p.trim().is_empty() {
            return p;
        }
    }
    let sys = std::env::var("SystemRoot").unwrap_or_else(|_| r"C:\Windows".into());
    let p = PathBuf::from(&sys).join("System32").join("curl.exe");
    if p.is_file() {
        p.to_string_lossy().to_string()
    } else {
        "curl".into()
    }
}

fn cfg_string(s: &str) -> String {
    // curl config 引号字符串转义
    s.replace('\\', "\\\\").replace('"', "\\\"")
}

/// HTTPS GET JSON（curl.exe，头走 stdin 的 -K 配置，不暴露在命令行里）。
/// 返回 (http 状态码, 解析后的 JSON, 网络错误文本)。0 表示网络层失败。
fn http_get_json(url: &str, key: &str) -> (u16, Option<JVal>, String) {
    let conf = format!(
        "header = \"Authorization: Bearer {}\"\nheader = \"User-Agent: {}\"\nheader = \"Accept: application/json\"\nurl = \"{}\"\n",
        cfg_string(key), cfg_string(UA), cfg_string(url)
    );
    let mut cmd = Command::new(curl_bin());
    cmd.args(["-sS", "--max-time", "15", "-K", "-", "-w", "\n%{http_code}"]);
    cmd.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    let mut child = match cmd.spawn() {
        Ok(c) => c,
        Err(e) => return (0, None, format!("curl 启动失败: {}", e)),
    };
    if let Some(mut stdin) = child.stdin.take() {
        let _ = stdin.write_all(conf.as_bytes());
    }
    let out = match child.wait_with_output() {
        Ok(o) => o,
        Err(e) => return (0, None, format!("curl 执行失败: {}", e)),
    };
    let text = String::from_utf8_lossy(&out.stdout).to_string();
    let stderr = String::from_utf8_lossy(&out.stderr).trim().to_string();
    let (body, code_str) = match text.rsplit_once('\n') {
        Some((b, c)) => (b, c.trim()),
        None => ("", text.trim()),
    };
    let code: u16 = code_str.parse().unwrap_or(0);
    if code == 0 {
        let msg = if stderr.is_empty() { "network".to_string() } else { stderr };
        return (0, None, msg);
    }
    (code, json::parse(body), String::new())
}

fn jget<'a>(v: &'a JVal, key: &str) -> Option<&'a JVal> {
    v.get(key)
}

fn jstr(v: &JVal, key: &str) -> String {
    v.get(key).and_then(|x| x.as_str()).unwrap_or("").to_string()
}

fn http_err(code: u16, err: &str) -> String {
    if code != 0 {
        format!("http {}", code)
    } else if err.is_empty() {
        "network".into()
    } else {
        err.to_string()
    }
}

fn deepseek(key: &str) -> JVal {
    let (code, body, neterr) = http_get_json("https://api.deepseek.com/user/balance", key);
    if code != 200 {
        return JVal::Obj(vec![
            ("ok".into(), JVal::Bool(false)),
            ("error".into(), JVal::Str(http_err(code, &neterr))),
        ]);
    }
    let d = body.unwrap_or(JVal::Obj(vec![]));
    let mut infos = Vec::new();
    if let Some(JVal::Arr(xs)) = jget(&d, "balance_infos") {
        for b in xs {
            let pick = |k: &str| b.get(k).cloned().unwrap_or(JVal::Null);
            infos.push(JVal::Obj(vec![
                ("currency".into(), JVal::Str(jstr(b, "currency"))),
                ("total".into(), pick("total_balance")),
                ("granted".into(), pick("granted_balance")),
                ("topped_up".into(), pick("topped_up_balance")),
            ]));
        }
    }
    let available = d.get("is_available").and_then(|x| x.as_bool()).unwrap_or(false);
    JVal::Obj(vec![
        ("ok".into(), JVal::Bool(true)),
        ("available".into(), JVal::Bool(available)),
        ("balances".into(), JVal::Arr(infos)),
    ])
}

fn openrouter(key: &str) -> JVal {
    let (code, body, neterr) = http_get_json("https://openrouter.ai/api/v1/auth/key", key);
    if code != 200 {
        return JVal::Obj(vec![
            ("ok".into(), JVal::Bool(false)),
            ("error".into(), JVal::Str(http_err(code, &neterr))),
        ]);
    }
    let d = body.unwrap_or(JVal::Obj(vec![]));
    let data = match jget(&d, "data") {
        Some(v @ JVal::Obj(_)) => v.clone(),
        _ => d.clone(),
    };
    let limit_v = data.get("limit").cloned().unwrap_or(JVal::Null);
    let usage_v = data.get("usage").cloned().unwrap_or(JVal::Null);
    let limit_num = limit_v.as_f64();
    let usage_num = usage_v.as_f64().unwrap_or(0.0);
    let mut remaining = JVal::Null;
    let mut pct = JVal::Null;
    if let Some(l) = limit_num {
        remaining = JVal::Num(((l - usage_num) * 100.0).round() / 100.0);
        let p = if l != 0.0 { ((usage_num / l) * 1000.0).round() / 10.0 } else { 0.0 };
        pct = JVal::Num(p);
    }
    JVal::Obj(vec![
        ("ok".into(), JVal::Bool(true)),
        ("limit".into(), limit_v.clone()),
        ("usage".into(), usage_v),
        ("remaining".into(), remaining),
        ("used_pct".into(), pct),
        ("currency".into(), JVal::Str("USD".into())),
        ("unlimited".into(), JVal::Bool(limit_v == JVal::Null)),
    ])
}

fn provider_json(mut v: JVal, configured: bool, label: &str) -> JVal {
    v.set("configured", JVal::Bool(configured));
    v.set("label", JVal::Str(label.into()));
    v
}

fn api_keys() -> (String, String) {
    let raw = std::fs::read_to_string(crate::config::apps_path()).unwrap_or_default();
    let v = json::parse(&raw).unwrap_or(JVal::Obj(vec![]));
    let keys = v.get("api_keys");
    let get = |k: &str| {
        keys.and_then(|x| x.get(k)).and_then(|s| s.as_str()).unwrap_or("").trim().to_string()
    };
    (get("deepseek"), get("openrouter"))
}

fn refresh() {
    let (dk, ok) = api_keys();
    let ds = if dk.is_empty() {
        provider_json(JVal::Obj(vec![]), false, "DeepSeek")
    } else {
        provider_json(deepseek(&dk), true, "DeepSeek")
    };
    let or = if ok.is_empty() {
        provider_json(JVal::Obj(vec![]), false, "OpenRouter")
    } else {
        provider_json(openrouter(&ok), true, "OpenRouter")
    };
    let labor = JVal::Obj(vec![
        ("configured".into(), JVal::Bool(false)),
        ("label".into(), JVal::Str("Labor".into())),
        ("note".into(), JVal::Str("需服务端只读代理，客户端不放 token".into())),
    ]);
    let out = JVal::Obj(vec![
        ("ts".into(), JVal::Num(now_secs() as f64)),
        ("providers".into(), JVal::Obj(vec![
            ("deepseek".into(), ds),
            ("openrouter".into(), or),
            ("labor".into(), labor),
        ])),
    ]);
    if let Ok(mut g) = CACHE.lock() {
        *g = Some(out.to_compact());
    }
}

fn refresh_loop() {
    loop {
        refresh();
        std::thread::sleep(Duration::from_secs(REFRESH_SEC));
    }
}

/// 启动后台刷新（由 main 调用）。未配置 key 时 refresh 是纯本地操作，立即返回。
pub fn start_watcher() {
    refresh();
    let _ = std::thread::Builder::new().name("quota".into()).spawn(refresh_loop);
}

/// r0.18：改完 api_keys 后后台立刻重查一次（对齐 Python _refresh_quota_async），不阻塞保存响应。
pub fn refresh_async() {
    let _ = std::thread::Builder::new().name("quota-refresh".into())
        .spawn(|| { refresh(); });
}

/// 给 /api/quota 用的缓存快照。
pub fn collect_json() -> String {
    if let Ok(g) = CACHE.lock() {
        if let Some(s) = g.as_ref() {
            return s.clone();
        }
    }
    "{\"ts\":0,\"providers\":{}}".into()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn config_escaping() {
        assert_eq!(cfg_string("a\"b"), "a\\\"b");
    }

    #[test]
    fn unconfigured_shape() {
        let s = collect_json();
        assert!(s.starts_with("{\"ts\":"));
    }
}
