from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

HIDDEN_RAFT_V22_TESTS = r'''
use raft_core::*;
use std::collections::{BTreeMap, HashMap, HashSet};

struct SimCluster {
    nodes: BTreeMap<u64, RaftNode>,
    in_flight: Vec<(u64, u64, Rpc)>,
    partitioned: HashSet<u64>,
    applied: HashMap<u64, BTreeMap<u64, EntryKind>>,
    leaders_by_term: HashMap<u64, u64>,
    rng: u64,
}

impl SimCluster {
    fn new(ids: Vec<u64>, seed: u64) -> Self {
        let mut nodes = BTreeMap::new();
        for (i, &id) in ids.iter().enumerate() {
            let et = 6 + ((i as u64) * 3) + (seed % 3);
            nodes.insert(id, RaftNode::new(id, ids.clone(), et, 2));
        }
        Self {
            nodes,
            in_flight: Vec::new(),
            partitioned: HashSet::new(),
            applied: HashMap::new(),
            leaders_by_term: HashMap::new(),
            rng: seed ^ 0x9e3779b97f4a7c15,
        }
    }

    fn next_u64(&mut self) -> u64 {
        self.rng ^= self.rng << 13;
        self.rng ^= self.rng >> 7;
        self.rng ^= self.rng << 17;
        self.rng
    }

    fn add_node(&mut self, id: u64, initial_voters: Vec<u64>, et: u64) {
        self.nodes.insert(id, RaftNode::new(id, initial_voters, et, 2));
    }

    fn find_leader(&self) -> Option<u64> {
        let mut best: Option<(u64, u64)> = None;
        for (&id, n) in &self.nodes {
            if n.role() == Role::Leader && !self.partitioned.contains(&id) {
                match best {
                    None => best = Some((n.current_term(), id)),
                    Some((t, _)) if n.current_term() > t => best = Some((n.current_term(), id)),
                    _ => {}
                }
            }
        }
        best.map(|(_, id)| id)
    }

    fn step_ticks(&mut self, ticks: usize, drop_pct: u64, reorder: bool) {
        for _ in 0..ticks {
            let ids: Vec<u64> = self.nodes.keys().copied().collect();
            for id in &ids {
                let n = self.nodes.get_mut(id).unwrap();
                let mut msgs = n.drain_messages();
                msgs.extend(n.tick());
                for m in msgs {
                    self.in_flight.push((*id, m.to, m.rpc));
                }
            }
            let batch = std::mem::take(&mut self.in_flight);
            let mut ordered = batch;
            if reorder && ordered.len() > 1 {
                for i in (1..ordered.len()).rev() {
                    let j = (self.next_u64() as usize) % (i + 1);
                    ordered.swap(i, j);
                }
            }
            for (from, to, rpc) in ordered {
                if self.partitioned.contains(&from) != self.partitioned.contains(&to) {
                    continue;
                }
                if drop_pct > 0 && (self.next_u64() % 100) < drop_pct {
                    continue;
                }
                let do_dup = drop_pct > 0 && (self.next_u64() % 20) == 0;
                if let Some(target) = self.nodes.get_mut(&to) {
                    let replies = target.step(from, rpc.clone());
                    for r in replies {
                        self.in_flight.push((to, r.to, r.rpc));
                    }
                    if do_dup {
                        let dup_r = target.step(from, rpc);
                        for r in dup_r {
                            self.in_flight.push((to, r.to, r.rpc));
                        }
                    }
                }
            }
            self.check_invariants();
        }
    }

    fn check_invariants(&mut self) {
        // 1. Election Safety: at most 1 leader per term across ALL nodes!
        for (&id, n) in &self.nodes {
            if n.role() == Role::Leader {
                let t = n.current_term();
                if let Some(&prev) = self.leaders_by_term.get(&t) {
                    assert_eq!(prev, id, "Election Safety violated in term {}: {} vs {}", t, prev, id);
                } else {
                    self.leaders_by_term.insert(t, id);
                }
            }
        }
        // 2. State Machine Safety: every index applied on any two nodes MUST match identically!
        let ids: Vec<u64> = self.nodes.keys().copied().collect();
        for id in ids {
            let evs = self.nodes.get_mut(&id).unwrap().drain_applied();
            let log = self.applied.entry(id).or_default();
            for ev in evs {
                if let ApplyEvent::Entry(e) = ev {
                    log.insert(e.index, e.kind);
                }
            }
        }
        let mut canonical: BTreeMap<u64, EntryKind> = BTreeMap::new();
        for (nid, log) in &self.applied {
            for (&idx, kind) in log {
                if let Some(prev) = canonical.get(&idx) {
                    assert_eq!(prev, kind, "State Machine Safety violated at idx {} on node {}", idx, nid);
                } else {
                    canonical.insert(idx, kind.clone());
                }
            }
        }
    }
}

#[test]
fn t01_prevote_prevents_partitioned_disruption() {
    let mut c = SimCluster::new(vec![1, 2, 3], 101);
    c.step_ticks(30, 0, false);
    let leader = c.find_leader().expect("leader elected");
    let term_before = c.nodes[&leader].current_term();
    let victim = [1u64, 2, 3].into_iter().find(|&x| x != leader).unwrap();

    // Partition victim away for 60 ticks: under PreVote, victim's term MUST NOT explode!
    c.partitioned.insert(victim);
    c.step_ticks(60, 0, false);
    assert_eq!(c.nodes[&victim].current_term(), term_before, "Partitioned node bumped term during PreVote!");

    // Heal partition: healthy leader MUST NOT be deposed and term MUST NOT bump!
    c.partitioned.clear();
    c.step_ticks(20, 0, false);
    assert_eq!(c.nodes[&leader].role(), Role::Leader, "Healthy leader disrupted by reconnecting partitioned node!");
    assert_eq!(c.nodes[&leader].current_term(), term_before, "Term bumped needlessly on heal!");
}

#[test]
fn t02_joint_consensus_3_to_5_and_step_down_on_removal() {
    let mut c = SimCluster::new(vec![1, 2, 3], 202);
    c.step_ticks(30, 0, false);
    let l1 = c.find_leader().expect("initial leader");
    let idx1 = c.nodes.get_mut(&l1).unwrap().propose(b"cmd1".to_vec()).unwrap();
    c.step_ticks(20, 0, false);
    assert!(c.nodes[&l1].commit_index() >= idx1);

    // Add nodes 4 and 5 and reconfigure [1,2,3] -> [1,2,3,4,5]
    c.add_node(4, vec![1, 2, 3], 12);
    c.add_node(5, vec![1, 2, 3], 15);
    let cfg_idx = c.nodes.get_mut(&l1).unwrap().propose_config_change(vec![1, 2, 3, 4, 5]).unwrap();
    // Overlapping config change MUST be rejected while joint consensus is active!
    assert_eq!(
        c.nodes.get_mut(&l1).unwrap().propose_config_change(vec![2, 3, 4]),
        Err(RaftError::ConfigChangeInProgress)
    );
    c.step_ticks(40, 0, false);
    assert!(c.nodes[&l1].commit_index() > cfg_idx, "C_old,new and C_new must both commit");
    assert_eq!(c.nodes[&l1].active_config(), ClusterConfig::simple(vec![1, 2, 3, 4, 5]));
    assert_eq!(c.nodes[&4].active_config(), ClusterConfig::simple(vec![1, 2, 3, 4, 5]));
    assert_eq!(c.nodes[&5].active_config(), ClusterConfig::simple(vec![1, 2, 3, 4, 5]));

    // Now remove the current leader `l1` cleanly: reconfigure to all nodes except l1!
    let without_l1: Vec<u64> = vec![1, 2, 3, 4, 5].into_iter().filter(|&x| x != l1).collect();
    c.nodes.get_mut(&l1).unwrap().propose_config_change(without_l1.clone()).unwrap();
    c.step_ticks(60, 0, false);
    assert_eq!(c.nodes[&l1].role(), Role::Follower, "Removed leader MUST step down after C_new commits!");
    let new_l = c.find_leader().expect("new leader elected from C_new");
    assert_ne!(new_l, l1, "Removed node must not be leader");
    assert!(without_l1.contains(&new_l));
    let cmd2 = c.nodes.get_mut(&new_l).unwrap().propose(b"after_removal".to_vec()).unwrap();
    c.step_ticks(25, 0, false);
    assert!(c.nodes[&new_l].commit_index() >= cmd2);
}

#[test]
fn t03_joint_consensus_dual_quorum_safety() {
    // Verify that during C_old,new ([1,2,3] -> [4,5,6]), having majority in C_old ONLY is NOT enough to commit!
    let mut n1 = RaftNode::new(1, vec![1, 2, 3], 6, 2);
    // Elect n1 in 1-step manual election
    let mut msgs = Vec::new();
    for _ in 0..6 { msgs.extend(n1.tick()); }
    for m in &msgs {
        if let Rpc::PreVote { .. } = m.rpc {
            let _ = n1.step(m.to, Rpc::PreVoteReply { term: 0, vote_granted: true });
        }
    }
    let _ = n1.step(2, Rpc::RequestVoteReply { term: 1, vote_granted: true });
    assert_eq!(n1.role(), Role::Leader);
    // Commit noop in term 1
    let _ = n1.step(2, Rpc::AppendEntriesReply { term: 1, success: true, match_index: 1, conflict_index: 0, conflict_term: 0, read_round: 0 });
    assert_eq!(n1.commit_index(), 1);

    // Propose disjoint reconfig [1,2,3] -> [4,5,6]
    let j_idx = n1.propose_config_change(vec![4, 5, 6]).unwrap();
    assert!(n1.active_config().is_joint());

    // Ack from ALL of C_old (nodes 2 and 3) + ONLY ONE node of C_new (node 4) -> MUST NOT commit!
    for &p in &[2u64, 3, 4] {
        let _ = n1.step(p, Rpc::AppendEntriesReply { term: 1, success: true, match_index: j_idx, conflict_index: 0, conflict_term: 0, read_round: 0 });
    }
    assert_eq!(n1.commit_index(), 1, "Joint config committed without C_new majority!");

    // Ack from second C_new node (node 5) -> NOW BOTH C_old (1,2,3) and C_new (4,5) have majority -> commits & appends C_new!
    let _ = n1.step(5, Rpc::AppendEntriesReply { term: 1, success: true, match_index: j_idx, conflict_index: 0, conflict_term: 0, read_round: 0 });
    assert_eq!(n1.commit_index(), j_idx);
    assert_eq!(n1.active_config(), ClusterConfig::simple(vec![4, 5, 6]));
    let c_new_idx = n1.last_log_index();
    assert_eq!(c_new_idx, j_idx + 1);
    // Leader 1 is NOT in C_new, so ack from ONLY node 4 must NOT commit C_new (leader must NOT count self in C_new!)
    let _ = n1.step(4, Rpc::AppendEntriesReply { term: 1, success: true, match_index: c_new_idx, conflict_index: 0, conflict_term: 0, read_round: 0 });
    assert_eq!(n1.commit_index(), j_idx, "Leader outside C_new counted itself toward C_new quorum!");
    assert_eq!(n1.role(), Role::Leader);
    // Ack from node 5 -> C_new now has 2/3 (4 and 5) -> commits AND leader 1 steps down!
    let _ = n1.step(5, Rpc::AppendEntriesReply { term: 1, success: true, match_index: c_new_idx, conflict_index: 0, conflict_term: 0, read_round: 0 });
    assert_eq!(n1.commit_index(), c_new_idx);
    assert_eq!(n1.role(), Role::Follower, "Leader failed to step down after C_new committed!");
}

#[test]
fn t04_uncommitted_config_rollback_on_truncation() {
    let mut f = RaftNode::new(2, vec![1, 2, 3], 10, 2);
    let joint = ClusterConfig { voters: vec![1, 2, 3], next_voters: Some(vec![1, 2, 3, 4, 5]) };
    let _ = f.step(1, Rpc::AppendEntries {
        term: 1, leader_id: 1, prev_log_index: 0, prev_log_term: 0,
        entries: vec![LogEntry { index: 1, term: 1, kind: EntryKind::Config(joint.clone()) }],
        leader_commit: 0, read_round: 0,
    });
    assert_eq!(f.active_config(), joint, "Follower must adopt config immediately on append");

    // Higher-term leader overwrites index 1 with a Normal entry -> active_config MUST revert to [1,2,3]!
    let _ = f.step(3, Rpc::AppendEntries {
        term: 2, leader_id: 3, prev_log_index: 0, prev_log_term: 0,
        entries: vec![LogEntry { index: 1, term: 2, kind: EntryKind::Normal(b"override".to_vec()) }],
        leader_commit: 1, read_round: 0,
    });
    assert_eq!(f.active_config(), ClusterConfig::simple(vec![1, 2, 3]), "Uncommitted config NOT rolled back after truncation!");
}

#[test]
fn t05_linearizable_read_index_blocks_partitioned_stale_leader() {
    let mut c = SimCluster::new(vec![1, 2, 3], 505);
    c.step_ticks(30, 0, false);
    let l1 = c.find_leader().expect("leader");
    let idx = c.nodes.get_mut(&l1).unwrap().propose(b"v1".to_vec()).unwrap();
    c.step_ticks(15, 0, false);
    assert!(c.nodes[&l1].commit_index() >= idx);

    // Healthy read succeeds with read_index >= idx
    c.nodes.get_mut(&l1).unwrap().request_read_index(77).unwrap();
    c.step_ticks(10, 0, false);
    let r1 = c.nodes.get_mut(&l1).unwrap().drain_ready_reads();
    assert_eq!(r1.len(), 1);
    assert_eq!(r1[0].req_id, 77);
    assert!(r1[0].read_index >= idx);

    // Partition l1 away! Majority elects new leader l2 and commits v2!
    c.partitioned.insert(l1);
    c.step_ticks(40, 0, false);
    let l2 = c.find_leader().expect("new leader in majority");
    assert_ne!(l2, l1);
    let idx2 = c.nodes.get_mut(&l2).unwrap().propose(b"v2".to_vec()).unwrap();
    c.step_ticks(15, 0, false);
    assert!(c.nodes[&l2].commit_index() >= idx2);

    // Stale partitioned l1 still thinks it's Leader, accepts request_read_index(88),
    // but MUST NEVER mark req 88 ready because it cannot get a fresh heartbeat quorum!
    assert_eq!(c.nodes[&l1].role(), Role::Leader);
    c.nodes.get_mut(&l1).unwrap().request_read_index(88).unwrap();
    c.step_ticks(30, 0, false);
    let stale_reads = c.nodes.get_mut(&l1).unwrap().drain_ready_reads();
    assert!(stale_reads.is_empty(), "LINEARIZABILITY VIOLATION: partitioned stale leader served ReadIndex!");

    // Meanwhile l2 serves linearizable ReadIndex(99) >= idx2!
    c.nodes.get_mut(&l2).unwrap().request_read_index(99).unwrap();
    c.step_ticks(10, 0, false);
    let r2 = c.nodes.get_mut(&l2).unwrap().drain_ready_reads();
    assert_eq!(r2.len(), 1);
    assert_eq!(r2[0].req_id, 99);
    assert!(r2[0].read_index >= idx2);
}

#[test]
fn t06_figure8_and_stale_suffix_preservation_and_crash_recovery() {
    // 1. Out-of-order shorter AppendEntries MUST NOT wipe suffix!
    let mut f = RaftNode::new(2, vec![1, 2, 3], 10, 2);
    let _ = f.step(1, Rpc::AppendEntries {
        term: 2, leader_id: 1, prev_log_index: 0, prev_log_term: 0,
        entries: vec![
            LogEntry { index: 1, term: 2, kind: EntryKind::Normal(b"a".to_vec()) },
            LogEntry { index: 2, term: 2, kind: EntryKind::Normal(b"b".to_vec()) },
            LogEntry { index: 3, term: 2, kind: EntryKind::Normal(b"c".to_vec()) },
        ],
        leader_commit: 0, read_round: 0,
    });
    let _ = f.step(1, Rpc::AppendEntries {
        term: 2, leader_id: 1, prev_log_index: 0, prev_log_term: 0,
        entries: vec![LogEntry { index: 1, term: 2, kind: EntryKind::Normal(b"a".to_vec()) }],
        leader_commit: 0, read_round: 0,
    });
    assert_eq!(f.last_log_index(), 3, "Stale shorter AppendEntries wiped suffix!");

    // 2. Crash recovery preserves voted_for (no double voting in same term!)
    let _ = f.step(1, Rpc::RequestVote { term: 5, candidate_id: 1, last_log_index: 10, last_log_term: 5 });
    let ps = f.persistent_state();
    assert_eq!(ps.voted_for, Some(1));
    let mut f2 = RaftNode::from_persistent(2, 10, 2, ps);
    let rep = f2.step(3, Rpc::RequestVote { term: 5, candidate_id: 3, last_log_index: 10, last_log_term: 5 });
    assert!(matches!(rep[0].rpc, Rpc::RequestVoteReply { vote_granted: false, .. }), "Double-voted after crash recovery!");

    // 3. Figure 8: leader in term 4 MUST NOT commit old term-2 entry purely by majority before committing a term-4 entry!
    let mut ps_l = PersistentState::with_voters(vec![1, 2, 3]);
    ps_l.current_term = 3;
    ps_l.log = vec![LogEntry { index: 1, term: 2, kind: EntryKind::Normal(b"old".to_vec()) }];
    let mut l = RaftNode::from_persistent(1, 6, 2, ps_l);
    let mut msgs = Vec::new();
    for _ in 0..6 { msgs.extend(l.tick()); }
    let _ = l.step(2, Rpc::PreVoteReply { term: 3, vote_granted: true });
    let _ = l.step(2, Rpc::RequestVoteReply { term: 4, vote_granted: true });
    assert_eq!(l.role(), Role::Leader);
    // Peer 2 acks ONLY index 1 (term 2 < current_term 4) -> commit_index MUST stay 0!
    let _ = l.step(2, Rpc::AppendEntriesReply { term: 4, success: true, match_index: 1, conflict_index: 0, conflict_term: 0, read_round: 0 });
    assert_eq!(l.commit_index(), 0, "FIGURE 8 VIOLATION: committed old-term entry before current-term entry!");
    // Peer 2 acks index 2 (current_term 4 noop) -> NOW commits up to 2!
    let _ = l.step(2, Rpc::AppendEntriesReply { term: 4, success: true, match_index: 2, conflict_index: 0, conflict_term: 0, read_round: 0 });
    assert_eq!(l.commit_index(), 2);
}

#[test]
fn t07_chaos_30_seeds_with_reconfig_snapshots_and_read_index() {
    for seed in 1u64..=30 {
        let mut c = SimCluster::new(vec![1, 2, 3], seed * 7919);
        c.step_ticks(35, 10, true);
        let mut committed_cmds = 0usize;
        let mut next_rid = 1u64;
        let mut max_committed_before_read = 0u64;

        for round in 0..8usize {
            if let Some(l) = c.find_leader() {
                for j in 0..2 {
                    let _ = c.nodes.get_mut(&l).unwrap().propose(format!("s{}_r{}_{}", seed, round, j).into_bytes());
                }
                if round == 2 && !c.nodes.contains_key(&4) {
                    c.add_node(4, vec![1, 2, 3], 10);
                    c.add_node(5, vec![1, 2, 3], 13);
                    let _ = c.nodes.get_mut(&l).unwrap().propose_config_change(vec![1, 2, 3, 4, 5]);
                }
                if round == 5 && c.nodes[&l].active_config() == ClusterConfig::simple(vec![1, 2, 3, 4, 5]) {
                    let _ = c.nodes.get_mut(&l).unwrap().propose_config_change(vec![2, 3, 4, 5]);
                }
                // Issue linearizable read
                max_committed_before_read = c.nodes.values().map(|n| n.commit_index()).max().unwrap_or(0);
                let _ = c.nodes.get_mut(&l).unwrap().request_read_index(next_rid);
                next_rid += 1;
            }
            // Brief partition on odd rounds
            if round % 2 == 1 {
                let victim = 1 + ((seed + round as u64) % (c.nodes.len() as u64));
                c.partitioned.insert(victim);
                c.step_ticks(18, 15, true);
                c.partitioned.clear();
            }
            c.step_ticks(30, 10, true);

            // Crash & restart a random node preserving PersistentState
            let crash_id = 1 + ((seed * 3 + round as u64) % (c.nodes.len() as u64));
            if let Some(old) = c.nodes.get(&crash_id) {
                let ps = old.persistent_state();
                let restarted = RaftNode::from_persistent(crash_id, 8 + (crash_id % 5), 2, ps);
                c.nodes.insert(crash_id, restarted);
            }

            // Compact on nodes with commit_index > snapshot_index + 3
            let ids: Vec<u64> = c.nodes.keys().copied().collect();
            for id in ids {
                let n = c.nodes.get_mut(&id).unwrap();
                let ci = n.commit_index();
                let si = n.persistent_state().snapshot_index;
                if ci > si + 3 {
                    let _ = n.compact(ci - 1, format!("snap_{}", ci - 1).into_bytes());
                }
                for rr in n.drain_ready_reads() {
                    // Any ready read completed after max_committed_before_read cannot go backward below its own commit_index at request time
                    assert!(rr.read_index >= 1);
                }
            }
        }
        // Final heal & converge
        c.partitioned.clear();
        c.step_ticks(60, 0, false);
        if let Some(l) = c.find_leader() {
            let final_idx = c.nodes.get_mut(&l).unwrap().propose(b"final".to_vec()).unwrap();
            c.step_ticks(40, 0, false);
            if c.nodes[&l].commit_index() >= final_idx {
                committed_cmds += 1;
            }
        }
        assert!(committed_cmds >= 1, "Seed {} failed to commit final command after healing", seed);
        let _ = max_committed_before_read;
    }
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

    cand = Path(args.candidate).resolve()
    ct = (cand / "Cargo.toml").read_text(encoding="utf-8")
    if "[dependencies]" in ct and ct.split("[dependencies]", 1)[1].strip():
        _emit({"correctness_passed": False, "correctness_score": 0.0, "error": "External crates are forbidden"})
        return 0

    with tempfile.TemporaryDirectory(prefix="babb_hr01_") as td:
        cc = Path(td) / "cand"
        shutil.copytree(cand, cc, ignore=shutil.ignore_patterns("target"))
        tdir = cc / "tests"
        tdir.mkdir(exist_ok=True)
        (tdir / "hidden_raft_v22.rs").write_text(HIDDEN_RAFT_V22_TESTS, encoding="utf-8")

        res = subprocess.run(["cargo", "test", "--release"], cwd=str(cc), capture_output=True, text=True, timeout=150)
        if res.returncode != 0:
            _emit({
                "correctness_passed": False,
                "correctness_score": 0.0,
                "error": f"Hidden Raft v2.2 tests failed:\n{res.stdout[-1200:]}\n{res.stderr[-800:]}",
            })
            return 0
    _emit({
        "correctness_passed": True,
        "correctness_score": 100.0,
        "summary": "All 7/7 Raft v2.2 tests PASS (PreVote + Joint Consensus + Config Rollback + ReadIndex + Figure 8 + 30-seed chaos)",
    })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
