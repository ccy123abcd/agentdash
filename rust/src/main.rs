//! AgentDash 电脑端 Rust 验证版（r0.xx 独立版本线）
//!
//! 一期：HTTP 看板骨架 + 静态前端 + UDP 发现 + 只读 API + token 鉴权。
//! 和 Python 版并行跑在不同端口，互不干扰。详见 SPEC.md。

mod api;
mod audio_sink;
#[allow(dead_code)]
mod bridge;
mod bridge_service;
mod config;
mod config_store;
mod discovery;
mod events;
mod hardware;
mod http;
mod json;
mod pair_auth;
mod sysinfo;

fn main() {
    let port = config::port();
    println!("=== AgentDash Rust 验证版 {} ===", config::VERSION);
    println!("前端: {}", config::dashboard_dir().display());

    // 音视频桥（默认关闭；显式 AGENTDASH_RUST_BRIDGE=1 才起，绝不碰 Python 8868/8869）
    bridge_service::maybe_start();

    // UDP 发现线程
    let udp = std::thread::Builder::new()
        .name("discovery".into())
        .spawn(|| {
            if let Err(e) = discovery::serve() {
                eprintln!("[rust] UDP 发现启动失败（可能 8866 被占用）: {}", e);
            }
        });
    if let Err(e) = udp {
        eprintln!("[rust] 无法启动发现线程: {}", e);
    }

    // HTTP 服务（主线程）
    if let Err(e) = http::serve(port) {
        eprintln!("[rust] HTTP 服务失败: {}", e);
        std::process::exit(1);
    }
}
