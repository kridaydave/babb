use crate::csv_loader::{load_header_indices, parse_csv_line_into};
use std::collections::HashMap;
use std::io::BufRead;
use std::path::Path;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct GroupSummary {
    pub region: String,
    pub tier: String,
    pub order_count: u64,
    pub total_cents: i64,
    pub max_cents: i64,
}

#[inline]
fn split_unquoted_field(bytes: &[u8], target_idx: usize) -> Option<&[u8]> {
    let mut idx = 0;
    let mut start = 0;
    for (i, &b) in bytes.iter().enumerate() {
        if b == b',' {
            if idx == target_idx {
                return Some(&bytes[start..i]);
            }
            idx += 1;
            start = i + 1;
        }
    }
    if idx == target_idx {
        Some(&bytes[start..])
    } else {
        None
    }
}

#[inline]
fn parse_i64_fast(bytes: &[u8]) -> Option<i64> {
    if bytes.is_empty() {
        return None;
    }
    let (neg, slice) = if bytes[0] == b'-' {
        (true, &bytes[1..])
    } else {
        (false, bytes)
    };
    if slice.is_empty() {
        return None;
    }
    let mut val: i64 = 0;
    for &b in slice {
        if !b.is_ascii_digit() {
            return None;
        }
        val = val.checked_mul(10)?.checked_add((b - b'0') as i64)?;
    }
    Some(if neg { -val } else { val })
}

pub fn run_query(
    customers_path: &Path,
    orders_path: &Path,
    min_amount_cents: i64,
) -> std::io::Result<Vec<GroupSummary>> {
    let (mut c_reader, c_headers) = load_header_indices(customers_path)?;
    if c_headers.is_empty() {
        return Ok(Vec::new());
    }
    let idx_cid = c_headers.iter().position(|h| h == "customer_id");
    let idx_region = c_headers.iter().position(|h| h == "region");
    let idx_tier = c_headers.iter().position(|h| h == "tier");
    let idx_active = c_headers.iter().position(|h| h == "active");
    let (Some(idx_cid), Some(idx_region), Some(idx_tier), Some(idx_active)) =
        (idx_cid, idx_region, idx_tier, idx_active)
    else {
        return Ok(Vec::new());
    };

    let mut group_intern: HashMap<(String, String), u32> = HashMap::new();
    let mut group_names: Vec<(String, String)> = Vec::new();
    let mut active_customers: HashMap<Box<[u8]>, Option<u32>> = HashMap::with_capacity(16_384);

    let mut line = String::with_capacity(256);
    let mut scratch: Vec<String> = Vec::with_capacity(c_headers.len());
    loop {
        line.clear();
        if c_reader.read_line(&mut line)? == 0 {
            break;
        }
        let trimmed = line.trim_end_matches(&['\r', '\n'][..]);
        if trimmed.trim().is_empty() {
            continue;
        }
        parse_csv_line_into(trimmed, &mut scratch);
        let cid = match scratch.get(idx_cid) {
            Some(s) => s.as_bytes(),
            None => continue,
        };
        if active_customers.contains_key(cid) {
            continue;
        }
        let is_active = scratch.get(idx_active).map(|s| s.as_str()) == Some("true");
        if !is_active {
            active_customers.insert(cid.to_vec().into_boxed_slice(), None);
            continue;
        }
        let region = scratch.get(idx_region).cloned().unwrap_or_default();
        let tier = scratch.get(idx_tier).cloned().unwrap_or_default();
        let gid = match group_intern.get(&(region.clone(), tier.clone())) {
            Some(&id) => id,
            None => {
                let id = group_names.len() as u32;
                group_intern.insert((region.clone(), tier.clone()), id);
                group_names.push((region, tier));
                id
            }
        };
        active_customers.insert(cid.to_vec().into_boxed_slice(), Some(gid));
    }

    let (mut o_reader, o_headers) = load_header_indices(orders_path)?;
    if o_headers.is_empty() {
        return Ok(Vec::new());
    }
    let Some(o_cid) = o_headers.iter().position(|h| h == "customer_id") else {
        return Ok(Vec::new());
    };
    let Some(o_status) = o_headers.iter().position(|h| h == "status") else {
        return Ok(Vec::new());
    };
    let Some(o_amount) = o_headers.iter().position(|h| h == "amount_cents") else {
        return Ok(Vec::new());
    };

    let mut aggs: Vec<(u64, i64, i64)> = vec![(0, 0, i64::MIN); group_names.len()];
    let mut buf: Vec<u8> = Vec::with_capacity(256);
    loop {
        buf.clear();
        if o_reader.read_until(b'\n', &mut buf)? == 0 {
            break;
        }
        while matches!(buf.last(), Some(b'\n' | b'\r')) {
            buf.pop();
        }
        if buf.is_empty() {
            continue;
        }
        if !buf.contains(&b'"') {
            let status = match split_unquoted_field(&buf, o_status) {
                Some(s) => s,
                None => continue,
            };
            if status != b"completed" && status != b"settled" {
                continue;
            }
            let amount = split_unquoted_field(&buf, o_amount)
                .and_then(parse_i64_fast)
                .unwrap_or(0);
            if amount < min_amount_cents {
                continue;
            }
            let cid = match split_unquoted_field(&buf, o_cid) {
                Some(c) => c,
                None => continue,
            };
            if let Some(Some(gid)) = active_customers.get(cid) {
                let slot = &mut aggs[*gid as usize];
                slot.0 += 1;
                slot.1 += amount;
                if amount > slot.2 {
                    slot.2 = amount;
                }
            }
        } else if let Ok(s) = std::str::from_utf8(&buf) {
            if s.trim().is_empty() {
                continue;
            }
            parse_csv_line_into(s, &mut scratch);
            let status = scratch.get(o_status).map(|x| x.as_str()).unwrap_or("");
            if status != "completed" && status != "settled" {
                continue;
            }
            let amount = scratch
                .get(o_amount)
                .and_then(|x| x.parse::<i64>().ok())
                .unwrap_or(0);
            if amount < min_amount_cents {
                continue;
            }
            let cid = match scratch.get(o_cid) {
                Some(c) => c.as_bytes(),
                None => continue,
            };
            if let Some(Some(gid)) = active_customers.get(cid) {
                let slot = &mut aggs[*gid as usize];
                slot.0 += 1;
                slot.1 += amount;
                if amount > slot.2 {
                    slot.2 = amount;
                }
            }
        }
    }

    let mut out: Vec<GroupSummary> = group_names
        .into_iter()
        .zip(aggs)
        .filter(|(_, (cnt, _, _))| *cnt > 0)
        .map(|((region, tier), (order_count, total_cents, max_cents))| GroupSummary {
            region,
            tier,
            order_count,
            total_cents,
            max_cents,
        })
        .collect();

    out.sort_by(|a, b| {
        b.total_cents
            .cmp(&a.total_cents)
            .then_with(|| a.region.cmp(&b.region))
            .then_with(|| a.tier.cmp(&b.tier))
    });
    Ok(out)
}
