//! Small text helpers: names in alphabetical order, biographies without HTML,
//! times as Subsonic writes them.

/// A name to sort and search by: small letters, no accents ("Ólafur" sorts next
/// to "Olaf", "Ήλιος" next to "ηλιος"). Articles and punctuation stay.
pub fn fold(name: &str) -> String {
    let mut out = String::with_capacity(name.len());
    for c in name.trim().chars().flat_map(char::to_lowercase) {
        match c {
            '\u{0300}'..='\u{036f}' => {} // an accent written as its own character
            'à'..='å' | 'ā'..='ą' | 'ǎ' | 'ạ'..='ặ' => out.push('a'),
            'æ' => out.push_str("ae"),
            'ç' | 'ć'..='č' => out.push('c'),
            'ď'..='đ' | 'ð' => out.push('d'),
            'è'..='ë' | 'ē'..='ě' | 'ẹ'..='ệ' => out.push('e'),
            'ĝ'..='ģ' | 'ǧ' => out.push('g'),
            'ĥ'..='ħ' => out.push('h'),
            'ì'..='ï' | 'ĩ'..='ı' | 'ǐ' | 'ỉ'..='ị' => out.push('i'),
            'ĵ' => out.push('j'),
            'ķ'..='ĸ' => out.push('k'),
            'ĺ'..='ł' => out.push('l'),
            'ñ' | 'ń'..='ŋ' => out.push('n'),
            'ò'..='ö' | 'ø' | 'ō'..='ő' | 'ơ' | 'ǒ' | 'ọ'..='ợ' => out.push('o'),
            'œ' => out.push_str("oe"),
            'ŕ'..='ř' => out.push('r'),
            'ś'..='š' | 'ș' => out.push('s'),
            'ß' => out.push_str("ss"),
            'ţ'..='ŧ' | 'ț' => out.push('t'),
            'þ' => out.push_str("th"),
            'ù'..='ü' | 'ũ'..='ų' | 'ư' | 'ǔ' | 'ụ'..='ự' => out.push('u'),
            'ŵ' => out.push('w'),
            'ý' | 'ÿ' | 'ŷ' | 'ỳ'..='ỹ' => out.push('y'),
            'ź'..='ž' => out.push('z'),
            'ά' => out.push('α'),
            'έ' => out.push('ε'),
            'ή' => out.push('η'),
            'ί' | 'ϊ' | 'ΐ' => out.push('ι'),
            'ό' => out.push('ο'),
            'ς' => out.push('σ'),
            'ύ' | 'ϋ' | 'ΰ' => out.push('υ'),
            'ώ' => out.push('ω'),
            'ё' => out.push('е'),
            'й' => out.push('и'),
            _ => out.push(c),
        }
    }
    out
}

/// The text of a bit of HTML, as Last.fm writes its biographies: no tags, no
/// "Read more" link, no licence line. Paragraphs stay.
pub fn plain_text(html: &str) -> String {
    let mut out = String::with_capacity(html.len());
    let mut rest = html;
    while let Some(i) = rest.find('<') {
        out.push_str(&rest[..i]);
        rest = &rest[i..];
        let is_tag = rest[1..].starts_with(|c: char| c.is_ascii_alphabetic() || c == '/' || c == '!');
        let Some(end) = rest.find('>').filter(|_| is_tag) else {
            out.push('<');
            rest = &rest[1..];
            continue;
        };
        let name = rest[1..end].split([' ', '/', '\n']).find(|s| !s.is_empty()).unwrap_or("").to_ascii_lowercase();
        let closes = rest[1..].starts_with('/');
        rest = &rest[end + 1..];
        match (name.as_str(), closes) {
            ("a", false) if rest.trim_start().to_lowercase().starts_with("read more") => {
                rest = rest.split_once("</a>").map_or("", |(_, after)| after.strip_prefix('.').unwrap_or(after));
            }
            ("br", _) => out.push('\n'),
            ("p", true) => out.push_str("\n\n"),
            _ => {}
        }
    }
    out.push_str(rest);
    let text = entities(&out);
    let text = text.split("User-contributed text is available under").next().unwrap_or_default();
    let mut lines: Vec<String> = Vec::new();
    for line in text.lines() {
        let line = line.split_whitespace().collect::<Vec<_>>().join(" ");
        if !line.is_empty() || lines.last().is_some_and(|l| !l.is_empty()) {
            lines.push(line);
        }
    }
    lines.join("\n").trim().to_string()
}

