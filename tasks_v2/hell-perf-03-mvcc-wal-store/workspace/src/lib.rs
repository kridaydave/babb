use std::collections::{BTreeMap, HashMap, HashSet};
use std::fs::{self, File, OpenOptions};
use std::io::{self, Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};
use std::sync::Mutex;

pub type TxId = u64;

#[derive(Debug, PartialEq, Eq)]
pub enum StoreError {
    InvalidTx,
    Conflict,
    Io(String),
}

impl From<io::Error> for StoreError {
    fn from(e: io::Error) -> Self {
        StoreError::Io(e.to_string())
    }
}

#[derive(Clone)]
struct Version {
    commit_ts: u64,
    value: Option<Vec<u8>>,
}

struct TxState {
    read_ts: u64,
    start_seq: u64,
    writes: BTreeMap<String, Option<Vec<u8>>>,
    point_reads: HashSet<String>,
    range_reads: Vec<(String, String)>,
    in_conflict: bool,
    out_conflict: bool,
}

struct CommittedSsi {
    id: TxId,
    read_ts: u64,
    commit_ts: u64,
    commit_seq: u64,
    point_reads: HashSet<String>,
    range_reads: Vec<(String, String)>,
    writes: HashSet<String>,
    in_conflict: bool,
    out_conflict: bool,
}

fn reads_overlap_key(points: &HashSet<String>, ranges: &[(String, String)], key: &str) -> bool {
    if points.contains(key) {
        return true;
    }
    for (s, e) in ranges {
        if key >= s.as_str() && key < e.as_str() {
            return true;
        }
    }
    false
}

fn reads_overlap_writes(points: &HashSet<String>, ranges: &[(String, String)], writes: &HashSet<String>) -> bool {
    for k in writes {
        if reads_overlap_key(points, ranges, k) {
            return true;
        }
    }
    false
}

struct Inner {
    wal_path: PathBuf,
    wal_file: File,
    commit_ts: u64,
    seq: u64,
    next_tx: u64,
    data: BTreeMap<String, Vec<Version>>,
    active: HashMap<TxId, TxState>,
    committed_ssi: Vec<CommittedSsi>,
}

pub struct MvccStore {
    inner: Mutex<Inner>,
}

pub fn crc32c(data: &[u8]) -> u32 {
    let mut crc: u32 = 0xFFFF_FFFF;
    for &b in data {
        crc ^= b as u32;
        for _ in 0..8 {
            if (crc & 1) != 0 {
                crc = (crc >> 1) ^ 0x82F6_3B78;
            } else {
                crc >>= 1;
            }
        }
    }
    !crc
}

fn encode_frame(commit_ts: u64, writes: &BTreeMap<String, Option<Vec<u8>>>) -> Vec<u8> {
    let mut payload = Vec::new();
    payload.extend_from_slice(&commit_ts.to_le_bytes());
    payload.extend_from_slice(&(writes.len() as u32).to_le_bytes());
    for (k, v) in writes {
        match v {
            Some(bytes) => {
                payload.push(1);
                payload.extend_from_slice(&(k.len() as u32).to_le_bytes());
                payload.extend_from_slice(k.as_bytes());
                payload.extend_from_slice(&(bytes.len() as u32).to_le_bytes());
                payload.extend_from_slice(bytes);
            }
            None => {
                payload.push(0);
                payload.extend_from_slice(&(k.len() as u32).to_le_bytes());
                payload.extend_from_slice(k.as_bytes());
                payload.extend_from_slice(&0u32.to_le_bytes());
            }
        }
    }
    let crc = crc32c(&payload);
    let mut frame = Vec::with_capacity(12 + payload.len());
    frame.extend_from_slice(b"MWAL");
    frame.extend_from_slice(&(payload.len() as u32).to_le_bytes());
    frame.extend_from_slice(&payload);
    frame.extend_from_slice(&crc.to_le_bytes());
    frame
}

