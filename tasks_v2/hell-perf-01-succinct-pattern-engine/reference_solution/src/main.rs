use std::env;
use std::fs::File;
use std::io::{BufRead, BufReader, BufWriter, Read, Write};
use std::thread;

const MAGIC: &[u8; 8] = b"BABBFM01";
const OCC_INT: usize = 128;
const SA_INT: usize = 32;

fn sais(s: &[u32], k: usize) -> Vec<u32> {
    let n = s.len();
    if n == 0 { return vec![]; }
    if n == 1 { return vec![0]; }
    if n == 2 { return if s[0] < s[1] { vec![0, 1] } else { vec![1, 0] }; }
    let mut is_s = vec![false; n];
    is_s[n - 1] = true;
    for i in (0..n - 1).rev() {
        is_s[i] = if s[i] < s[i + 1] { true } else if s[i] > s[i + 1] { false } else { is_s[i + 1] };
    }
    let is_lms = |i: usize, is_s: &[bool]| -> bool { i > 0 && is_s[i] && !is_s[i - 1] };
    let mut bucket_sizes = vec![0usize; k];
    for &c in s { bucket_sizes[c as usize] += 1; }
    let mut bucket_heads = vec![0usize; k];
    let mut bucket_tails = vec![0usize; k];
    let mut sum = 0;
    for i in 0..k { bucket_heads[i] = sum; sum += bucket_sizes[i]; bucket_tails[i] = sum; }
    let induce = |sa: &mut [u32], s: &[u32], is_s: &[bool], bh: &[usize], bt: &[usize]| {
        let mut heads = bh.to_vec();
        for i in 0..sa.len() {
            let j = sa[i];
            if j != u32::MAX && j > 0 {
                let p = (j - 1) as usize;
                if !is_s[p] { let c = s[p] as usize; sa[heads[c]] = p as u32; heads[c] += 1; }
            }
        }
        let mut tails = bt.to_vec();
        for i in (0..sa.len()).rev() {
            let j = sa[i];
            if j != u32::MAX && j > 0 {
                let p = (j - 1) as usize;
                if is_s[p] { let c = s[p] as usize; tails[c] -= 1; sa[tails[c]] = p as u32; }
            }
        }
    };
    let mut sa = vec![u32::MAX; n];
    let mut tails = bucket_tails.clone();
    for i in 1..n {
        if is_lms(i, &is_s) { let c = s[i] as usize; tails[c] -= 1; sa[tails[c]] = i as u32; }
    }
    induce(&mut sa, s, &is_s, &bucket_heads, &bucket_tails);
    let mut lms_pos = Vec::new();
    for &p in &sa { if is_lms(p as usize, &is_s) { lms_pos.push(p as usize); } }
    let mut lms_names = vec![u32::MAX; n];
    let mut name = 0u32;
    if !lms_pos.is_empty() {
        lms_names[lms_pos[0]] = 0;
        for w in lms_pos.windows(2) {
            let (mut a, mut b) = (w[0], w[1]);
            let mut diff = false;
            loop {
                if s[a] != s[b] || is_s[a] != is_s[b] { diff = true; break; }
                if a != w[0] && (is_lms(a, &is_s) || is_lms(b, &is_s)) { break; }
                a += 1; b += 1;
            }
            if diff { name += 1; }
            lms_names[w[1]] = name;
        }
    }
    let mut s1 = Vec::with_capacity(lms_pos.len());
    let mut s1_pos = Vec::with_capacity(lms_pos.len());
    for i in 0..n { if lms_names[i] != u32::MAX { s1.push(lms_names[i]); s1_pos.push(i as u32); } }
    let sa1 = if (name as usize) + 1 < s1.len() {
        sais(&s1, (name as usize) + 1)
    } else {
        let mut direct = vec![0u32; s1.len()];
        for (i, &v) in s1.iter().enumerate() { direct[v as usize] = i as u32; }
        direct
    };
    sa.fill(u32::MAX);
    let mut tails = bucket_tails.clone();
    for &idx in sa1.iter().rev() {
        let p = s1_pos[idx as usize] as usize;
        let c = s[p] as usize;
        tails[c] -= 1;
        sa[tails[c]] = p as u32;
    }
    induce(&mut sa, s, &is_s, &bucket_heads, &bucket_tails);
    sa
}

#[inline]
fn c2i(b: u8) -> u8 {
    match b {
        b'A' => 0,
        b'C' => 1,
        b'G' => 2,
        b'T' => 3,
        _ => panic!("invalid symbol"),
    }
}

struct FmHalf {
    n: usize,
    c: [u32; 5],
    sp: u32,
    bwt: Vec<u64>,
    occ: Vec<[u32; 4]>,
    sa: Vec<u32>,
}

