# Deterministic Raft v2.2 Consensus Specification (Joint Consensus + Pre-Vote + ReadIndex)

Implement `RaftNode` in `src/lib.rs` matching all public types and exact Raft protocol semantics below (Ongaro PhD Thesis: Figure 2, Figure 8, §6 Joint Consensus, §6.4 ReadIndex, §9.6 Pre-Vote).

## 1. Configuration, Indexing & Persistent State
- `ClusterConfig { voters: Vec<u64>, next_voters: Option<Vec<u64>> }`:
  - Simple config: `next_voters == None`; active quorum is a strict majority of `voters` (`cnt * 2 > voters.len()`).
  - Joint config (`C_old,new`): `next_voters == Some(new_v)`; active quorum requires **BOTH** a strict majority of `voters` **AND** a strict majority of `new_v` simultaneously!
  - `all_peers()`: union of `voters` and `next_voters` (sorted, deduplicated).
  - `is_voter(id)`: true iff `id` is in `voters` OR in `next_voters`.
- Log indices are **1-based** (`index = 0, term = 0` sentinel).
- `EntryKind`: `Normal(Vec<u8>)`, `Noop`, `Config(ClusterConfig)`.
- `PersistentState`: `current_term`, `voted_for`, `snapshot_index`, `snapshot_term`, `snapshot_data`, `snapshot_config`, `log: Vec<LogEntry>`.
- **Active Configuration Rule (Ongaro §6):** A node's `active_config()` is ALWAYS the `ClusterConfig` from the **last `EntryKind::Config(...)` entry currently in `state.log`**, or `state.snapshot_config` if no `Config` entry exists in `state.log`.
  - When a `Config` entry is appended (by leader or follower), `active_config()` updates IMMEDIATELY (before commit).
  - When conflicting uncommitted entries are truncated by `AppendEntries` or replaced by `InstallSnapshot`, `active_config()` MUST immediately revert to the latest remaining `Config` entry (or `snapshot_config`)!
- Crash recovery: `RaftNode::from_persistent(id, election_timeout, heartbeat_interval, state)` restores `state` as `Role::Follower` with `commit_index = state.snapshot_index`, `last_applied = state.snapshot_index`, preserving `current_term` and `voted_for`.

## 2. Pre-Vote & Elections (Ongaro §9.6)
- `tick(&mut self) -> Vec<OutboundMsg>`:
  - `Follower` / `PreCandidate` / `Candidate`: increment `ticks_since_heard`.
    - Only nodes where `active_config().is_voter(self.id)` may start elections! Non-voters stay `Follower`.
    - When `ticks_since_heard >= election_timeout`:
      - Transition to `Role::PreCandidate` (do NOT increment `current_term` and do NOT modify `voted_for`!).
      - Reset `ticks_since_heard = 0`, record self pre-vote, and broadcast `Rpc::PreVote { next_term: current_term + 1, candidate_id: id, last_log_index, last_log_term }` to all other nodes in `active_config().all_peers()`.
      - If self alone already forms a quorum in `active_config()` (e.g., 1-node cluster), immediately enter real election (and win immediately if still quorum!).
  - `Leader`: increment `heartbeat_ticks`. When `heartbeat_ticks >= heartbeat_interval`, reset to 0 and broadcast `AppendEntries` (or `InstallSnapshot` if `next_index[p] <= snapshot_index`) to all peers `p != self.id` in `active_config().all_peers()`.
- **`Rpc::PreVote { next_term, candidate_id, last_log_index, last_log_term }`:**
  - NEVER increments receiver's `current_term`, NEVER changes `voted_for`, NEVER causes a Leader or Candidate to step down!
  - Grants (`vote_granted: true`) iff ALL THREE hold:
    1. `next_term > current_term`,
    2. Receiver is NOT currently protected by an active leader lease: specifically, `role != Role::Leader && (leader_id.is_none() || ticks_since_heard >= election_timeout)`,
    3. Candidate's log is at least as up-to-date as receiver's log (`last_log_term > my_last_term || (last_log_term == my_last_term && last_log_index >= my_last_index)`).
  - Reply `Rpc::PreVoteReply { term: current_term, vote_granted }`.
- **`Rpc::PreVoteReply { term, vote_granted }`:**
  - If `term > current_term`: step down to `Follower`, set `current_term = term`, `voted_for = None`.
  - If `role == PreCandidate && vote_granted`: track distinct pre-voters; once pre-voters satisfy `active_config().has_quorum(&pre_votes)`, start real election: `role = Role::Candidate`, `current_term += 1`, `voted_for = Some(id)`, `ticks_since_heard = 0`, vote for self, and broadcast `RequestVote` to all other peers in `active_config().all_peers()`.
- **`RequestVote` & `RequestVoteReply`:**
  - Standard Term Rule: any non-PreVote RPC/reply with `term > current_term` sets `current_term = term`, `voted_for = None`, `role = Follower`, `leader_id = None`.
  - `RequestVote` grants iff `term == current_term` (after term update), `(voted_for.is_none() || voted_for == Some(candidate_id))`, AND candidate log is at least as up-to-date. On grant: set `voted_for = Some(candidate_id)` and `ticks_since_heard = 0`.
  - `RequestVoteReply`: track distinct voters; when `active_config().has_quorum(&votes)` becomes true, become `Role::Leader`!
  - **On Becoming Leader:**
    - Initialize `next_index[p] = last_log_index + 1`, `match_index[p] = 0` for all peers.
    - Immediately append `EntryKind::Noop` at `index = last_log_index + 1, term = current_term` (`noop_index = that index`).
    - Immediately broadcast `AppendEntries` to all peers (and if 1-node quorum already satisfied, advance `commit_index` immediately).

