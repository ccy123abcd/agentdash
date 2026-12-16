//! r0.18：本机 APK 分发元数据（对齐 Python server.py /api/apk/latest|download）。
//! 只从随包目录读固定文件，不接受路径参数；没有 APK 就 404，绝不去猜路径。
use std::fs;
use std::path::PathBuf;

use sha2::{Digest, Sha256};

use crate::config;

fn apk_path() -> PathBuf {
    config::repo_root().join("apk").join("dist").join("agent-dash.apk")
}

pub fn read_apk() -> Option<Vec<u8>> {
    fs::read(apk_path()).ok()
}

fn sha256_hex(data: &[u8]) -> String {
    let d = Sha256::digest(data);
    d.iter().map(|b| format!("{:02x}", b)).collect()
}

fn between(text: &str, key: &str) -> String {
    let Some(i) = text.find(key) else { return String::new() };
    let rest = &text[i + key.len()..];
    rest.find('"').map(|e| rest[..e].to_string()).unwrap_or_default()
}

fn manifest_version() -> (u64, String) {
    let raw = fs::read_to_string(config::repo_root().join("apk").join("AndroidManifest.xml"))
        .unwrap_or_default();
    let code = between(&raw, "android:versionCode=\"")
        .parse::<u64>().unwrap_or(0);
    let name = between(&raw, "android:versionName=\"");
    (code, name)
}

/// GET /api/apk/latest：host 由请求 Host 头传入，绝不写死开发机地址。
pub fn latest_json(host: &str) -> String {
    let Some(data) = read_apk() else {
        return "{\"error\":\"no apk\"}".into();
    };
    let (vc, vn) = manifest_version();
    let host = if host.trim().is_empty() { "127.0.0.1:18865" } else { host };
    crate::json::JVal::Obj(vec![
        ("versionCode".into(), crate::json::JVal::Num(vc as f64)),
        ("versionName".into(), crate::json::JVal::Str(vn)),
        ("protocol".into(), crate::json::JVal::Num(1.0)),
        ("sha256".into(), crate::json::JVal::Str(sha256_hex(&data))),
        ("size".into(), crate::json::JVal::Num(data.len() as f64)),
        ("download_url".into(), crate::json::JVal::Str(
            format!("http://{}/api/apk/download", host))),
    ]).to_compact()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sha256_is_known_vector() {
        assert_eq!(sha256_hex(b"abc"),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
    }

    #[test]
    fn manifest_parser_reads_quoted_values() {
        let x = "<manifest android:versionCode=\"167\" android:versionName=\"1.67\">";
        assert_eq!(between(x, "android:versionCode=\""), "167");
        assert_eq!(between(x, "android:versionName=\""), "1.67");
    }
}
