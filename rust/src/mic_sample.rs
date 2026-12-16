//! r0.18：把桥里保留的最近一段 PCM 导成 WAV（对齐 Python /api/mic/sample.wav）。
//! 只读内存里的最后 PCM，不另开麦克风、不写生产文件；没有推流就明确返回错误。
use crate::bridge_service;

fn put_u16(out: &mut Vec<u8>, v: u16) {
    out.extend_from_slice(&v.to_le_bytes());
}
fn put_u32(out: &mut Vec<u8>, v: u32) {
    out.extend_from_slice(&v.to_le_bytes());
}

/// 16bit PCM → 44 字节标准 WAV 头 + 数据。
pub fn wav_bytes(pcm: &[u8], rate: u32, ch: u16, bits: u16) -> Vec<u8> {
    let block_align = (ch as u32) * (bits as u32 / 8);
    let byte_rate = rate * block_align;
    let data_len = pcm.len() as u32;
    let mut out = Vec::with_capacity(44 + pcm.len());
    out.extend_from_slice(b"RIFF");
    put_u32(&mut out, 36 + data_len);
    out.extend_from_slice(b"WAVE");
    out.extend_from_slice(b"fmt ");
    put_u32(&mut out, 16);
    put_u16(&mut out, 1); // PCM
    put_u16(&mut out, ch);
    put_u32(&mut out, rate);
    put_u32(&mut out, byte_rate);
    put_u16(&mut out, block_align as u16);
    put_u16(&mut out, bits);
    out.extend_from_slice(b"data");
    put_u32(&mut out, data_len);
    out.extend_from_slice(pcm);
    out
}

/// GET /api/mic/sample.wav：有 PCM 才给音频；没有就 404 让前端显示「暂无录音」。
pub fn sample_wav() -> Result<Vec<u8>, String> {
    let (pcm, rate, ch, bits) = bridge_service::mic_state().recent_pcm();
    if pcm.is_empty() {
        return Err("no mic frames".into());
    }
    Ok(wav_bytes(&pcm, rate, ch.max(1), bits))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn wav_header_matches_pcm16_mono() {
        let pcm = [1u8, 2, 3, 4];
        let wav = wav_bytes(&pcm, 48000, 1, 16);
        assert_eq!(&wav[..4], b"RIFF");
        assert_eq!(&wav[8..12], b"WAVE");
        assert_eq!(&wav[36..40], b"data");
        assert_eq!(u32::from_le_bytes([wav[40], wav[41], wav[42], wav[43]]), 4);
        assert_eq!(wav.len(), 48);
        assert_eq!(&wav[44..], &pcm);
    }
}
