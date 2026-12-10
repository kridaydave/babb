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

    pub fn has_quorum(&self, acks: &std::collections::HashSet<u64>) -> bool {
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

pub struct RaftNode {
    id: u64,
    state: PersistentState,
}

impl RaftNode {
    pub fn new(id: u64, voters: Vec<u64>, election_timeout: u64, heartbeat_interval: u64) -> Self {
        Self::from_persistent(id, election_timeout, heartbeat_interval, PersistentState::with_voters(voters))
    }

    pub fn from_persistent(
        id: u64,
        _election_timeout: u64,
        _heartbeat_interval: u64,
        state: PersistentState,
    ) -> Self {
        Self { id, state }
    }

    pub fn id(&self) -> u64 { self.id }
    pub fn role(&self) -> Role { Role::Follower }
    pub fn current_term(&self) -> u64 { self.state.current_term }
    pub fn leader_id(&self) -> Option<u64> { None }
    pub fn commit_index(&self) -> u64 { 0 }
    pub fn last_log_index(&self) -> u64 { self.state.snapshot_index + self.state.log.len() as u64 }
    pub fn last_log_term(&self) -> u64 { 0 }
    pub fn active_config(&self) -> ClusterConfig { self.state.snapshot_config.clone() }
    pub fn persistent_state(&self) -> PersistentState { self.state.clone() }
    pub fn tick(&mut self) -> Vec<OutboundMsg> { Vec::new() }
    pub fn step(&mut self, _from: u64, _rpc: Rpc) -> Vec<OutboundMsg> { Vec::new() }
    pub fn propose(&mut self, _data: Vec<u8>) -> Result<u64, RaftError> { Err(RaftError::NotLeader) }
    pub fn propose_config_change(&mut self, _new_voters: Vec<u64>) -> Result<u64, RaftError> { Err(RaftError::NotLeader) }
    pub fn request_read_index(&mut self, _req_id: u64) -> Result<(), RaftError> { Err(RaftError::NotLeader) }
    pub fn drain_messages(&mut self) -> Vec<OutboundMsg> { Vec::new() }
    pub fn drain_applied(&mut self) -> Vec<ApplyEvent> { Vec::new() }
    pub fn drain_ready_reads(&mut self) -> Vec<ReadyRead> { Vec::new() }
    pub fn compact(&mut self, _up_to_index: u64, _snapshot_data: Vec<u8>) -> bool { false }
}
