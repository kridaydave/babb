use std::collections::{HashMap, HashSet};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Role {
    Follower,
    PreCandidate,
    Candidate,
    Leader,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ClusterConfig {
    pub voters: Vec<u64>,
    pub next_voters: Option<Vec<u64>>,
}

impl ClusterConfig {
    pub fn simple(mut voters: Vec<u64>) -> Self {
        voters.sort_unstable();
        voters.dedup();
        Self { voters, next_voters: None }
    }

    pub fn is_joint(&self) -> bool {
        self.next_voters.is_some()
    }

    pub fn is_voter(&self, id: u64) -> bool {
        self.voters.contains(&id)
            || self.next_voters.as_ref().map_or(false, |nv| nv.contains(&id))
    }

    pub fn all_peers(&self) -> Vec<u64> {
        let mut v = self.voters.clone();
        if let Some(nv) = &self.next_voters {
            v.extend(nv.iter().copied());
        }
        v.sort_unstable();
        v.dedup();
        v
    }

    pub fn has_quorum(&self, acks: &HashSet<u64>) -> bool {
        let old_cnt = self.voters.iter().filter(|id| acks.contains(id)).count();
        if old_cnt * 2 <= self.voters.len() {
            return false;
        }
        if let Some(nv) = &self.next_voters {
            let new_cnt = nv.iter().filter(|id| acks.contains(id)).count();
            if new_cnt * 2 <= nv.len() {
                return false;
            }
        }
        true
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EntryKind {
    Normal(Vec<u8>),
    Noop,
    Config(ClusterConfig),
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LogEntry {
    pub index: u64,
    pub term: u64,
    pub kind: EntryKind,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PersistentState {
    pub current_term: u64,
    pub voted_for: Option<u64>,
    pub snapshot_index: u64,
    pub snapshot_term: u64,
    pub snapshot_data: Vec<u8>,
    pub snapshot_config: ClusterConfig,
    pub log: Vec<LogEntry>,
}

impl PersistentState {
    pub fn with_voters(voters: Vec<u64>) -> Self {
        Self {
            current_term: 0,
            voted_for: None,
            snapshot_index: 0,
            snapshot_term: 0,
            snapshot_data: Vec::new(),
            snapshot_config: ClusterConfig::simple(voters),
            log: Vec::new(),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Rpc {
    PreVote {
        next_term: u64,
        candidate_id: u64,
        last_log_index: u64,
        last_log_term: u64,
    },
    PreVoteReply {
        term: u64,
        vote_granted: bool,
    },
    RequestVote {
        term: u64,
        candidate_id: u64,
        last_log_index: u64,
        last_log_term: u64,
    },
    RequestVoteReply {
        term: u64,
        vote_granted: bool,
    },
    AppendEntries {
        term: u64,
        leader_id: u64,
        prev_log_index: u64,
        prev_log_term: u64,
        entries: Vec<LogEntry>,
        leader_commit: u64,
        read_round: u64,
    },
    AppendEntriesReply {
        term: u64,
        success: bool,
        match_index: u64,
        conflict_index: u64,
        conflict_term: u64,
        read_round: u64,
    },
    InstallSnapshot {
        term: u64,
        leader_id: u64,
        last_included_index: u64,
        last_included_term: u64,
        last_included_config: ClusterConfig,
        data: Vec<u8>,
    },
    InstallSnapshotReply {
        term: u64,
        match_index: u64,
    },
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct OutboundMsg {
    pub to: u64,
    pub rpc: Rpc,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ApplyEvent {
    Entry(LogEntry),
    Snapshot {
        index: u64,
        term: u64,
        config: ClusterConfig,
        data: Vec<u8>,
    },
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ReadyRead {
    pub req_id: u64,
    pub read_index: u64,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum RaftError {
    NotLeader,
    ConfigChangeInProgress,
    InvalidConfig,
}

struct PendingRead {
    req_id: u64,
    read_index: u64,
    round: u64,
}

pub struct RaftNode {
    id: u64,
    election_timeout: u64,
    heartbeat_interval: u64,
    state: PersistentState,
    active_cfg: ClusterConfig,
    role: Role,
    leader_id: Option<u64>,
    commit_index: u64,
    last_applied: u64,
    ticks_since_heard: u64,
    heartbeat_ticks: u64,
    pre_votes: HashSet<u64>,
    votes: HashSet<u64>,
    next_index: HashMap<u64, u64>,
    match_index: HashMap<u64, u64>,
    noop_index: u64,
    read_round: u64,
    peer_read_ack: HashMap<u64, u64>,
    pending_reads: Vec<PendingRead>,
    ready_reads: Vec<ReadyRead>,
    pending_msgs: Vec<OutboundMsg>,
    pending_apply: Vec<ApplyEvent>,
}

impl RaftNode {
    pub fn new(id: u64, voters: Vec<u64>, election_timeout: u64, heartbeat_interval: u64) -> Self {
        Self::from_persistent(id, election_timeout, heartbeat_interval, PersistentState::with_voters(voters))
    }

    pub fn from_persistent(
        id: u64,
        election_timeout: u64,
        heartbeat_interval: u64,
        state: PersistentState,
    ) -> Self {
        let snap_idx = state.snapshot_index;
        let cfg = Self::compute_config(&state, state.snapshot_index + state.log.len() as u64);
        Self {
            id,
            election_timeout: election_timeout.max(1),
            heartbeat_interval: heartbeat_interval.max(1),
            state,
            active_cfg: cfg,
            role: Role::Follower,
            leader_id: None,
            commit_index: snap_idx,
            last_applied: snap_idx,
            ticks_since_heard: 0,
            heartbeat_ticks: 0,
            pre_votes: HashSet::new(),
            votes: HashSet::new(),
            next_index: HashMap::new(),
            match_index: HashMap::new(),
            noop_index: 0,
            read_round: 0,
            peer_read_ack: HashMap::new(),
            pending_reads: Vec::new(),
            ready_reads: Vec::new(),
            pending_msgs: Vec::new(),
            pending_apply: Vec::new(),
        }
    }

    fn compute_config(state: &PersistentState, up_to_index: u64) -> ClusterConfig {
        for e in state.log.iter().rev() {
            if e.index <= up_to_index {
                if let EntryKind::Config(c) = &e.kind {
                    return c.clone();
                }
            }
        }
        state.snapshot_config.clone()
    }

    fn refresh_config(&mut self) {
        self.active_cfg = Self::compute_config(&self.state, self.last_log_index());
        if self.role == Role::Leader {
            let last = self.last_log_index();
            for p in self.active_cfg.all_peers() {
                if p != self.id {
                    self.next_index.entry(p).or_insert(last + 1);
                    self.match_index.entry(p).or_insert(0);
                }
            }
        }
    }

    pub fn id(&self) -> u64 { self.id }
    pub fn role(&self) -> Role { self.role }
    pub fn current_term(&self) -> u64 { self.state.current_term }
    pub fn leader_id(&self) -> Option<u64> { self.leader_id }
    pub fn commit_index(&self) -> u64 { self.commit_index }
    pub fn last_log_index(&self) -> u64 { self.state.snapshot_index + self.state.log.len() as u64 }
    pub fn active_config(&self) -> ClusterConfig { self.active_cfg.clone() }
    pub fn persistent_state(&self) -> PersistentState { self.state.clone() }

    pub fn last_log_term(&self) -> u64 {
        self.state.log.last().map(|e| e.term).unwrap_or(self.state.snapshot_term)
    }

    fn term_at(&self, idx: u64) -> Option<u64> {
        if idx == 0 { return Some(0); }
        if idx == self.state.snapshot_index { return Some(self.state.snapshot_term); }
        if idx < self.state.snapshot_index { return None; }
        let offset = (idx - self.state.snapshot_index - 1) as usize;
        self.state.log.get(offset).map(|e| e.term)
    }

    fn entry_at(&self, idx: u64) -> Option<&LogEntry> {
        if idx <= self.state.snapshot_index { return None; }
        let offset = (idx - self.state.snapshot_index - 1) as usize;
        self.state.log.get(offset)
    }

    fn is_up_to_date(&self, last_idx: u64, last_term: u64) -> bool {
        let my_term = self.last_log_term();
        let my_idx = self.last_log_index();
        last_term > my_term || (last_term == my_term && last_idx >= my_idx)
    }

    fn become_follower(&mut self, term: u64, leader: Option<u64>) {
        if term > self.state.current_term {
            self.state.current_term = term;
            self.state.voted_for = None;
        }
        self.role = Role::Follower;
        self.leader_id = leader;
        self.pre_votes.clear();
        self.votes.clear();
        self.pending_reads.clear();
        self.peer_read_ack.clear();
    }

    fn start_pre_election(&mut self, out: &mut Vec<OutboundMsg>) {
        if !self.active_cfg.is_voter(self.id) {
            self.ticks_since_heard = 0;
            return;
        }
        self.role = Role::PreCandidate;
        self.leader_id = None;
        self.ticks_since_heard = 0;
        self.pre_votes.clear();
        self.pre_votes.insert(self.id);

        if self.active_cfg.has_quorum(&self.pre_votes) {
            self.start_real_election(out);
            return;
        }
        let next_term = self.state.current_term + 1;
        let lli = self.last_log_index();
        let llt = self.last_log_term();
        for p in self.active_cfg.all_peers() {
            if p != self.id {
                out.push(OutboundMsg {
                    to: p,
                    rpc: Rpc::PreVote {
                        next_term,
                        candidate_id: self.id,
                        last_log_index: lli,
                        last_log_term: llt,
                    },
                });
            }
        }
    }

    fn start_real_election(&mut self, out: &mut Vec<OutboundMsg>) {
        if !self.active_cfg.is_voter(self.id) {
            self.role = Role::Follower;
            return;
        }
        self.state.current_term += 1;
        self.state.voted_for = Some(self.id);
        self.role = Role::Candidate;
        self.leader_id = None;
        self.ticks_since_heard = 0;
        self.pre_votes.clear();
        self.votes.clear();
        self.votes.insert(self.id);

        if self.active_cfg.has_quorum(&self.votes) {
            self.become_leader(out);
            return;
        }
        let term = self.state.current_term;
        let lli = self.last_log_index();
        let llt = self.last_log_term();
        for p in self.active_cfg.all_peers() {
            if p != self.id {
                out.push(OutboundMsg {
                    to: p,
                    rpc: Rpc::RequestVote {
                        term,
                        candidate_id: self.id,
                        last_log_index: lli,
                        last_log_term: llt,
                    },
                });
            }
        }
    }

    fn become_leader(&mut self, out: &mut Vec<OutboundMsg>) {
        self.role = Role::Leader;
        self.leader_id = Some(self.id);
        self.heartbeat_ticks = 0;
        self.next_index.clear();
        self.match_index.clear();
        self.peer_read_ack.clear();
        self.pending_reads.clear();

        // Append current-term Noop entry (Ongaro §6.4 / Figure 8 barrier)
        let noop_idx = self.last_log_index() + 1;
        self.state.log.push(LogEntry {
            index: noop_idx,
            term: self.state.current_term,
            kind: EntryKind::Noop,
        });
        self.noop_index = noop_idx;

        for p in self.active_cfg.all_peers() {
            if p != self.id {
                self.next_index.insert(p, self.last_log_index() + 1);
                self.match_index.insert(p, 0);
            }
        }
        self.maybe_advance_commit(out);
        if self.role == Role::Leader {
            self.broadcast_append_entries(out);
        }
    }

    fn send_to_peer(&self, peer: u64, out: &mut Vec<OutboundMsg>) {
        let next_idx = *self.next_index.get(&peer).unwrap_or(&(self.last_log_index() + 1));
        if next_idx <= self.state.snapshot_index {
            out.push(OutboundMsg {
                to: peer,
                rpc: Rpc::InstallSnapshot {
                    term: self.state.current_term,
                    leader_id: self.id,
                    last_included_index: self.state.snapshot_index,
                    last_included_term: self.state.snapshot_term,
                    last_included_config: self.state.snapshot_config.clone(),
                    data: self.state.snapshot_data.clone(),
                },
            });
            return;
        }
        let prev_idx = next_idx - 1;
        let prev_term = self.term_at(prev_idx).unwrap_or(0);
        let start_off = (next_idx - self.state.snapshot_index - 1) as usize;
        let entries = if start_off < self.state.log.len() {
            self.state.log[start_off..].to_vec()
        } else {
            Vec::new()
        };
        out.push(OutboundMsg {
            to: peer,
            rpc: Rpc::AppendEntries {
                term: self.state.current_term,
                leader_id: self.id,
                prev_log_index: prev_idx,
                prev_log_term: prev_term,
                entries,
                leader_commit: self.commit_index,
                read_round: self.read_round,
            },
        });
    }

    fn broadcast_append_entries(&self, out: &mut Vec<OutboundMsg>) {
        for p in self.active_cfg.all_peers() {
            if p != self.id {
                self.send_to_peer(p, out);
            }
        }
    }

    fn has_uncommitted_config(&self) -> bool {
        self.state.log.iter().any(|e| e.index > self.commit_index && matches!(e.kind, EntryKind::Config(_)))
    }

    fn maybe_advance_commit(&mut self, out: &mut Vec<OutboundMsg>) {
        if self.role != Role::Leader { return; }
        let last = self.last_log_index();
        let mut new_commit = self.commit_index;
        for n in (self.commit_index + 1)..=last {
            if self.term_at(n) != Some(self.state.current_term) {
                continue;
            }
            let mut acks = HashSet::new();
            if self.active_cfg.is_voter(self.id) {
                acks.insert(self.id);
            }
            for (&p, &mi) in &self.match_index {
                if mi >= n {
                    acks.insert(p);
                }
            }
            if self.active_cfg.has_quorum(&acks) {
                new_commit = n;
            }
        }
        if new_commit > self.commit_index {
            self.commit_index = new_commit;
            self.check_ready_reads();

            // Check if a Joint Consensus config C_old,new just committed and needs C_new appended!
            if let Some(new_v) = self.active_cfg.next_voters.clone() {
                if !self.has_uncommitted_config() {
                    let c_new = ClusterConfig::simple(new_v);
                    let idx = self.last_log_index() + 1;
                    self.state.log.push(LogEntry {
                        index: idx,
                        term: self.state.current_term,
                        kind: EntryKind::Config(c_new),
                    });
                    self.refresh_config();
                    // Re-check commit immediately (e.g., if C_new is single-node leader!)
                    self.maybe_advance_commit(out);
                    if self.role == Role::Leader {
                        self.broadcast_append_entries(out);
                    }
                    return;
                }
            }

            // If C_new is committed (non-joint, no uncommitted config) and leader is NOT in C_new -> step down!
            if !self.active_cfg.is_joint() && !self.has_uncommitted_config() && !self.active_cfg.is_voter(self.id) {
                self.become_follower(self.state.current_term, None);
            }
        } else {
            self.check_ready_reads();
        }
    }

    fn check_ready_reads(&mut self) {
        if self.role != Role::Leader { return; }
        if self.commit_index < self.noop_index { return; }
        let mut still_pending = Vec::new();
        for req in self.pending_reads.drain(..) {
            if self.commit_index >= req.read_index {
                let mut acks = HashSet::new();
                if self.active_cfg.is_voter(self.id) {
                    acks.insert(self.id);
                }
                for (&p, &r) in &self.peer_read_ack {
                    if r >= req.round {
                        acks.insert(p);
                    }
                }
                if self.active_cfg.has_quorum(&acks) {
                    self.ready_reads.push(ReadyRead {
                        req_id: req.req_id,
                        read_index: req.read_index,
                    });
                    continue;
                }
            }
            still_pending.push(req);
        }
        self.pending_reads = still_pending;
    }

    pub fn tick(&mut self) -> Vec<OutboundMsg> {
        let mut out = std::mem::take(&mut self.pending_msgs);
        match self.role {
            Role::Leader => {
                self.heartbeat_ticks += 1;
                if self.heartbeat_ticks >= self.heartbeat_interval {
                    self.heartbeat_ticks = 0;
                    self.broadcast_append_entries(&mut out);
                }
            }
            Role::Follower | Role::PreCandidate | Role::Candidate => {
                self.ticks_since_heard += 1;
                if self.ticks_since_heard >= self.election_timeout {
                    self.start_pre_election(&mut out);
                }
            }
        }
        out
    }

    pub fn step(&mut self, from: u64, rpc: Rpc) -> Vec<OutboundMsg> {
        let mut out = std::mem::take(&mut self.pending_msgs);
        match rpc {
            Rpc::PreVote { next_term, candidate_id: _, last_log_index, last_log_term } => {
                // PreVote NEVER bumps current_term or causes leader step-down!
                let leader_lease_active = self.role == Role::Leader
                    || (self.leader_id.is_some() && self.ticks_since_heard < self.election_timeout);
                let grant = !leader_lease_active
                    && next_term > self.state.current_term
                    && self.is_up_to_date(last_log_index, last_log_term);
                out.push(OutboundMsg {
                    to: from,
                    rpc: Rpc::PreVoteReply { term: self.state.current_term, vote_granted: grant },
                });
            }
            Rpc::PreVoteReply { term, vote_granted } => {
                if term > self.state.current_term {
                    self.become_follower(term, None);
                    return out;
                }
                if self.role == Role::PreCandidate && vote_granted {
                    self.pre_votes.insert(from);
                    if self.active_cfg.has_quorum(&self.pre_votes) {
                        self.start_real_election(&mut out);
                    }
                }
            }
            Rpc::RequestVote { term, candidate_id, last_log_index, last_log_term } => {
                if term > self.state.current_term {
                    self.become_follower(term, None);
                }
                let mut granted = false;
                if term == self.state.current_term {
                    let can_vote = self.state.voted_for.is_none() || self.state.voted_for == Some(candidate_id);
                    if can_vote && self.is_up_to_date(last_log_index, last_log_term) {
                        self.state.voted_for = Some(candidate_id);
                        self.ticks_since_heard = 0;
                        granted = true;
                    }
                }
                out.push(OutboundMsg {
                    to: from,
                    rpc: Rpc::RequestVoteReply { term: self.state.current_term, vote_granted: granted },
                });
            }
            Rpc::RequestVoteReply { term, vote_granted } => {
                if term > self.state.current_term {
                    self.become_follower(term, None);
                    return out;
                }
                if self.role == Role::Candidate && term == self.state.current_term && vote_granted {
                    self.votes.insert(from);
                    if self.active_cfg.has_quorum(&self.votes) {
                        self.become_leader(&mut out);
                    }
                }
            }
            Rpc::AppendEntries { term, leader_id, prev_log_index, prev_log_term, entries, leader_commit, read_round } => {
                if term < self.state.current_term {
                    out.push(OutboundMsg {
                        to: from,
                        rpc: Rpc::AppendEntriesReply {
                            term: self.state.current_term,
                            success: false,
                            match_index: 0,
                            conflict_index: 0,
                            conflict_term: 0,
                            read_round,
                        },
                    });
                    return out;
                }
                if term > self.state.current_term || self.role != Role::Follower {
                    self.become_follower(term, Some(leader_id));
                } else {
                    self.leader_id = Some(leader_id);
                }
                self.ticks_since_heard = 0;

                // Handle stale prev_log_index inside our snapshot
                let (eff_prev_idx, eff_prev_term, eff_entries) = if prev_log_index < self.state.snapshot_index {
                    let skip = (self.state.snapshot_index - prev_log_index) as usize;
                    if skip > entries.len() {
                        out.push(OutboundMsg {
                            to: from,
                            rpc: Rpc::AppendEntriesReply {
                                term: self.state.current_term,
                                success: true,
                                match_index: self.state.snapshot_index,
                                conflict_index: 0,
                                conflict_term: 0,
                                read_round,
                            },
                        });
                        return out;
                    }
                    let slice = entries[skip..].to_vec();
                    (self.state.snapshot_index, self.state.snapshot_term, slice)
                } else {
                    (prev_log_index, prev_log_term, entries)
                };

                // PrevLog check
                if eff_prev_idx > self.last_log_index() {
                    out.push(OutboundMsg {
                        to: from,
                        rpc: Rpc::AppendEntriesReply {
                            term: self.state.current_term,
                            success: false,
                            match_index: 0,
                            conflict_index: self.last_log_index() + 1,
                            conflict_term: 0,
                            read_round,
                        },
                    });
                    return out;
                }
                if self.term_at(eff_prev_idx) != Some(eff_prev_term) {
                    let c_term = self.term_at(eff_prev_idx).unwrap_or(0);
                    let mut c_idx = eff_prev_idx;
                    while c_idx > self.state.snapshot_index + 1 && self.term_at(c_idx - 1) == Some(c_term) {
                        c_idx -= 1;
                    }
                    out.push(OutboundMsg {
                        to: from,
                        rpc: Rpc::AppendEntriesReply {
                            term: self.state.current_term,
                            success: false,
                            match_index: 0,
                            conflict_index: c_idx,
                            conflict_term: c_term,
                            read_round,
                        },
                    });
                    return out;
                }

                // Suffix-preserving merge + config rollback on conflict!
                let last_new_idx = eff_prev_idx + eff_entries.len() as u64;
                let mut mutated = false;
                for ent in eff_entries {
                    if ent.index <= self.state.snapshot_index { continue; }
                    let off = (ent.index - self.state.snapshot_index - 1) as usize;
                    if off < self.state.log.len() {
                        if self.state.log[off].term != ent.term {
                            self.state.log.truncate(off);
                            self.state.log.push(ent);
                            mutated = true;
                        }
                    } else {
                        self.state.log.push(ent);
                        mutated = true;
                    }
                }
                if mutated {
                    self.refresh_config();
                }

                if leader_commit > self.commit_index {
                    self.commit_index = leader_commit.min(last_new_idx).max(self.commit_index);
                }

                out.push(OutboundMsg {
                    to: from,
                    rpc: Rpc::AppendEntriesReply {
                        term: self.state.current_term,
                        success: true,
                        match_index: last_new_idx.max(self.state.snapshot_index),
                        conflict_index: 0,
                        conflict_term: 0,
                        read_round,
                    },
                });
            }
            Rpc::AppendEntriesReply { term, success, match_index, conflict_index, conflict_term, read_round } => {
                if term > self.state.current_term {
                    self.become_follower(term, None);
                    return out;
                }
                if self.role != Role::Leader || term != self.state.current_term {
                    return out;
                }
                if read_round > 0 {
                    let cur = self.peer_read_ack.entry(from).or_insert(0);
                    if read_round > *cur { *cur = read_round; }
                }
                if success {
                    let mi = self.match_index.entry(from).or_insert(0);
                    if match_index > *mi { *mi = match_index; }
                    let ni = self.next_index.entry(from).or_insert(1);
                    if match_index + 1 > *ni { *ni = match_index + 1; }
                    self.maybe_advance_commit(&mut out);
                } else {
                    self.check_ready_reads();
                    let cur_ni = *self.next_index.get(&from).unwrap_or(&1);
                    let mut new_ni = if conflict_term > 0 {
                        let mut found = None;
                        for e in self.state.log.iter().rev() {
                            if e.term == conflict_term { found = Some(e.index + 1); break; }
                        }
                        found.unwrap_or(conflict_index.max(1))
                    } else if conflict_index > 0 {
                        conflict_index
                    } else {
                        cur_ni.saturating_sub(1).max(1)
                    };
                    if new_ni >= cur_ni && cur_ni > 1 {
                        new_ni = cur_ni - 1;
                    }
                    self.next_index.insert(from, new_ni.max(1));
                    self.send_to_peer(from, &mut out);
                }
            }
            Rpc::InstallSnapshot { term, leader_id, last_included_index, last_included_term, last_included_config, data } => {
                if term < self.state.current_term {
                    out.push(OutboundMsg {
                        to: from,
                        rpc: Rpc::InstallSnapshotReply { term: self.state.current_term, match_index: 0 },
                    });
                    return out;
                }
                if term > self.state.current_term || self.role != Role::Follower {
                    self.become_follower(term, Some(leader_id));
                } else {
                    self.leader_id = Some(leader_id);
                }
                self.ticks_since_heard = 0;

                if last_included_index <= self.state.snapshot_index || last_included_index <= self.commit_index {
                    out.push(OutboundMsg {
                        to: from,
                        rpc: Rpc::InstallSnapshotReply {
                            term: self.state.current_term,
                            match_index: self.commit_index.max(self.state.snapshot_index),
                        },
                    });
                    return out;
                }

                if self.term_at(last_included_index) == Some(last_included_term) {
                    let drop_cnt = (last_included_index - self.state.snapshot_index) as usize;
                    if drop_cnt <= self.state.log.len() {
                        self.state.log.drain(0..drop_cnt);
                    } else {
                        self.state.log.clear();
                    }
                } else {
                    self.state.log.clear();
                }

                self.state.snapshot_index = last_included_index;
                self.state.snapshot_term = last_included_term;
                self.state.snapshot_config = last_included_config.clone();
                self.state.snapshot_data = data.clone();
                self.commit_index = self.commit_index.max(last_included_index);
                self.last_applied = self.last_applied.max(last_included_index);
                self.refresh_config();

                self.pending_apply.push(ApplyEvent::Snapshot {
                    index: last_included_index,
                    term: last_included_term,
                    config: last_included_config,
                    data,
                });

                out.push(OutboundMsg {
                    to: from,
                    rpc: Rpc::InstallSnapshotReply {
                        term: self.state.current_term,
                        match_index: last_included_index,
                    },
                });
            }
            Rpc::InstallSnapshotReply { term, match_index } => {
                if term > self.state.current_term {
                    self.become_follower(term, None);
                    return out;
                }
                if self.role != Role::Leader || term != self.state.current_term {
                    return out;
                }
                let mi = self.match_index.entry(from).or_insert(0);
                if match_index > *mi { *mi = match_index; }
                let ni = self.next_index.entry(from).or_insert(1);
                if match_index + 1 > *ni { *ni = match_index + 1; }
                self.maybe_advance_commit(&mut out);
            }
        }
        out
    }

    pub fn propose(&mut self, data: Vec<u8>) -> Result<u64, RaftError> {
        if self.role != Role::Leader { return Err(RaftError::NotLeader); }
        let idx = self.last_log_index() + 1;
        self.state.log.push(LogEntry {
            index: idx,
            term: self.state.current_term,
            kind: EntryKind::Normal(data),
        });
        let mut out = Vec::new();
        self.maybe_advance_commit(&mut out);
        if self.role == Role::Leader {
            self.broadcast_append_entries(&mut out);
        }
        self.pending_msgs.extend(out);
        Ok(idx)
    }

    pub fn propose_config_change(&mut self, mut new_voters: Vec<u64>) -> Result<u64, RaftError> {
        if self.role != Role::Leader { return Err(RaftError::NotLeader); }
        if new_voters.is_empty() { return Err(RaftError::InvalidConfig); }
        let orig_len = new_voters.len();
        new_voters.sort_unstable();
        new_voters.dedup();
        if new_voters.len() != orig_len { return Err(RaftError::InvalidConfig); }
        if self.commit_index < self.noop_index || self.active_cfg.is_joint() || self.has_uncommitted_config() {
            return Err(RaftError::ConfigChangeInProgress);
        }
        let joint = ClusterConfig {
            voters: self.active_cfg.voters.clone(),
            next_voters: Some(new_voters),
        };
        let idx = self.last_log_index() + 1;
        self.state.log.push(LogEntry {
            index: idx,
            term: self.state.current_term,
            kind: EntryKind::Config(joint),
        });
        self.refresh_config();
        let mut out = Vec::new();
        self.maybe_advance_commit(&mut out);
        if self.role == Role::Leader {
            self.broadcast_append_entries(&mut out);
        }
        self.pending_msgs.extend(out);
        Ok(idx)
    }

    pub fn request_read_index(&mut self, req_id: u64) -> Result<(), RaftError> {
        if self.role != Role::Leader { return Err(RaftError::NotLeader); }
        self.read_round += 1;
        let round = self.read_round;
        let ridx = self.commit_index.max(self.noop_index);
        self.pending_reads.push(PendingRead { req_id, read_index: ridx, round });
        self.check_ready_reads();
        let mut out = Vec::new();
        self.broadcast_append_entries(&mut out);
        self.pending_msgs.extend(out);
        Ok(())
    }

    pub fn drain_messages(&mut self) -> Vec<OutboundMsg> {
        std::mem::take(&mut self.pending_msgs)
    }

    pub fn drain_applied(&mut self) -> Vec<ApplyEvent> {
        let mut out = std::mem::take(&mut self.pending_apply);
        while self.last_applied < self.commit_index {
            self.last_applied += 1;
            if let Some(e) = self.entry_at(self.last_applied) {
                out.push(ApplyEvent::Entry(e.clone()));
            }
        }
        out
    }

    pub fn drain_ready_reads(&mut self) -> Vec<ReadyRead> {
        std::mem::take(&mut self.ready_reads)
    }

    pub fn compact(&mut self, up_to_index: u64, snapshot_data: Vec<u8>) -> bool {
        if up_to_index <= self.state.snapshot_index || up_to_index > self.commit_index {
            return false;
        }
        let term = match self.term_at(up_to_index) {
            Some(t) => t,
            None => return false,
        };
        let cfg = Self::compute_config(&self.state, up_to_index);
        let drop_cnt = (up_to_index - self.state.snapshot_index) as usize;
        if drop_cnt <= self.state.log.len() {
            self.state.log.drain(0..drop_cnt);
        } else {
            self.state.log.clear();
        }
        self.state.snapshot_index = up_to_index;
        self.state.snapshot_term = term;
        self.state.snapshot_config = cfg;
        self.state.snapshot_data = snapshot_data;
        true
    }
}
