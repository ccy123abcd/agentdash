//! 一期 API 路由（只读为主）。
//! 鉴权严格遵循 v1.67 教训：?k= 命中直接放行，绝不先记 fail。
use std::fs;
use std::path::Path;

use crate::config;
use crate::http::{Request, Response};

/// 鉴权：X-Token 头 或 ?k= 查询参数。任一命中即放行。
/// 注意顺序：先查 ?k=（<img> 带不了头），命中直接 return true；
/// 一期没有 fail 计数，但顺序保持和 Python v1.67 一致，避免踩老坑。
fn authed(req: &Request) -> bool {
    let token = config::token();
    if token.is_empty() {
        // 读不到 token 时 fail-closed，但给页面一个能看的空壳（一期自用）。
        return false;
    }
    if let Some(k) = req.query_param("k") {
        if k == token {
            return true;
        }
    }
    if let Some(h) = req.header("X-Token") {
        if h == token {
            return true;
        }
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

pub fn dispatch(req: &Request) -> Response {
    let p = req.path.as_str();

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
        "/api/events" => Response::json(200, "[]"),
        "/api/license/status" => Response::json(200,
            "{\"state\":\"inactive\",\"note\":\"Rust 一期授权只读占位\"}"),
        "/api/quota" => not_implemented("quota"),
        "/api/usage" => Response::json(200, "{\"events\":[]}"),
        "/api/workbuddy/hook" => Response::json(200,
            "{\"workbuddy_installed\":false,\"ready\":false}"),
        "/api/hermes/hook" => Response::json(200, "{\"ready\":false}"),
        "/api/update/check" => Response::json(200, "{\"update\":false}"),
        "/api/update/status" => Response::json(200, "{\"state\":\"idle\"}"),
        "/api/diag/preview" => Response::json(200, "{\"enabled\":false}"),
        "/api/folder" => Response::json(200, "{\"folder\":\"\"}"),
        "/api/media" => not_implemented("media"),
        "/api/config" => api_config_get(),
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

fn api_config_get() -> Response {
    // 一期只读：返回前端需要的最小配置（不含 token / api_keys）
    let path = config::dashboard_dir().join("apps.json");
    let raw = fs::read_to_string(path).unwrap_or_default();
    let lang = crate::json::get_string_field(&raw, "lang").unwrap_or_else(|| "zh".into());
    let theme = crate::json::get_string_field(&raw, "theme").unwrap_or_else(|| "dark".into());
    Response::json(200, &format!("{{\"lang\":{},\"theme\":{}}}",
        crate::json::escape(&lang), crate::json::escape(&theme)))
}

fn api_stats() -> Response {
    // r0.02：CPU / 内存 / 系统信息 / 进程列表真实采集；
    // r0.03：health.cam / health.mic 接入桥状态（默认关桥时为离线）。
    // GPU 温度 / 网络流量 / 音频仍占位（后续阶段搬），诚实标注。
    let (cpu_pct, cores) = crate::sysinfo::cpu_snapshot();
    let (mem_used, mem_total, mem_pct) = crate::sysinfo::memory();
    let sysinfo = crate::hardware::sysinfo_json();
    let procs = crate::hardware::procs_json(8);
    let (cam_on, cam_client, cam_fps) = crate::bridge_service::cam_state().health();
    let (mic_on, mic_device, mic_level) = crate::bridge_service::mic_state().health();

    let cores_json: Vec<String> = cores.iter().map(|c| c.to_string()).collect();
    let body = format!(
        concat!(
            "{{\"apps\":[],\"audio\":{{\"ok\":false,\"vol\":0,\"mute\":true}},",
            "\"cpu\":{{\"pct\":{},\"cores\":[{}],\"freq\":0,\"src\":\"rust\"}},",
            "\"disk\":[],\"gpu\":{{\"temp\":null,\"util\":null,\"mem_used\":null,\"mem_total\":null}},",
            "\"health\":{{\"cam\":{{\"on\":{},\"link\":\"usb\",\"fps\":{},\"client\":{},\"error\":\"\"}},",
            "\"mic\":{{\"on\":{},\"device\":{},\"level\":{},\"sink\":\"rust_capture_only\"}},\"net\":{{\"usb\":\"\",\"wifi\":\"\"}}}},",
            "\"hw\":{{\"notes\":[\"r0.03: GPU温/网络流量/音频待搬，health 已接桥状态\"]}},\"license\":{{\"state\":\"inactive\"}},",
            "\"mem\":{{\"used\":{},\"total\":{},\"pct\":{}}},\"net\":[],\"phone\":{{}},",
            "\"proc_top5\":{},\"procs\":{},\"sys\":{},",
            "\"top\":{{}},\"ts\":{},\"uptime\":0,\"engine\":\"rust\"}}"
        ),
        round1(cpu_pct), cores_json.join(","),
        cam_on, cam_fps, crate::json::escape(&cam_client),
        mic_on, crate::json::escape(&mic_device), mic_level,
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
    Response::json(200, "{\"usb\":\"\",\"wifi\":\"\",\"order\":[],\"hosts\":\"\"}")
}

fn now_secs() -> u64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs()).unwrap_or(0)
}