## 3. Replication, Figure 8 Commitment & Dynamic Reconfiguration (Ongaro §6)
- `propose(&mut self, data: Vec<u8>) -> Result<u64, RaftError>`: Leader appends `EntryKind::Normal(data)`, returns `Ok(index)` (or `Err(RaftError::NotLeader)`).
- `propose_config_change(&mut self, new_voters: Vec<u64>) -> Result<u64, RaftError>`:
  - Must be `Role::Leader` (`Err(RaftError::NotLeader)`).
  - `new_voters` must be non-empty with no duplicates (`Err(RaftError::InvalidConfig)`).
  - Reject with `Err(RaftError::ConfigChangeInProgress)` if:
    1. Leader has not yet committed any entry in `current_term` (`commit_index < noop_index`), OR
    2. `active_config().is_joint()`, OR
    3. There is any uncommitted `EntryKind::Config` entry in `state.log` (at `index > commit_index`).
  - Appends `EntryKind::Config(ClusterConfig { voters: active_config().voters.clone(), next_voters: Some(new_voters) })` (`C_old,new`), initializes `next_index`/`match_index` for any newly added peers, and returns `Ok(index)`.
- **`AppendEntries` & `AppendEntriesReply`:**
  - `AppendEntries` carries `read_round: u64`; follower echoes `read_round` in `AppendEntriesReply`.
  - Preserves **Out-of-Order Suffix Preservation**: only truncate existing log entries on term mismatch at the same index; NEVER wipe matching prefix entries when a delayed shorter RPC arrives!
  - Recomputes `active_config` after any truncation or append.
  - **Figure 8 + Joint Quorum Commitment:** Leader may advance `commit_index` to `N > commit_index` ONLY if `term_at(N) == Some(current_term)` AND the set of nodes with `match_index >= N` (including leader itself if `active_config().is_voter(self.id)`) satisfies `active_config().has_quorum(...)`!
  - **Automatic `C_old,new` -> `C_new` Transition:** Whenever Leader advances `commit_index` across a committed `C_old,new` config entry (and `active_config()` is still that `C_old,new` with no later `C_new` entry in log), Leader AUTOMATICALLY appends `EntryKind::Config(ClusterConfig { voters: new_v, next_voters: None })` in `current_term` and broadcasts `AppendEntries`!
  - **Leader Step-Down on Self-Removal:** Whenever Leader commits a non-joint `C_new` config entry (`active_config().next_voters.is_none()`) and `!active_config().is_voter(self.id)`, Leader IMMEDIATELY steps down to `Role::Follower` (`leader_id = None`)!
  - Note: While replicating `C_new`, even if the Leader is NOT in `C_new.voters`, it continues leading until `C_new` commits, and does NOT count itself toward `C_new`'s quorum!
- **`InstallSnapshot`:** Carries `last_included_config: ClusterConfig`. Updates `snapshot_config` alongside `snapshot_index`/`snapshot_term`/`snapshot_data`, recomputing `active_config()` cleanly.

## 4. Linearizable `ReadIndex` Quorum Reads (Ongaro §6.4)
- `request_read_index(&mut self, req_id: u64) -> Result<(), RaftError>`:
  - Only `Leader` (`Err(RaftError::NotLeader)`).
  - Increments `read_round += 1`, records pending read `(req_id, read_index = commit_index.max(noop_index), round = read_round)`, records self ack if `active_config().is_voter(self.id)`, and immediately broadcasts `AppendEntries` carrying `read_round` to all peers in `active_config().all_peers()`.
  - When `AppendEntriesReply` arrives for `current_term` (regardless of `success`, since any matching-term reply proves peer recognizes this leader's term!): record `peer_read_ack[from] = max(peer_read_ack[from], reply.read_round)`.
  - A pending read becomes ready iff:
    1. `commit_index >= req.read_index` (guaranteeing leader has committed in `current_term` AND reached `req.read_index`), AND
    2. The set of nodes with `ack_round >= req.round` satisfies `active_config().has_quorum(...)`!
  - Ready reads are returned by `drain_ready_reads(&mut self) -> Vec<ReadyRead>` (`ReadyRead { req_id, read_index }`). Stepping down cancels/drops unfulfilled pending reads.

## 5. Application & Compaction
- `drain_applied(&mut self) -> Vec<ApplyEvent>`: emits pending snapshots and committed entries up to `commit_index` in strict index order.
- `compact(&mut self, up_to_index: u64, snapshot_data: Vec<u8>) -> bool`: requires `up_to_index > snapshot_index && up_to_index <= commit_index`; updates `snapshot_config` to the effective config at `up_to_index`, discards log entries `<= up_to_index`, updates `snapshot_index`/`snapshot_term`/`snapshot_data`, returns `true`.
