//! r0.18：AI 审批同源代理（对齐 dashboard/approval_core.py）。
//! 不执行命令、不放 token 进 APK；只把 poll / decide / test 转给 Worker（同源绕 CORS）。
//! 可用 AGENTDASH_APPROVAL_BASE 覆盖，闸门用本地假 Worker 验形状。
use std::time::{SystemTime, UNIX_EPOCH};

use crate::http_client::{self, Resp};
use crate::json::{self, JVal};

const BASE: &str = "https://agentdash-license.ccy123abcd.workers.dev/api/agentdash/approvals";
const UA: &str = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36";
const TIMEOUT: u64 = 15;
const VALID_DECISIONS: &[&str] = &["allow-once", "allow-always", "deny"];
const VALID_AGENTS: &[&str] = &["openclaw", "hermes", "claude"];

fn base() -> String {
    let s = std::env::var("AGENTDASH_APPROVAL_BASE")
        .map(|s| s.trim().trim_end_matches('/').to_string())
        .unwrap_or_else(|_| BASE.to_string());
    if s.is_empty() { BASE.to_string() } else { s }
}

fn now() -> i64 {
    SystemTime::now().duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs() as i64).unwrap_or(0)
}

fn now_ms() -> i64 {
    SystemTime::now().duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as i64).unwrap_or(0)
}

fn req(path: &str, method: &str, body: Option<&str>) -> Resp {
    let url = format!("{}{}", base(), path);
    let accept = ("Accept", "application/json");
    let ua = ("User-Agent", UA);
    let mut headers: Vec<(&str, &str)> = vec![ua, accept];
    let content = ("Content-Type", "application/json; charset=utf-8");
    if body.is_some() {
        headers.push(content);
    }
    http_client::request(method, &url, &headers, body.map(|s| s.as_bytes()), TIMEOUT)
}

fn valid_decision(s: &str) -> bool {
    VALID_DECISIONS.contains(&s)
}

fn valid_id(s: &str) -> bool {
    !s.is_empty() && s.chars().filter(|c| *c != '-').all(|c| c.is_alphanumeric())
}

fn trunc(s: &str, n: usize) -> String {
    s.chars().take(n).collect()
}

fn error_of(code: u16, resp: &Resp, fallback: &str) -> String {
    if let Some(j) = resp.json() {
        if let Some(e) = j.get("error").and_then(|v| v.as_str()) {
            if !e.is_empty() {
                return e.to_string();
            }
        }
    }
    if code != 0 {
        format!("http {}", code)
    } else if !resp.err.is_empty() {
        resp.err.clone()
    } else {
        fallback.to_string()
    }
}

/// GET /api/approval/poll：拉 since 之后的审批（含 pending / decided / expired）。
pub fn poll_json(since: &str) -> String {
    let since = since.trim().parse::<i64>().unwrap_or(0);
    let resp = req(&format!("?since={}", since), "GET", None);
    if resp.code == 200 {
        if let Some(j) = resp.json() {
            if matches!(j, JVal::Obj(_)) {
                let approvals = j.get("approvals").cloned()
                    .unwrap_or(JVal::Arr(Vec::new()));
                return JVal::Obj(vec![
                    ("ok".into(), JVal::Bool(true)),
                    ("approvals".into(), approvals),
                    ("since".into(), JVal::Num(since as f64)),
                ]).to_compact();
            }
        }
    }
    let err = error_of(resp.code, &resp, "poll failed");
    JVal::Obj(vec![
        ("ok".into(), JVal::Bool(false)),
        ("approvals".into(), JVal::Arr(Vec::new())),
        ("error".into(), JVal::Str(err)),
        ("since".into(), JVal::Num(since as f64)),
    ]).to_compact()
}

