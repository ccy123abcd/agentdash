//! AgentDash 电脑端 Rust 正式版（r0.xx 独立版本线）
//!
//! 一期：HTTP 看板骨架 + 静态前端 + UDP 发现 + 只读 API + token 鉴权。
//! 和 Python 版并行跑在不同端口，互不干扰。详见 SPEC.md。

mod addon;
mod addon_look;
mod api;
mod approval;
mod apk;
mod audio_guard;
#[cfg(not(feature = "addon"))]
mod audio_sink;
#[cfg(not(feature = "addon"))]
#[allow(dead_code)]
mod bridge;
#[cfg(not(feature = "addon"))]
mod bridge_service;
#[cfg(feature = "addon")]
#[path = "bridge_service_stub.rs"]
mod bridge_service;
mod claude_l0;
mod codex_hook;
mod config;
mod config_store;
mod conn_ops;
mod desktop;
mod diagnostics;
mod discovery;
mod dock;
mod events;
mod hardware;
mod hermes_hook;
mod hermes_l0;
mod http;
mod http_client;
mod hwdata;
mod icon;
mod json;
mod launcher;
mod license;
mod media;
mod memory;
mod metrics;
mod mic_sample;
mod netinfo;
mod pair_auth;
mod pages;
mod quota;
mod switch;
mod sysinfo;
mod tether;
mod tray;
mod updater;
mod voucher;
mod wake;
mod watchdog;
mod window_keeper;
mod winutil;
mod workbuddy_hook;
#[cfg(not(feature = "addon"))]
mod zoomcam;

