//! RustyFiles `look.json` 解析、调色映射与运行时文件监视（分支独立实现，零新增第三方 crate）。
//!
//! 规则依据 RustyFiles `docs/addons.md`：
//! - 跟随 theme(light/dark/black)、accent、font、text_percent、material、glass、colors、language；
//! - `glass` 材质允许回退到 Acrylic（本实现明确回退并在状态里记录 material_requested/material_applied）；
//! - 颜色 `#RRGGBB` 或 `#RRGGBBAA`（带 alpha 的底色与主题基色合成成不透明色，保证文字可读）；
//! - 忽略未知字段与未知语言码；文件由 RustyFiles 原子替换，按内容比对监视变化。
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::{OnceLock, RwLock};
use std::time::Duration;

use crate::json::{self, JVal};

pub const COLOR_KEYS: [&str; 15] = [
    "window", "sidebar", "content", "card", "text", "text_secondary", "text_tertiary",
    "border", "divider", "accent", "accent_text", "hover", "pressed", "selection", "danger",
];

#[derive(Clone, Debug, PartialEq)]
pub struct GlassParams {
    pub frost: u32,
    pub tint: u32,
    pub refraction: u32,
    pub saturation: u32,
    pub surface: Option<u32>,
}

#[derive(Clone, Debug, PartialEq)]
pub struct LookState {
    pub theme: String,         // light | dark | black（当前实际主题）
    pub theme_setting: String, // system | light | dark | black
    pub language: String,      // RustyFiles 当前语言，如 en / zh-Hans（不为 system）
    pub accent: String,
    pub font: String,
    pub text_percent: u32,
    pub material: String, // 请求材质：mica/mica_alt/acrylic/solid/glass
    pub glass: Option<GlassParams>,
    pub colors: Vec<(String, String)>,
}

fn default_dark_colors() -> Vec<(String, String)> {
    [
        ("window", "#101216"), ("sidebar", "#0B0D10"), ("content", "#101216"),
        ("card", "#15181D"), ("text", "#E6EDF3"), ("text_secondary", "#9AA5B1"),
        ("text_tertiary", "#6E7A87"), ("border", "#242A32"), ("divider", "#20262E"),
        ("accent", "#2EA043"), ("accent_text", "#FFFFFF"), ("hover", "#1D232C"),
        ("pressed", "#26303C"), ("selection", "#223A2A"), ("danger", "#D43C40"),
    ].iter().map(|(k, v)| (k.to_string(), v.to_string())).collect()
}

fn default_light_colors() -> Vec<(String, String)> {
    [
        ("window", "#F4F6F9"), ("sidebar", "#ECEFF3"), ("content", "#F4F6F9"),
        ("card", "#FFFFFF"), ("text", "#111827"), ("text_secondary", "#5B6470"),
        ("text_tertiary", "#8B949E"), ("border", "#DFE4EA"), ("divider", "#E5E9EF"),
        ("accent", "#2EA043"), ("accent_text", "#FFFFFF"), ("hover", "#EEF2F7"),
        ("pressed", "#E2E8F0"), ("selection", "#DCF3E3"), ("danger", "#D43C40"),
    ].iter().map(|(k, v)| (k.to_string(), v.to_string())).collect()
}

fn default_black_colors() -> Vec<(String, String)> {
    [
        ("window", "#000000"), ("sidebar", "#050505"), ("content", "#000000"),
        ("card", "#0A0A0A"), ("text", "#F2F2F2"), ("text_secondary", "#A0A8B0"),
        ("text_tertiary", "#6E7A87"), ("border", "#1E1E1E"), ("divider", "#181818"),
        ("accent", "#2EA043"), ("accent_text", "#FFFFFF"), ("hover", "#141414"),
        ("pressed", "#1C1C1C"), ("selection", "#12301C"), ("danger", "#D43C40"),
    ].iter().map(|(k, v)| (k.to_string(), v.to_string())).collect()
}

