//! r0.30：默认播放设备守护——VB-CABLE 只给录音用，不许占用系统默认播放设备。
//! r0.31：修正 IMMDevice.GetId 的 vtable 槽位（索引 5），恢复默认播放设备识别。
//!
//! 背景（用户反馈）：虚拟声卡主要是拿来录音的（手机麦克风 → CABLE Input → 转录软件选
//! CABLE Output），但 VB-CABLE 安装/驱动刷新后 Windows 会把 "CABLE Input"（VB-Audio
//! Virtual Cable 的播放端点）设成默认播放设备，用户音箱/微信/音乐全没声。
//! Python 版 mic_bridge 有 `_guard_render_default()` 每分钟检查并抢回真实扬声器；
//! Rust 版此前没有这道守护。
//!
//! 口径与 Python 一致：
//!   · 只有默认播放端点（eConsole）确实是 VB-CABLE 时才动手；用户自己选的播放设备一律不动。
//!   · 恢复目标：优先名字含 SONY / 扬声器 / Speakers / Headphones / 耳机 / Realtek 的
//!     非虚拟线活动端点；没有匹配的退回第一个非虚拟线活动端点；全是虚拟线则不动。
//!   · 三个角色（eConsole / eMultimedia / eCommunications）一起恢复。
//!
//! COM 部分用 windows-sys 手写 vtable（同 media.rs），零新增依赖。

use std::ffi::c_void;
use std::time::Duration;

use windows_sys::core::{GUID, HRESULT};
use windows_sys::Win32::Media::Audio::MMDeviceEnumerator;
use windows_sys::Win32::System::Com::{
    CoCreateInstance, CoInitialize, CoTaskMemFree, CoUninitialize, CLSCTX_ALL,
};
use windows_sys::Win32::System::Registry::{
    RegCloseKey, RegOpenKeyExW, RegQueryValueExW, HKEY, HKEY_LOCAL_MACHINE, KEY_READ,
};

use crate::json::JVal;

const S_OK: HRESULT = 0;

// IID_IMMDeviceEnumerator {A95664D2-9614-4F35-A746-DE8DB63617E6}
const IID_IMMDEVICEENUMERATOR: GUID =
    GUID::from_u128(0xa95664d2_9614_4f35_a746_de8db63617e6);
// CLSID_PolicyConfigClient {870af99c-171d-4f9e-af0d-e63df40c2bc9}
const CLSID_POLICYCONFIGCLIENT: GUID =
    GUID::from_u128(0x870af99c_171d_4f9e_af0d_e63df40c2bc9);
// IID_IPolicyConfig {f8679f50-850a-41cf-9c72-430f290290c8}
const IID_IPOLICYCONFIG: GUID =
    GUID::from_u128(0xf8679f50_850a_41cf_9c72_430f290290c8);
// IID_IPolicyConfig_Win10 {568b9108-44bf-40b4-9006-86afe5b5a620}
const IID_IPOLICYCONFIG_WIN10: GUID =
    GUID::from_u128(0x568b9108_44bf_40b4_9006_86afe5b5a620);

// ---- COM vtable 最小布局：只列到要调用的方法 ----

#[repr(C)]
struct EnumVtbl {
    _qi: usize,
    _addref: usize,
    _release: usize,
    // HRESULT EnumAudioEndpoints(EDataFlow dataFlow, DWORD stateMask, IMMDeviceCollection **ppDevices)
    enum_audio_endpoints:
        unsafe extern "system" fn(*mut c_void, i32, u32, *mut *mut c_void) -> HRESULT,
    // HRESULT GetDefaultAudioEndpoint(EDataFlow dataFlow, ERole role, IMMDevice **ppDevice)
    get_default: unsafe extern "system" fn(*mut c_void, i32, i32, *mut *mut c_void) -> HRESULT,
}

#[repr(C)]
struct CollectionVtbl {
    _qi: usize,
    _addref: usize,
    _release: usize,
    // HRESULT GetCount(UINT *pcDevices)
    get_count: unsafe extern "system" fn(*mut c_void, *mut u32) -> HRESULT,
    // HRESULT Item(UINT nDevice, IMMDevice **ppDevice)
    item: unsafe extern "system" fn(*mut c_void, u32, *mut *mut c_void) -> HRESULT,
}

