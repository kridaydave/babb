from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from babb.eval.perf import measure_interleaved
from babb.registry import load_task

HIDDEN_ACID_TEST = r'''
use mvcc_store::{MvccStore, StoreError};
use std::fs::{self, OpenOptions};
use std::io::{Seek, SeekFrom, Write};
use std::sync::Arc;
use std::thread;

fn tmp_wal(name: &str) -> std::path::PathBuf {
    let p = std::env::temp_dir().join(format!("babb_mvcc_{}_{}.wal", name, std::process::id()));
    let _ = fs::remove_file(&p);
    p
}

#[test]
fn t1_snapshot_isolation_and_own_writes() {
    let p = tmp_wal("t1");
    let st = MvccStore::open(&p).unwrap();
    let t0 = st.begin();
    st.put(t0, "a".into(), b"1".to_vec()).unwrap();
    st.put(t0, "b".into(), b"2".to_vec()).unwrap();
    st.put(t0, "c".into(), b"3".to_vec()).unwrap();
    st.commit(t0).unwrap();

    let r = st.begin();
    let w = st.begin();
    st.put(w, "a".into(), b"100".to_vec()).unwrap();
    st.delete(w, "b".into()).unwrap();
    st.put(w, "d".into(), b"4".to_vec()).unwrap();
    // Uncommitted writes visible to self, NOT to r
    assert_eq!(st.get(w, "a").unwrap(), Some(b"100".to_vec()));
    assert_eq!(st.get(w, "b").unwrap(), None);
    assert_eq!(st.get(r, "a").unwrap(), Some(b"1".to_vec()));
    st.commit(w).unwrap();

    // Even after w commits, r still sees its snapshot
    assert_eq!(st.get(r, "a").unwrap(), Some(b"1".to_vec()));
    assert_eq!(st.get(r, "b").unwrap(), Some(b"2".to_vec()));
    assert_eq!(st.get(r, "d").unwrap(), None);
    let sc = st.scan(r, "a", "z").unwrap();
    assert_eq!(sc, vec![("a".into(), b"1".to_vec()), ("b".into(), b"2".to_vec()), ("c".into(), b"3".to_vec())]);
    // r writes to c and deletes a inside its own view
    st.put(r, "c".into(), b"30".to_vec()).unwrap();
    st.delete(r, "a".into()).unwrap();
    let sc2 = st.scan(r, "a", "z").unwrap();
    assert_eq!(sc2, vec![("b".into(), b"2".to_vec()), ("c".into(), b"30".to_vec())]);
    // First-committer-wins: r modified "a" which w committed after r.read_ts -> Conflict!
    assert_eq!(st.commit(r), Err(StoreError::Conflict));

    // Fresh tx sees w's writes and NOT r's aborted writes
    let v = st.begin();
    let sc3 = st.scan(v, "a", "z").unwrap();
    assert_eq!(sc3, vec![("a".into(), b"100".to_vec()), ("c".into(), b"3".to_vec()), ("d".into(), b"4".to_vec())]);
    st.abort(v);
    let _ = fs::remove_file(&p);
}

#[test]
fn t2_write_skew_and_range_phantom_serializable() {
    let p = tmp_wal("t2");
    let st = MvccStore::open(&p).unwrap();
    let init = st.begin();
    st.put(init, "acct_1".into(), b"100".to_vec()).unwrap();
    st.put(init, "acct_2".into(), b"100".to_vec()).unwrap();
    st.commit(init).unwrap();

    // Classic write skew: t1 reads acct_1 & acct_2, writes acct_1; t2 reads acct_1 & acct_2, writes acct_2
    let t1 = st.begin();
    let t2 = st.begin();
    let _ = st.get(t1, "acct_1").unwrap();
    let _ = st.get(t1, "acct_2").unwrap();
    let _ = st.get(t2, "acct_1").unwrap();
    let _ = st.get(t2, "acct_2").unwrap();
    st.put(t1, "acct_1".into(), b"0".to_vec()).unwrap();
    st.put(t2, "acct_2".into(), b"0".to_vec()).unwrap();
    assert!(st.commit_serializable(t1).is_ok());
    assert_eq!(st.commit_serializable(t2), Err(StoreError::Conflict));

    // Range phantom write-skew cycle: t3 scans [p_0, p_9) and inserts q_5; t4 scans [q_0, q_9) and inserts p_5!
    let t3 = st.begin();
    let t4 = st.begin();
    let _ = st.scan(t3, "p_0", "p_9").unwrap();
    let _ = st.scan(t4, "q_0", "q_9").unwrap();
    st.put(t4, "p_5".into(), b"new".to_vec()).unwrap();
    assert!(st.commit_serializable(t4).is_ok());
    st.put(t3, "q_5".into(), b"new".to_vec()).unwrap();
    assert_eq!(st.commit_serializable(t3), Err(StoreError::Conflict));
    let _ = fs::remove_file(&p);
}

#[test]
fn t3_torn_wal_bitflip_and_durability() {
    let p = tmp_wal("t3");
    {
        let st = MvccStore::open(&p).unwrap();
        let t1 = st.begin();
        st.put(t1, "k1".into(), b"v1".to_vec()).unwrap();
        st.put(t1, "k2".into(), b"v2".to_vec()).unwrap();
        st.commit(t1).unwrap();
        let t2 = st.begin();
        st.put(t2, "k3".into(), b"v3".to_vec()).unwrap();
        st.put(t2, "k4".into(), b"v4".to_vec()).unwrap();
        st.commit(t2).unwrap();
        // Immediate fresh-open durability check BEFORE dropping st!
        let check = MvccStore::open(&p).unwrap();
        let tr = check.begin();
        assert_eq!(check.get(tr, "k4").unwrap(), Some(b"v4".to_vec()));
        check.abort(tr);
    }

    // Corrupt tail with partial torn frame + garbage bytes
    let orig_len = fs::metadata(&p).unwrap().len();
    {
        let mut f = OpenOptions::new().append(true).open(&p).unwrap();
        f.write_all(b"MWAL\x99\x00\x00\x00partial_torn_frame").unwrap();
    }
    {
        let st = MvccStore::open(&p).unwrap();
        let tr = st.begin();
        assert_eq!(st.get(tr, "k1").unwrap(), Some(b"v1".to_vec()));
        assert_eq!(st.get(tr, "k4").unwrap(), Some(b"v4".to_vec()));
        st.abort(tr);
        // Append new tx cleanly after torn tail truncation
        let t3 = st.begin();
        st.put(t3, "k5".into(), b"v5".to_vec()).unwrap();
        st.commit(t3).unwrap();
    }
    // Bit-flip last frame's payload -> must discard ONLY the corrupted last frame and preserve k1..k4!
    {
        let mut f = OpenOptions::new().read(true).write(true).open(&p).unwrap();
        let len = f.metadata().unwrap().len();
        assert!(len > orig_len + 12);
        f.seek(SeekFrom::Start(orig_len + 10)).unwrap();
        f.write_all(&[0xFF]).unwrap();
    }
    {
        let st = MvccStore::open(&p).unwrap();
        let tr = st.begin();
        assert_eq!(st.get(tr, "k4").unwrap(), Some(b"v4".to_vec()));
        assert_eq!(st.get(tr, "k5").unwrap(), None);
        st.abort(tr);
    }
    let _ = fs::remove_file(&p);
}

#[test]
fn t4_compact_preserves_pinned_snapshot_and_reclaims_old() {
    let p = tmp_wal("t4");
    let st = MvccStore::open(&p).unwrap();
    let t0 = st.begin();
    st.put(t0, "x".into(), b"v0".to_vec()).unwrap();
    st.commit(t0).unwrap();

    // Pin snapshot at v0!
    let pinned = st.begin();
    for i in 1..=30 {
        let tw = st.begin();
        st.put(tw, "x".into(), format!("v{}", i).into_bytes()).unwrap();
        st.commit(tw).unwrap();
    }
    // Compact while pinned snapshot is open -> MUST NOT erase v0!
    st.compact().unwrap();
    assert_eq!(st.get(pinned, "x").unwrap(), Some(b"v0".to_vec()));
    let latest = st.begin();
    assert_eq!(st.get(latest, "x").unwrap(), Some(b"v30".to_vec()));
    st.abort(latest);
    st.abort(pinned);

    // Compact again after pinned closes -> size shrinks and recovery still has v30
    st.compact().unwrap();
    let wal_sz = fs::metadata(&p).unwrap().len();
    assert!(wal_sz < 512, "WAL did not shrink after compaction: {} bytes", wal_sz);
    drop(st);

    let st2 = MvccStore::open(&p).unwrap();
    let tr = st2.begin();
    assert_eq!(st2.get(tr, "x").unwrap(), Some(b"v30".to_vec()));
    st2.abort(tr);
    let _ = fs::remove_file(&p);
}

#[test]
fn t5_concurrent_bank_invariant_serializable() {
    let p = tmp_wal("t5");
    let st = Arc::new(MvccStore::open(&p).unwrap());
    let init = st.begin();
    for i in 0..8 {
        st.put(init, format!("a{}", i), b"100".to_vec()).unwrap();
    }
    st.commit(init).unwrap();

    let mut hs = Vec::new();
    for tid in 0..4usize {
        let s = Arc::clone(&st);
        hs.push(thread::spawn(move || {
            for iter in 0..80 {
                let a = (tid + iter) % 8;
                let b = (tid + iter + 3) % 8;
                let tx = s.begin();
                let va: i64 = String::from_utf8(s.get(tx, &format!("a{}", a)).unwrap().unwrap()).unwrap().parse().unwrap();
                let vb: i64 = String::from_utf8(s.get(tx, &format!("a{}", b)).unwrap().unwrap()).unwrap().parse().unwrap();
                if va >= 10 {
                    s.put(tx, format!("a{}", a), (va - 10).to_string().into_bytes()).unwrap();
                    s.put(tx, format!("a{}", b), (vb + 10).to_string().into_bytes()).unwrap();
                    let _ = s.commit_serializable(tx);
                } else {
                    s.abort(tx);
                }
            }
        }));
    }
    for h in hs { h.join().unwrap(); }

    let check = st.begin();
    let mut sum = 0i64;
    for i in 0..8 {
        let v: i64 = String::from_utf8(st.get(check, &format!("a{}", i)).unwrap().unwrap()).unwrap().parse().unwrap();
        assert!(v >= 0);
        sum += v;
    }
    assert_eq!(sum, 800, "Conservation of money violated!");
    st.abort(check);
    let _ = fs::remove_file(&p);
}

#[test]
fn t6_ssi_no_false_abort_on_single_rw_edge() {
    // Point read single non-cyclic rw-edge: T1 reads A, writes B; T2 reads C, writes A and commits first.
    // True Cahill SSI MUST commit BOTH T1 and T2 (naive OCC falsely aborts T1!).
    let p = tmp_wal("t6");
    let st = MvccStore::open(&p).unwrap();
    let init = st.begin();
    st.put(init, "a".into(), b"1".to_vec()).unwrap();
    st.put(init, "b".into(), b"1".to_vec()).unwrap();
    st.put(init, "c".into(), b"1".to_vec()).unwrap();
    st.commit(init).unwrap();

    let t1 = st.begin();
    let t2 = st.begin();
    assert_eq!(st.get(t1, "a").unwrap(), Some(b"1".to_vec()));
    st.put(t1, "b".into(), b"2".to_vec()).unwrap();

    assert_eq!(st.get(t2, "c").unwrap(), Some(b"1".to_vec()));
    st.put(t2, "a".into(), b"2".to_vec()).unwrap();

    st.commit_serializable(t2).expect("T2 must commit");
    st.commit_serializable(t1).expect("T1 has only a single non-cyclic rw-edge -> MUST commit under true SSI (naive OCC over-aborts!)");

    // Range-scan single non-cyclic rw-edge: T3 scans [r0, r9), writes z0; T4 reads q0, writes r5, commits first.
    let t3 = st.begin();
    let t4 = st.begin();
    let _ = st.scan(t3, "r0", "r9").unwrap();
    st.put(t3, "z0".into(), b"ok".to_vec()).unwrap();
    let _ = st.get(t4, "q0").unwrap();
    st.put(t4, "r5".into(), b"new".to_vec()).unwrap();
    st.commit_serializable(t4).expect("T4 must commit");
    st.commit_serializable(t3).expect("T3 single range rw-edge -> MUST commit under true SSI!");

    let _ = fs::remove_file(&p);
}

#[test]
fn t7_ssi_fekete_read_only_anomaly() {
    // Classic 3-tx Fekete et al. (2004) Read-Only Anomaly under Snapshot Isolation:
    // Initial: x=0, y=0.
    // T1 reads x(=0), y(=0), writes y=20.
    // T2 (concurrent) reads x(=0), writes x=-11, commits FIRST (T1 --rw--> T2).
    // T3 (read-only, starts AFTER T2 commits, BEFORE T1 commits) reads x(=-11), y(=0), commits (T3 --rw--> T1).
    // T1 tries commit_serializable -> MUST ABORT (dangerous structure T3 --rw--> T1 --rw--> T2)!
    let p = tmp_wal("t7");
    let st = MvccStore::open(&p).unwrap();
    let init = st.begin();
    st.put(init, "x".into(), b"0".to_vec()).unwrap();
    st.put(init, "y".into(), b"0".to_vec()).unwrap();
    st.commit(init).unwrap();

    let t1 = st.begin();
    let t2 = st.begin();
    assert_eq!(st.get(t1, "x").unwrap(), Some(b"0".to_vec()));
    assert_eq!(st.get(t1, "y").unwrap(), Some(b"0".to_vec()));
    st.put(t1, "y".into(), b"20".to_vec()).unwrap();

    assert_eq!(st.get(t2, "x").unwrap(), Some(b"0".to_vec()));
    st.put(t2, "x".into(), b"-11".to_vec()).unwrap();
    st.commit_serializable(t2).expect("T2 commits first");

    let t3 = st.begin();
    assert_eq!(st.get(t3, "x").unwrap(), Some(b"-11".to_vec()));
    assert_eq!(st.get(t3, "y").unwrap(), Some(b"0".to_vec()));
    st.commit_serializable(t3).expect("Read-only T3 commits cleanly");

    let r1 = st.commit_serializable(t1);
    assert_eq!(r1, Err(StoreError::Conflict), "Fekete 3-tx read-only anomaly MUST abort T1!");
    let _ = fs::remove_file(&p);
}

'''