impl Default for LookState {
    fn default() -> Self {
        Self {
            theme: "dark".into(),
            theme_setting: "system".into(),
            language: "en".into(),
            accent: "#2EA043".into(),
            font: "Segoe UI Variable Text".into(),
            text_percent: 100,
            material: "solid".into(),
            glass: None,
            colors: default_dark_colors(),
        }
    }
}

fn num(v: Option<&JVal>, def: f64) -> f64 {
    v.and_then(|x| x.as_f64()).unwrap_or(def)
}

fn clean_font(s: &str) -> Option<String> {
    let t: String = s.chars()
        .filter(|c| c.is_alphanumeric() || matches!(c, ' ' | '-' | '_' | '.'))
        .collect();
    let t = t.trim().to_string();
    if t.is_empty() || t.len() > 64 { None } else { Some(t) }
}

pub fn is_hex_color(s: &str) -> bool {
    matches!(s.len(), 7 | 9) && s.starts_with('#')
        && s[1..].bytes().all(|b| b.is_ascii_hexdigit())
}

impl LookState {
    pub fn from_json(raw: &str) -> Option<Self> {
        let v = json::parse(raw)?;
        if !matches!(v, JVal::Obj(_)) { return None; }
        let mut out = Self::default();
        if let Some(t) = v.get("theme").and_then(|x| x.as_str()) {
            if matches!(t, "light" | "dark" | "black") { out.theme = t.to_string(); }
        }
        // 缺省配色必须跟主题走：浅色主题若沿用深色默认 sidebar，会变成深底深字看不清。
        match out.theme.as_str() {
            "light" => out.colors = default_light_colors(),
            "black" => out.colors = default_black_colors(),
            _ => {}
        }
        if let Some(t) = v.get("theme_setting").and_then(|x| x.as_str()) {
            if matches!(t, "system" | "light" | "dark" | "black") { out.theme_setting = t.to_string(); }
        }
        if let Some(l) = v.get("language").and_then(|x| x.as_str()).map(str::trim)
            .filter(|s| !s.is_empty() && !s.eq_ignore_ascii_case("system")) {
            out.language = l.chars().take(24).collect();
        }
        if let Some(a) = v.get("accent").and_then(|x| x.as_str()).filter(|s| is_hex_color(s)) {
            out.accent = a.to_string();
        }
        if let Some(f) = v.get("font").and_then(|x| x.as_str()).and_then(clean_font) {
            out.font = f;
        }
        let tp = num(v.get("text_percent"), 100.0).round() as i64;
        out.text_percent = tp.clamp(75, 160) as u32;
        if let Some(m) = v.get("material").and_then(|x| x.as_str()) {
            if matches!(m, "mica" | "mica_alt" | "acrylic" | "solid" | "glass") {
                out.material = m.to_string();
            }
        }
        if let Some(JVal::Obj(_)) = v.get("glass") {
            let g = v.get("glass").unwrap();
            let u32c = |k: &str| num(g.get(k), 50.0).round().clamp(0.0, 100.0) as u32;
            let surface = g.get("surface").and_then(|x| x.as_f64())
                .map(|n| n.round().clamp(0.0, 100.0) as u32);
            out.glass = Some(GlassParams {
                frost: u32c("frost"), tint: u32c("tint"), refraction: u32c("refraction"),
                saturation: u32c("saturation"), surface,
            });
        }
        if let Some(JVal::Obj(_)) = v.get("colors") {
            for key in COLOR_KEYS {
                if let Some(c) = v.get("colors").and_then(|cc| cc.get(key))
                    .and_then(|x| x.as_str()).filter(|s| is_hex_color(s)) {
                    out.set_color(key, c);
                    if key == "accent" { out.accent = c.to_string(); }
                }
            }
        }
        if let Some(c) = v.get("accent").and_then(|x| x.as_str()).filter(|s| is_hex_color(s)) {
            // colors.accent 若单独给出以 colors 内值为准；缺省与顶层 accent 对齐。
            if !v.get("colors").and_then(|cc| cc.get("accent")).is_some() {
                out.set_color("accent", c);
            }
        }
        Some(out)
    }

