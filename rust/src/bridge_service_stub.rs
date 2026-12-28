//! addon/rustyfiles 免费核心包桥桩：编译进 addon 二进制的是本文件，而不是 bridge_service.rs。
//!
//! 因此加载项包二进制内不含摄像头收帧循环、麦克风 PCM 收流循环、AGENTAUTH 桥握手或声卡渲染代码；
//! 原有路由调用方通过同名的少量只读接口拿到「免费核心不含 Pro 桥」的明确状态。
use std::sync::{Arc, OnceLock};

pub struct CamStub;
pub struct MicStub;

static CAM: OnceLock<Arc<CamStub>> = OnceLock::new();
static MIC: OnceLock<Arc<MicStub>> = OnceLock::new();

pub fn cam_state() -> Arc<CamStub> {
    CAM.get_or_init(|| Arc::new(CamStub)).clone()
}
pub fn mic_state() -> Arc<MicStub> {
    MIC.get_or_init(|| Arc::new(MicStub)).clone()
}

impl CamStub {
    pub fn latest(&self) -> Option<Vec<u8>> { None }
    pub fn latest_with_seq(&self) -> (u64, Option<Vec<u8>>) { (0, None) }
}

impl MicStub {
    pub fn recent_pcm(&self) -> (Vec<u8>, u32, u16, u16) { (Vec::new(), 48000, 1, 16) }
    pub fn client_ip(&self) -> String { String::new() }
}

pub fn maybe_start() {
    // 免费核心包永不启动摄像头/麦克风 TCP 桥。
}

pub fn cam_status_json() -> String {
    "{\"on\":false,\"client\":\"\",\"frames\":0,\"pro_feature\":false,\"error\":\"camera_not_included_in_store_addon\"}".into()
}

pub fn mic_status_json() -> String {
    "{\"on\":false,\"client\":\"\",\"frames\":0,\"pro_feature\":false,\"error\":\"microphone_not_included_in_store_addon\"}".into()
}
