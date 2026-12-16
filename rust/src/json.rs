//! 极简 JSON 工具（零依赖）。
//! 一期只需要：读 apps.json 的 token 字段、构造固定结构的响应、转义字符串。
//! 不做完整 JSON 解析器——需要更复杂解析时再引入 serde_json。

/// 从 JSON 文本里取出顶层字符串字段的值。
/// 只处理 `"key": "value"` 形式（value 内可能有转义），够读 apps.json 的 token。
pub fn get_string_field(text: &str, key: &str) -> Option<String> {
    let needle = format!("\"{}\"", key);
    let at = text.find(&needle)? + needle.len();
    let rest = &text[at..];
    let colon = rest.find(':')?;
    let rest = rest[colon + 1..].trim_start();
    if !rest.starts_with('"') {
        return None;
    }
    unquote(rest).map(|v| v.0)
}

/// 解析一个带引号的 JSON 字符串，返回 (值, 剩余部分)。
/// s 必须以 '"' 开头；逐个 char 扫描，遇到未转义的 '"' 即结束。
fn unquote(s: &str) -> Option<(String, &str)> {
    if !s.starts_with('"') {
        return None;
    }
    let bytes = s.as_bytes();
    let mut i = 1usize; // 跳过开头引号
    while i < bytes.len() {
        match bytes[i] {
            b'\\' => i += 2, // 跳过转义符及其后一字节
            b'"' => {
                return Some((unescape(&s[1..i]), &s[i + 1..]));
            }
            _ => i += 1,
        }
    }
    None
}

fn unescape(s: &str) -> String {
    let mut out = String::new();
    let mut it = s.chars().peekable();
    while let Some(c) = it.next() {
        if c != '\\' {
            out.push(c);
            continue;
        }
        match it.next() {
            Some('n') => out.push('\n'),
            Some('r') => out.push('\r'),
            Some('t') => out.push('\t'),
            Some('"') => out.push('"'),
            Some('\\') => out.push('\\'),
            Some('/') => out.push('/'),
            Some('u') => {
                // Python json.dumps 默认把中文写成 \uXXXX；不解码会让事件流变成乱码。
                let mut code = 0u32;
                for _ in 0..4 {
                    let h = it.next().and_then(|x| x.to_digit(16)).unwrap_or(0);
                    code = code * 16 + h;
                }
                if (0xD800..=0xDBFF).contains(&code) {
                    let mut low = 0u32;
                    if it.peek() == Some(&'\\') {
                        it.next();
                        if it.peek() == Some(&'u') {
                            it.next();
                            for _ in 0..4 {
                                let h = it.next().and_then(|x| x.to_digit(16)).unwrap_or(0);
                                low = low * 16 + h;
                            }
                            code = 0x10000 + ((code - 0xD800) << 10) + (low.saturating_sub(0xDC00));
                        }
                    }
                }
                if let Some(ch) = char::from_u32(code) {
                    out.push(ch);
                }
            }
            Some(other) => {
                out.push('\\');
                out.push(other);
            }
            None => out.push('\\'),
        }
    }
    out
}

/// 顶层字符串字段写入（只改字符串值，不动其它字段）。
/// apps.json 首启生成 token 时用；不引完整 JSON 依赖。
pub fn set_string_field(text: &str, key: &str, value: &str) -> String {
    let needle = format!("\"{}\"", key);
    if let Some(k) = text.find(&needle) {
        let after = &text[k + needle.len()..];
        if let Some(colon) = after.find(':') {
            let bytes = text.as_bytes();
            let mut i = k + needle.len() + colon + 1;
            while i < bytes.len() && bytes[i].is_ascii_whitespace() { i += 1; }
            if i < bytes.len() && bytes[i] == b'"' {
                let mut j = i + 1;
                while j < bytes.len() {
                    match bytes[j] {
                        b'\\' => j += 2,
                        b'"' => { j += 1; break; }
                        _ => j += 1,
                    }
                }
                return format!("{}{}{}", &text[..i], escape(value), &text[j..]);
            }
        }
    }
    if let Some(pos) = text.rfind('}') {
        let prefix = &text[..pos];
        let sep = if prefix.trim_end().ends_with('{') { "" } else { "," };
        return format!("{}{}\"{}\":{}{}", prefix, sep, key, escape(value), &text[pos..]);
    }
    format!("{{\"{}\":{}}}", key, escape(value))
}