#[repr(C)]
struct DeviceVtbl {
    _qi: usize,
    _addref: usize,
    _release: usize,
    _activate: usize,
    // IMMDevice 的 GetId 在 vtable 索引 5：IUnknown 3 个 + Activate + 一个填充槽。
    // r0.31 之前少了这个填充槽，误把索引 4 当 GetId，导致端点 ID 全为空。
    _pad: usize,
    // HRESULT GetId(LPWSTR *ppstrId)
    get_id: unsafe extern "system" fn(*mut c_void, *mut *mut u16) -> HRESULT,
    _get_state: usize,
}

#[repr(C)]
struct PolicyConfigVtbl {
    // IUnknown 3 个 + GetMixFormat/GetDeviceFormat/ResetDeviceFormat/SetDeviceFormat/
    // GetProcessingPeriod/SetProcessingPeriod/GetShareMode/SetShareMode/
    // GetPropertyValue/SetPropertyValue 共 10 个 = 13 个槽位，SetDefaultEndpoint 在索引 13。
    _pad: [usize; 13],
    // HRESULT SetDefaultEndpoint(PCWSTR wszDeviceId, ERole eRole)
    set_default_endpoint: unsafe extern "system" fn(*mut c_void, *const u16, i32) -> HRESULT,
}

unsafe fn release(com: *mut c_void) {
    if com.is_null() {
        return;
    }
    let vtbl = *(com as *const *const usize);
    let f: unsafe extern "system" fn(*mut c_void) -> u32 = std::mem::transmute(*vtbl.add(2));
    f(com);
}

/// 名字是否是 VB-CABLE 虚拟线的播放端点（对齐 audio_sink::is_cable / Python 口径）。
pub fn is_cable_name(name: &str) -> bool {
    let low = name.to_ascii_lowercase();
    ["virtual cable", "vb-audio", "cable input", "cable in"]
        .iter()
        .any(|h| low.contains(h))
}

/// 从活动播放端点里挑恢复目标：跳过虚拟线，优先常见真实扬声器/耳机，否则第一个非虚拟线。
pub fn pick_restore_target(items: &[(String, String)]) -> Option<String> {
    let non_cable: Vec<&(String, String)> = items
        .iter()
        .filter(|(_, n)| !n.trim().is_empty() && !is_cable_name(n))
        .collect();
    if non_cable.is_empty() {
        return None;
    }
    let prefs = [
        "sony", "扬声器", "speakers", "headphone", "headset", "耳机", "realtek",
    ];
    for (id, name) in &non_cable {
        let low = name.to_lowercase();
        if prefs.iter().any(|p| low.contains(p)) {
            return Some(id.clone());
        }
    }
    Some(non_cable[0].0.clone())
}

fn reg_sz(path: &str, name: &str) -> String {
    let wp: Vec<u16> = path.encode_utf16().chain(std::iter::once(0)).collect();
    let wn: Vec<u16> = name.encode_utf16().chain(std::iter::once(0)).collect();
    let mut key: HKEY = 0;
    let rc = unsafe { RegOpenKeyExW(HKEY_LOCAL_MACHINE, wp.as_ptr(), 0, KEY_READ, &mut key) };
    if rc != 0 {
        return String::new();
    }
    let mut kind: u32 = 0;
    let mut buf = vec![0u8; 1024];
    let mut len = buf.len() as u32;
    let rc = unsafe {
        RegQueryValueExW(
            key,
            wn.as_ptr(),
            std::ptr::null(),
            &mut kind,
            buf.as_mut_ptr(),
            &mut len,
        )
    };
    unsafe { RegCloseKey(key) };
    if rc != 0 || (kind != 1 && kind != 2) {
        return String::new();
    }
    let units = (len as usize / 2).min(512);
    let words: Vec<u16> = buf[..units * 2]
        .chunks_exact(2)
        .map(|c| u16::from_le_bytes([c[0], c[1]]))
        .collect();
    String::from_utf16_lossy(&words)
        .trim_end_matches('\0')
        .trim()
        .to_string()
}