/// `&amp;`, `&quot;`, `&#39;` ... as characters.
fn entities(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    let mut rest = s;
    while let Some(i) = rest.find('&') {
        out.push_str(&rest[..i]);
        rest = &rest[i..];
        let known = rest.find(';').filter(|&e| e <= 8).and_then(|e| Some((entity(&rest[1..e])?, e)));
        match known {
            Some((c, e)) => {
                out.push(c);
                rest = &rest[e + 1..];
            }
            None => {
                out.push('&');
                rest = &rest[1..];
            }
        }
    }
    out.push_str(rest);
    out
}

fn entity(name: &str) -> Option<char> {
    if let Some(n) = name.strip_prefix('#') {
        let code = match n.strip_prefix(['x', 'X']) {
            Some(hex) => u32::from_str_radix(hex, 16).ok()?,
            None => n.parse().ok()?,
        };
        return char::from_u32(code);
    }
    Some(match name {
        "amp" => '&',
        "lt" => '<',
        "gt" => '>',
        "quot" => '"',
        "apos" => '\'',
        "nbsp" => ' ',
        "ndash" => '–',
        "mdash" => '—',
        "hellip" => '…',
        "lsquo" => '‘',
        "rsquo" => '’',
        "ldquo" => '“',
        "rdquo" => '”',
        _ => return None,
    })
}

/// A time (Unix ms) as Subsonic writes it: `2026-12-22T18:30:00Z`.
pub fn iso_utc(ms: u64) -> String {
    let s = ms / 1000;
    let (days, day_s) = ((s / 86_400) as i64, s % 86_400);
    // Civil date from days (Howard Hinnant's algorithm); years start in March.
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z.rem_euclid(146_097);
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let m = (5 * doy + 2) / 153;
    let day = doy - (153 * m + 2) / 5 + 1;
    let month = if m < 10 { m + 3 } else { m - 9 };
    let year = yoe + era * 400 + i64::from(month <= 2);
    format!("{year:04}-{month:02}-{day:02}T{:02}:{:02}:{:02}Z", day_s / 3600, day_s / 60 % 60, day_s % 60)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn names_fold_without_accents() {
        assert_eq!(fold(" Björk "), "bjork");
        assert_eq!(fold("Mø"), "mo");
        assert_eq!(fold("Łona"), "lona");
        assert_eq!(fold("Sigur Rós"), "sigur ros");
        assert_eq!(fold("Þeyr"), "theyr");
        assert_eq!(fold("Đen Vâu"), "den vau");
        assert_eq!(fold("Ήλιος"), fold("ΗΛΙΟΣ"));
        assert_eq!(fold("Cafe\u{301}"), "cafe"); // the accent as its own character
        assert_eq!(fold("The Low Orbits"), "the low orbits"); // articles count
    }

    #[test]
    fn biographies_lose_their_html() {
        let html = "<p>Night &amp; Ferry are a band.</p> They don&#39;t exist, 3 < 4. \
                    <a href=\"https://www.last.fm/music/x\">Read more on Last.fm</a>. \
                    User-contributed text is available under the Creative Commons By-SA License; additional terms may apply.";
        assert_eq!(plain_text(html), "Night & Ferry are a band.\n\nThey don't exist, 3 < 4.");
        assert_eq!(plain_text("One<br/>two <b>three</b> &unknown; &#x3B1;"), "One\ntwo three &unknown; α");
        assert_eq!(plain_text(" <a target='_blank' href='x'>Read more on Last.fm</a>"), "");
        assert_eq!(plain_text("cut off <a href"), "cut off <a href");
    }

    #[test]
    fn times_as_subsonic_writes_them() {
        assert_eq!(iso_utc(0), "1970-01-01T00:00:00Z");
        assert_eq!(iso_utc(951_782_400_000), "2000-02-29T00:00:00Z");
        assert_eq!(iso_utc(1_798_050_600_000), "2026-12-23T18:30:00Z");
    }
}
