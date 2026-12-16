//! 一期 API 路由（只读为主）。
//! 鉴权严格遵循 v1.67 教训：?k= 命中直接放行，绝不先记 fail。
use std::fs;
use std::path::Path;

use crate::config;
use crate::http::{Request, Response};

/// 鉴权：X-Token 头 或 ?k= 查询参数。任一命中即放行。
/// 注意顺序：先查 ?k=（<img> 带不了头），命中直接 return true；
/// 一期没有 fail 计数，但顺序保持和 Python v1.67 一致，避免踩老坑。
fn is_local(ip: &str) -> bool {
    ip.is_empty() || ip == "127.0.0.1" || ip == "::1"
}

/// v0.44 的 is_lan_ip：只拒绝「明确公网」来源，避免公司/VPN/Tailscale 白名单漏。
fn is_lan_ip(ip: &str) -> bool {
    let parts: Vec<&str> = ip.split('.').collect();
    if parts.len() == 4 {
        let a = parts[0].parse::<u8>().ok();
        let b = parts[1].parse::<u8>().ok();
        if let (Some(a), Some(b)) = (a, b) {
            return a == 10 || a == 127 || a == 169 && b == 254
                || a == 172 && (16..=31).contains(&b)
                || a == 192 && b == 168
                || a == 100 && (64..=127).contains(&b);
        }
        return false;
    }
    ip.starts_with("fe80:") || ip.starts_with("fd") || ip == "::1"
}

fn authed(req: &Request) -> bool {
    let token = config::token();
    if token.is_empty() {
        return false;
    }
    // v1.67 铁律：?k= 命中就直接放行，绝不先记 fail（图标 <img> 带不了头）。
    if let Some(k) = req.query_param("k") {
        if k == token {
            return true;
        }
    }
    if let Some(h) = req.header("X-Token") {
        if h == token {
            if !is_local(&req.peer) {
                crate::pair_auth::success(&req.peer);
            }
            return true;
        }
    }
    if !is_local(&req.peer) {
        crate::pair_auth::fail(&req.peer);
    }
    false
}

fn not_implemented(module: &str) -> Response {
    Response::json(200, &format!(
        "{{\"error\":\"not_implemented\",\"module\":\"{}\",\"note\":\"Rust 一期暂未实现\"}}", module))
}

fn forbidden() -> Response {
    Response::json(403, "{\"error\":\"forbidden\"}")
}

fn token_resp(token: &str) -> Response {
    Response::json(200, &format!("{{\"token\":{}}}", crate::json::escape(token)))
}

fn handle_pair(req: &Request) -> Response {
    let src = req.peer.as_str();
    if !is_lan_ip(src) {
        return Response::json(403, "{\"error\":\"lan_only\"}");
    }
    if crate::pair_auth::is_locked(src) {
        return Response::json(403, "{\"error\":\"rate_limited\"}");
    }
    let token = config::token();
    let carried = req.query_param("k").or_else(|| req.header("X-Token"));
    if let Some(c) = carried {
        if !token.is_empty() && c == token {
            crate::pair_auth::success(src);
            return token_resp(&token);
        }
    }
    // v1.63：poll 必须在「窗口还开着」判断之前处理，窗口最后一秒点同意也能取走。
    if let Some(nonce) = req.query_param("poll") {
        if crate::pair_auth::take_approved(nonce, src) {
            crate::pair_auth::success(src);
            return token_resp(&token);
        }
        return Response::json(403, "{\"error\":\"pair_pending\"}");
    }
    if !crate::pair_auth::window_open() {
        crate::pair_auth::fail(src);
        return Response::json(403, "{\"error\":\"pair_locked\"}");
    }
    let nonce = crate::pair_auth::new_nonce();
    if !crate::pair_auth::create_request(src, &nonce) {
        crate::pair_auth::fail(src);
        return Response::json(403, "{\"error\":\"pair_locked\"}");
    }
    // r0.07：有托盘就在消息线程弹确认框；闸门关托盘时是 no-op，仍可用 confirm 接口。
    crate::tray::request_confirm(src, &nonce);
    Response::json(200, &format!("{{\"pending\":true,\"poll\":{},\"ip\":{}}}",
        crate::json::escape(&nonce), crate::json::escape(src)))
}

fn pair_confirm(req: &Request) -> Response {
    if !is_local(&req.peer) {
        return Response::json(403, "{\"error\":\"local_only\"}");
    }
    let body = crate::json::parse(&req.body).unwrap_or(crate::json::JVal::Obj(Vec::new()));
    let nonce = body.get("nonce").and_then(|v| v.as_str()).unwrap_or("");
    let allow = body.get("allow").and_then(|v| v.as_bool()).unwrap_or(false);
    match crate::pair_auth::confirm(nonce, allow) {
        Some(ip) => Response::json(200, &format!("{{\"ok\":true,\"ip\":{}}}",
            crate::json::escape(&ip))),
        None => Response::json(400, "{\"ok\":false,\"error\":\"no pending\"}"),
    }
}

