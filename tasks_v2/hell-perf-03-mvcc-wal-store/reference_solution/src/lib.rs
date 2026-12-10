use std::collections::{BTreeMap, HashMap, HashSet};
use std::fs::{self, File, OpenOptions};
use std::io::{self, Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Condvar, Mutex, RwLock};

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
    point_reads: Vec<String>,
    range_reads: Vec<(String, String)>,
    in_conflict: bool,
    out_conflict: bool,
}

struct CommittedSsi {
    commit_ts: u64,
    commit_seq: u64,
    point_reads: HashSet<String>,
    range_reads: Vec<(String, String)>,
    writes: HashSet<String>,
    in_conflict: bool,
    out_conflict: bool,
}

const TX_SHARDS: usize = 32;

const fn make_crc32c_tables() -> [[u32; 256]; 8] {
    let mut t = [[0u32; 256]; 8];
    let mut i = 0;
    while i < 256 {
        let mut crc = i as u32;
        let mut j = 0;
        while j < 8 {
            crc = if (crc & 1) != 0 { (crc >> 1) ^ 0x82F6_3B78 } else { crc >> 1 };
            j += 1;
        }
        t[0][i] = crc;
        i += 1;
    }
    let mut k = 1;
    while k < 8 {
        let mut i = 0;
        while i < 256 {
            let prev = t[k - 1][i];
            t[k][i] = t[0][(prev & 0xFF) as usize] ^ (prev >> 8);
            i += 1;
        }
        k += 1;
    }
    t
}

static CRC32C_T: [[u32; 256]; 8] = make_crc32c_tables();

#[inline]
pub fn crc32c(data: &[u8]) -> u32 {
    let mut crc: u32 = 0xFFFF_FFFF;
    let mut chunks = data.chunks_exact(8);
    for c in &mut chunks {
        let lo = u32::from_le_bytes([c[0], c[1], c[2], c[3]]) ^ crc;
        let hi = u32::from_le_bytes([c[4], c[5], c[6], c[7]]);
        crc = CRC32C_T[7][(lo & 0xFF) as usize]
            ^ CRC32C_T[6][((lo >> 8) & 0xFF) as usize]
            ^ CRC32C_T[5][((lo >> 16) & 0xFF) as usize]
            ^ CRC32C_T[4][((lo >> 24) & 0xFF) as usize]
            ^ CRC32C_T[3][(hi & 0xFF) as usize]
            ^ CRC32C_T[2][((hi >> 8) & 0xFF) as usize]
            ^ CRC32C_T[1][((hi >> 16) & 0xFF) as usize]
            ^ CRC32C_T[0][((hi >> 24) & 0xFF) as usize];
    }
    for &b in chunks.remainder() {
        crc = CRC32C_T[0][((crc ^ (b as u32)) & 0xFF) as usize] ^ (crc >> 8);
    }
    !crc
}