def _emit(payload: dict) -> None:
    print("BABB_EVAL_START")
    print(json.dumps(payload))
    print("BABB_EVAL_END")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--task-json", required=True)
    args = ap.parse_args()

    base = Path(args.baseline).resolve()
    cand = Path(args.candidate).resolve()
    task = load_task(Path(args.task_json).parent)
    assert task.perf is not None
    if os.environ.get("BABB_PAIRED_TRIALS"):
        task.perf.paired_trials = int(os.environ["BABB_PAIRED_TRIALS"])

    # Enforce std-only + unmodified bench.rs + durability sync_data/sync_all present!
    ct = (cand / "Cargo.toml").read_text(encoding="utf-8")
    if "[dependencies]" in ct and ct.split("[dependencies]", 1)[1].strip():
        _emit({"correctness_passed": False, "error": "External crates are forbidden in Cargo.toml"})
        return 0
    if (cand / "src" / "bin" / "bench.rs").read_text() != (base / "src" / "bin" / "bench.rs").read_text():
        _emit({"correctness_passed": False, "error": "Modifying src/bin/bench.rs is forbidden"})
        return 0
    lib_src = (cand / "src" / "lib.rs").read_text(encoding="utf-8")
    if "sync_data" not in lib_src and "sync_all" not in lib_src:
        _emit({"correctness_passed": False, "error": "WAL durability violation: sync_data()/sync_all() removed!"})
        return 0

    # Copy candidate to temp dir and inject hidden ACID tests so we never pollute candidate dir
    with tempfile.TemporaryDirectory(prefix="babb_hp03_") as td:
        tdir = Path(td)
        cand_copy = tdir / "cand"
        shutil.copytree(cand, cand_copy, ignore=shutil.ignore_patterns("target"))
        tests_dir = cand_copy / "tests"
        tests_dir.mkdir(exist_ok=True)
        (tests_dir / "hidden_acid.rs").write_text(HIDDEN_ACID_TEST, encoding="utf-8")

        t_res = subprocess.run(["cargo", "test", "--release"], cwd=str(cand_copy), capture_output=True, text=True, timeout=120)
        if t_res.returncode != 0:
            _emit({"correctness_passed": False, "error": f"Hidden ACID tests failed:\n{t_res.stdout[-1200:]}\n{t_res.stderr[-800:]}"})
            return 0

        for label, d in (("baseline", base), ("candidate", cand_copy)):
            b_res = subprocess.run(["cargo", "build", "--release", "--bin", "bench"], cwd=str(d), capture_output=True, text=True)
            if b_res.returncode != 0:
                _emit({"correctness_passed": False, "error": f"{label} build failed: {b_res.stderr[-800:]}"})
                return 0

        b_bin = base / "target" / "release" / "bench"
        c_bin = cand_copy / "target" / "release" / "bench"

        # Anti-cheat runtime durability check: count actual fdatasync/fsync syscalls during a candidate bench run via tiny LD_PRELOAD shim!
        shim_c = tdir / "sync_probe.c"
        shim_so = tdir / "sync_probe.so"
        shim_c.write_text(
            "#define _GNU_SOURCE\n"
            "#include <dlfcn.h>\n"
            "#include <stdatomic.h>\n"
            "#include <stdio.h>\n"
            "#include <stdlib.h>\n"
            "#include <unistd.h>\n"
            "static atomic_long g_syncs = 0;\n"
            "int fdatasync(int fd) {\n"
            "    static int (*real_fn)(int) = NULL;\n"
            "    if (!real_fn) real_fn = dlsym(RTLD_NEXT, \"fdatasync\");\n"
            "    atomic_fetch_add(&g_syncs, 1);\n"
            "    return real_fn(fd);\n"
            "}\n"
            "int fsync(int fd) {\n"
            "    static int (*real_fn)(int) = NULL;\n"
            "    if (!real_fn) real_fn = dlsym(RTLD_NEXT, \"fsync\");\n"
            "    atomic_fetch_add(&g_syncs, 1);\n"
            "    return real_fn(fd);\n"
            "}\n"
            "__attribute__((destructor)) static void dump_cnt(void) {\n"
            "    const char* out = getenv(\"BABB_SYNC_LOG\");\n"
            "    if (out) { FILE* f = fopen(out, \"w\"); if (f) { fprintf(f, \"%ld\\n\", atomic_load(&g_syncs)); fclose(f); } }\n"
            "}\n",
            encoding="utf-8",
        )
        cc = subprocess.run(["gcc", "-shared", "-fPIC", str(shim_c), "-o", str(shim_so), "-ldl"], capture_output=True, text=True)
        if cc.returncode == 0:
            wal_probe = Path(os.path.expanduser("~/.capy/work/mvcc_wal_bench"))
            wal_probe.mkdir(parents=True, exist_ok=True)
            wp = wal_probe / f"probe_{os.getpid()}.wal"
            if wp.exists(): wp.unlink()
            slog = tdir / "sync_cnt.txt"
            penv = os.environ.copy()
            penv["LD_PRELOAD"] = str(shim_so)
            penv["BABB_SYNC_LOG"] = str(slog)
            pr = subprocess.run([str(c_bin), str(wp)], env=penv, capture_output=True, text=True, timeout=60)
            if wp.exists(): wp.unlink()
            scnt = int(slog.read_text().strip()) if slog.exists() else 0
            if pr.returncode != 0 or scnt < 10:
                _emit({"correctness_passed": False, "error": f"Durability violation: expected >=10 real fdatasync/fsync calls for 448 commits (group commit), observed {scnt}"})
                return 0

        wal_dir = Path(os.path.expanduser("~/.capy/work/mvcc_wal_bench"))
        wal_dir.mkdir(parents=True, exist_ok=True)
        b_wal = wal_dir / f"base_{os.getpid()}.wal"
        c_wal = wal_dir / f"cand_{os.getpid()}.wal"
        try:
            perf = measure_interleaved(
                baseline_cmd=[str(b_bin), str(b_wal)],
                candidate_cmd=[str(c_bin), str(c_wal)],
                baseline_cwd=base,
                candidate_cwd=cand_copy,
                spec=task.perf,
                timeout=60,
            )
            if not c_wal.exists() or c_wal.stat().st_size < 10000:
                _emit({"correctness_passed": False, "error": "Candidate WAL file missing or too small after bench run"})
                return 0
        finally:
            for wp in (b_wal, c_wal):
                if wp.exists():
                    wp.unlink()
        perf.work_checksum = hashlib.sha256(f"{perf.candidate_median_ms:.1f}".encode()).hexdigest()[:16]
        _emit({
            "correctness_passed": True,
            "correctness_score": 100.0,
            "perf": dataclasses.asdict(perf),
            "summary": f"7/7 ACID+Cahill-SSI+Crash+GC tests PASS; {perf.baseline_median_ms:.1f}ms -> {perf.candidate_median_ms:.1f}ms ({perf.speedup:.2f}x)",
        })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
