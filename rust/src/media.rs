//! r0.13：系统音量读写 + 静音切换 + 媒体键（对齐 Python dashboard/server.py::do_media）。
//!
//! 事故来源：r0.12 真机自测发现多媒体页「上一首/播放/下一首」只改前端本地态，
//! 音量条和静音按钮无反应；根因是 Rust /api/media 仍是 not_implemented，
//! /api/stats.audio 写死 ok:false/vol:0/mute:true。Python 版有真实实现
//! （keybd_event 发媒体键 + WASAPI IAudioEndpointVolume 读写默认播放设备音量）。
//!
//! 本模块用 windows-sys 原始绑定手写 COM vtable，零新增依赖：
//!   · CoCreateInstance(MMDeviceEnumerator) → GetDefaultAudioEndpoint(eRender, eConsole)
//!     → Activate(IID_IAudioEndpointVolume) → Get/SetMasterVolumeLevelScalar、Get/SetMute。
//!   · 和 Python 一样「每次现取端点接口」——COM 接口线程绑定，不能跨线程缓存。
//!   · COM 初始化每个线程各做一次（CoInitialize/CoUninitialize 配对）。
//!   · 音量写串行化用进程级 Mutex，避免多 HTTP 线程抢写导致音量跳回旧值。
//!
//! 边界：只动系统音量/静音状态与媒体键，不碰录音(VB-CABLE sink)、推流、APK、Python。
use std::ffi::c_void;
use std::sync::Mutex;

use windows_sys::core::{GUID, HRESULT};
use windows_sys::Win32::Foundation::BOOL;
use windows_sys::Win32::Media::Audio::{eConsole, eRender, MMDeviceEnumerator};
use windows_sys::Win32::System::Com::{CoCreateInstance, CoInitialize, CoUninitialize, CLSCTX_ALL};
use windows_sys::Win32::UI::Input::KeyboardAndMouse::keybd_event;

// IID_IMMDeviceEnumerator {A95664D2-9614-4F35-A746-DE8DB63617E6}
const IID_IMMDEVICEENUMERATOR: GUID =
    GUID::from_u128(0xa95664d2_9614_4f35_a746_de8db63617e6);
// IID_IMMDevice {D666063F-1587-4E43-81F1-B948E807363F}
// Activate() 传的是「要激活的接口 IID」（IAudioEndpointVolume），本常量仅用于布局测试锁定。
#[allow(dead_code)]
const IID_IMMDEVICE: GUID = GUID::from_u128(0xd666063f_1587_4e43_81f1_b948e807363f);
// IID_IAudioEndpointVolume {5CDF2C82-841E-4546-9722-0CF74078229A}
const IID_IAUDIOENDPOINTVOLUME: GUID =
    GUID::from_u128(0x5cdf2c82_841e_4546_9722_0cf74078229a);

const S_OK: HRESULT = 0;
const KEYEVENTF_KEYUP: u32 = 0x0002;
// VK_MEDIA_PLAY_PAUSE / NEXT_TRACK / PREV_TRACK —— 与 Python VK_MEDIA 一致。
const VK_MEDIA_NEXT: u8 = 0xB0;
const VK_MEDIA_PREV: u8 = 0xB1;
const VK_MEDIA_PLAY: u8 = 0xB3;

/// 串行化音量/静音写入（对齐 Python AUDIO_LOCK）。
static AUDIO_LOCK: Mutex<()> = Mutex::new(());

// ---- COM vtable 最小布局：只列到我们要调用的方法为止 ----
// IUnknown 的前三个槽位固定：QueryInterface / AddRef / Release。
// 用 fn 指针占位只是为了布局对齐，永不调用占位项。

#[repr(C)]
struct ImmDeviceEnumeratorVtbl {
    _qi: usize,
    _addref: usize,
    _release: usize,
    _enum_audio_endpoints: usize,
    // HRESULT GetDefaultAudioEndpoint(EDataFlow dataFlow, ERole role, IMMDevice **ppDevice)
    get_default: unsafe extern "system" fn(
        *mut c_void, i32, i32, *mut *mut c_void,
    ) -> HRESULT,
}

#[repr(C)]
struct ImmDeviceVtbl {
    _qi: usize,
    _addref: usize,
    _release: usize,
    // HRESULT Activate(REFIID iid, DWORD clsCtx, PROPVARIANT *pParams, void **ppv)
    activate: unsafe extern "system" fn(
        *mut c_void, *const GUID, u32, *mut c_void, *mut *mut c_void,
    ) -> HRESULT,
}