/// 端点 ID 形如 `{0.0.0.00000000}.{guid}`，后半段就是 MMDevices 注册表里的设备键名。
/// 和 Python audio_route._friendly 一样直接读注册表拿友好名，省掉 PROPVARIANT 处理。
fn friendly_name(endpoint_id: &str) -> String {
    let guid = endpoint_id.rsplit("}.").next().unwrap_or("");
    if guid.len() < 10 {
        return String::new();
    }
    let path = format!(
        "SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\MMDevices\\Audio\\Render\\{}\\Properties",
        guid
    );
    reg_sz(&path, "{a45c254e-df1c-4efd-8020-67d146a850e0},2")
}

unsafe fn device_id(dev: *mut c_void) -> String {
    let vtbl = &**(dev as *const *const DeviceVtbl);
    let mut p: *mut u16 = std::ptr::null_mut();
    if (vtbl.get_id)(dev, &mut p) != S_OK || p.is_null() {
        return String::new();
    }
    let mut len = 0usize;
    while *p.add(len) != 0 {
        len += 1;
    }
    let s = String::from_utf16_lossy(std::slice::from_raw_parts(p, len));
    CoTaskMemFree(p as *const c_void);
    s
}

/// 列出所有活动的播放端点（stateMask=DEVICE_STATE_ACTIVE=1）：[(端点ID, 友好名)]。
/// 当前三个角色的默认播放端点 ID（eConsole/eMultimedia/eCommunications）。
unsafe fn default_render_ids(enumr: *mut c_void) -> Vec<String> {
    let vtbl = &**(enumr as *const *const EnumVtbl);
    let mut out = Vec::new();
    for role in 0..3 {
        let mut dev: *mut c_void = std::ptr::null_mut();
        if (vtbl.get_default)(enumr, 0 /* eRender */, role, &mut dev) != S_OK || dev.is_null() {
            out.push(String::new());
            continue;
        }
        let id = device_id(dev);
        release(dev);
        out.push(id);
    }
    out
}

fn backup_path() -> std::path::PathBuf {
    crate::config::logs_dir().join("audio_default_backup.json")
}

/// 启动时保存"原默认播放设备"（三个角色）；若当前默认已经是虚拟线则不存，
/// 免得把被占用的状态当成用户原设置。端点 ID 不是 token，不含私人路径。
pub fn save_original() -> bool {
    unsafe {
        let hr = CoInitialize(std::ptr::null());
        let owned = hr == S_OK;
        if hr != S_OK && hr != 1 {
            return false;
        }
        let mut enumr: *mut c_void = std::ptr::null_mut();
        let hr = CoCreateInstance(
            &MMDeviceEnumerator,
            std::ptr::null_mut(),
            CLSCTX_ALL,
            &IID_IMMDEVICEENUMERATOR,
            &mut enumr,
        );
        let ok = if hr == S_OK && !enumr.is_null() {
            let ids = default_render_ids(enumr);
            release(enumr);
            if ids.iter().all(|id| id.is_empty() || !is_cable_name(&friendly_name(id))) {
                let p = backup_path();
                if let Some(parent) = p.parent() {
                    let _ = std::fs::create_dir_all(parent);
                }
                std::fs::write(&p, crate::json::JVal::Arr(
                    ids.into_iter().map(JVal::Str).collect()
                ).to_compact().as_bytes()).is_ok()
            } else {
                false
            }
        } else {
            false
        };
        if owned {
            CoUninitialize();
        }
        ok
    }
}