    fn set_color(&mut self, key: &str, val: &str) {
        if let Some((_, v)) = self.colors.iter_mut().find(|(k, _)| k == key) {
            *v = val.to_string();
        } else {
            self.colors.push((key.to_string(), val.to_string()));
        }
    }

    pub fn color(&self, key: &str) -> String {
        self.colors.iter().find(|(k, _)| k == key).map(|(_, v)| v.clone())
            .unwrap_or_else(|| "#101216".into())
    }

    pub fn ui_lang(&self) -> &'static str {
        if self.language.to_ascii_lowercase().starts_with("zh") { "zh" } else { "en" }
    }

    /// glass 在加载项内按官方允许的回退策略落 Acrylic；其余材质原样。
    pub fn effective_material(&self) -> String {
        if self.material == "glass" { "acrylic".into() } else { self.material.clone() }
    }

    pub fn summary_json(&self, applied_material: &str) -> String {
        format!(
            "{{\"theme\":{},\"theme_setting\":{},\"language\":{},\"ui_lang\":{},\"accent\":{},\"font\":{},\"text_percent\":{},\"material_requested\":{},\"material_applied\":{},\"glass\":{}}}",
            json::escape(&self.theme), json::escape(&self.theme_setting),
            json::escape(&self.language), json::escape(self.ui_lang()),
            json::escape(&self.accent), json::escape(&self.font), self.text_percent,
            json::escape(&self.material), json::escape(applied_material),
            if self.glass.is_some() { "true" } else { "false" })
    }

    /// 映射到看板 CSS（全部值已校验 hex / 清洗字体，不存在 CSS 注入）。
    pub fn css(&self) -> String {
        let base_bg = match self.theme.as_str() {
            "light" => "#F4F6F9",
            "black" => "#000000",
            _ => "#0E1014",
        };
        let bg = solid_hex(&self.color("window"), base_bg);
        let rail = solid_hex(&self.color("sidebar"), &bg);
        let card = solid_hex(&self.color("card"), &bg);
        let content = solid_hex(&self.color("content"), &card);
        let card2 = if content == card {
            lighten_or_darken(&card, if self.theme == "light" { -3 } else { 3 })
        } else { content };
        let line = solid_hex(&self.color("border"), &card);
        let tx = solid_hex(&self.color("text"), &card);
        let mu = solid_hex(&self.color("text_secondary"), &card);
        let dim = solid_hex(&self.color("text_tertiary"), &card);
        let acc = solid_hex(&self.accent, &card);
        let sel = solid_hex(&self.color("selection"), &card);
        format!(
            ":root,html[data-theme=\"light\"]{{--bg:{bg};--rail:{rail};--card:{card};--card2:{card2};--line:{line};--tx:{tx};--mu:{mu};--dim:{dim};--grn:{acc};--blu:{acc};}}\
             html[data-theme],html,body,#app{{background-color:{bg};color:{tx};font-family:'{font}',sans-serif;}}\
             .tab.on,.pill,.chip.on{{background-color:{sel};border-color:{acc};color:{tx};}}",
            font = self.font)
    }

    /// 注入 WebView2 的 JS：改主题属性与变量样式、暴露只读 __RF_LOOK__ 供核验；语言不同则走前端 setLang。
    pub fn apply_js(&self) -> String {
        let css = self.css();
        let theme_attr = if self.theme == "light" { "light" } else { "dark" };
        format!(
            "(function(){{try{{\
var h=document.documentElement;h.setAttribute('data-theme','{theme_attr}');\
var st=document.getElementById('rfLookStyle');if(!st){{st=document.createElement('style');st.id='rfLookStyle';document.head.appendChild(st);}}\
st.textContent={css};\
window.__RF_LOOK__={{theme:{theme},language:{lang},uiLang:'{ui_lang}',accent:{acc},font:{font},textPercent:{tp},materialRequested:{mreq},materialEffective:{mapp}}};\
if(window.CFG && typeof setLang==='function'){{var cur=(CFG.lang||'zh');if(cur!=='{ui_lang}'){{setLang('{ui_lang}');}}}}\
}}catch(e){{}}}})();",
            theme_attr = theme_attr, css = json::escape(&css),
            theme = json::escape(&self.theme), lang = json::escape(&self.language),
            ui_lang = self.ui_lang(), acc = json::escape(&self.accent),
            font = json::escape(&self.font), tp = self.text_percent,
            mreq = json::escape(&self.material), mapp = json::escape(&self.effective_material()))
    }
}