#[repr(C)]
struct AudioEndpointVolumeVtbl {
    _qi: usize,
    _addref: usize,
    _release: usize,
    _register_notify: usize,
    _unregister_notify: usize,
    _get_channel_count: usize,
    _set_master_volume_level: usize,
    // HRESULT SetMasterVolumeLevelScalar(float fLevel, LPCGUID pguidEventContext)
    set_scalar: unsafe extern "system" fn(*mut c_void, f32, *const GUID) -> HRESULT,
    _get_master_volume_level: usize,
    // HRESULT GetMasterVolumeLevelScalar(float *pfLevel)
    get_scalar: unsafe extern "system" fn(*mut c_void, *mut f32) -> HRESULT,
    _set_channel_volume_level: usize,
    _set_channel_volume_level_scalar: usize,
    _get_channel_volume_level: usize,
    _get_channel_volume_level_scalar: usize,
    // HRESULT SetMute(BOOL bMute, LPCGUID pguidEventContext)
    set_mute: unsafe extern "system" fn(*mut c_void, BOOL, *const GUID) -> HRESULT,
    // HRESULT GetMute(BOOL *pbMute)
    get_mute: unsafe extern "system" fn(*mut c_void, *mut BOOL) -> HRESULT,
}

/// 每次现取默认播放设备的 IAudioEndpointVolume；调用方负责 Release。
/// COM 接口线程绑定——绝不能缓存到全局或跨 HTTP 线程复用。
unsafe fn open_endpoint() -> Option<*mut c_void> {
    let mut enumerator: *mut c_void = std::ptr::null_mut();
    let hr = CoCreateInstance(
        &MMDeviceEnumerator,
        std::ptr::null_mut(),
        CLSCTX_ALL,
        &IID_IMMDEVICEENUMERATOR,
        &mut enumerator as *mut *mut c_void,
    );
    if hr != S_OK || enumerator.is_null() {
        return None;
    }

    let mut device: *mut c_void = std::ptr::null_mut();
    {
        let vtbl = &**(enumerator as *const *const ImmDeviceEnumeratorVtbl);
        let hr = (vtbl.get_default)(enumerator, eRender, eConsole, &mut device as *mut *mut c_void);
        if hr != S_OK || device.is_null() {
            release(enumerator);
            return None;
        }
    }
    release(enumerator);

    let mut volume: *mut c_void = std::ptr::null_mut();
    {
        let vtbl = &**(device as *const *const ImmDeviceVtbl);
        let hr = (vtbl.activate)(
            device,
            &IID_IAUDIOENDPOINTVOLUME,
            CLSCTX_ALL,
            std::ptr::null_mut(),
            &mut volume as *mut *mut c_void,
        );
        if hr != S_OK || volume.is_null() {
            release(device);
            return None;
        }
    }
    release(device);
    Some(volume)
}

/// IUnknown::Release（前三个槽位固定，所有 COM 接口通用）。
unsafe fn release(com: *mut c_void) {
    if com.is_null() {
        return;
    }
    let vtbl = *(com as *const *const usize);
    let release_fn: unsafe extern "system" fn(*mut c_void) -> u32 = std::mem::transmute(*vtbl.add(2));
    release_fn(com);
}

/// 音量状态读取结果：ok / vol(0..100) / mute。与 Python collect_audio() 同结构。
#[derive(Clone, Copy)]
pub struct AudioState {
    pub ok: bool,
    pub vol: i32,
    pub mute: bool,
}

impl AudioState {
    pub fn unavailable() -> Self {
        AudioState { ok: false, vol: 0, mute: false }
    }
    pub fn json(self) -> String {
        format!(
            "{{\"ok\":{},\"vol\":{},\"mute\":{}}}",
            self.ok, self.vol, self.mute
        )
    }
}

