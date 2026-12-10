# Task: Implement Raft + Joint Consensus + Pre-Vote + Linearizable ReadIndex (Rust, std-only)

Read `SPEC.md` carefully and implement `RaftNode` in `src/lib.rs`.

- Rust `std` only, no `unsafe`, no external crates.
- **All-or-nothing strict gate:** Must pass all deterministic unit tests (Pre-Vote disruption prevention, Figure 8 commitment safety, stale shorter AppendEntries suffix preservation, InstallSnapshot + config compaction, Joint Consensus `C_old,new` -> `C_new` dual-quorum elections & commits, uncommitted config rollback on truncation, leader self-removal step-down, linearizable `ReadIndex` quorum reads under stale-leader partition, crash recovery) AND a 30-seed chaos simulator with live cluster membership reconfigurations, partitions, packet drops/reordering/duplication, crashes, snapshots, and linearizability checks.
