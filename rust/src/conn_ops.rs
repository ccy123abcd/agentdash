//! r0.55：桌面「连接」页后端（`/api/conn/*` 的 GET /api/conn/status 与 POST 动作）。
//! 全部复用 tray.rs 已有函数，不改它们的行为；路由层统一要求 token 鉴权。
//! 异步动作（usb-tether / retry-install / audio-fix / restart）由 tray 内部线程执行，
//! 这里只回「已执行/已开始」，详细结果仍由托盘气泡通知。
use crate::config;
use crate::json::{self, JVal};
use crate::tray;

fn ok_json() -> String {
    "{\"ok\":true}".to_string()
}

/// GET /api/conn/status：连接状态 + 端口 + 开机自启 + 手机地址（不含 token）。
pub fn status_json() -> String {
    let autostart = tray::autostart_read().is_some();
    let url = tray::phone_url();
    let obj = vec![
        ("ok".to_string(), JVal::Bool(true)),
        ("autostart".to_string(), JVal::Bool(autostart)),
        ("url".to_string(), JVal::Str(url)),
        ("version".to_string(), JVal::Str(config::version())),
        ("http_port".to_string(), JVal::Num(config::port() as f64)),
        ("cam_port".to_string(), JVal::Num(config::cam_port() as f64)),
        ("mic_port".to_string(), JVal::Num(config::mic_port() as f64)),
    ];
    JVal::Obj(obj).to_compact()
}

/// POST /api/conn/*：返回响应 JSON。调用方已做 authed 检查。
pub fn post(path: &str, body: &str) -> String {
    match path {
        "/api/conn/copy-url" => {
            let ok = tray::copy_phone_url_quiet();
            format!("{{\"ok\":{}}}", ok)
        }
        "/api/conn/pair" => {
            tray::open_pair_window();
            ok_json()
        }
        "/api/conn/setup" => {
            tray::open_setup();
            ok_json()
        }
        "/api/conn/usb-tether" => {
            tray::usb_tether();
            ok_json()
        }
        "/api/conn/restart" => {
            tray::restart_service();
            ok_json()
        }
        "/api/conn/retry-install" => {
            tray::retry_install_apk();
            ok_json()
        }
        "/api/conn/open-logs" => {
            tray::open_logs();
            ok_json()
        }
        "/api/conn/audio-fix" => {
            tray::audio_fix();
            ok_json()
        }
        "/api/conn/firewall-fix" => {
            tray::firewall_fix();
            ok_json()
        }
        "/api/conn/port-fix" => {
            tray::port_fix();
            ok_json()
        }
        "/api/conn/autostart" => {
            let on = json::parse(body)
                .and_then(|v| v.get("on").and_then(|x| x.as_bool()))
                .unwrap_or(false);
            let ok = tray::autostart_set(on);
            format!("{{\"ok\":{},\"autostart\":{}}}", ok,
                if tray::autostart_read().is_some() { "true" } else { "false" })
        }
        _ => "{\"ok\":false,\"error\":\"not found\"}".to_string(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn status_json_has_ports_version_and_no_token() {
        let s = status_json();
        assert!(s.contains("\"ok\":true") && s.contains("\"autostart\":"));
        assert!(s.contains("\"http_port\":") && s.contains("\"cam_port\":")
            && s.contains("\"mic_port\":") && s.contains("\"version\":"));
        let tok = config::token();
        if !tok.is_empty() {
            assert!(!s.contains(&tok) && !s.contains("token"));
        }
    }

    #[test]
    fn unknown_conn_route_returns_not_found() {
        assert!(post("/api/conn/nope", "{}").contains("not found"));
    }
}
