use mvcc_store::{MvccStore, StoreError};
use std::env;
use std::path::Path;
use std::sync::Arc;
use std::thread;

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() != 2 {
        eprintln!("usage: bench <wal_path>");
        std::process::exit(2);
    }
    let wal = Path::new(&args[1]);
    let _ = std::fs::remove_file(wal);
    let store = Arc::new(MvccStore::open(wal).expect("open"));

    for b in 0..2u32 {
        let tx = store.begin();
        for i in 0..320u32 {
            let k = format!("k{:05}", b * 320 + i);
            let v = format!("init_{:05}_payload_data_0123456789", b * 320 + i).into_bytes();
            store.put(tx, k, v).unwrap();
        }
        store.commit(tx).unwrap();
    }

    let hist_tx = store.begin();

    // 8 reader/scanner threads + 32 concurrent writer threads (576 durable commits + non-cyclic SSI commits)
    let mut handles = Vec::new();
    for tid in 0..40usize {
        let st = Arc::clone(&store);
        handles.push(thread::spawn(move || -> (u64, u64) {
            let mut acc: u64 = 0;
            let mut ssi_ok: u64 = 0;
            let mut state: u64 = 0x9e3779b97f4a7c15 ^ ((tid as u64 + 1) * 0xbf58476d1ce4e5b9);
            let mut next_rand = || {
                state ^= state << 13;
                state ^= state >> 7;
                state ^= state << 17;
                state
            };

            if tid < 8 {
                for step in 0..1600usize {
                    let tx = st.begin();
                    if step % 4 == 0 {
                        let s_idx = (next_rand() % 600) as usize;
                        let s = format!("k{:05}", s_idx);
                        let e = format!("k{:05}", s_idx + 20);
                        if let Ok(rows) = st.scan(tx, &s, &e) {
                            acc = acc.wrapping_add(rows.len() as u64);
                        }
                    } else {
                        for _ in 0..8 {
                            let k = format!("k{:05}", next_rand() % 640);
                            if let Ok(Some(v)) = st.get(tx, &k) {
                                acc = acc.wrapping_add(v.len() as u64);
                            }
                        }
                    }
                    let _ = st.commit(tx);
                }
            } else {
                let w_idx = tid - 8;
                for step in 0..18usize {
                    let tx = st.begin();
                    let k1 = format!("k{:05}", w_idx * 20 + (step % 15));
                    let k2 = format!("k{:05}", w_idx * 20 + (step % 15) + 1);
                    let val = format!("w{:02}_s{:03}_durable_payload_bytes", w_idx, step).into_bytes();
                    let _ = st.put(tx, k1.clone(), val.clone());
                    let _ = st.put(tx, k2, val);
                    if step % 3 == 0 {
                        // Read another writer's key (creates single non-cyclic rw-edge if updated concurrently)
                        // while writing own disjoint keys -> True SSI commits cleanly!
                        let hot_r = format!("k{:05}", ((w_idx + 1) % 32) * 20);
                        let _ = st.get(tx, &hot_r);
                        match st.commit_serializable(tx) {
                            Ok(_) => {
                                acc = acc.wrapping_add(1);
                                ssi_ok += 1;
                            }
                            Err(StoreError::Conflict) => {}
                            Err(e) => panic!("unexpected err: {:?}", e),
                        }
                    } else if st.commit(tx).is_ok() {
                        acc = acc.wrapping_add(1);
                    }
                }
            }
            (acc, ssi_ok)
        }));
    }
    let mut total = 0u64;
    let mut total_ssi = 0u64;
    for h in handles {
        let (a, s) = h.join().unwrap();
        total = total.wrapping_add(a);
        total_ssi += s;
    }
    let hv = store.get(hist_tx, "k00000").unwrap().unwrap();
    assert!(hv.starts_with(b"init_00000"));
    store.abort(hist_tx);
    println!("OK {} ssi={}", total, total_ssi);
}