fn decode_all_valid_frames(buf: &[u8]) -> (Vec<(u64, Vec<(String, Option<Vec<u8>>)>)>, usize) {
    let mut pos = 0usize;
    let mut out = Vec::new();
    while pos + 12 <= buf.len() {
        if &buf[pos..pos + 4] != b"MWAL" { break; }
        let plen = u32::from_le_bytes(buf[pos + 4..pos + 8].try_into().unwrap()) as usize;
        let end = match pos.checked_add(8).and_then(|x| x.checked_add(plen)).and_then(|x| x.checked_add(4)) {
            Some(e) if e <= buf.len() => e,
            _ => break,
        };
        let payload = &buf[pos + 8..pos + 8 + plen];
        let expected_crc = u32::from_le_bytes(buf[pos + 8 + plen..end].try_into().unwrap());
        if crc32c(payload) != expected_crc { break; }
        if plen < 12 { break; }
        let cts = u64::from_le_bytes(payload[0..8].try_into().unwrap());
        let nops = u32::from_le_bytes(payload[8..12].try_into().unwrap()) as usize;
        let mut p = 12usize;
        let mut ops = Vec::with_capacity(nops.min(1024));
        let mut ok = true;
        for _ in 0..nops {
            if p + 5 > plen { ok = false; break; }
            let kind = payload[p]; p += 1;
            let klen = u32::from_le_bytes(payload[p..p + 4].try_into().unwrap()) as usize; p += 4;
            if p + klen + 4 > plen { ok = false; break; }
            let key = match String::from_utf8(payload[p..p + klen].to_vec()) { Ok(s) => s, Err(_) => { ok = false; break; } };
            p += klen;
            let vlen = u32::from_le_bytes(payload[p..p + 4].try_into().unwrap()) as usize; p += 4;
            if p + vlen > plen { ok = false; break; }
            let val = if kind == 1 { Some(payload[p..p + vlen].to_vec()) } else { None };
            p += vlen;
            ops.push((key, val));
        }
        if !ok || p != plen { break; }
        out.push((cts, ops));
        pos = end;
    }
    (out, pos)
}

impl MvccStore {
    pub fn open(wal_path: &Path) -> io::Result<Self> {
        let mut f = OpenOptions::new().create(true).read(true).write(true).open(wal_path)?;
        let mut buf = Vec::new();
        f.read_to_end(&mut buf)?;
        let (frames, valid_len) = decode_all_valid_frames(&buf);
        if valid_len < buf.len() {
            f.set_len(valid_len as u64)?;
            f.sync_data()?;
        }
        f.seek(SeekFrom::End(0))?;
        let mut data: BTreeMap<String, Vec<Version>> = BTreeMap::new();
        let mut max_ts = 0u64;
        for (cts, ops) in frames {
            if cts > max_ts { max_ts = cts; }
            for (k, v) in ops {
                data.entry(k).or_default().push(Version { commit_ts: cts, value: v });
            }
        }
        Ok(MvccStore {
            inner: Mutex::new(Inner {
                wal_path: wal_path.to_path_buf(),
                wal_file: f,
                commit_ts: max_ts,
                seq: max_ts,
                next_tx: 1,
                data,
                active: HashMap::new(),
                committed_ssi: Vec::new(),
            }),
        })
    }

    pub fn begin(&self) -> TxId {
        let mut g = self.inner.lock().unwrap();
        let id = g.next_tx;
        g.next_tx += 1;
        g.seq += 1;
        let rts = g.commit_ts;
        let sseq = g.seq;
        g.active.insert(id, TxState {
            read_ts: rts,
            start_seq: sseq,
            writes: BTreeMap::new(),
            point_reads: HashSet::new(),
            range_reads: Vec::new(),
            in_conflict: false,
            out_conflict: false,
        });
        id
    }

