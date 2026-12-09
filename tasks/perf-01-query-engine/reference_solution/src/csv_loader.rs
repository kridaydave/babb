use std::fs::File;
use std::io::{BufRead, BufReader};
use std::path::Path;

#[inline]
pub fn parse_csv_line_into(line: &str, out: &mut Vec<String>) {
    out.clear();
    let bytes = line.as_bytes();
    if !bytes.contains(&b'"') {
        for part in line.split(',') {
            out.push(part.to_string());
        }
        return;
    }
    let mut cur = String::new();
    let mut in_quotes = false;
    let mut chars = line.chars().peekable();
    while let Some(c) = chars.next() {
        if in_quotes {
            if c == '"' {
                if chars.peek() == Some(&'"') {
                    chars.next();
                    cur.push('"');
                } else {
                    in_quotes = false;
                }
            } else {
                cur.push(c);
            }
        } else if c == '"' {
            in_quotes = true;
        } else if c == ',' {
            out.push(std::mem::take(&mut cur));
        } else {
            cur.push(c);
        }
    }
    out.push(cur);
}

pub fn load_header_indices(path: &Path) -> std::io::Result<(BufReader<File>, Vec<String>)> {
    let file = File::open(path)?;
    let mut reader = BufReader::with_capacity(256 * 1024, file);
    let mut header_line = String::new();
    let n = reader.read_line(&mut header_line)?;
    if n == 0 {
        return Ok((reader, Vec::new()));
    }
    let trimmed = header_line.trim_end_matches(&['\r', '\n'][..]);
    let mut headers = Vec::new();
    parse_csv_line_into(trimmed, &mut headers);
    Ok((reader, headers))
}