fn hex_rgb(h: &str) -> (u32, u32, u32, u32) {
    let r = u32::from_str_radix(&h[1..3], 16).unwrap_or(16);
    let g = u32::from_str_radix(&h[3..5], 16).unwrap_or(16);
    let b = u32::from_str_radix(&h[5..7], 16).unwrap_or(16);
    let a = if h.len() == 9 { u32::from_str_radix(&h[7..9], 16).unwrap_or(255) } else { 255 };
    (r, g, b, a)
}

/// 把 `#RRGGBBAA` 按 alpha 叠到不透明底色 `base` 上，返回不透明 `#RRGGBB`。
pub fn solid_hex(c: &str, base: &str) -> String {
    if !is_hex_color(c) { return base.to_string(); }
    let (r, g, b, a) = hex_rgb(c);
    let (br, bg, bb, _) = hex_rgb(base);
    let blend = |fg: u32, bv: u32| ((fg * a + bv * (255 - a)) / 255) as u8;
    format!("#{:02X}{:02X}{:02X}", blend(r, br), blend(g, bg), blend(b, bb))
}

fn lighten_or_darken(hex: &str, delta: i32) -> String {
    if !is_hex_color(hex) { return hex.to_string(); }
    let adj = |v: u32| (v as i32 + delta).clamp(0, 255) as u8;
    let (r, g, b, _) = hex_rgb(hex);
    format!("#{:02X}{:02X}{:02X}", adj(r), adj(g), adj(b))
}

/// 定位 look.json：
/// 1) `RUSTYFILES_LOOK` 环境变量（RustyFiles Open 总是传）；
/// 2) 程序文件夹上两级 `<add-ons folder>/look.json`（exe 在 `<addons>/<id>/<version>/`）；
/// 3) 上三级兜底（兼容 exe 多一层目录的摆放）。
pub fn resolve_look_path() -> PathBuf {
    if let Ok(p) = std::env::var("RUSTYFILES_LOOK") {
        if !p.trim().is_empty() { return PathBuf::from(p); }
    }
    let exe = std::env::current_exe().unwrap_or_default();
    let dir = exe.parent().unwrap_or(Path::new("."));
    let two_up = dir.join("..").join("..").join("look.json");
    if two_up.is_file() { return two_up; }
    let three_up = dir.join("..").join("..").join("..").join("look.json");
    if three_up.is_file() { return three_up; }
    two_up
}

pub fn load_from(path: &Path) -> Option<LookState> {
    fs::read_to_string(path).ok().and_then(|s| LookState::from_json(&s))
}

static ACTIVE_LOOK: OnceLock<RwLock<LookState>> = OnceLock::new();

pub fn active() -> LookState {
    ACTIVE_LOOK.get_or_init(|| RwLock::new(LookState::default()))
        .read().unwrap_or_else(|e| e.into_inner()).clone()
}

pub fn set_active(look: LookState) {
    *ACTIVE_LOOK.get_or_init(|| RwLock::new(LookState::default()))
        .write().unwrap_or_else(|e| e.into_inner()) = look;
}