/// JSON 字符串转义。
pub fn escape(s: &str) -> String {
    let mut out = String::with_capacity(s.len() + 2);
    out.push('"');
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if c < '\u{20}' => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

/// 构造一个简洁的 JSON 对象字符串（值为 &str）。
#[allow(dead_code)]
pub fn obj_str(pairs: &[(&str, String)]) -> String {
    let mut out = String::from("{");
    for (i, (k, v)) in pairs.iter().enumerate() {
        if i > 0 {
            out.push(',');
        }
        out.push_str(&escape(k));
        out.push(':');
        out.push_str(v);
    }
    out.push('}');
    out
}

// ---- r0.04：够用的 JSON 值解析（配置写入 / 事件流要用）----
// 不引 serde_json：项目保持零第三方 JSON 依赖。只支持对象/数组/字符串/数字/布尔/null。

#[derive(Clone, Debug, PartialEq)]
pub enum JVal {
    Null,
    Bool(bool),
    Num(f64),
    Str(String),
    Arr(Vec<JVal>),
    Obj(Vec<(String, JVal)>),
}

impl JVal {
    pub fn get(&self, key: &str) -> Option<&JVal> {
        match self {
            JVal::Obj(items) => items.iter().find(|(k, _)| k == key).map(|(_, v)| v),
            _ => None,
        }
    }
    pub fn as_str(&self) -> Option<&str> {
        if let JVal::Str(s) = self { Some(s) } else { None }
    }
    pub fn as_bool(&self) -> Option<bool> {
        if let JVal::Bool(b) = self { Some(*b) } else { None }
    }
    pub fn as_f64(&self) -> Option<f64> {
        if let JVal::Num(n) = self { Some(*n) } else { None }
    }
    pub fn set(&mut self, key: &str, value: JVal) {
        if let JVal::Obj(items) = self {
            if let Some((_, v)) = items.iter_mut().find(|(k, _)| k == key) {
                *v = value;
            } else {
                items.push((key.to_string(), value));
            }
        }
    }
    pub fn to_compact(&self) -> String {
        let mut out = String::new();
        write_compact(self, &mut out);
        out
    }
    /// r0.14：缩进 2 空格的易读格式（写用户 settings.json 用，别把人家文件压成一行）。
    pub fn to_pretty(&self) -> String {
        let mut out = String::new();
        write_pretty(self, &mut out, 0);
        out
    }
}

fn push_indent(out: &mut String, n: usize) {
    for _ in 0..n { out.push(' '); }
}

fn write_pretty(v: &JVal, out: &mut String, indent: usize) {
    match v {
        JVal::Arr(xs) => {
            if xs.is_empty() { out.push_str("[]"); return; }
            out.push_str("[\n");
            for (i, x) in xs.iter().enumerate() {
                if i > 0 { out.push_str(",\n"); }
                push_indent(out, indent + 2);
                write_pretty(x, out, indent + 2);
            }
            out.push('\n');
            push_indent(out, indent);
            out.push(']');
        }
        JVal::Obj(items) => {
            if items.is_empty() { out.push_str("{}"); return; }
            out.push_str("{\n");
            for (i, (k, x)) in items.iter().enumerate() {
                if i > 0 { out.push_str(",\n"); }
                push_indent(out, indent + 2);
                out.push_str(&escape(k));
                out.push_str(": ");
                write_pretty(x, out, indent + 2);
            }
            out.push('\n');
            push_indent(out, indent);
            out.push('}');
        }
        _ => write_compact(v, out),
    }
}

fn write_compact(v: &JVal, out: &mut String) {
    match v {
        JVal::Null => out.push_str("null"),
        JVal::Bool(b) => out.push_str(if *b { "true" } else { "false" }),
        JVal::Num(n) => {
            if n.fract() == 0.0 && n.abs() < 9e15 {
                out.push_str(&(*n as i64).to_string());
            } else {
                out.push_str(&n.to_string());
            }
        }
        JVal::Str(s) => out.push_str(&escape(s)),
        JVal::Arr(xs) => {
            out.push('[');
            for (i, x) in xs.iter().enumerate() {
                if i > 0 { out.push(','); }
                write_compact(x, out);
            }
            out.push(']');
        }
        JVal::Obj(items) => {
            out.push('{');
            for (i, (k, x)) in items.iter().enumerate() {
                if i > 0 { out.push(','); }
                out.push_str(&escape(k));
                out.push(':');
                write_compact(x, out);
            }
            out.push('}');
        }
    }
}

struct Parser<'a> {
    s: &'a str,
    i: usize,
}