/// 退出时恢复"原默认播放设备"：只有当前默认确实被虚拟线占用才写回。
pub fn restore_original() -> GuardOutcome {
    let raw = std::fs::read_to_string(backup_path()).unwrap_or_default();
    let parsed = crate::json::parse(&raw);
    let saved: Vec<String> = match &parsed {
        Some(JVal::Arr(xs)) => xs
            .iter()
            .filter_map(|x| x.as_str().map(|s| s.to_string()))
            .collect(),
        _ => Vec::new(),
    };
    if saved.is_empty() {
        return GuardOutcome {
            ok: true,
            restored: false,
            default_name: String::new(),
            target: String::new(),
            error: String::new(),
        };
    }
    unsafe {
        let hr = CoInitialize(std::ptr::null());
        let owned = hr == S_OK;
        if hr != S_OK && hr != 1 {
            return GuardOutcome {
                ok: false,
                restored: false,
                default_name: String::new(),
                target: String::new(),
                error: format!("coinit 0x{:08X}", hr as u32),
            };
        }
        let mut enumr: *mut c_void = std::ptr::null_mut();
        let hr = CoCreateInstance(
            &MMDeviceEnumerator,
            std::ptr::null_mut(),
            CLSCTX_ALL,
            &IID_IMMDEVICEENUMERATOR,
            &mut enumr,
        );
        if hr != S_OK || enumr.is_null() {
            if owned { CoUninitialize(); }
            return GuardOutcome {
                ok: false,
                restored: false,
                default_name: String::new(),
                target: String::new(),
                error: format!("enum 0x{:08X}", hr as u32),
            };
        }
        let current = default_render_ids(enumr);
        release(enumr);
        let occupied = current.iter().any(|id| !id.is_empty() && is_cable_name(&friendly_name(id)));
        if !occupied {
            if owned { CoUninitialize(); }
            return GuardOutcome {
                ok: true,
                restored: false,
                default_name: String::new(),
                target: String::new(),
                error: String::new(),
            };
        }
        let mut ok = true;
        let mut target = String::new();
        for (role, id) in saved.iter().enumerate().take(3) {
            if id.is_empty() || is_cable_name(&friendly_name(id)) {
                continue;
            }
            ok = set_default_endpoint_role(id, role as i32) && ok;
            if target.is_empty() {
                target = friendly_name(id);
            }
        }
        if owned { CoUninitialize(); }
        GuardOutcome {
            ok,
            restored: ok,
            default_name: String::new(),
            target,
            error: if ok { String::new() } else { "set_default_failed".into() },
        }
    }
}

unsafe fn set_default_endpoint_role(endpoint_id: &str, role: i32) -> bool {
    let mut pc: *mut c_void = std::ptr::null_mut();
    let mut hr = CoCreateInstance(
        &CLSID_POLICYCONFIGCLIENT,
        std::ptr::null_mut(),
        CLSCTX_ALL,
        &IID_IPOLICYCONFIG,
        &mut pc,
    );
    if hr != S_OK || pc.is_null() {
        pc = std::ptr::null_mut();
        hr = CoCreateInstance(
            &CLSID_POLICYCONFIGCLIENT,
            std::ptr::null_mut(),
            CLSCTX_ALL,
            &IID_IPOLICYCONFIG_WIN10,
            &mut pc,
        );
    }
    if hr != S_OK || pc.is_null() {
        return false;
    }
    let vtbl = &**(pc as *const *const PolicyConfigVtbl);
    let wide: Vec<u16> = endpoint_id.encode_utf16().chain(std::iter::once(0)).collect();
    let done = (vtbl.set_default_endpoint)(pc, wide.as_ptr(), role) == S_OK;
    release(pc);
    done
}

unsafe fn collect_active_render(enumr: *mut c_void) -> Vec<(String, String)> {
    let vtbl = &**(enumr as *const *const EnumVtbl);
    let mut coll: *mut c_void = std::ptr::null_mut();
    if (vtbl.enum_audio_endpoints)(enumr, 0 /* eRender */, 1, &mut coll) != S_OK
        || coll.is_null()
    {
        return Vec::new();
    }
    let cvtbl = &**(coll as *const *const CollectionVtbl);
    let mut n: u32 = 0;
    if (cvtbl.get_count)(coll, &mut n) != S_OK {
        release(coll);
        return Vec::new();
    }
    let mut out = Vec::new();
    for i in 0..n {
        let mut dev: *mut c_void = std::ptr::null_mut();
        if (cvtbl.item)(coll, i, &mut dev) != S_OK || dev.is_null() {
            continue;
        }
        let id = device_id(dev);
        release(dev);
        if id.is_empty() {
            continue;
        }
        let name = friendly_name(&id);
        out.push((id, name));
    }
    release(coll);
    out
}

