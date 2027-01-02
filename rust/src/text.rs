//! Base64, and taking private things out of a text.
const ALPHABET: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
pub const HIDDEN: &str = "(hidden)";

pub fn base64(data: &[u8]) -> String {
    let mut out = String::with_capacity(data.len().div_ceil(3) * 4);
    for part in data.chunks(3) {
        let bits = part.iter().enumerate().fold(0_u32, |bits, (i, b)| bits | (*b as u32) << (16 - 8 * i));
        for i in 0..4 {
            out.push(if i <= part.len() { ALPHABET[(bits >> (18 - 6 * i)) as usize & 63] as char } else { '=' });
        }
    }
    out
}

pub fn from_base64(text: &str) -> Option<Vec<u8>> {
    if !text.len().is_multiple_of(4) {
        return None;
    }
    let digits = text.strip_suffix("==").or(text.strip_suffix('=')).unwrap_or(text);
    let mut out = Vec::with_capacity(digits.len() * 3 / 4);
    for part in digits.as_bytes().chunks(4) {
        let mut bits = 0;
        for (i, c) in part.iter().enumerate() {
            bits |= (ALPHABET.iter().position(|a| a == c)? as u32) << (18 - 6 * i);
        }
        out.extend_from_slice(&bits.to_be_bytes()[1..part.len()]);
    }
    Some(out)
}

/// Hides what is known to be private, and everything that looks like a network address.
pub fn hide(text: &str, private: &[String]) -> String {
    let letters: Vec<char> = text.chars().collect();
    let mut private: Vec<Vec<char>> = private.iter().filter(|p| !p.is_empty()).map(|p| p.chars().collect()).collect();
    private.sort_by_key(|p| std::cmp::Reverse(p.len()));
    let same = |a: &char, b: &char| a == b || a.to_lowercase().eq(b.to_lowercase());
    let (mut out, mut at) = (String::new(), 0);
    while at < letters.len() {
        let rest = &letters[at..];
        let known = private.iter().find(|p| rest.len() >= p.len() && p.iter().zip(rest).all(|(a, b)| same(a, b))).map(Vec::len);
        let before = at.checked_sub(1).map(|i| letters[i]);
        match known.or_else(|| address(rest)).or_else(|| bare_address(rest, before)) {
            Some(size) => {
                out.push_str(HIDDEN);
                at += size;
            }
            None => {
                out.push(letters[at]);
                at += 1;
            }
        }
    }
    out
}

fn run(text: &[char], most: usize, fits: fn(&char) -> bool) -> usize {
    text.iter().take(most).take_while(|c| fits(c)).count()
}

/// The length of an address like 192.0.2.1, 02:00:00:aa:bb:cc or fe80::1:2:3:4 at the start of a text.
fn address(text: &[char]) -> Option<usize> {
    let mut at = 0;
    for part in 0..4 {
        let digits = run(&text[at..], 3, char::is_ascii_digit);
        at += digits;
        if digits == 0 {
            break;
        }
        if part == 3 {
            return Some(at);
        }
        if text.get(at) != Some(&'.') {
            break;
        }
        at += 1;
    }
    let (mut at, mut parts) = (0, 0);
    loop {
        let end = at + run(&text[at..], 4, char::is_ascii_hexdigit);
        if !matches!(text.get(end), Some(':' | '-')) {
            return (parts >= 4).then_some(end);
        }
        (at, parts) = (end + 1, parts + 1);
    }
}

/// Twelve hex digits on their own are a network address too.
fn bare_address(text: &[char], before: Option<char>) -> Option<usize> {
    let word = |c: &char| c.is_alphanumeric() || *c == '_';
    let alone = !before.is_some_and(|c| word(&c)) && !text.get(12).is_some_and(word);
    (alone && run(text, 12, char::is_ascii_hexdigit) == 12).then_some(12)
}

/// Whether a field with this name holds something private.
pub fn is_private_label(label: &str) -> bool {
    let label = label.to_lowercase();
    ["serial", "token", "key", "mac", "addr", "host", "ssid"].iter().any(|word| label.contains(word)) || label.ends_with("id")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn base64_both_ways() {
        for (data, text) in [("", ""), ("f", "Zg=="), ("fo", "Zm8="), ("foo", "Zm9v"), ("foob", "Zm9vYg=="), ("\0\0\0", "AAAA")] {
            assert_eq!(base64(data.as_bytes()), text);
            assert_eq!(from_base64(text).as_deref(), Some(data.as_bytes()));
        }
        for wrong in ["A", "AAA", "====", "A===", "AAé=", "AA=A", "A-==", " AAA"] {
            assert!(from_base64(wrong).is_none_or(|d| d.is_empty()), "{wrong}");
        }
    }

    #[test]
    fn private_things_are_hidden() {
        let private = ["Pokoj".to_string(), "Pokoj Šárka".into(), "".into()];
        for (text, wanted) in [
            ("pokoj šárka, POKOJ", "(hidden), (hidden)"),
            ("at http://192.0.2.17:16021/x", "at http://(hidden):16021/x"),
            ("1.2.3", "1.2.3"),
            ("02:00:00:AA:BB:CC", "(hidden)"),
            ("02-00-00-aa-bb-cc", "(hidden)"),
            ("fe80::1:2:3:4 end", "(hidden) end"),
            ("020000aabbcc", "(hidden)"),
            ("x020000aabbcc", "x020000aabbcc"),
            ("12:30", "12:30"),
            ("Cozy Glow", "Cozy Glow"),
        ] {
            assert_eq!(hide(text, &private), wanted);
        }
        assert!(is_private_label("deviceId") && is_private_label("macAddress") && !is_private_label("animType"));
    }
}