    fn visible_version<'a>(versions: &'a [Version], read_ts: u64) -> Option<&'a [u8]> {
        for v in versions.iter().rev() {
            if v.commit_ts <= read_ts {
                return v.value.as_deref();
            }
        }
        None
    }

    pub fn get(&self, tx: TxId, key: &str) -> Result<Option<Vec<u8>>, StoreError> {
        let mut g = self.inner.lock().unwrap();
        let (rts, own) = {
            let st = g.active.get_mut(&tx).ok_or(StoreError::InvalidTx)?;
            st.point_reads.insert(key.to_string());
            (st.read_ts, st.writes.get(key).cloned())
        };
        if let Some(ov) = own { return Ok(ov); }
        Ok(g.data.get(key).and_then(|vs| Self::visible_version(vs, rts)).map(|s| s.to_vec()))
    }

    pub fn scan(&self, tx: TxId, start_incl: &str, end_excl: &str) -> Result<Vec<(String, Vec<u8>)>, StoreError> {
        let mut g = self.inner.lock().unwrap();
        let (rts, own_writes) = {
            let st = g.active.get_mut(&tx).ok_or(StoreError::InvalidTx)?;
            st.range_reads.push((start_incl.to_string(), end_excl.to_string()));
            (st.read_ts, st.writes.clone())
        };
        let mut merged: BTreeMap<String, Vec<u8>> = BTreeMap::new();
        if start_incl < end_excl {
            for (k, vs) in g.data.range(start_incl.to_string()..end_excl.to_string()) {
                if let Some(val) = Self::visible_version(vs, rts) {
                    merged.insert(k.clone(), val.to_vec());
                }
            }
            for (k, v) in own_writes.range(start_incl.to_string()..end_excl.to_string()) {
                match v {
                    Some(bytes) => { merged.insert(k.clone(), bytes.clone()); }
                    None => { merged.remove(k); }
                }
            }
        }
        Ok(merged.into_iter().collect())
    }

    pub fn put(&self, tx: TxId, key: String, value: Vec<u8>) -> Result<(), StoreError> {
        let mut g = self.inner.lock().unwrap();
        let st = g.active.get_mut(&tx).ok_or(StoreError::InvalidTx)?;
        st.writes.insert(key, Some(value));
        Ok(())
    }

    pub fn delete(&self, tx: TxId, key: String) -> Result<(), StoreError> {
        let mut g = self.inner.lock().unwrap();
        let st = g.active.get_mut(&tx).ok_or(StoreError::InvalidTx)?;
        st.writes.insert(key, None);
        Ok(())
    }

    pub fn abort(&self, tx: TxId) {
        let mut g = self.inner.lock().unwrap();
        g.active.remove(&tx);
        Self::gc_ssi(&mut g);
    }

    fn gc_ssi(g: &mut Inner) {
        let min_active_seq = g.active.values().map(|t| t.start_seq).min().unwrap_or(u64::MAX);
        g.committed_ssi.retain(|c| c.commit_seq >= min_active_seq);
    }

    fn do_commit(&self, tx: TxId, serializable: bool) -> Result<u64, StoreError> {
        let mut g = self.inner.lock().unwrap();
        let mut st = g.active.remove(&tx).ok_or(StoreError::InvalidTx)?;

        // First-committer-wins on write-set
        for k in st.writes.keys() {
            if let Some(vs) = g.data.get(k) {
                if let Some(last) = vs.last() {
                    if last.commit_ts > st.read_ts {
                        Self::gc_ssi(&mut g);
                        return Err(StoreError::Conflict);
                    }
                }
            }
        }

        let write_keys: HashSet<String> = st.writes.keys().cloned().collect();
        let has_writes = !write_keys.is_empty();

        // True Cahill SSI rw-antidependency validation
        if serializable {
            let mut my_in = st.in_conflict;
            let mut my_out = st.out_conflict;
            let mut out_targets: Vec<usize> = Vec::new(); // indices in committed_ssi getting in_conflict
            let mut in_sources_committed: Vec<usize> = Vec::new(); // indices in committed_ssi getting out_conflict

            // 1. Outgoing rw-edges: st --rw--> other (other already committed with commit_ts > st.read_ts)
            for (idx, other) in g.committed_ssi.iter().enumerate() {
                if other.commit_ts > st.read_ts && !other.writes.is_empty() {
                    if reads_overlap_writes(&st.point_reads, &st.range_reads, &other.writes) {
                        if other.out_conflict {
                            // Dangerous structure: st --rw--> other --rw--> T3
                            Self::gc_ssi(&mut g);
                            return Err(StoreError::Conflict);
                        }
                        my_out = true;
                        out_targets.push(idx);
                    }
                }
            }

            // 2. Incoming rw-edges: other --rw--> st (only if st writes)
            if has_writes {
                for (idx, other) in g.committed_ssi.iter().enumerate() {
                    // Concurrent: st started before other committed
                    if st.start_seq < other.commit_seq {
                        if reads_overlap_writes(&other.point_reads, &other.range_reads, &write_keys) {
                            if other.in_conflict {
                                // Dangerous structure: T0 --rw--> other --rw--> st
                                Self::gc_ssi(&mut g);
                                return Err(StoreError::Conflict);
                            }
                            my_in = true;
                            in_sources_committed.push(idx);
                        }
                    }
                }
                for other in g.active.values() {
                    if reads_overlap_writes(&other.point_reads, &other.range_reads, &write_keys) {
                        my_in = true;
                    }
                }
            }

            if my_in && my_out {
                // Dangerous structure: T_in --rw--> st --rw--> T_out
                Self::gc_ssi(&mut g);
                return Err(StoreError::Conflict);
            }

            // Apply conflict flags!
            st.in_conflict = my_in;
            st.out_conflict = my_out;
            for idx in out_targets {
                g.committed_ssi[idx].in_conflict = true;
            }
            for idx in in_sources_committed {
                g.committed_ssi[idx].out_conflict = true;
            }
        }

        // Propagate incoming rw-edges to still-active transactions when ANY write tx commits
        if has_writes {
            for other in g.active.values_mut() {
                if reads_overlap_writes(&other.point_reads, &other.range_reads, &write_keys) {
                    other.out_conflict = true;
                    st.in_conflict = true;
                }
            }
        }

        let new_ts = if has_writes {
            let ts = g.commit_ts + 1;
            let frame = encode_frame(ts, &st.writes);
            g.wal_file.write_all(&frame)?;
            g.wal_file.sync_data()?;
            g.commit_ts = ts;
            for (k, v) in st.writes {
                g.data.entry(k).or_default().push(Version { commit_ts: ts, value: v });
            }
            ts
        } else {
            st.read_ts
        };

        g.seq += 1;
        let cseq = g.seq;
        if !g.active.is_empty() && (has_writes || !st.point_reads.is_empty() || !st.range_reads.is_empty()) {
            g.committed_ssi.push(CommittedSsi {
                id: tx,
                read_ts: st.read_ts,
                commit_ts: new_ts,
                commit_seq: cseq,
                point_reads: st.point_reads,
                range_reads: st.range_reads,
                writes: write_keys,
                in_conflict: st.in_conflict,
                out_conflict: st.out_conflict,
            });
        }
        Self::gc_ssi(&mut g);
        Ok(new_ts)
    }

    pub fn commit(&self, tx: TxId) -> Result<u64, StoreError> {
        self.do_commit(tx, false)
    }

    pub fn commit_serializable(&self, tx: TxId) -> Result<u64, StoreError> {
        self.do_commit(tx, true)
    }

    pub fn compact(&self) -> io::Result<()> {
        let mut g = self.inner.lock().unwrap();
        let min_active = g.active.values().map(|t| t.read_ts).min().unwrap_or(g.commit_ts);
        let mut by_ts: BTreeMap<u64, BTreeMap<String, Option<Vec<u8>>>> = BTreeMap::new();
        let mut empty_keys = Vec::new();
        for (k, vs) in g.data.iter_mut() {
            let mut keep_idx = None;
            for (i, v) in vs.iter().enumerate() {
                if v.commit_ts <= min_active { keep_idx = Some(i); }
            }
            let start = keep_idx.unwrap_or(0);
            if start > 0 { vs.drain(0..start); }
            if vs.len() == 1 && vs[0].value.is_none() && vs[0].commit_ts <= min_active {
                empty_keys.push(k.clone());
                continue;
            }
            for v in vs.iter() {
                by_ts.entry(v.commit_ts).or_default().insert(k.clone(), v.value.clone());
            }
        }
        for k in empty_keys { g.data.remove(&k); }
        let tmp_path = g.wal_path.with_extension("wal.tmp");
        {
            let mut tf = OpenOptions::new().create(true).write(true).truncate(true).open(&tmp_path)?;
            for (cts, writes) in &by_ts {
                tf.write_all(&encode_frame(*cts, writes))?;
            }
            tf.sync_data()?;
        }
        fs::rename(&tmp_path, &g.wal_path)?;
        let mut new_f = OpenOptions::new().create(true).read(true).write(true).open(&g.wal_path)?;
        new_f.seek(SeekFrom::End(0))?;
        g.wal_file = new_f;
        Ok(())
    }
}
