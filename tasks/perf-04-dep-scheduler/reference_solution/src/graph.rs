use std::collections::HashMap;
use std::fs::File;
use std::io::{BufRead, BufReader};
use std::path::Path;

#[derive(Debug, Clone)]
pub struct BuildGraph {
    pub id_map: HashMap<String, u32>,
    pub costs: Vec<u64>,
    pub fwd_offsets: Vec<u32>,
    pub fwd_targets: Vec<u32>,
    pub rev_offsets: Vec<u32>,
    pub rev_targets: Vec<u32>,
}

impl BuildGraph {
    pub fn load(nodes_path: &Path, edges_path: &Path) -> std::io::Result<Self> {
        let mut id_map: HashMap<String, u32> = HashMap::with_capacity(8_192);
        let mut costs: Vec<u64> = Vec::with_capacity(8_192);

        let mut reader = BufReader::with_capacity(256 * 1024, File::open(nodes_path)?);
        let mut line = String::with_capacity(128);
        loop {
            line.clear();
            if reader.read_line(&mut line)? == 0 {
                break;
            }
            let trimmed = line.trim_end_matches(&['\r', '\n'][..]);
            if trimmed.trim().is_empty() {
                continue;
            }
            if let Some((name, ms_str)) = trimmed.split_once('\t') {
                let ms: u64 = ms_str.split('\t').next().unwrap_or("0").parse().unwrap_or(0);
                if let Some(&idx) = id_map.get(name) {
                    costs[idx as usize] = ms;
                } else {
                    let idx = costs.len() as u32;
                    id_map.insert(name.to_string(), idx);
                    costs.push(ms);
                }
            }
        }

        let n = costs.len();
        let mut raw_edges: Vec<(u32, u32)> = Vec::with_capacity(n * 4);
        let mut fwd_deg = vec![0u32; n];
        let mut rev_deg = vec![0u32; n];

        let mut er = BufReader::with_capacity(256 * 1024, File::open(edges_path)?);
        loop {
            line.clear();
            if er.read_line(&mut line)? == 0 {
                break;
            }
            let trimmed = line.trim_end_matches(&['\r', '\n'][..]);
            if trimmed.trim().is_empty() {
                continue;
            }
            if let Some((a, rest)) = trimmed.split_once('\t') {
                let b = rest.split('\t').next().unwrap_or("");
                if let (Some(&u), Some(&v)) = (id_map.get(a), id_map.get(b)) {
                    raw_edges.push((u, v));
                    fwd_deg[u as usize] += 1;
                    rev_deg[v as usize] += 1;
                }
            }
        }

        let mut fwd_offsets = vec![0u32; n + 1];
        let mut rev_offsets = vec![0u32; n + 1];
        for i in 0..n {
            fwd_offsets[i + 1] = fwd_offsets[i] + fwd_deg[i];
            rev_offsets[i + 1] = rev_offsets[i] + rev_deg[i];
        }
        let m = raw_edges.len();
        let mut fwd_targets = vec![0u32; m];
        let mut rev_targets = vec![0u32; m];
        let mut fwd_cur = fwd_offsets[..n].to_vec();
        let mut rev_cur = rev_offsets[..n].to_vec();
        for (u, v) in raw_edges {
            let fi = fwd_cur[u as usize] as usize;
            fwd_targets[fi] = v;
            fwd_cur[u as usize] += 1;
            let ri = rev_cur[v as usize] as usize;
            rev_targets[ri] = u;
            rev_cur[v as usize] += 1;
        }

        Ok(Self { id_map, costs, fwd_offsets, fwd_targets, rev_offsets, rev_targets })
    }
}