impl<'a> Parser<'a> {
    fn ws(&mut self) {
        while self.i < self.s.len() && self.s.as_bytes()[self.i].is_ascii_whitespace() {
            self.i += 1;
        }
    }
    fn value(&mut self) -> Option<JVal> {
        self.ws();
        let c = *self.s.as_bytes().get(self.i)?;
        match c {
            b'{' => self.object(),
            b'[' => self.array(),
            b'"' => {
                let (v, rest) = unquote(&self.s[self.i..])?;
                self.i = self.s.len() - rest.len();
                Some(JVal::Str(v))
            }
            b't' if self.s[self.i..].starts_with("true") => { self.i += 4; Some(JVal::Bool(true)) }
            b'f' if self.s[self.i..].starts_with("false") => { self.i += 5; Some(JVal::Bool(false)) }
            b'n' if self.s[self.i..].starts_with("null") => { self.i += 4; Some(JVal::Null) }
            b'-' | b'0'..=b'9' => {
                let start = self.i;
                while self.i < self.s.len()
                    && matches!(self.s.as_bytes()[self.i], b'-' | b'+' | b'0'..=b'9' | b'.' | b'e' | b'E')
                { self.i += 1; }
                self.s[start..self.i].parse::<f64>().ok().map(JVal::Num)
            }
            _ => None,
        }
    }
    fn object(&mut self) -> Option<JVal> {
        self.i += 1; // {
        let mut items = Vec::new();
        self.ws();
        if self.s.as_bytes().get(self.i) == Some(&b'}') { self.i += 1; return Some(JVal::Obj(items)); }
        loop {
            self.ws();
            let (k, rest) = unquote(&self.s[self.i..])?;
            self.i = self.s.len() - rest.len();
            self.ws();
            if self.s.as_bytes().get(self.i) != Some(&b':') { return None; }
            self.i += 1;
            let v = self.value()?;
            items.push((k, v));
            self.ws();
            match self.s.as_bytes().get(self.i) {
                Some(b',') => self.i += 1,
                Some(b'}') => { self.i += 1; break; }
                _ => return None,
            }
        }
        Some(JVal::Obj(items))
    }
    fn array(&mut self) -> Option<JVal> {
        self.i += 1; // [
        let mut xs = Vec::new();
        self.ws();
        if self.s.as_bytes().get(self.i) == Some(&b']') { self.i += 1; return Some(JVal::Arr(xs)); }
        loop {
            xs.push(self.value()?);
            self.ws();
            match self.s.as_bytes().get(self.i) {
                Some(b',') => self.i += 1,
                Some(b']') => { self.i += 1; break; }
                _ => return None,
            }
        }
        Some(JVal::Arr(xs))
    }
}

pub fn parse(text: &str) -> Option<JVal> {
    let mut p = Parser { s: text, i: 0 };
    let v = p.value()?;
    p.ws();
    if p.i == text.len() { Some(v) } else { None }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn token_field() {
        let j = r#"{"token":"abc123","folder":"D:/x"}"#;
        assert_eq!(get_string_field(j, "token").as_deref(), Some("abc123"));
        assert_eq!(get_string_field(j, "folder").as_deref(), Some("D:/x"));
        assert_eq!(get_string_field(j, "missing"), None);
    }
    #[test]
    fn escaping() {
        assert_eq!(escape("a\"b"), "\"a\\\"b\"");
    }

    #[test]
    fn parse_nested_values() {
        let v = parse(r#"{"lang":"zh","ok":true,"n":3,"xs":[1,"二",false],"o":{"a":1}}"#).unwrap();
        assert_eq!(v.get("lang").and_then(|x| x.as_str()), Some("zh"));
        assert_eq!(v.get("ok").and_then(|x| x.as_bool()), Some(true));
        assert_eq!(v.get("n").and_then(|x| x.as_f64()), Some(3.0));
        match v.get("xs") {
            Some(JVal::Arr(xs)) => assert_eq!(xs.len(), 3),
            _ => panic!("xs not array"),
        }
        assert!(v.get("o").and_then(|x| x.get("a")).is_some());
        assert!(parse(r#"{"bad":}"#).is_none());
    }

    #[test]
    fn unicode_escape_decoded() {
        let v = parse(r#"{"text":"\u9700\u8981\u6388\u6743"}"#).unwrap();
        assert_eq!(v.get("text").and_then(|x| x.as_str()), Some("需要授权"));
    }

    #[test]
    fn compact_roundtrip() {
        let v = parse(r#"{"a":"中文","b":[true,null,2]}"#).unwrap();
        let s = v.to_compact();
        assert_eq!(parse(&s).unwrap(), v);
    }

    #[test]
    fn pretty_roundtrip_and_shape() {
        let v = parse(r#"{"hooks":{"Stop":[{"hooks":[{"type":"command","timeout":10}]}]}}"#).unwrap();
        let s = v.to_pretty();
        assert!(s.contains("\n  \"hooks\": {\n"));
        assert!(s.contains("\"timeout\": 10"));
        assert_eq!(parse(&s).unwrap(), v);
        assert_eq!(parse("{}").unwrap().to_pretty(), "{}");
    }
}