fn dispatch_post(req: &Request) -> Response {
    let p = req.path.as_str();
    if p == "/api/pair/confirm" {
        return pair_confirm(req);
    }
    if p == "/api/config" {
        if !authed(req) { return forbidden(); }
        return match crate::config_store::apply(&req.body) {
            Ok(s) => Response::json(200, &s),
            Err(e) => Response::json(400, &format!("{{\"ok\":false,\"msg\":{}}}",
                crate::json::escape(&e))),
        };
    }
    if p == "/api/events" {
        if !authed(req) { return forbidden(); }
        return match crate::events::append(&req.body) {
            Ok(s) => Response::json(200, &format!("{{\"ok\":true,\"event\":{}}}", s)),
            Err(e) => Response::json(400, &format!("{{\"ok\":false,\"error\":{}}}",
                crate::json::escape(&e))),
        };
    }
    // r0.10：前端设置页激活框走这里；只收 code，绝不回显明文码。
    if p == "/api/license/activate" {
        if !authed(req) { return forbidden(); }
        return Response::json(200, &crate::license::activate(&req.body));
    }
    if p == "/api/license/open-buy" {
        if !authed(req) { return forbidden(); }
        return Response::json(200, &crate::license::open_buy_json());
    }
    // r0.14：WorkBuddy 语音钩子「接入 / 断开」，对齐 Python workbuddy_hook。
    if p == "/api/workbuddy/hook/install" || p == "/api/workbuddy/hook/uninstall" {
        if !authed(req) { return forbidden(); }
        let res = if p.ends_with("/install") {
            crate::workbuddy_hook::install()
        } else {
            crate::workbuddy_hook::uninstall()
        };
        let ok = crate::json::parse(&res)
            .and_then(|v| v.get("ok").and_then(|b| b.as_bool()))
            .unwrap_or(false);
        // 和 Python 一样把最新 status 合并进回包：res 去掉末尾 } 再补 "status":{...}}
        let status = crate::workbuddy_hook::status_json();
        let merged = match res.strip_suffix('}') {
            Some(head) => format!("{},\"status\":{}}}", head, status),
            None => res,
        };
        return Response::json(if ok { 200 } else { 400 }, &merged);
    }
    // r0.15：HERMES 通知钩子「接入 / 断开」，对齐 Python hermes_hook。
    if p == "/api/hermes/hook/install" || p == "/api/hermes/hook/uninstall" {
        if !authed(req) { return forbidden(); }
        let res = if p.ends_with("/install") {
            crate::hermes_hook::install()
        } else {
            crate::hermes_hook::uninstall()
        };
        let ok = crate::json::parse(&res)
            .and_then(|v| v.get("ok").and_then(|b| b.as_bool()))
            .unwrap_or(false);
        let status = crate::hermes_hook::status_json();
        let merged = match res.strip_suffix('}') {
            Some(head) => format!("{},\"status\":{}}}", head, status),
            None => res,
        };
        return Response::json(if ok { 200 } else { 400 }, &merged);
    }
    // r0.13：多媒体页的 上一首/播放/下一首/静音/音量 走这里，对齐 Python do_media()。
    if p == "/api/media" {
        if !authed(req) { return forbidden(); }
        let action = crate::json::parse(&req.body)
            .and_then(|v| v.get("action").and_then(|a| a.as_str()).map(|s| s.to_string()))
            .unwrap_or_default();
        let value = crate::json::parse(&req.body)
            .and_then(|v| v.get("value").and_then(|a| a.as_f64()))
            .unwrap_or(0.0) as i32;
        return Response::json(200, &crate::media::media_json(&action, value));
    }
    Response::json(404, "{\"error\":\"not found\"}")
}