/// 用未公开的 IPolicyConfig::SetDefaultEndpoint 把端点设为三个角色的默认播放设备。
unsafe fn set_default_endpoint(endpoint_id: &str) -> bool {
    let mut pc: *mut c_void = std::ptr::null_mut();
    let mut hr = CoCreateInstance(
        &CLSID_POLICYCONFIGCLIENT,
        std::ptr::null_mut(),
        CLSCTX_ALL,
        &IID_IPOLICYCONFIG,
        &mut pc,
    );
    if hr != S_OK || pc.is_null() {
        pc = std::ptr::null_mut();
        hr = CoCreateInstance(
            &CLSID_POLICYCONFIGCLIENT,
            std::ptr::null_mut(),
            CLSCTX_ALL,
            &IID_IPOLICYCONFIG_WIN10,
            &mut pc,
        );
    }
    if hr != S_OK || pc.is_null() {
        return false;
    }
    let vtbl = &**(pc as *const *const PolicyConfigVtbl);
    let wide: Vec<u16> = endpoint_id.encode_utf16().chain(std::iter::once(0)).collect();
    let mut ok = true;
    for role in 0..3 {
        if (vtbl.set_default_endpoint)(pc, wide.as_ptr(), role) != S_OK {
            ok = false;
        }
    }
    release(pc);
    ok
}

pub struct GuardOutcome {
    pub ok: bool,
    pub restored: bool,
    pub default_name: String,
    pub target: String,
    pub error: String,
}

pub fn outcome_json(r: &GuardOutcome) -> String {
    format!(
        "{{\"ok\":{},\"restored\":{},\"default\":{},\"target\":{},\"error\":{}}}",
        r.ok,
        r.restored,
        crate::json::escape(&r.default_name),
        crate::json::escape(&r.target),
        crate::json::escape(&r.error)
    )
}

/// 检查一次默认播放设备；被 VB-CABLE 占了就恢复成真实扬声器。返回是否恢复。
pub fn guard_once() -> GuardOutcome {
    unsafe {
        let hr = CoInitialize(std::ptr::null());
        let owned = hr == S_OK;
        if hr != S_OK && hr != 1 {
            return GuardOutcome {
                ok: false,
                restored: false,
                default_name: String::new(),
                target: String::new(),
                error: format!("coinit 0x{:08X}", hr as u32),
            };
        }
        let res = guard_inner();
        if owned {
            CoUninitialize();
        }
        res
    }
}

unsafe fn guard_inner() -> GuardOutcome {
    let mut enumr: *mut c_void = std::ptr::null_mut();
    let hr = CoCreateInstance(
        &MMDeviceEnumerator,
        std::ptr::null_mut(),
        CLSCTX_ALL,
        &IID_IMMDEVICEENUMERATOR,
        &mut enumr,
    );
    if hr != S_OK || enumr.is_null() {
        return GuardOutcome {
            ok: false,
            restored: false,
            default_name: String::new(),
            target: String::new(),
            error: format!("enum 0x{:08X}", hr as u32),
        };
    }
    let vtbl = &**(enumr as *const *const EnumVtbl);
    let mut dev: *mut c_void = std::ptr::null_mut();
    let mut default_name = String::new();
    if (vtbl.get_default)(enumr, 0 /* eRender */, 0 /* eConsole */, &mut dev) == S_OK
        && !dev.is_null()
    {
        let id = device_id(dev);
        release(dev);
        default_name = friendly_name(&id);
    }
    if !is_cable_name(&default_name) {
        release(enumr);
        return GuardOutcome {
            ok: true,
            restored: false,
            default_name,
            target: String::new(),
            error: String::new(),
        };
    }
    let items = collect_active_render(enumr);
    release(enumr);
    let target_id = match pick_restore_target(&items) {
        Some(id) => id,
        None => {
            return GuardOutcome {
                ok: true,
                restored: false,
                default_name,
                target: String::new(),
                error: String::new(),
            }
        }
    };
    let target_name = items
        .iter()
        .find(|(id, _)| *id == target_id)
        .map(|(_, n)| n.clone())
        .unwrap_or_default();
    let done = set_default_endpoint(&target_id);
    GuardOutcome {
        ok: done,
        restored: done,
        default_name,
        target: target_name,
        error: if done { String::new() } else { "set_default_failed".into() },
    }
}

