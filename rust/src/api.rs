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
    // addon/rustyfiles 分支：加载项引导（完成/重置）与 USB 安装手机 App（全部要 token）。
    if p == "/api/addon/onboarding" {
        if !authed(req) { return forbidden(); }
        return Response::json(200, &crate::addon::onboarding_post(&req.body));
    }
    if p == "/api/addon/usb-install" {
        if !authed(req) { return forbidden(); }
        return Response::json(200, &crate::addon::usb_install_json(&req.body));
    }
    // r0.50：窗口管家（记忆 / 不再记忆 / 恢复 / 忘记某个软件），桌面窗口「窗口管家」页调用。
    if p.starts_with("/api/wk/") {
        if !authed(req) { return forbidden(); }
        return wk_post(req);
    }
    // r0.55：桌面「连接」页动作（全部要 token，复用 tray.rs 已有函数，不改其行为）。
    if p.starts_with("/api/conn/") {
        if !authed(req) { return forbidden(); }
        return Response::json(200, &crate::conn_ops::post(p, &req.body));
    }
    // r0.56：Codex hooks 接入（全部要 token；未配对设备无法批准）。
    if p == "/api/codex/hook/install" || p == "/api/codex/hook/uninstall" {
        if !authed(req) { return forbidden(); }
        let res = if p.ends_with("/install") {
            crate::codex_hook::install()
        } else {
            crate::codex_hook::uninstall()
        };
        let ok = crate::json::parse(&res)
            .and_then(|v| v.get("ok").and_then(|b| b.as_bool()))
            .unwrap_or(false);
        let status = crate::codex_hook::status_json();
        let merged = match res.strip_suffix('}') {
            Some(head) => format!("{},\"status\":{}}}", head, status),
            None => res,
        };
        return Response::json(if ok { 200 } else { 400 }, &merged);
    }
    if p.starts_with("/api/codex/") {
        if !authed(req) { return forbidden(); }
        return match p {
            "/api/codex/hook/request" => Response::json(200, &crate::codex_hook::request_json(&req.body)),
            "/api/codex/hook/decide" => {
                let (ok, out) = crate::codex_hook::decide_json(&req.body);
                Response::json(if ok { 200 } else { 400 }, &out)
            }
            "/api/codex/hook/stop" => Response::json(200, &crate::codex_hook::stop_json(&req.body)),
            "/api/codex/hook/selftest" => Response::json(200, &crate::codex_hook::selftest_json()),
            _ => Response::json(404, "{\"error\":\"not found\"}"),
        };
    }
    // r0.43：内存释放接口。深度释放会临时提权，普通一键释放永远普通权限。
    if p == "/api/memory/free" {
        if !authed(req) { return forbidden(); }
        return Response::json(200, &crate::memory::free_json());
    }
    if p == "/api/memory/deep" {
        if !authed(req) { return forbidden(); }
        return Response::json(200, &crate::memory::deep_free_json());
    }
    if p == "/api/config" {
        if !authed(req) { return forbidden(); }
        return match crate::config_store::apply(&req.body) {
            Ok(s) => {
                // r0.57：配置保存后通知原生 Dock 立即刷新（开关/大小/顺序）
                crate::dock::refresh();
                Response::json(200, &s)
            }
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
    // r0.18：应用启动器（只按 apps.json 白名单，id 来自前端按钮）。
    if p == "/api/launch" {
        if !authed(req) { return forbidden(); }
        let id = crate::json::parse(&req.body)
            .and_then(|v| v.get("id").and_then(|a| a.as_str()).map(|s| s.to_string()))
            .unwrap_or_default();
        let (code, body) = crate::launcher::launch_by_id(&id);
        return Response::json(code, &body);
    }
    // r0.18：审批代理（同源绕 CORS），动态 /api/approval/<id>/decision 对齐 Python。
    let approval_decision = p.starts_with("/api/approval/") && p.ends_with("/decision");
    if p == "/api/approval/decide" || p == "/api/approval/test" || approval_decision {
        if !authed(req) { return forbidden(); }
        let body = crate::json::parse(&req.body).unwrap_or(crate::json::JVal::Obj(Vec::new()));
        let (ok, out) = if p == "/api/approval/test" {
            crate::approval::create_test_json(&body)
        } else {
            let id = if p == "/api/approval/decide" {
                body.get("id").and_then(|v| v.as_str()).unwrap_or("").to_string()
            } else {
                p.trim_start_matches("/api/approval/").trim_end_matches("/decision").to_string()
            };
            let decision = body.get("decision").and_then(|v| v.as_str()).unwrap_or("");
            crate::approval::decide_json(&id, decision)
        };
        return Response::json(if ok { 200 } else { 400 }, &out);
    }
    // r0.18：匿名诊断，用户主动点才写本地日志/按需外发。
    if p == "/api/diag/send" {
        if !authed(req) { return forbidden(); }
        let reason = crate::json::parse(&req.body)
            .and_then(|v| v.get("reason").and_then(|a| a.as_str()).map(|s| s.to_string()))
            .unwrap_or_else(|| "manual".into());
        return Response::json(200, &crate::diagnostics::send(&reason));
    }
    // r0.18：HERMES / Claude 自检，派生真实事件后写入同一事件流。
    if p == "/api/hermes/selftest" || p == "/api/claude/selftest" {
        if !authed(req) { return forbidden(); }
        let (source, ev, origin) = if p == "/api/hermes/selftest" {
            ("HERMES", crate::hermes_l0::selftest_event(), "HERMES state.db")
        } else {
            ("CLAUDE", crate::claude_l0::selftest_event(), "CLAUDE sessions")
        };
        let Some(ev) = ev else {
            return Response::json(404, "{\"ok\":false,\"error\":\"no session\"}");
        };
        let res = match crate::events::append(&ev) {
            Ok(e) => format!("{{\"ok\":true,\"source\":\"{}\",\"from\":\"{}\",\"event\":{}}}",
                source, origin, e),
            Err(e) => return Response::json(500, &format!("{{\"ok\":false,\"error\":{}}}",
                crate::json::escape(&e))),
        };
        return Response::json(200, &res);
    }
    // r0.18：更新只在用户确认后下载/安装；安装 worker 独立于当前进程。
    if p == "/api/update/download" || p == "/api/update/install" {
        if !authed(req) { return forbidden(); }
        let (ok, out) = if p == "/api/update/download" {
            crate::updater::start_download()
        } else {
            crate::updater::install_json()
        };
        return Response::json(if ok { 200 } else { 400 }, &out);
    }
    // r0.18：兑换码后台同步（只上报 hash / 拉吊销，不影响离线激活）。
    if p == "/api/voucher/sync" {
        if !authed(req) { return forbidden(); }
        return Response::json(200, &crate::voucher::sync_json());
    }
    Response::json(404, "{\"error\":\"not found\"}")
}

/// r0.50：窗口管家写入类接口。返回统一 `{"ok":...}`，错误用短码交给前端映射文案，
/// 不暴露本机路径。remember/forget 用的是 window_keeper 的「最近前台窗口」快照，
/// 所以用户在桌面窗口里点按钮时，目标仍是刚才点过的那个软件窗口。
fn wk_post(req: &Request) -> Response {
    let p = req.path.as_str();
    use crate::window_keeper::{forget_current, remember_current, restore_all, ForgetErr, RememberErr};
    if p == "/api/wk/remember" {
        return match remember_current() {
            Ok(proc) => Response::json(200, &format!(
                "{{\"ok\":true,\"process\":{}}}", crate::json::escape(&proc))),
            Err(RememberErr::NoTarget) => Response::json(200, "{\"ok\":false,\"error\":\"no_target\"}"),
            Err(RememberErr::SaveFailed) => Response::json(200, "{\"ok\":false,\"error\":\"save_failed\"}"),
        };
    }
    if p == "/api/wk/forget" {
        return match forget_current() {
            Ok(proc) => Response::json(200, &format!(
                "{{\"ok\":true,\"process\":{}}}", crate::json::escape(&proc))),
            Err(ForgetErr::NoTarget) => Response::json(200, "{\"ok\":false,\"error\":\"no_target\"}"),
            Err(ForgetErr::NotMemorized) => Response::json(200, "{\"ok\":false,\"error\":\"not_memorized\"}"),
            Err(ForgetErr::SaveFailed) => Response::json(200, "{\"ok\":false,\"error\":\"save_failed\"}"),
        };
    }
    if p == "/api/wk/restore" {
        let n = restore_all();
        return Response::json(200, &format!("{{\"ok\":true,\"count\":{}}}", n));
    }
    if p == "/api/wk/forget-one" {
        let proc = crate::json::parse(&req.body)
            .and_then(|v| v.get("process").and_then(|x| x.as_str()).map(|s| s.to_string()))
            .unwrap_or_default();
        if proc.is_empty() {
            return Response::json(200, "{\"ok\":false,\"error\":\"no_target\"}");
        }
        let ok = crate::window_keeper::forget(&proc);
        return Response::json(200, &format!(
            "{{\"ok\":{},\"process\":{}}}", ok, crate::json::escape(&proc)));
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
    // 加载项：首次启动引导页（手机 App 安装优先，五步说明；英文）。
    if p == "/onboarding" || p == "/onboarding.html" {
        return serve_onboarding(req);
    }
    if p == "/addon.js" {
        return serve_static("addon.js", "application/javascript; charset=utf-8");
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
    // r0.24：三个说明页沿用 Python 的页面模块渲染；token 只给本机或已配对来源。
    if matches!(p, "/setup" | "/desktop" | "/homescreen") {
        let cfg_token = config::token();
        let carried = req.query_param("k").unwrap_or("");
        let paired = !cfg_token.is_empty() && carried == cfg_token;
        let token = if is_local(&req.peer) {
            if paired { carried.to_string() } else { cfg_token }
        } else if paired {
            carried.to_string()
        } else {
            String::new()
        };
        return crate::pages::response(p.trim_start_matches('/'), req, &token);
    }
    if p == "/api/ping" {
        return Response::json(200, &format!(
            "{{\"ok\":true,\"version\":\"{}\",\"engine\":\"rust\"}}", config::version()));
    }
    if p == "/api/i18n" {
        let default_loc = config::locale();
        let loc = req.query_param("lang").unwrap_or(&default_loc);
        return Response::json(200, &config::ui_strings(loc));
    }
    // r0.18：APK 分发免 token（只从随包固定路径读，不接受路径参数）。
    if p == "/api/apk/latest" {
        return Response::json(200, &crate::apk::latest_json(req.header("Host").unwrap_or("")));
    }
    if p == "/api/apk/download" {
        return match crate::apk::read_apk() {
            Some(b) => Response::bytes(200, "application/vnd.android.package-archive", b),
            None => Response::json(404, "{\"error\":\"no apk\"}"),
        };
    }
    // r0.18：更新清单检查免 token；失败静默，绝不弹错误吓用户。
    if p == "/api/update/check" {
        return Response::json(200, &crate::updater::check_json());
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
        // addon/rustyfiles：加载项状态与 look.json 实际生效值（核验用）。
        "/api/addon/status" => Response::json(200, &crate::addon::status_json()),
        "/api/addon/look" => Response::json(200, &crate::addon::look_json()),
        "/api/quota" => Response::json(200, &crate::quota::collect_json()),
        "/api/usage" => Response::json(200, &crate::hermes_l0::usage_snapshot()),
        // r0.14：WorkBuddy 语音提示钩子真实状态（对齐 Python workbuddy_hook.status()）。
        "/api/workbuddy/hook" => Response::json(200, &crate::workbuddy_hook::status_json()),
        "/api/hermes/hook" => Response::json(200, &crate::hermes_hook::status_json()),
        "/api/update/status" => Response::json(200, &crate::updater::state_json()),
        "/api/memory/status" => Response::json(200, &crate::memory::status_json()),
        // r0.50：窗口管家状态（已记忆列表 + 最近可记忆窗口），桌面窗口「窗口管家」页用。
        "/api/wk/status" => Response::json(200, &crate::window_keeper::status_json()),
        // r0.55：桌面「连接」页状态（端口 / 版本 / 手机地址 / 开机自启），同样要 token。
        "/api/conn/status" => if authed(req) {
            Response::json(200, &crate::conn_ops::status_json())
        } else { forbidden() },
        // r0.56：Codex hooks 状态与手机待批准列表（全部要 token）。
        "/api/codex/hook" => Response::json(200, &crate::codex_hook::status_json()),
        "/api/codex/approval/poll" => Response::json(200, &crate::codex_hook::poll_json()),
        "/api/codex/hook/decision" => Response::json(200, &crate::codex_hook::decision_json(
            req.query_param("id").unwrap_or(""))),
        "/api/diag/preview" => Response::json(200, &crate::diagnostics::preview()),
        "/api/folder" => {
            let (code, body) = crate::launcher::folder_json(req.query_param("path"));
            Response::json(code, &body)
        }
        "/api/approval/poll" => Response::json(200, &crate::approval::poll_json(
            req.query_param("since").unwrap_or("0"))),
        "/api/voucher/status" => Response::json(200, &crate::voucher::status_json()),
        "/api/mic/sample.wav" => match crate::mic_sample::sample_wav() {
            Ok(wav) => Response::bytes(200, "audio/wav", wav),
            Err(e) => Response::json(404, &format!("{{\"error\":{}}}", crate::json::escape(&e))),
        },
        // r0.13：/api/media 由 dispatch_post 处理（真实读写系统音量/媒体键），GET 不再有占位。
        "/api/config" => Response::json(200, &crate::config_store::get_summary()),
        "/api/icon" => {
            let Some(p_raw) = req.query_param("p") else {
                return Response::json(404, "{\"error\":\"not found\"}");
            };
            // r0.52：前端用 quote_url 编码（%3A、中文等），这里必须先解码，否则 metadata 找不到文件。
            let p = crate::hardware::url_decode(p_raw);
            match crate::icon::icon_png(&p) {
                Some(png) => Response::bytes(200, "image/png", png),
                None => Response::json(404, "{\"error\":\"no icon\"}"),
            }
        }
        // 写入类 API 一期一律明确拒绝
        _ if req.method == "POST" => Response::json(403,
            "{\"error\":\"write_not_supported\",\"note\":\"Rust 一期只读\"}"),
        _ => Response::json(404, "{\"error\":\"not found\"}"),
    }
}

/// r0.29：Host 头是否是本机回环地址（防 DNS rebinding：外站域名解析到 127.0.0.1
/// 时 Host 仍是外站域名，不能把 token 注入给这种请求）。
fn host_is_loopback(req: &Request) -> bool {
    let h = req.header("Host").unwrap_or("").trim().to_ascii_lowercase();
    let name = if h.starts_with('[') {
        // [::1]:18865 -> [::1]
        match h.find(']') {
            Some(i) => h[..=i].to_string(),
            None => h.clone(),
        }
    } else {
        h.split(':').next().unwrap_or("").to_string()
    };
    name == "127.0.0.1" || name == "localhost" || name == "[::1]" || name == "::1"
}

fn serve_index(req: &Request) -> Response {
    let raw = match fs::read(config::dashboard_dir().join("index.html")) {
        Ok(b) => b,
        Err(e) => return Response::text(500, &format!("index.html 读取失败: {}", e)),
    };
    let mut html = String::from_utf8_lossy(&raw).to_string();

    // 和 Python server.py 一样的占位符注入
    let ua = req.header("User-Agent").unwrap_or("").to_ascii_lowercase();
    let mut desktop = !["android", "iphone", "ipad", "windows phone", "mobile"]
        .iter().any(|x| ua.contains(x));
    let play = ua.contains("play/1");
    // r0.50：桌面 APP 窗口（--desktop-app 加载 /?app=1）注入外壳开关 __AGENT_APP__。
    let app_mode = req.query_param("app").map(|v| v == "1").unwrap_or(false);
    if app_mode { desktop = true; }
    let default_loc = config::locale();
    let loc = req.query_param("lang").unwrap_or(&default_loc);
    let strings = config::ui_strings(loc);

    html = html.replace("__AGENT_THEME__", &config::theme());
    html = html.replace("__AGENT_HOSTS__", &config::hosts_csv());
    html = html.replace("__AGENT_DESKTOP__", if desktop { "true" } else { "false" });
    html = html.replace("__AGENT_PLAY__", if play { "true" } else { "false" });
    html = html.replace("__AGENT_APP__", if app_mode { "true" } else { "false" });
    html = html.replace("__I18N__", &strings);

    // r0.29：电脑浏览器直接打开 http://127.0.0.1:<端口>/ 时 URL 没有 ?k=token，
    // 前端拿不到 token → /api/config 403 → CFG.blocks 为空 → 布局把所有卡片隐藏，
    // 主区域一片黑（用户反馈）。这里只对「来源是回环 IP 且 Host 也是本机名」的
    // 请求把当前 token 写进 localStorage；局域网/手机请求不注入，口径不变。
    if is_local(&req.peer) && host_is_loopback(req) {
        let tok = config::token();
        if !tok.is_empty() {
            let js = format!(
                "<script>try{{localStorage.setItem('agent_dash_token',{});}}catch(e){{}}</script>",
                crate::json::escape(&tok));
            if let Some(pos) = html.find("</head>") {
                html.insert_str(pos, &js);
            } else {
                html.push_str(&js);
            }
        }
    }

    // 加载项：注入 __AGENT_ADDON__ 标记 + addon.js（右下角「手机安装引导」入口 + 配对确认条）。
    if config::is_addon() {
        let js = format!(
            "<script>window.__AGENT_ADDON__=true;window.__AGENT_UI_LANG__={};</script><script src=\"/addon.js\"></script>",
            crate::json::escape(crate::addon_look::active().ui_lang()));
        if let Some(pos) = html.rfind("</body>") {
            html.insert_str(pos, &js);
        } else {
            html.push_str(&js);
        }
    }

    Response::bytes(200, "text/html; charset=utf-8", html.into_bytes())
}

/// 加载项引导页：读 dashboard/onboarding.html，注入当前 look.json 样式变量与版本号；
/// 仅本机回环请求注入 token（和 serve_index 同口径），页面按钮才能调 /api/addon/*。
fn serve_onboarding(req: &Request) -> Response {
    let raw = match fs::read(config::dashboard_dir().join("onboarding.html")) {
        Ok(b) => b,
        Err(e) => return Response::text(500, &format!("onboarding.html read failed: {}", e)),
    };
    let mut html = String::from_utf8_lossy(&raw).to_string();
    let look = crate::addon_look::active();
    html = html.replace("__AGENT_LOOK_CSS__", &look.css());
    html = html.replace("__AGENT_VERSION__", &crate::json::escape(&config::version()));
    html = html.replace("__AGENT_UI_LANG__", &crate::json::escape(look.ui_lang()));
    let tok = if is_local(&req.peer) && host_is_loopback(req) { config::token() } else { String::new() };
    let tok_js = if tok.is_empty() { "\"\"".to_string() } else { crate::json::escape(&tok) };
    html = html.replace("__AGENT_TOKEN__", &tok_js);
    html = html.replace("__OFFICIAL_PAGE__", &crate::json::escape(crate::addon::OFFICIAL_PAGE_URL));
    html = html.replace("__OFFICIAL_APK__", &crate::json::escape(crate::addon::OFFICIAL_APK_URL));    Response::bytes(200, "text/html; charset=utf-8", html.into_bytes())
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
    // r0.03：health.cam / health.mic 接入桥状态；
    // r0.17：补齐 GPU / 磁盘 / 网卡吞吐 / 手机电量 / 内存 TOP / 应用启动器 / hw 硬件详情，
    // 与 Python loop_collect + hwdata 对齐（读不到的字段如实给 null / 空数组）。
    let (cpu_pct, cores) = crate::sysinfo::cpu_snapshot();
    let (mem_used, mem_total, mem_pct) = crate::sysinfo::memory();
    let snap = crate::hardware::snapshot_procs();
    let sysinfo = crate::hardware::sysinfo_json();
    let proc_top5 = crate::hardware::proc_top5_json(&snap, 5);
    let top = crate::hardware::top_json(&snap, 5);
    let procs = crate::hardware::procs_json(&snap);
    let apps = crate::hardware::apps_json(&snap);
    let disk = crate::hardware::disks_json();
    let gpu = crate::metrics::gpu_json();
    let net_flows = crate::metrics::net_json();
    let phone = crate::metrics::phone_json();
    let uptime = crate::metrics::uptime_string();
    let hw = crate::hwdata::collect_json();
    let license = crate::license::public_status_json();
    let net = crate::netinfo::info();
    let audio = crate::media::collect();
    let (_cpu_freq_max, cpu_freq_cur) = crate::hardware::cpu_freq_mhz();
    // r0.17：health.mic 直接用完整状态（含 link），修复 3 秒 tick 覆盖 railMic 后
    // 丢失 link 导致链路图标在 USB / WiFi 之间跳动的问题。
    let cam_health = crate::bridge_service::cam_status_json();
    let mic_health = crate::bridge_service::mic_status_json();

    let cores_json: Vec<String> = cores.iter().map(|c| c.to_string()).collect();
    let pct_r1 = round1(cpu_pct);
    let body = format!(
        concat!(
            "{{\"apps\":{},\"audio\":{},",
            "\"cpu\":{{\"pct\":{},\"pct_raw\":{},\"cores\":[{}],\"freq\":{},\"src\":\"rust\"}},",
            "\"disk\":{},\"gpu\":{},",
            "\"health\":{{\"cam\":{},\"mic\":{},\"net\":{{\"usb\":{},\"wifi\":{}}}}},",
            "\"hw\":{},\"license\":{},",
            "\"mem\":{{\"used\":{},\"total\":{},\"pct\":{}}},\"net\":{},\"phone\":{},",
            "\"proc_top5\":{},\"procs\":{},\"sys\":{},",
            "\"top\":{},\"ts\":{},\"uptime\":{},\"engine\":\"rust\"}}"
        ),
        apps,
        audio.json(),
        pct_r1, pct_r1, cores_json.join(","), cpu_freq_cur,
        disk, gpu,
        cam_health, mic_health,
        crate::json::escape(&net.usb), crate::json::escape(&net.wifi),
        hw, license,
        mem_used, mem_total, round1(mem_pct),
        net_flows, phone,
        proc_top5, procs, sysinfo,
        top,
        now_secs(), crate::json::escape(&uptime)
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