/// 现取默认播放设备音量/静音。每次调用都做 COM init + 现取接口 + 释放。
pub fn collect() -> AudioState {
    unsafe {
        // CoInitialize 返回 S_OK(0) 表示本次初始化成功；S_FALSE(1) 表示本线程已初始化过。
        // 只有 S_OK 才需要本函数配对 CoUninitialize，避免把别人的 COM 引用计数减掉。
        let hr = CoInitialize(std::ptr::null());
        let owned = hr == S_OK;
        if hr != S_OK && hr != 1 {
            return AudioState::unavailable();
        }
        let result = match open_endpoint() {
            Some(ep) => {
                let vtbl = &**(ep as *const *const AudioEndpointVolumeVtbl);
                let mut scalar: f32 = 0.0;
                let mut mute: BOOL = 0;
                let ok = (vtbl.get_scalar)(ep, &mut scalar) == S_OK
                    && (vtbl.get_mute)(ep, &mut mute) == S_OK;
                release(ep);
                if ok {
                    AudioState {
                        ok: true,
                        vol: ((scalar * 100.0).round() as i32).clamp(0, 100),
                        mute: mute != 0,
                    }
                } else {
                    AudioState::unavailable()
                }
            }
            None => AudioState::unavailable(),
        };
        if owned {
            CoUninitialize();
        }
        result
    }
}

fn media_key(vk: u8) {
    unsafe {
        keybd_event(vk, 0, 0, 0);
        keybd_event(vk, 0, KEYEVENTF_KEYUP, 0);
    }
}

/// 执行一个媒体动作。返回 (ok, msg)，msg 语义对齐 Python do_media()。
/// action: play / next / prev / mute / vol；value 仅 vol 用（0..100）。
pub fn do_action(action: &str, value: i32) -> (bool, String) {
    match action {
        "play" => { media_key(VK_MEDIA_PLAY); (true, "ok".to_string()) }
        "next" => { media_key(VK_MEDIA_NEXT); (true, "ok".to_string()) }
        "prev" => { media_key(VK_MEDIA_PREV); (true, "ok".to_string()) }
        "mute" | "vol" => {
            let _guard = AUDIO_LOCK.lock();
            unsafe {
                let hr = CoInitialize(std::ptr::null());
                let owned = hr == S_OK;
                if hr != S_OK && hr != 1 {
                    return (false, "音频设备不可用".to_string());
                }
                let result = match open_endpoint() {
                    Some(ep) => {
                        let vtbl = &**(ep as *const *const AudioEndpointVolumeVtbl);
                        let done = if action == "mute" {
                            let mut cur: BOOL = 0;
                            if (vtbl.get_mute)(ep, &mut cur) != S_OK {
                                false
                            } else {
                                (vtbl.set_mute)(ep, if cur == 0 { 1 } else { 0 }, std::ptr::null())
                                    == S_OK
                            }
                        } else {
                            let v = value.clamp(0, 100) as f32 / 100.0;
                            (vtbl.set_scalar)(ep, v, std::ptr::null()) == S_OK
                        };
                        release(ep);
                        if done {
                            (true, "ok".to_string())
                        } else {
                            (false, "音频设备不可用".to_string())
                        }
                    }
                    None => (false, "音频设备不可用".to_string()),
                };
                if owned {
                    CoUninitialize();
                }
                result
            }
        }
        _ => (false, "unknown action".to_string()),
    }
}

/// POST /api/media 的完整响应体（对齐 Python：ok / msg / audio）。
pub fn media_json(action: &str, value: i32) -> String {
    let (ok, msg) = do_action(action, value);
    let audio = collect();
    format!(
        "{{\"ok\":{},\"msg\":{},\"audio\":{}}}",
        ok,
        crate::json::escape(&msg),
        audio.json()
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn audio_state_json_shape() {
        let s = AudioState { ok: true, vol: 42, mute: true }.json();
        assert_eq!(s, "{\"ok\":true,\"vol\":42,\"mute\":true}");
        let u = AudioState::unavailable().json();
        assert_eq!(u, "{\"ok\":false,\"vol\":0,\"mute\":false}");
    }

    #[test]
    fn unknown_action_is_rejected() {
        let (ok, msg) = do_action("bogus", 0);
        assert!(!ok);
        assert_eq!(msg, "unknown action");
    }

    #[test]
    fn guid_layout_matches_windows() {
        // from_u128 的数值就是 GUID 的字节布局，锁住避免改动时写错 IID。
        assert_eq!(IID_IMMDEVICEENUMERATOR.data1, 0xa95664d2);
        assert_eq!(IID_IMMDEVICE.data1, 0xd666063f);
        assert_eq!(IID_IAUDIOENDPOINTVOLUME.data1, 0x5cdf2c82);
    }
}