/// 后台守护线程：启动 3 秒后查一次，之后每 60 秒查一次（对齐 Python 守护节奏）。
pub fn start() {
    let _ = save_original();
    let _ = std::thread::Builder::new()
        .name("audio-guard".into())
        .spawn(|| {
            std::thread::sleep(Duration::from_secs(3));
            loop {
                let r = guard_once();
                if r.restored {
                    eprintln!(
                        "[rust] 默认播放设备被虚拟声卡占用（{}），已恢复为: {}",
                        r.default_name, r.target
                    );
                }
                std::thread::sleep(Duration::from_secs(60));
            }
        });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cable_names_are_detected() {
        assert!(is_cable_name("CABLE In 16 Ch (VB-Audio Virtual Cable)"));
        assert!(is_cable_name("扬声器 (VB-Audio Virtual Cable)"));
        assert!(is_cable_name("CABLE Input (VB-Audio Virtual Cable)"));
        assert!(!is_cable_name("SONY 蓝牙音箱（高）"));
        assert!(!is_cable_name("火影游戏本扬声器 (Realtek High Definition Audio)"));
    }

    #[test]
    fn restore_target_prefers_real_speaker() {
        let items = vec![
            ("cable-id".to_string(), "CABLE In 16 Ch (VB-Audio Virtual Cable)".to_string()),
            ("hdmi-id".to_string(), "DELL U2720Q (Intel Display Audio)".to_string()),
            ("spk-id".to_string(), "扬声器 (Realtek(R) Audio)".to_string()),
        ];
        assert_eq!(pick_restore_target(&items).as_deref(), Some("spk-id"));
    }

    #[test]
    fn restore_target_falls_back_to_first_non_cable() {
        let items = vec![
            ("cable-id".to_string(), "CABLE Input (VB-Audio Virtual Cable)".to_string()),
            ("usb-id".to_string(), "USB Audio DAC".to_string()),
        ];
        assert_eq!(pick_restore_target(&items).as_deref(), Some("usb-id"));
    }

    #[test]
    fn restore_target_none_when_only_cable() {
        let items = vec![(
            "cable-id".to_string(),
            "CABLE In 16 Ch (VB-Audio Virtual Cable)".to_string(),
        )];
        assert!(pick_restore_target(&items).is_none());
        assert!(pick_restore_target(&[]).is_none());
    }

    #[test]
    fn policy_config_iids_match_windows() {
        assert_eq!(IID_IMMDEVICEENUMERATOR.data1, 0xa95664d2);
        assert_eq!(CLSID_POLICYCONFIGCLIENT.data1, 0x870af99c);
        assert_eq!(IID_IPOLICYCONFIG.data1, 0xf8679f50);
        assert_eq!(IID_IPOLICYCONFIG_WIN10.data1, 0x568b9108);
        // SetDefaultEndpoint 在 vtable 索引 13（13 个占位槽位之后）。
        assert_eq!(std::mem::size_of::<PolicyConfigVtbl>(), 14 * std::mem::size_of::<usize>());
    }

    #[test]
    fn device_get_id_vtable_slot() {
        // r0.31 回归：IMMDevice.GetId 在索引 5，不是索引 4。
        // 少一个填充槽会让默认播放端点 ID 变空，守护误判「没有占用」。
        assert_eq!(
            std::mem::offset_of!(DeviceVtbl, get_id),
            5 * std::mem::size_of::<usize>()
        );
        assert_eq!(
            std::mem::size_of::<DeviceVtbl>(),
            7 * std::mem::size_of::<usize>()
        );
    }
}