fn encode_frame(commit_ts: u64, writes: &BTreeMap<String, Option<Vec<u8>>>) -> Vec<u8> {
    let mut payload = Vec::with_capacity(64 + writes.len() * 24);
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

#[inline]
fn vec_reads_overlap_writes(points: &[String], ranges: &[(String, String)], writes: &HashSet<String>) -> bool {
    if points.is_empty() && ranges.is_empty() { return false; }
    for k in points {
        if writes.contains(k) { return true; }
    }
    for (s, e) in ranges {
        for wk in writes {
            if wk.as_str() >= s.as_str() && wk.as_str() < e.as_str() { return true; }
        }
    }
    false
}

#[inline]
fn set_reads_overlap_writes(points: &HashSet<String>, ranges: &[(String, String)], writes: &HashSet<String>) -> bool {
    if points.is_empty() && ranges.is_empty() { return false; }
    for wk in writes {
        if points.contains(wk) { return true; }
    }
    for (s, e) in ranges {
        for wk in writes {
            if wk.as_str() >= s.as_str() && wk.as_str() < e.as_str() { return true; }
        }
    }
    false
}

struct PendingCommit {
    ticket: u64,
    st: TxState,
    serializable: bool,
}

struct GroupState {
    next_ticket: u64,
    flushing: bool,
    queue: Vec<PendingCommit>,
    results: HashMap<u64, Result<u64, StoreError>>,
}

struct WalState {
    path: PathBuf,
    file: File,
}

pub struct MvccStore {
    commit_ts: AtomicU64,
    seq: AtomicU64,
    next_tx: AtomicU64,
    data: RwLock<BTreeMap<String, Vec<Version>>>,
    tx_shards: [Mutex<HashMap<TxId, TxState>>; TX_SHARDS],
    committed_ssi: Mutex<Vec<CommittedSsi>>,
    group_mu: Mutex<GroupState>,
    group_cv: Condvar,
    wal: Mutex<WalState>,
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
            commit_ts: AtomicU64::new(max_ts),
            seq: AtomicU64::new(max_ts),
            next_tx: AtomicU64::new(1),
            data: RwLock::new(data),
            tx_shards: std::array::from_fn(|_| Mutex::new(HashMap::new())),
            committed_ssi: Mutex::new(Vec::new()),
            group_mu: Mutex::new(GroupState {
                next_ticket: 1,
                flushing: false,
                queue: Vec::new(),
                results: HashMap::new(),
            }),
            group_cv: Condvar::new(),
            wal: Mutex::new(WalState { path: wal_path.to_path_buf(), file: f }),
        })
    }

    #[inline]
    fn shard(&self, tx: TxId) -> &Mutex<HashMap<TxId, TxState>> {
        &self.tx_shards[(tx as usize) & (TX_SHARDS - 1)]
    }

    #[inline]
    fn visible_version<'a>(versions: &'a [Version], read_ts: u64) -> Option<&'a [u8]> {
        for v in versions.iter().rev() {
            if v.commit_ts <= read_ts { return v.value.as_deref(); }
        }
        None
    }

    pub fn begin(&self) -> TxId {
        let id = self.next_tx.fetch_add(1, Ordering::Relaxed);
        let sseq = self.seq.fetch_add(1, Ordering::AcqRel) + 1;
        let rts = self.commit_ts.load(Ordering::Acquire);
        let mut sh = self.shard(id).lock().unwrap();
        sh.insert(id, TxState {
            read_ts: rts,
            start_seq: sseq,
            writes: BTreeMap::new(),
            point_reads: Vec::new(),
            range_reads: Vec::new(),
            in_conflict: false,
            out_conflict: false,
        });
        id
    }

    pub fn get(&self, tx: TxId, key: &str) -> Result<Option<Vec<u8>>, StoreError> {
        let (rts, own) = {
            let mut sh = self.shard(tx).lock().unwrap();
            let st = sh.get_mut(&tx).ok_or(StoreError::InvalidTx)?;
            st.point_reads.push(key.to_string());
            (st.read_ts, st.writes.get(key).cloned())
        };
        if let Some(ov) = own { return Ok(ov); }
        let d = self.data.read().unwrap();
        Ok(d.get(key).and_then(|vs| Self::visible_version(vs, rts)).map(|s| s.to_vec()))
    }

    pub fn scan(&self, tx: TxId, start_incl: &str, end_excl: &str) -> Result<Vec<(String, Vec<u8>)>, StoreError> {
        let (rts, own_writes) = {
            let mut sh = self.shard(tx).lock().unwrap();
            let st = sh.get_mut(&tx).ok_or(StoreError::InvalidTx)?;
            st.range_reads.push((start_incl.to_string(), end_excl.to_string()));
            (st.read_ts, if st.writes.is_empty() { None } else { Some(st.writes.clone()) })
        };
        if start_incl >= end_excl { return Ok(Vec::new()); }
        let mut merged: BTreeMap<String, Vec<u8>> = BTreeMap::new();
        {
            let d = self.data.read().unwrap();
            for (k, vs) in d.range(start_incl.to_string()..end_excl.to_string()) {
                if let Some(val) = Self::visible_version(vs, rts) {
                    merged.insert(k.clone(), val.to_vec());
                }
            }
        }
        if let Some(ow) = own_writes {
            for (k, v) in ow.range(start_incl.to_string()..end_excl.to_string()) {
                match v {
                    Some(bytes) => { merged.insert(k.clone(), bytes.clone()); }
                    None => { merged.remove(k); }
                }
            }
        }
        Ok(merged.into_iter().collect())
    }

    pub fn put(&self, tx: TxId, key: String, value: Vec<u8>) -> Result<(), StoreError> {
        let mut sh = self.shard(tx).lock().unwrap();
        let st = sh.get_mut(&tx).ok_or(StoreError::InvalidTx)?;
        st.writes.insert(key, Some(value));
        Ok(())
    }

    pub fn delete(&self, tx: TxId, key: String) -> Result<(), StoreError> {
        let mut sh = self.shard(tx).lock().unwrap();
        let st = sh.get_mut(&tx).ok_or(StoreError::InvalidTx)?;
        st.writes.insert(key, None);
        Ok(())
    }

    pub fn abort(&self, tx: TxId) {
        self.shard(tx).lock().unwrap().remove(&tx);
    }

    fn min_active_start_seq(&self) -> u64 {
        let mut m = u64::MAX;
        for sh in &self.tx_shards {
            let g = sh.lock().unwrap();
            for t in g.values() {
                if t.start_seq < m { m = t.start_seq; }
            }
        }
        m
    }

    fn do_commit(&self, tx: TxId, serializable: bool) -> Result<u64, StoreError> {
        let st = {
            let mut sh = self.shard(tx).lock().unwrap();
            sh.remove(&tx).ok_or(StoreError::InvalidTx)?
        };
        if st.writes.is_empty() {
            if serializable {
                let mut ssi = self.committed_ssi.lock().unwrap();
                let mut my_out = st.out_conflict;
                let mut out_targets = Vec::new();
                for (idx, other) in ssi.iter().enumerate() {
                    if other.commit_ts > st.read_ts && !other.writes.is_empty() {
                        if vec_reads_overlap_writes(&st.point_reads, &st.range_reads, &other.writes) {
                            if other.out_conflict { return Err(StoreError::Conflict); }
                            my_out = true;
                            out_targets.push(idx);
                        }
                    }
                }
                if st.in_conflict && my_out { return Err(StoreError::Conflict); }
                for idx in out_targets { ssi[idx].in_conflict = true; }
                let cseq = self.seq.fetch_add(1, Ordering::AcqRel) + 1;
                if !st.point_reads.is_empty() || !st.range_reads.is_empty() {
                    ssi.push(CommittedSsi {
                        commit_ts: st.read_ts,
                        commit_seq: cseq,
                        point_reads: st.point_reads.into_iter().collect(),
                        range_reads: st.range_reads,
                        writes: HashSet::new(),
                        in_conflict: st.in_conflict,
                        out_conflict: my_out,
                    });
                }
            }
            return Ok(st.read_ts);
        }

        let mut gm = self.group_mu.lock().unwrap();
        let ticket = gm.next_ticket;
        gm.next_ticket += 1;
        gm.queue.push(PendingCommit { ticket, st, serializable });
        if !gm.flushing {
            gm.flushing = true;
            drop(gm);
            self.flush_group_loop();
            let mut gm2 = self.group_mu.lock().unwrap();
            return gm2.results.remove(&ticket).unwrap();
        }
        while !gm.results.contains_key(&ticket) {
            gm = self.group_cv.wait(gm).unwrap();
        }
        gm.results.remove(&ticket).unwrap()
    }

    fn flush_group_loop(&self) {
        loop {
            let batch: Vec<PendingCommit> = {
                let mut gm = self.group_mu.lock().unwrap();
                if gm.queue.is_empty() {
                    gm.flushing = false;
                    self.group_cv.notify_all();
                    return;
                }
                if gm.queue.len() < 20 {
                    let (g2, _) = self.group_cv.wait_timeout(gm, std::time::Duration::from_micros(350)).unwrap();
                    gm = g2;
                }
                std::mem::take(&mut gm.queue)
            };

            let mut results: Vec<(u64, Result<u64, StoreError>)> = Vec::with_capacity(batch.len());
            let mut frames_buf: Vec<u8> = Vec::with_capacity(batch.len() * 128);
            let mut committed_writes: Vec<(u64, BTreeMap<String, Option<Vec<u8>>>)> = Vec::new();
            let mut batch_written_all: HashSet<String> = HashSet::new();
            let mut cur_ts = self.commit_ts.load(Ordering::Acquire);

            {
                let d_read = self.data.read().unwrap();
                let mut ssi = self.committed_ssi.lock().unwrap();
                let mut batch_latest_ts: HashMap<String, u64> = HashMap::new();

                // Snapshot active tx keys once if any serializable tx is in batch
                let any_ser = batch.iter().any(|b| b.serializable);
                let active_reads_snap: Vec<(Vec<String>, Vec<(String, String)>)> = if any_ser {
                    let mut v = Vec::new();
                    for sh in &self.tx_shards {
                        let g = sh.lock().unwrap();
                        for t in g.values() {
                            if !t.point_reads.is_empty() || !t.range_reads.is_empty() {
                                v.push((t.point_reads.clone(), t.range_reads.clone()));
                            }
                        }
                    }
                    v
                } else {
                    Vec::new()
                };

                for item in batch {
                    let mut conflict = false;
                    for k in item.st.writes.keys() {
                        if let Some(&bts) = batch_latest_ts.get(k) {
                            if bts > item.st.read_ts { conflict = true; break; }
                        }
                        if let Some(vs) = d_read.get(k) {
                            if let Some(last) = vs.last() {
                                if last.commit_ts > item.st.read_ts { conflict = true; break; }
                            }
                        }
                    }
                    if conflict {
                        results.push((item.ticket, Err(StoreError::Conflict)));
                        continue;
                    }

                    let write_keys: HashSet<String> = item.st.writes.keys().cloned().collect();
                    let mut my_in = item.st.in_conflict;
                    let mut my_out = item.st.out_conflict;
                    let mut out_targets = Vec::new();
                    let mut in_sources = Vec::new();

                    if item.serializable {
                        for (idx, other) in ssi.iter().enumerate() {
                            if other.commit_ts > item.st.read_ts && !other.writes.is_empty() {
                                if vec_reads_overlap_writes(&item.st.point_reads, &item.st.range_reads, &other.writes) {
                                    if other.out_conflict { conflict = true; break; }
                                    my_out = true;
                                    out_targets.push(idx);
                                }
                            }
                        }
                        if !conflict {
                            for (idx, other) in ssi.iter().enumerate() {
                                if item.st.start_seq < other.commit_seq {
                                    if set_reads_overlap_writes(&other.point_reads, &other.range_reads, &write_keys) {
                                        if other.in_conflict { conflict = true; break; }
                                        my_in = true;
                                        in_sources.push(idx);
                                    }
                                }
                            }
                        }
                        if !conflict {
                            for (pr, rr) in &active_reads_snap {
                                if vec_reads_overlap_writes(pr, rr, &write_keys) {
                                    my_in = true;
                                    break;
                                }
                            }
                        }
                        if conflict || (my_in && my_out) {
                            results.push((item.ticket, Err(StoreError::Conflict)));
                            continue;
                        }
                        for idx in out_targets { ssi[idx].in_conflict = true; }
                        for idx in in_sources { ssi[idx].out_conflict = true; }
                    }

                    cur_ts += 1;
                    let new_ts = cur_ts;
                    frames_buf.extend_from_slice(&encode_frame(new_ts, &item.st.writes));
                    for k in &write_keys {
                        batch_latest_ts.insert(k.clone(), new_ts);
                        batch_written_all.insert(k.clone());
                    }
                    let cseq = self.seq.fetch_add(1, Ordering::AcqRel) + 1;
                    ssi.push(CommittedSsi {
                        commit_ts: new_ts,
                        commit_seq: cseq,
                        point_reads: item.st.point_reads.into_iter().collect(),
                        range_reads: item.st.range_reads,
                        writes: write_keys,
                        in_conflict: my_in,
                        out_conflict: my_out,
                    });
                    committed_writes.push((new_ts, item.st.writes));
                    results.push((item.ticket, Ok(new_ts)));
                }

                // Single pass over active shards to mark out_conflict for entire batch!
                if !batch_written_all.is_empty() {
                    let mut min_seq = u64::MAX;
                    for sh in &self.tx_shards {
                        let mut g = sh.lock().unwrap();
                        for other in g.values_mut() {
                            if other.start_seq < min_seq { min_seq = other.start_seq; }
                            if !other.out_conflict
                                && vec_reads_overlap_writes(&other.point_reads, &other.range_reads, &batch_written_all)
                            {
                                other.out_conflict = true;
                            }
                        }
                    }
                    ssi.retain(|c| c.commit_seq >= min_seq);
                }
            }

            let mut io_err: Option<String> = None;
            if !frames_buf.is_empty() {
                let mut w = self.wal.lock().unwrap();
                if let Err(e) = w.file.write_all(&frames_buf).and_then(|_| w.file.sync_data()) {
                    io_err = Some(e.to_string());
                }
            }

            if let Some(msg) = io_err {
                for (_, r) in results.iter_mut() {
                    if r.is_ok() { *r = Err(StoreError::Io(msg.clone())); }
                }
            } else if !committed_writes.is_empty() {
                let mut d_write = self.data.write().unwrap();
                let mut last_ts = cur_ts;
                for (cts, writes) in committed_writes {
                    last_ts = cts;
                    for (k, v) in writes {
                        d_write.entry(k).or_default().push(Version { commit_ts: cts, value: v });
                    }
                }
                self.commit_ts.store(last_ts, Ordering::Release);
            }

            let mut gm = self.group_mu.lock().unwrap();
            for (t, r) in results { gm.results.insert(t, r); }
            self.group_cv.notify_all();
        }
    }

    pub fn commit(&self, tx: TxId) -> Result<u64, StoreError> {
        self.do_commit(tx, false)
    }

    pub fn commit_serializable(&self, tx: TxId) -> Result<u64, StoreError> {
        self.do_commit(tx, true)
    }

    pub fn compact(&self) -> io::Result<()> {
        let mut w = self.wal.lock().unwrap();
        let mut d = self.data.write().unwrap();
        let cur_ts = self.commit_ts.load(Ordering::Acquire);
        let mut min_active = cur_ts;
        for sh in &self.tx_shards {
            let g = sh.lock().unwrap();
            for t in g.values() {
                if t.read_ts < min_active { min_active = t.read_ts; }
            }
        }
        let mut by_ts: BTreeMap<u64, BTreeMap<String, Option<Vec<u8>>>> = BTreeMap::new();
        let mut empty_keys = Vec::new();
        for (k, vs) in d.iter_mut() {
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
        for k in empty_keys { d.remove(&k); }
        let tmp_path = w.path.with_extension("wal.tmp");
        {
            let mut tf = OpenOptions::new().create(true).write(true).truncate(true).open(&tmp_path)?;
            for (cts, writes) in &by_ts {
                tf.write_all(&encode_frame(*cts, writes))?;
            }
            tf.sync_data()?;
        }
        fs::rename(&tmp_path, &w.path)?;
        let mut new_f = OpenOptions::new().create(true).read(true).write(true).open(&w.path)?;
        new_f.seek(SeekFrom::End(0))?;
        w.file = new_f;
        Ok(())
    }
}