impl FmHalf {
    fn build(text: &[u8], keep_sa: bool) -> Self {
        let n = text.len() + 1;
        let mut s = Vec::with_capacity(n);
        for &b in text { s.push((c2i(b) + 1) as u32); }
        s.push(0);
        let sa_full = sais(&s, 5);
        drop(s);
        let mut cnt = [0u32; 4];
        for &b in text { cnt[c2i(b) as usize] += 1; }
        let mut c = [0u32; 5];
        c[0] = 1;
        for i in 0..4 { c[i + 1] = c[i] + cnt[i]; }
        let mut bwt = vec![0u64; (n + 31) / 32];
        let mut sp = 0u32;
        let mut occ = Vec::with_capacity((n / OCC_INT) + 1);
        let mut run = [0u32; 4];
        for (i, &sa_i) in sa_full.iter().enumerate() {
            if i % OCC_INT == 0 { occ.push(run); }
            if sa_i == 0 {
                sp = i as u32;
            } else {
                let sym = c2i(text[(sa_i - 1) as usize]);
                bwt[i >> 5] |= (sym as u64) << ((i & 31) << 1);
                run[sym as usize] += 1;
            }
        }
        let sa = if keep_sa {
            (0..n).step_by(SA_INT).map(|i| sa_full[i]).collect()
        } else {
            Vec::new()
        };
        FmHalf { n, c, sp, bwt, occ, sa }
    }

    fn write_to<W: Write>(&self, w: &mut W) {
        w.write_all(&(self.n as u32).to_le_bytes()).unwrap();
        for x in &self.c { w.write_all(&x.to_le_bytes()).unwrap(); }
        w.write_all(&self.sp.to_le_bytes()).unwrap();
        w.write_all(&(self.bwt.len() as u32).to_le_bytes()).unwrap();
        for &x in &self.bwt { w.write_all(&x.to_le_bytes()).unwrap(); }
        w.write_all(&(self.occ.len() as u32).to_le_bytes()).unwrap();
        for row in &self.occ {
            for &x in row { w.write_all(&x.to_le_bytes()).unwrap(); }
        }
        w.write_all(&(self.sa.len() as u32).to_le_bytes()).unwrap();
        for &x in &self.sa { w.write_all(&x.to_le_bytes()).unwrap(); }
    }

    fn read_from<R: Read>(r: &mut R) -> Self {
        let mut b4 = [0u8; 4];
        let mut b8 = [0u8; 8];
        r.read_exact(&mut b4).unwrap();
        let n = u32::from_le_bytes(b4) as usize;
        let mut c = [0u32; 5];
        for i in 0..5 { r.read_exact(&mut b4).unwrap(); c[i] = u32::from_le_bytes(b4); }
        r.read_exact(&mut b4).unwrap();
        let sp = u32::from_le_bytes(b4);

        r.read_exact(&mut b4).unwrap();
        let bwt_len = u32::from_le_bytes(b4) as usize;
        let mut bwt = Vec::with_capacity(bwt_len);
        for _ in 0..bwt_len { r.read_exact(&mut b8).unwrap(); bwt.push(u64::from_le_bytes(b8)); }

        r.read_exact(&mut b4).unwrap();
        let occ_len = u32::from_le_bytes(b4) as usize;
        let mut occ = Vec::with_capacity(occ_len);
        for _ in 0..occ_len {
            let mut row = [0u32; 4];
            for j in 0..4 { r.read_exact(&mut b4).unwrap(); row[j] = u32::from_le_bytes(b4); }
            occ.push(row);
        }

        r.read_exact(&mut b4).unwrap();
        let sa_len = u32::from_le_bytes(b4) as usize;
        let mut sa = Vec::with_capacity(sa_len);
        for _ in 0..sa_len { r.read_exact(&mut b4).unwrap(); sa.push(u32::from_le_bytes(b4)); }

        FmHalf { n, c, sp, bwt, occ, sa }
    }

    #[inline]
    fn bwt_sym(&self, i: usize) -> u8 {
        ((self.bwt[i >> 5] >> ((i & 31) << 1)) & 3) as u8
    }

    #[inline]
    fn rank(&self, sym: u8, pos: u32) -> u32 {
        let p = pos as usize;
        let cp = p / OCC_INT;
        let mut cnt = self.occ[cp][sym as usize];
        let start = cp * OCC_INT;
        let mut idx = start;
        let m: u64 = 0x5555_5555_5555_5555;
        let lx = if (sym & 1) == 0 { m } else { 0 };
        let hx = if (sym & 2) == 0 { m } else { 0 };
        while idx + 32 <= p {
            let w = self.bwt[idx >> 5];
            cnt += (((w & m) ^ lx) & (((w >> 1) & m) ^ hx)).count_ones();
            idx += 32;
        }
        if idx < p {
            let rem = p - idx;
            let w = self.bwt[idx >> 5];
            let vm = (1u64 << (rem << 1)) - 1;
            cnt += (((w & m) ^ lx) & (((w >> 1) & m) ^ hx) & vm).count_ones();
        }
        if sym == 0 {
            let sp = self.sp as usize;
            if sp >= start && sp < p { cnt -= 1; }
        }
        cnt
    }