#[allow(unreachable_code)]
fn main() {
    let args: Vec<String> = std::env::args().collect();
    // addon/rustyfiles 分支：加载项模式（独立版本线 0.1.0，只含免费核心）。
    // RustyFiles 商店安装后以 `--theme ... --lang ...` 直接拉起窗口；`--uninstall` 一键自清理。
    #[cfg(feature = "addon")]
    {
        if args.iter().any(|a| a == "--uninstall") {
            std::process::exit(addon::run_uninstall());
        }
        addon::run_addon_mode(&args);
    }
    // r0.14：WorkBuddy 语音钩子子命令。由 WorkBuddy 以子进程调用，必须最先处理、
    // 不启动任何服务/线程，失败也 exit 0（绝不能拖累 WorkBuddy 本体）。
    if args.iter().any(|a| a == "--hook-notify") {
        std::process::exit(workbuddy_hook::run_notify(&args));
    }
    // r0.15：HERMES 通知钩子子命令（由 HERMES 以子进程调用，同样最先处理、失败 exit 0）。
    if args.iter().any(|a| a == "--hermes-notify") {
        std::process::exit(hermes_hook::run_notify(&args));
    }
    // r0.56：Codex hooks 子命令（由 Codex 以子进程调用，stdin 读事件 JSON，失败 exit 0）。
    if args.iter().any(|a| a == "--codex-hook") {
        std::process::exit(codex_hook::run_hook(&args));
    }
    if let Some(code) = codex_hook::run_cli(&args) {
        std::process::exit(code);
    }
    if let Some(code) = workbuddy_hook::run_cli(&args) {
        std::process::exit(code);
    }
    // r0.50：桌面 APP 窗口子进程（托盘左键双击 / 「电脑端主界面」拉起）。
    // 只开窗口，不起 HTTP/托盘/看门狗；关闭窗口即退出本进程，主进程服务不受影响。
    if args.iter().any(|a| a == "--desktop-app") {
        std::process::exit(desktop::run());
    }
    // r0.16：USB 共享自动开启单次巡检（闸门/排查用），不启动任何服务/线程。
    if args.iter().any(|a| a == "--tether-once") {
        let force = args.iter().any(|a| a == "--force");
        let _ = tether::cli_once(force);
        std::process::exit(0);
    }
    // r0.43：深度内存释放的一次性提权子进程入口；不启动任何服务/线程，绝不常驻管理员。
    if let Some(code) = memory::cli_deep_free(&args) {
        std::process::exit(code);
    }
    if args.iter().any(|a| a == "--watchdog-loop") {
        watchdog::loop_forever();
        return;
    }
    if args.iter().any(|a| a == "--watchdog-check") {
        let ok = watchdog::check_once();
        std::process::exit(if ok { 0 } else { 1 });
    }
    // r0.30：默认播放设备守护单次检查（闸门 / 排查用），不启动任何服务。
    if args.iter().any(|a| a == "--render-guard-once") {
        let r = audio_guard::guard_once();
        println!("{}", audio_guard::outcome_json(&r));
        std::process::exit(if r.ok { 0 } else { 1 });
    }
    // r0.30：退出时恢复原默认播放设备（启动器 bat 在 exe 退出后调用）。
    if args.iter().any(|a| a == "--restore-audio") {
        let r = audio_guard::restore_original();
        println!("{}", audio_guard::outcome_json(&r));
        std::process::exit(if r.ok { 0 } else { 1 });
    }
    // r0.08：只由用户手动执行，工具/闸门绝不调用。
    if args.iter().any(|a| a == "--switch-rust") {
        switch::switch_to_rust();
        return;
    }
    if args.iter().any(|a| a == "--switch-python") {
        switch::switch_to_python();
        return;
    }

    // 默认（双击）：起服务 + 顺手拉独立 watchdog；--server 只起服务（watchdog 拉起时用）。
    let spawn_watchdog = !args.iter().any(|a| a == "--server");
    let port = config::port();
    println!("=== AgentDash Rust {} ===", config::version());
    println!("前端: {}", config::dashboard_dir().display());
    // r0.08 独立包首启生成 token；并行验证时读现有 token，不覆盖 Python 生产配置。
    let _ = config::ensure_token();

    // 音视频桥（默认关闭；显式 AGENTDASH_RUST_BRIDGE=1 才起，绝不碰 Python 8868/8869）
    bridge_service::maybe_start();

    // r0.17：/api/stats、/api/usage、/api/quota 的后台采集（对齐 Python 的
    // hwdata / phone_loop / hermes_l0 / quota_core watcher）。
    // 闸门隔离：AGENTDASH_RUST_NO_WATCHDOG=1 时不起（避免老闸门写生产 logs/usage.*）。
    let no_watchdog = std::env::var("AGENTDASH_RUST_NO_WATCHDOG").map(|v| v == "1").unwrap_or(false);
    if !no_watchdog {
        hwdata::start_watcher();
        metrics::start_watchers();
        hermes_l0::start();
        claude_l0::start();
        quota::start_watcher();
        diagnostics::start_watcher();
        voucher::start_watcher();
        // r0.22：对齐 Python wake.py——每 5s 记录真实推流意图，开机按意图 adb 唤醒
        // 待机中的手机麦克风/摄像头（隐私：摄像头只在意图=true时唤，麦克风还要 mic_auto）。
        wake::start();
        // r0.20：拉起 Python zoomcam.py（虚拟摄像头喂帧），仅本机设置了
        // AGENTDASH_PYTHON + AGENTDASH_ZOOMCAM 才生效；闸门隔离时内部跳过。
        #[cfg(not(feature = "addon"))]
        zoomcam::ensure_zoomcam();
        // r0.30：VB-CABLE 只给录音用；默认播放被虚拟线抢走时抢回真实扬声器。
        audio_guard::start();
        // r0.35：记忆窗口位置小工具（并入独立版，单实例不双跑；AGENTDASH_RUST_WK=off 可关）。
        window_keeper::start();
        // r0.41：对齐 Python v1.04 自动更新循环（auto_update 开时每小时检查 + 有新版自动下载，
        // 安装仍需用户确认；默认关）。
        // r0.43：内存自动清理（默认关；每 5 分钟检查，阈值/空闲条件由用户设置）。
        memory::start();
    }

    // r0.49：自动更新线程与看门狗无关，放在 no_watchdog 判断之外（闸门隔离实例也能验证三档模式）。
    // 默认 manual 不后台联网；download/full 才按设置自动检查下载。
    updater::start_auto_update();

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

    // r0.07：托盘消息线程（闸门可用 AGENTDASH_RUST_TRAY=off 关掉）
    tray::start();
    // r0.57：托盘启动后延迟预热桌面窗口（--desktop-app --hidden），首次双击也秒开。
    tray::prewarm_desktop();
    // r0.57：原生 Rust Dock 栏线程（配置 dock_enabled 控制显隐；AGENTDASH_RUST_DOCK=off 关闭）。
    dock::start();
    if spawn_watchdog {
        watchdog::ensure_watchdog();
    }

    // HTTP 服务（主线程）
    if let Err(e) = http::serve(port) {
        eprintln!("[rust] HTTP 服务失败: {}", e);
        std::process::exit(1);
    }
}
