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
    let mut it = s.chars();
    while let Some(c) = it.next() {
        if c == '\\' {
            match it.next() {
                Some('n') => out.push('\n'),
                Some('r') => out.push('\r'),
                Some('t') => out.push('\t'),
                Some('"') => out.push('"'),
                Some('\\') => out.push('\\'),
                Some(other) => {
                    out.push('\\');
                    out.push(other);
                }
                None => out.push('\\'),
            }
        } else {
            out.push(c);
        }
    }
    out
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
}