    #[inline]
    fn step(&self, sym: u8, l: u32, r: u32) -> (u32, u32) {
        let b = self.c[sym as usize];
        (b + self.rank(sym, l), b + self.rank(sym, r))
    }

    fn locate(&self, mut i: u32) -> u32 {
        let mut steps = 0u32;
        while (i as usize) % SA_INT != 0 {
            if i == self.sp { return steps; }
            let sym = self.bwt_sym(i as usize);
            i = self.c[sym as usize] + self.rank(sym, i);
            steps += 1;
        }
        let pos = self.sa[(i as usize) / SA_INT] + steps;
        if pos as usize >= self.n { pos - self.n as u32 } else { pos }
    }

    fn exact(&self, pat: &[u8]) -> (u32, u32) {
        let (mut l, mut r) = (0u32, self.n as u32);
        for &b in pat.iter().rev() {
            let (nl, nr) = self.step(c2i(b), l, r);
            l = nl; r = nr;
            if l >= r { return (0, 0); }
        }
        (l, r)
    }

    fn compute_d(&self, pat: &[u8], d: &mut Vec<u8>) {
        d.clear();
        let (mut z, mut l, mut r) = (0u8, 0u32, self.n as u32);
        for &b in pat {
            let (nl, nr) = self.step(c2i(b), l, r);
            if nl >= nr { z += 1; l = 0; r = self.n as u32; } else { l = nl; r = nr; }
            d.push(z);
        }
    }

    fn ham(&self, pat: &[u8], idx: isize, l: u32, r: u32, rem: u8, d: &[u8], out: &mut Vec<(u32, u32)>) {
        if l >= r { return; }
        if idx < 0 { out.push((l, r)); return; }
        let ui = idx as usize;
        if rem < d[ui] { return; }
        let ps = c2i(pat[ui]);
        let (nl, nr) = self.step(ps, l, r);
        if nl < nr { self.ham(pat, idx - 1, nl, nr, rem, d, out); }
        if rem > 0 {
            for c in 0u8..4 {
                if c == ps { continue; }
                let (nl, nr) = self.step(c, l, r);
                if nl < nr { self.ham(pat, idx - 1, nl, nr, rem - 1, d, out); }
            }
        }
    }

    fn edit(&self, pat: &[u8], idx: isize, l: u32, r: u32, rem: u8, d: &[u8], out: &mut Vec<(u32, u32)>) {
        if l >= r { return; }
        if idx < 0 {
            out.push((l, r));
            if rem > 0 {
                for c in 0u8..4 {
                    let (nl, nr) = self.step(c, l, r);
                    if nl < nr { self.edit(pat, -1, nl, nr, rem - 1, d, out); }
                }
            }
            return;
        }
        let ui = idx as usize;
        if rem < d[ui] { return; }
        let ps = c2i(pat[ui]);
        let (nl, nr) = self.step(ps, l, r);
        if nl < nr { self.edit(pat, idx - 1, nl, nr, rem, d, out); }
        if rem > 0 {
            self.edit(pat, idx - 1, l, r, rem - 1, d, out);
            let allow_ins = ui + 1 < pat.len();
            for c in 0u8..4 {
                let (nl, nr) = self.step(c, l, r);
                if nl < nr {
                    if c != ps { self.edit(pat, idx - 1, nl, nr, rem - 1, d, out); }
                    if allow_ins { self.edit(pat, idx, nl, nr, rem - 1, d, out); }
                }
            }
        }
    }
}

enum Query {
    Exact(Vec<u8>),
    Hamming(u8, Vec<u8>),
    Edit(u8, Vec<u8>),
}