pub fn dispatch(req: &Request) -> Response {
    let p = req.path.as_str();

    if req.method == "POST" {
        return dispatch_post(req);
    }

    // ---- 静态资源（前端全套）----
    if p == "/" || p == "/index.html" {
        return serve_index(req);
    }
    if p == "/manifest.json" {
        return serve_static("manifest.json", "application/manifest+json");
    }
    if p.starts_with("/icons/") {
        let name = p.rsplit('/').next().unwrap_or("");
        if name.ends_with(".png") {
            return serve_file(&config::dashboard_dir().join("icons").join(name), "image/png");
        }
    }
    if p == "/cam.html" || p == "/keys.html" {
        let name = p.trim_start_matches('/');
        return serve_html(name);
    }

    // ---- 只读 API ----
    if p == "/api/ping" {
        return Response::json(200, &format!(
            "{{\"ok\":true,\"version\":\"{}\",\"engine\":\"rust\"}}", config::version()));
    }
    if p == "/api/i18n" {
        let default_loc = config::locale();
        let loc = req.query_param("lang").unwrap_or(&default_loc);
        return Response::json(200, &config::ui_strings(loc));
    }

    // r0.04：配对窗口与配对请求（本机-only 的开窗/状态，局域网设备走 /api/pair）
    if p == "/api/pair/open" {
        if !is_local(&req.peer) {
            return Response::json(403, "{\"error\":\"local_only\"}");
        }
        let until = crate::pair_auth::open_window_default();
        return Response::json(200, &format!(
            "{{\"ok\":true,\"seconds\":{},\"until\":{}}}",
            crate::pair_auth::WINDOW_SECONDS, until));
    }
    if p == "/api/pair/close" {
        if !is_local(&req.peer) {
            return Response::json(403, "{\"error\":\"local_only\"}");
        }
        crate::pair_auth::close_window();
        return Response::json(200, "{\"ok\":true}");
    }
    if p == "/api/pair/status" {
        if !is_local(&req.peer) {
            return Response::json(403, "{\"error\":\"local_only\"}");
        }
        let pending: Vec<String> = crate::pair_auth::pending_list().into_iter()
            .map(|(n, ip, age)| format!("{{\"nonce\":{},\"ip\":{},\"age\":{}}}",
                crate::json::escape(&n), crate::json::escape(&ip), age)).collect();
        return Response::json(200, &format!(
            "{{\"open\":{},\"remaining\":{},\"pending\":[{}]}}",
            crate::pair_auth::window_open(), crate::pair_auth::window_remaining(),
            pending.join(",")));
    }
    if p == "/api/pair" {
        return handle_pair(req);
    }

    // 以下接口需要鉴权（和 Python 版一致）
    if !authed(req) {
        return forbidden();
    }

    match p {
        "/api/stats" => api_stats(),
        "/api/net" => api_net(),
        "/api/mic/status" => Response::json(200, &crate::bridge_service::mic_status_json()),
        "/api/cam/status" => Response::json(200, &crate::bridge_service::cam_status_json()),
        "/api/cam/frame.jpg" => match crate::bridge_service::cam_state().latest() {
            Some(jpeg) => Response::bytes(200, "image/jpeg", jpeg),
            None => Response::json(404, "{\"error\":\"no frame yet\"}"),
        },
        // r0.06：OBS 媒体源 / cam.html 用；HTTP 层接管长连接，只在 seq 变化时推新帧。
        "/api/cam.mjpg" => Response::cam_mjpeg(),
        "/api/events" => {
            let recent = req.query_param("recent").and_then(|v| v.parse::<usize>().ok());
            let after = req.query_param("after").and_then(|v| v.parse::<i64>().ok()).unwrap_or(0);
            match recent {
                Some(n) => Response::json(200, &crate::events::read(0, n.clamp(1, 30))),
                None if req.query_param("after").is_none() =>
                    Response::json(200, &crate::events::read(0, 0)),
                None => Response::json(200, &crate::events::read(after, 50)),
            }
        }
        "/api/license/status" => Response::json(200, &crate::license::status_json()),
        "/api/quota" => not_implemented("quota"),
        "/api/usage" => Response::json(200, "{\"events\":[]}"),
        // r0.14：WorkBuddy 语音提示钩子真实状态（对齐 Python workbuddy_hook.status()）。
        "/api/workbuddy/hook" => Response::json(200, &crate::workbuddy_hook::status_json()),
        "/api/hermes/hook" => Response::json(200, &crate::hermes_hook::status_json()),
        "/api/update/check" => Response::json(200, "{\"update\":false}"),
        "/api/update/status" => Response::json(200, "{\"state\":\"idle\"}"),
        "/api/diag/preview" => Response::json(200, "{\"enabled\":false}"),
        "/api/folder" => Response::json(200, "{\"folder\":\"\"}"),
        // r0.13：/api/media 由 dispatch_post 处理（真实读写系统音量/媒体键），GET 不再有占位。
        "/api/config" => Response::json(200, &crate::config_store::get_summary()),
        "/api/icon" => not_implemented("icon"),
        // 写入类 API 一期一律明确拒绝
        _ if req.method == "POST" => Response::json(403,
            "{\"error\":\"write_not_supported\",\"note\":\"Rust 一期只读\"}"),
        _ => Response::json(404, "{\"error\":\"not found\"}"),
    }
}

