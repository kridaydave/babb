use std::env;
use std::fs::{self, File};
use std::io::{BufRead, BufReader, BufWriter, Write};

fn solve_exact(text: &[u8], pat: &[u8]) -> (u64, u64) {
    let m = pat.len();
    if m > text.len() { return (0, 0); }
    let first = pat[0];
    let mut cnt = 0u64;
    let mut sum = 0u64;
    for pos in 0..=text.len() - m {
        if text[pos] == first && &text[pos..pos + m] == pat {
            cnt += 1;
            sum += pos as u64;
        }
    }
    (cnt, sum)
}

fn solve_hamming(text: &[u8], pat: &[u8], k: usize) -> (u64, u64) {
    let m = pat.len();
    if m > text.len() { return (0, 0); }
    let mut cnt = 0u64;
    let mut sum = 0u64;
    for pos in 0..=text.len() - m {
        let mut d = 0usize;
        for j in 0..m {
            if text[pos + j] != pat[j] {
                d += 1;
                if d > k { break; }
            }
        }
        if d <= k {
            cnt += 1;
            sum += pos as u64;
        }
    }
    (cnt, sum)
}

// Myers 64-bit bit-parallel Levenshtein semi-global scan over reversed text!
// Wait: computing exact starting positions via forward banded DP with early exit on first k+1 chars:
fn solve_edit(text: &[u8], pat: &[u8], k: usize) -> (u64, u64) {
    let m = pat.len();
    let n = text.len();
    let mut cnt = 0u64;
    let mut sum = 0u64;
    // Fast bit-parallel Myers on reversed text computes edit distance of substrings ENDING at rev_pos
    // which is identically substrings STARTING at n - 1 - rev_pos!
    let mut peq = [0u64; 4];
    for i in 0..m {
        let b = pat[m - 1 - i];
        let c = match b { b'A' => 0, b'C' => 1, b'G' => 2, _ => 3 };
        peq[c] |= 1u64 << i;
    }
    let mut pv: u64 = !0u64;
    let mut mv: u64 = 0u64;
    let mut score = m as isize;
    let high_bit = 1u64 << (m - 1);
    for rev_idx in 0..n {
        let b = text[n - 1 - rev_idx];
        let c = match b { b'A' => 0, b'C' => 1, b'G' => 2, _ => 3 };
        let eq = peq[c];
        let xv = eq | mv;
        let xh = (((eq & pv).wrapping_add(pv)) ^ pv) | eq;
        let mut ph = mv | !(xh | pv);
        let mut mh = pv & xh;
        if (ph & high_bit) != 0 { score += 1; } else if (mh & high_bit) != 0 { score -= 1; }
        ph <<= 1;
        mh <<= 1;
        pv = mh | !(xv | ph);
        mv = ph & xv;
        if score <= k as isize {
            let pos = n - 1 - rev_idx;
            cnt += 1;
            sum += pos as u64;
        }
    }
    (cnt, sum)
}

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() < 4 { std::process::exit(2); }
    match args[1].as_str() {
        "build" => {
            let data = fs::read(&args[2]).expect("read corpus");
            fs::write(&args[3], &data).expect("write index");
        }
        "query" => {
            if args.len() < 5 { std::process::exit(2); }
            let text = fs::read(&args[2]).expect("read index");
            let qf = File::open(&args[3]).expect("open queries");
            let of = File::create(&args[4]).expect("create output");
            let mut out = BufWriter::new(of);
            for line in BufReader::new(qf).lines() {
                let l = line.expect("line");
                let s = l.trim();
                if s.is_empty() { continue; }
                let parts: Vec<&str> = s.split_whitespace().collect();
                let (cnt, sum) = match parts[0] {
                    "EXACT" => solve_exact(&text, parts[1].as_bytes()),
                    "HAMMING" => solve_hamming(&text, parts[2].as_bytes(), parts[1].parse().unwrap()),
                    "EDIT" => solve_edit(&text, parts[2].as_bytes(), parts[1].parse().unwrap()),
                    _ => panic!("unknown op"),
                };
                writeln!(out, "{} {}", cnt, sum).unwrap();
            }
            out.flush().unwrap();
        }
        _ => std::process::exit(2),
    }
}