fn eval_query(fwd: &FmHalf, rev: &FmHalf, q: &Query, d: &mut Vec<u8>, iv: &mut Vec<(u32, u32)>, pos_buf: &mut Vec<u32>) -> (u64, u64) {
    let text_len = fwd.n - 1;
    iv.clear();
    pos_buf.clear();
    match q {
        Query::Exact(pat) => {
            if pat.len() > text_len { return (0, 0); }
            let (l, r) = fwd.exact(pat);
            let mut sum = 0u64;
            for j in l..r { sum += fwd.locate(j) as u64; }
            ((r - l) as u64, sum)
        }
        Query::Hamming(k, pat) => {
            if pat.len() > text_len { return (0, 0); }
            rev.compute_d(pat, d);
            fwd.ham(pat, pat.len() as isize - 1, 0, fwd.n as u32, *k, d, iv);
            let max_pos = (text_len - pat.len()) as u32;
            for &(l, r) in iv.iter() {
                for j in l..r {
                    let p = fwd.locate(j);
                    if p <= max_pos { pos_buf.push(p); }
                }
            }
            pos_buf.sort_unstable();
            pos_buf.dedup();
            let sum: u64 = pos_buf.iter().map(|&x| x as u64).sum();
            (pos_buf.len() as u64, sum)
        }
        Query::Edit(k, pat) => {
            rev.compute_d(pat, d);
            fwd.edit(pat, pat.len() as isize - 1, 0, fwd.n as u32, *k, d, iv);
            for &(l, r) in iv.iter() {
                for j in l..r {
                    let p = fwd.locate(j);
                    if (p as usize) < text_len { pos_buf.push(p); }
                }
            }
            pos_buf.sort_unstable();
            pos_buf.dedup();
            let sum: u64 = pos_buf.iter().map(|&x| x as u64).sum();
            (pos_buf.len() as u64, sum)
        }
    }
}

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() < 4 { std::process::exit(2); }
    match args[1].as_str() {
        "build" => {
            let text = std::fs::read(&args[2]).expect("read corpus");
            let rev_text: Vec<u8> = text.iter().rev().copied().collect();
            let (fwd, rev) = thread::scope(|s| {
                let h1 = s.spawn(|| FmHalf::build(&text, true));
                let h2 = s.spawn(|| FmHalf::build(&rev_text, false));
                (h1.join().unwrap(), h2.join().unwrap())
            });
            let f = File::create(&args[3]).expect("create index");
            let mut w = BufWriter::new(f);
            w.write_all(MAGIC).unwrap();
            fwd.write_to(&mut w);
            rev.write_to(&mut w);
            w.flush().unwrap();
        }
        "query" => {
            let f = File::open(&args[2]).expect("open index");
            let mut r = BufReader::with_capacity(64 * 1024, f);
            let mut magic = [0u8; 8];
            r.read_exact(&mut magic).unwrap();
            assert_eq!(&magic, MAGIC);
            let fwd = FmHalf::read_from(&mut r);
            let rev = FmHalf::read_from(&mut r);
            drop(r);

            let qf = File::open(&args[3]).expect("open queries");
            let mut queries = Vec::new();
            for line in BufReader::new(qf).lines() {
                let l = line.unwrap();
                let s = l.trim();
                if s.is_empty() { continue; }
                let parts: Vec<&str> = s.split_whitespace().collect();
                match parts[0] {
                    "EXACT" => queries.push(Query::Exact(parts[1].as_bytes().to_vec())),
                    "HAMMING" => queries.push(Query::Hamming(parts[1].parse().unwrap(), parts[2].as_bytes().to_vec())),
                    "EDIT" => queries.push(Query::Edit(parts[1].parse().unwrap(), parts[2].as_bytes().to_vec())),
                    _ => panic!("unknown op"),
                }
            }

            let num_threads = thread::available_parallelism().map(|n| n.get()).unwrap_or(1).min(4).max(1);
            let mut results = vec![(0u64, 0u64); queries.len()];
            if queries.len() < 32 || num_threads == 1 {
                let (mut d, mut iv, mut pb) = (Vec::new(), Vec::new(), Vec::new());
                for (i, q) in queries.iter().enumerate() {
                    results[i] = eval_query(&fwd, &rev, q, &mut d, &mut iv, &mut pb);
                }
            } else {
                let chunk = (queries.len() + num_threads - 1) / num_threads;
                let fwd_ref = &fwd;
                let rev_ref = &rev;
                let q_ref = &queries;
                thread::scope(|s| {
                    for (t_idx, res_chunk) in results.chunks_mut(chunk).enumerate() {
                        let start = t_idx * chunk;
                        s.spawn(move || {
                            let (mut d, mut iv, mut pb) = (Vec::new(), Vec::new(), Vec::new());
                            for (offset, slot) in res_chunk.iter_mut().enumerate() {
                                *slot = eval_query(fwd_ref, rev_ref, &q_ref[start + offset], &mut d, &mut iv, &mut pb);
                            }
                        });
                    }
                });
            }

            let of = File::create(&args[4]).expect("create out");
            let mut out = BufWriter::new(of);
            for (cnt, sum) in results {
                writeln!(out, "{} {}", cnt, sum).unwrap();
            }
            out.flush().unwrap();
        }
        _ => std::process::exit(2),
    }
}