fn serve_index(req: &Request) -> Response {
    let raw = match fs::read(config::dashboard_dir().join("index.html")) {
        Ok(b) => b,
        Err(e) => return Response::text(500, &format!("index.html 读取失败: {}", e)),
    };
    let mut html = String::from_utf8_lossy(&raw).to_string();

    // 和 Python server.py 一样的占位符注入
    let ua = req.header("User-Agent").unwrap_or("").to_ascii_lowercase();
    let desktop = !["android", "iphone", "ipad", "windows phone", "mobile"]
        .iter().any(|x| ua.contains(x));
    let play = ua.contains("play/1");
    let default_loc = config::locale();
    let loc = req.query_param("lang").unwrap_or(&default_loc);
    let strings = config::ui_strings(loc);

    html = html.replace("__AGENT_THEME__", &config::theme());
    html = html.replace("__AGENT_HOSTS__", &config::hosts_csv());
    html = html.replace("__AGENT_DESKTOP__", if desktop { "true" } else { "false" });
    html = html.replace("__AGENT_PLAY__", if play { "true" } else { "false" });
    html = html.replace("__I18N__", &strings);

    Response::bytes(200, "text/html; charset=utf-8", html.into_bytes())
}

fn serve_html(name: &str) -> Response {
    let path = config::dashboard_dir().join(name);
    serve_file(&path, "text/html; charset=utf-8")
}

fn serve_static(name: &str, ct: &str) -> Response {
    serve_file(&config::dashboard_dir().join(name), ct)
}

fn serve_file(path: &Path, ct: &str) -> Response {
    match fs::read(path) {
        Ok(b) => Response::bytes(200, ct, b),
        Err(_) => Response::json(404, "{\"error\":\"not found\"}"),
    }
}

fn api_stats() -> Response {
    // r0.02：CPU / 内存 / 系统信息 / 进程列表真实采集；
    // r0.03：health.cam / health.mic 接入桥状态（默认关桥时为离线）。
    // GPU 温度 / 网络流量 / 音频仍占位（后续阶段搬），诚实标注。
    let (cpu_pct, cores) = crate::sysinfo::cpu_snapshot();
    let (mem_used, mem_total, mem_pct) = crate::sysinfo::memory();
    let sysinfo = crate::hardware::sysinfo_json();
    let procs = crate::hardware::procs_json(8);
    let license = crate::license::public_status_json();
    let net = crate::netinfo::info();
    let audio = crate::media::collect();
    let (cam_on, cam_client, cam_fps) = crate::bridge_service::cam_state().health();
    let (mic_on, mic_device, mic_level, mic_sink, mic_sink_ok) =
        crate::bridge_service::mic_state().health();

    let cores_json: Vec<String> = cores.iter().map(|c| c.to_string()).collect();
    let body = format!(
        concat!(
            "{{\"apps\":[],\"audio\":{},",
            "\"cpu\":{{\"pct\":{},\"cores\":[{}],\"freq\":0,\"src\":\"rust\"}},",
            "\"disk\":[],\"gpu\":{{\"temp\":null,\"util\":null,\"mem_used\":null,\"mem_total\":null}},",
            "\"health\":{{\"cam\":{{\"on\":{},\"link\":{},\"fps\":{},\"client\":{},\"error\":\"\"}},",
            "\"mic\":{{\"on\":{},\"device\":{},\"level\":{},\"sink\":{},\"sink_ok\":{}}},\"net\":{{\"usb\":{},\"wifi\":{}}}}},",
            "\"hw\":{{\"notes\":[\"r0.03: GPU温/网络流量/音频待搬，health 已接桥状态\"]}},\"license\":{},",
            "\"mem\":{{\"used\":{},\"total\":{},\"pct\":{}}},\"net\":[],\"phone\":{{}},",
            "\"proc_top5\":{},\"procs\":{},\"sys\":{},",
            "\"top\":[],\"ts\":{},\"uptime\":0,\"engine\":\"rust\"}}"
        ),
        audio.json(),
        round1(cpu_pct), cores_json.join(","),
        cam_on, crate::json::escape(crate::netinfo::link_of(&cam_client)),
        cam_fps, crate::json::escape(&cam_client),
        mic_on, crate::json::escape(&mic_device), mic_level,
        crate::json::escape(&mic_sink), mic_sink_ok,
        crate::json::escape(&net.usb), crate::json::escape(&net.wifi),
        license,
        mem_used, mem_total, mem_pct,
        procs, procs, sysinfo,
        now_secs()
    );
    Response::json(200, &body)
}

fn round1(v: f64) -> f64 {
    (v * 10.0).round() / 10.0
}

fn api_net() -> Response {
    let d = crate::netinfo::info();
    let order = d.order.iter()
        .map(|ip| crate::json::escape(ip))
        .collect::<Vec<_>>()
        .join(",");
    let body = format!(
        "{{\"usb\":{},\"wifi\":{},\"order\":[{}],\"hosts\":{}}}",
        crate::json::escape(&d.usb),
        crate::json::escape(&d.wifi),
        order,
        crate::json::escape(&d.hosts)
    );
    Response::json(200, &body)
}

fn now_secs() -> u64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs()).unwrap_or(0)
}