/// 后台监视 look.json 内容变化；解析成功才更新 active()（UI 线程轮询 active() 热应用）。
pub fn start_watcher(path: PathBuf) {
    static STARTED: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);
    if STARTED.swap(true, std::sync::atomic::Ordering::Relaxed) { return; }
    let _ = std::thread::Builder::new().name("rf-look-watch".into()).spawn(move || {
        let mut last_raw = fs::read_to_string(&path).unwrap_or_default();
        loop {
            std::thread::sleep(Duration::from_millis(600));
            let raw = match fs::read_to_string(&path) {
                Ok(s) => s,
                Err(_) => continue,
            };
            if raw == last_raw { continue; }
            if let Some(look) = LookState::from_json(&raw) {
                last_raw = raw;
                set_active(look);
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_doc_example_and_glass_fallback() {
        let raw = r##"{"version":1,"theme":"dark","theme_setting":"system","language":"en","accent":"#29F7FF","font":"Segoe UI Variable Text","text_percent":112,"material":"glass","glass":{"frost":50,"tint":60,"refraction":40,"saturation":50,"surface":30},"colors":{"window":"#20202066","sidebar":"#00000000","card":"#2C2C2C","text":"#FFFFFFF0","accent":"#29F7FF"}}"##;
        let l = LookState::from_json(raw).unwrap();
        assert_eq!(l.theme, "dark");
        assert_eq!(l.text_percent, 112);
        assert_eq!(l.material, "glass");
        assert_eq!(l.effective_material(), "acrylic");
        assert_eq!(l.glass.as_ref().unwrap().surface, Some(30));
        // 0x20 * 0x66 / 255 = 12.8 → 0x0C：alpha 与底色正确合成成不透明色。
        assert_eq!(solid_hex("#20202066", "#000000"), "#0C0C0C");
        assert_eq!(solid_hex("#20202066", "#101010"), "#161616");
        assert!(l.css().contains("#29F7FF"));
    }

    #[test]
    fn maps_zh_hans_and_black_theme_and_clamps_inputs() {
        let raw = r##"{"theme":"black","material":"solid","language":"zh-Hans","text_percent":999,"font":"Segoe UI;}body{color:red","accent":"#FFAA00","colors":{"card":"#101010","text":"#FFFFFF"}}"##;
        let l = LookState::from_json(raw).unwrap();
        assert_eq!(l.theme, "black");
        assert_eq!(l.ui_lang(), "zh");
        assert_eq!(l.text_percent, 160);
        assert!(!l.font.contains(';') && !l.font.contains('}'));
        assert_eq!(l.ui_lang(), "zh");
    }

    #[test]
    fn light_theme_defaults_are_readable_without_colors() {
        let l = LookState::from_json(r##"{"theme":"light","theme_setting":"light","language":"en","material":"mica","colors":{"accent":"#FF8800"}}"##).unwrap();
        // 缺省 sidebar 必须随浅色主题变成浅底，text 为深字，accent 用 colors 内给定值。
        assert_eq!(l.color("sidebar"), "#ECEFF3");
        assert_eq!(l.color("text"), "#111827");
        assert_eq!(l.accent, "#FF8800");
        let css = l.css();
        assert!(css.contains("--rail:#ECEFF3"), "{}", css);
        assert!(css.contains("--tx:#111827"), "{}", css);
        let b = LookState::from_json(r##"{"theme":"black"}"##).unwrap();
        assert_eq!(b.color("window"), "#000000");
        assert_eq!(b.color("text"), "#F2F2F2");
    }

    #[test]
    fn real_user_look_shape_with_null_glass_parses() {
        let raw = r##"{"version":1,"theme":"black","theme_setting":"black","language":"zh-Hans","accent":"#76B9ED","font":".SystemUIFont","text_percent":100,"material":"solid","glass":null,"colors":{"window":"#000000","sidebar":"#00000000","card":"#0A0A0A","accent":"#76B9ED"}}"##;
        let l = LookState::from_json(raw).unwrap();
        assert_eq!(l.theme, "black");
        assert_eq!(l.material, "solid");
        assert!(l.glass.is_none());
        assert_eq!(l.ui_lang(), "zh");
        assert!(l.apply_js().contains("rfLookStyle"));
    }
}