/// POST /api/approval/decide：decision 只收三种；过期 410 / 已决 409 原样回传。
pub fn decide_json(id: &str, decision: &str) -> (bool, String) {
    if !valid_decision(decision) {
        return (false, "{\"ok\":false,\"error\":\"invalid_decision\"}".into());
    }
    if !valid_id(id) {
        return (false, "{\"ok\":false,\"error\":\"invalid_id\"}".into());
    }
    let body = format!("{{\"decision\":{},\"decided_at\":{}}}",
        json::escape(decision), now());
    let resp = req(&format!("/{}/decision", id), "POST", Some(&body));
    if resp.code == 200 || resp.code == 201 {
        let approval = resp.json().unwrap_or(JVal::Obj(Vec::new()));
        return (true, JVal::Obj(vec![
            ("ok".into(), JVal::Bool(true)),
            ("approval".into(), approval),
        ]).to_compact());
    }
    let err = error_of(resp.code, &resp, "decide failed");
    (false, JVal::Obj(vec![
        ("ok".into(), JVal::Bool(false)),
        ("code".into(), JVal::Num(resp.code as f64)),
        ("error".into(), JVal::Str(err)),
    ]).to_compact())
}

/// POST /api/approval/test：建一条测试审批（验收用）。
pub fn create_test_json(body: &JVal) -> (bool, String) {
    let get = |k: &str| body.get(k).and_then(|v| v.as_str()).unwrap_or("").to_string();
    let agent_in = get("agent");
    let agent = if VALID_AGENTS.contains(&agent_in.trim()) {
        agent_in.trim().to_string()
    } else {
        "openclaw".into()
    };
    let ttl = body.get("ttl_seconds").and_then(|v| v.as_f64()).unwrap_or(120.0) as i64;
    let ttl = ttl.max(10).min(3600);
    let t = now();
    let ms = now_ms().to_string();
    let suffix: String = ms.chars().rev().take(6).collect::<Vec<_>>().into_iter().rev().collect();
    let title = {
        let s = get("title");
        if s.trim().is_empty() { "AgentDash 审批联调测试".to_string() } else { trunc(&s, 100) }
    };
    let description = {
        let s = get("description");
        if s.trim().is_empty() {
            "这是一条测试审批：请在手机上点「允许一次 / 总是允许 / 拒绝」验证链路。".to_string()
        } else {
            trunc(&s, 500)
        }
    };
    let payload = JVal::Obj(vec![
        ("id".into(), JVal::Str(format!("wb-test-{}-{}", t, suffix))),
        ("agent".into(), JVal::Str(agent)),
        ("title".into(), JVal::Str(title)),
        ("description".into(), JVal::Str(description)),
        ("requested_at".into(), JVal::Num(t as f64)),
        ("expires_at".into(), JVal::Num((t + ttl) as f64)),
    ]).to_compact();
    let resp = req("", "POST", Some(&payload));
    if resp.code == 200 || resp.code == 201 {
        let approval = resp.json().unwrap_or(JVal::Obj(Vec::new()));
        return (true, JVal::Obj(vec![
            ("ok".into(), JVal::Bool(true)),
            ("approval".into(), approval),
        ]).to_compact());
    }
    let err = error_of(resp.code, &resp, "create failed");
    (false, JVal::Obj(vec![
        ("ok".into(), JVal::Bool(false)),
        ("code".into(), JVal::Num(resp.code as f64)),
        ("error".into(), JVal::Str(err)),
    ]).to_compact())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn decision_and_id_validation() {
        assert!(valid_decision("allow-once"));
        assert!(!valid_decision("yes"));
        assert!(valid_id("wb-test-123-abc"));
        assert!(!valid_id(""));
        assert!(!valid_id("bad/id"));
    }

    #[test]
    fn invalid_requests_never_hit_network() {
        let (ok, body) = decide_json("x", "wrong");
        assert!(!ok && body.contains("invalid_decision"));
        let (ok, body) = decide_json("bad/id", "deny");
        assert!(!ok && body.contains("invalid_id"));
    }
}
