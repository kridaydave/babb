from __future__ import annotations

from collections import deque
from typing import Dict, List, Optional, Set, Tuple


class CDCLSolver:
    """2-Watched-Literal CDCL SAT solver with 1-UIP learning, VSIDS, Luby restarts,
    and MiniSat-style assumption-based UNSAT core extraction."""

    def __init__(self) -> None:
        self.num_vars: int = 0
        self.clauses: List[List[int]] = []
        self.watches: Dict[int, List[int]] = {}  # lit -> list of clause indices
        self.assign: List[int] = [0]  # 0=unassigned, 1=True, -1=False (1-indexed)
        self.level: List[int] = [0]
        self.reason: List[int] = [-1]  # clause index or -1 for decision
        self.trail: List[int] = []
        self.trail_lim: List[int] = []
        self.qhead: int = 0
        self.activity: List[float] = [0.0]
        self.var_inc: float = 1.0
        self.var_decay: float = 0.95
        self.phase: List[int] = [1]  # saved phase (1 or -1)
        self.unsat_root: bool = False
        self.conflicts: int = 0

    def new_var(self) -> int:
        self.num_vars += 1
        v = self.num_vars
        self.assign.append(0)
        self.level.append(0)
        self.reason.append(-1)
        self.activity.append(0.0)
        self.phase.append(1)
        self.watches[v] = []
        self.watches[-v] = []
        return v

    def lit_val(self, lit: int) -> int:
        v = self.assign[abs(lit)]
        return v if lit > 0 else -v

    def _enqueue(self, lit: int, reason_ci: int) -> bool:
        val = self.lit_val(lit)
        if val != 0:
            return val > 0
        v = abs(lit)
        self.assign[v] = 1 if lit > 0 else -1
        self.level[v] = len(self.trail_lim)
        self.reason[v] = reason_ci
        self.trail.append(lit)
        return True

    def add_clause(self, lits: List[int], learned: bool = False) -> int:
        # Deduplicate and drop tautologies
        seen: Set[int] = set()
        clean: List[int] = []
        for l in lits:
            if -l in seen:
                return -2  # tautology
            if l not in seen:
                seen.add(l)
                clean.append(l)
        if not clean:
            self.unsat_root = True
            return -1
        if len(clean) == 1:
            if not learned:
                self.backtrack(0)
            if not self._enqueue(clean[0], -1):
                self.unsat_root = True
            ci = len(self.clauses)
            self.clauses.append(clean)
            return ci
        ci = len(self.clauses)
        self.clauses.append(clean)
        self.watches[clean[0]].append(ci)
        self.watches[clean[1]].append(ci)
        return ci

    def add_theory_clause(self, lits: List[int]) -> bool:
        """Adds a valid theory lemma clause dynamically at current state, backtracking if needed."""
        seen: Set[int] = set()
        clean: List[int] = []
        for l in lits:
            if -l in seen:
                return True
            if l not in seen:
                seen.add(l)
                clean.append(l)
        if not clean:
            self.unsat_root = True
            return False
        if len(clean) == 1:
            self.backtrack(0)
            if not self._enqueue(clean[0], -1):
                self.unsat_root = True
                return False
            self.clauses.append(clean)
            return True

        # Place highest-level / unassigned literals first so watches are valid
        def lit_priority(l: int) -> Tuple[int, int]:
            val = self.lit_val(l)
            if val > 0:
                return (3, -self.level[abs(l)])
            if val == 0:
                return (2, 0)
            return (1, self.level[abs(l)])

        clean.sort(key=lit_priority, reverse=True)
        ci = len(self.clauses)
        self.clauses.append(clean)
        self.watches[clean[0]].append(ci)
        self.watches[clean[1]].append(ci)

        v0 = self.lit_val(clean[0])
        v1 = self.lit_val(clean[1])
        if v0 < 0:
            # All literals are false — run 1-UIP conflict analysis directly!
            max_lvl = self.level[abs(clean[0])]
            if max_lvl == 0:
                self.unsat_root = True
                return False
            self.backtrack(max_lvl)
            self.conflicts += 1
            learnt, bt_lvl = self.analyze(ci)
            self.backtrack(bt_lvl)
            if len(learnt) == 1:
                if not self._enqueue(learnt[0], -1):
                    self.unsat_root = True
                    return False
                self.clauses.append(learnt)
            else:
                lci = self.add_clause(learnt, learned=True)
                self._enqueue(learnt[0], lci)
        elif v0 == 0 and v1 < 0:
            lvl = self.level[abs(clean[1])]
            if lvl < len(self.trail_lim):
                self.backtrack(lvl)
            self._enqueue(clean[0], ci)
        return True

    def backtrack(self, target_level: int) -> None:
        while len(self.trail_lim) > target_level:
            lim = self.trail_lim.pop()
            while len(self.trail) > lim:
                lit = self.trail.pop()
                v = abs(lit)
                self.phase[v] = self.assign[v]
                self.assign[v] = 0
                self.level[v] = 0
                self.reason[v] = -1
        self.qhead = len(self.trail)

    def propagate(self) -> int:
        """Unit propagation via 2-watched literals. Returns conflicting clause index or -1."""
        while self.qhead < len(self.trail):
            p = self.trail[self.qhead]
            self.qhead += 1
            false_lit = -p
            wlist = self.watches[false_lit]
            i = 0
            j = 0
            n = len(wlist)
            while i < n:
                ci = wlist[i]
                i += 1
                c = self.clauses[ci]
                if c[0] == false_lit:
                    c[0], c[1] = c[1], c[0]
                if self.lit_val(c[0]) > 0:
                    wlist[j] = ci
                    j += 1
                    continue
                found = False
                for k in range(2, len(c)):
                    if self.lit_val(c[k]) >= 0:
                        c[1], c[k] = c[k], c[1]
                        self.watches[c[1]].append(ci)
                        found = True
                        break
                if found:
                    continue
                wlist[j] = ci
                j += 1
                if self.lit_val(c[0]) < 0:
                    while i < n:
                        wlist[j] = wlist[i]
                        i += 1
                        j += 1
                    del wlist[j:]
                    return ci
                self._enqueue(c[0], ci)
            del wlist[j:]
        return -1

    def _bump_var(self, v: int) -> None:
        self.activity[v] += self.var_inc
        if self.activity[v] > 1e100:
            for i in range(1, self.num_vars + 1):
                self.activity[i] *= 1e-100
            self.var_inc *= 1e-100

    def analyze(self, confl_ci: int) -> Tuple[List[int], int]:
        """1-UIP conflict analysis."""
        cur_lvl = len(self.trail_lim)
        learnt: List[int] = [0]
        seen: Set[int] = set()
        path_c = 0
        p = 0
        index = len(self.trail) - 1
        ci = confl_ci

        while True:
            c = self.clauses[ci]
            start = 1 if p != 0 else 0
            for k in range(start, len(c)):
                q = c[k]
                v = abs(q)
                if v not in seen and self.level[v] > 0:
                    seen.add(v)
                    self._bump_var(v)
                    if self.level[v] >= cur_lvl:
                        path_c += 1
                    else:
                        learnt.append(q)
            while True:
                p = self.trail[index]
                index -= 1
                if abs(p) in seen:
                    break
            seen.remove(abs(p))
            path_c -= 1
            if path_c <= 0:
                break
            ci = self.reason[abs(p)]

        learnt[0] = -p
        self.var_inc /= self.var_decay

        if len(learnt) == 1:
            return learnt, 0
        max_i = 1
        max_lvl = self.level[abs(learnt[1])]
        for i in range(2, len(learnt)):
            lv = self.level[abs(learnt[i])]
            if lv > max_lvl:
                max_lvl = lv
                max_i = i
        learnt[1], learnt[max_i] = learnt[max_i], learnt[1]
        return learnt, max_lvl

    def analyze_final(self, failing_lit: int) -> List[int]:
        """MiniSat analyzeFinal: extracts subset of assumption literals responsible for UNSAT."""
        conflict = [failing_lit]
        cur_lvl = len(self.trail_lim)
        if cur_lvl == 0:
            return conflict
        seen: Set[int] = {abs(failing_lit)}
        for i in range(len(self.trail) - 1, -1, -1):
            lit = self.trail[i]
            v = abs(lit)
            if v in seen:
                if self.level[v] == 0:
                    break
                r = self.reason[v]
                if r == -1:
                    conflict.append(-lit)
                else:
                    for q in self.clauses[r]:
                        qv = abs(q)
                        if qv != v and self.level[qv] > 0:
                            seen.add(qv)
                seen.remove(v)
        return conflict

    def _pick_branch_var(self) -> int:
        best_v = 0
        best_act = -1.0
        assign = self.assign
        act = self.activity
        for v in range(1, self.num_vars + 1):
            if assign[v] == 0 and act[v] > best_act:
                best_act = act[v]
                best_v = v
        return best_v

    @staticmethod
    def _luby(i: int) -> int:
        k = 1
        while (1 << k) - 1 < i:
            k += 1
        if i == (1 << k) - 1:
            return 1 << (k - 1)
        return CDCLSolver._luby(i - (1 << (k - 1)) + 1)

    def solve(self, assumptions: List[int], theory_check) -> Tuple[str, List[int]]:
        """Runs DPLL(T) under assumptions. Returns ('SAT', []) or ('UNSAT', conflict_assumptions)."""
        if self.unsat_root:
            return "UNSAT", []
        self.backtrack(0)
        restart_idx = 1
        next_restart = 64

        while True:
            confl = self.propagate()
            if confl != -1:
                self.conflicts += 1
                if len(self.trail_lim) == 0:
                    return "UNSAT", []
                learnt, bt_lvl = self.analyze(confl)
                self.backtrack(bt_lvl)
                if len(learnt) == 1:
                    self._enqueue(learnt[0], -1)
                    self.clauses.append(learnt)
                else:
                    ci = self.add_clause(learnt, learned=True)
                    self._enqueue(learnt[0], ci)
                continue

            # Partial theory check (fast negative-cycle & eager congruence pruning)
            if len(self.trail_lim) >= len(assumptions):
                t_res = theory_check(full=False)
                if t_res is not None:
                    if not t_res:
                        self.unsat_root = True
                        return "UNSAT", []
                    # Inject theory conflict clause and let CDCL analyze it!
                    self._inject_theory_conflict(t_res)
                    if self.unsat_root:
                        return "UNSAT", []
                    continue

            # Luby restarts (never drop assumptions)
            if self.conflicts >= next_restart and len(self.trail_lim) > len(assumptions):
                restart_idx += 1
                next_restart = self.conflicts + 64 * self._luby(restart_idx)
                self.backtrack(len(assumptions))
                continue

            # Decide assumptions first
            next_lit = 0
            while len(self.trail_lim) < len(assumptions):
                p = assumptions[len(self.trail_lim)]
                val = self.lit_val(p)
                if val > 0:
                    self.trail_lim.append(len(self.trail))
                elif val < 0:
                    conflict = self.analyze_final(-p)
                    self.backtrack(0)
                    return "UNSAT", conflict
                else:
                    next_lit = p
                    break

            if next_lit != 0:
                self.trail_lim.append(len(self.trail))
                self._enqueue(next_lit, -1)
                continue

            v = self._pick_branch_var()
            if v == 0:
                # Full Boolean model — run complete theory check (IDL + EUF + lazy congruence)
                t_res = theory_check(full=True)
                if t_res is None:
                    return "SAT", []
                if not t_res:
                    self.unsat_root = True
                    return "UNSAT", []
                self._inject_theory_conflict(t_res)
                if self.unsat_root:
                    return "UNSAT", []
                continue

            self.trail_lim.append(len(self.trail))
            self._enqueue(v if self.phase[v] > 0 else -v, -1)

    def _inject_theory_conflict(self, clause: List[int]) -> None:
        """Handles a theory conflict/lemma clause cleanly via CDCL analysis when falsified."""
        seen: Set[int] = set()
        clean: List[int] = []
        for l in clause:
            if -l in seen:
                return
            if l not in seen:
                seen.add(l)
                clean.append(l)
        if not clean:
            self.unsat_root = True
            return
        if len(clean) == 1:
            self.backtrack(0)
            if not self._enqueue(clean[0], -1):
                self.unsat_root = True
            self.clauses.append(clean)
            return

        # Check if all literals in clean are currently false -> run 1-UIP analysis directly!
        all_false = all(self.lit_val(l) < 0 for l in clean)
        if all_false:
            clean.sort(key=lambda l: self.level[abs(l)], reverse=True)
            max_lvl = self.level[abs(clean[0])]
            if max_lvl == 0:
                self.unsat_root = True
                return
            self.backtrack(max_lvl)
            ci = len(self.clauses)
            self.clauses.append(clean)
            self.watches[clean[0]].append(ci)
            self.watches[clean[1]].append(ci)
            self.conflicts += 1
            learnt, bt_lvl = self.analyze(ci)
            self.backtrack(bt_lvl)
            if len(learnt) == 1:
                if not self._enqueue(learnt[0], -1):
                    self.unsat_root = True
                self.clauses.append(learnt)
            else:
                lci = self.add_clause(learnt, learned=True)
                self._enqueue(learnt[0], lci)
        else:
            self.add_theory_clause(clean)


class UFIDLSolver:
    """DPLL(T) solver for QF_UFIDL (EUF + Integer Difference Logic + Unsat Cores)."""

    def __init__(self) -> None:
        self.sat = CDCLSolver()
        # Term interning: 0 is anchor zero Z
        self.term_to_id: Dict[tuple, int] = {("zero",): 0}
        self.id_to_term: List[tuple] = [("zero",)]
        self.const_terms: List[Tuple[int, int]] = []  # (tid, value)
        self.var_terms: Dict[str, int] = {}
        self.bool_vars: Dict[str, int] = {}
        self.app_by_fn: Dict[str, List[Tuple[int, Tuple[int, ...]]]] = {}

        # Difference logic atoms: (u, v, c) -> sat_var  meaning u - v <= c
        self.le_to_var: Dict[Tuple[int, int, int], int] = {}
        self.var_to_le: Dict[int, Tuple[int, int, int]] = {}
        # Equality atoms: (min(u,v), max(u,v)) -> sat_var
        self.eq_to_var: Dict[Tuple[int, int], int] = {}
        self.added_congruences: Set[Tuple[int, int]] = set()
        self.last_potentials: List[int] = []

    def intern_term(self, t: dict) -> int:
        op = t["op"]
        if op == "const":
            val = int(t["value"])
            if val == 0:
                return 0
            key = ("const", val)
            if key not in self.term_to_id:
                tid = len(self.id_to_term)
                self.term_to_id[key] = tid
                self.id_to_term.append(key)
                self.const_terms.append((tid, val))
            return self.term_to_id[key]
        if op == "var":
            name = t["name"]
            key = ("var", name)
            if key not in self.term_to_id:
                tid = len(self.id_to_term)
                self.term_to_id[key] = tid
                self.id_to_term.append(key)
                self.var_terms[name] = tid
            return self.term_to_id[key]
        if op == "app":
            fn = t["fn"]
            arg_ids = tuple(self.intern_term(a) for a in t["args"])
            key = ("app", fn, arg_ids)
            if key not in self.term_to_id:
                tid = len(self.id_to_term)
                self.term_to_id[key] = tid
                self.id_to_term.append(key)
                self.app_by_fn.setdefault(fn, []).append((tid, arg_ids))
            return self.term_to_id[key]
        raise ValueError(f"Unknown term op: {op}")

    def get_le_lit(self, u: int, v: int, c: int) -> int:
        """Returns SAT literal for u - v <= c."""
        if u == v:
            # 0 <= c
            return self._const_bool(0 <= c)
        key = (u, v, c)
        if key in self.le_to_var:
            return self.le_to_var[key]
        # Check inverse negation: ¬(v - u <= -c - 1) <=> u - v <= c
        inv_key = (v, u, -c - 1)
        if inv_key in self.le_to_var:
            return -self.le_to_var[inv_key]
        sv = self.sat.new_var()
        self.le_to_var[key] = sv
        self.var_to_le[sv] = key
        return sv

    def get_eq_lit(self, u: int, v: int) -> int:
        if u == v:
            return self._const_bool(True)
        a, b = (u, v) if u < v else (v, u)
        key = (a, b)
        if key in self.eq_to_var:
            return self.eq_to_var[key]
        ev = self.sat.new_var()
        self.eq_to_var[key] = ev
        le_ab = self.get_le_lit(a, b, 0)
        le_ba = self.get_le_lit(b, a, 0)
        # ev <=> (le_ab AND le_ba)
        self.sat.add_theory_clause([-ev, le_ab])
        self.sat.add_theory_clause([-ev, le_ba])
        self.sat.add_theory_clause([-le_ab, -le_ba, ev])
        return ev

    def _const_bool(self, val: bool) -> int:
        if not hasattr(self, "_true_var"):
            self._true_var = self.sat.new_var()
            self.sat.add_clause([self._true_var])
        return self._true_var if val else -self._true_var

    def encode_formula(self, f: dict) -> int:
        op = f["op"]
        if op == "true":
            return self._const_bool(True)
        if op == "false":
            return self._const_bool(False)
        if op == "bool":
            name = f["name"]
            if name not in self.bool_vars:
                self.bool_vars[name] = self.sat.new_var()
            return self.bool_vars[name]
        if op == "not":
            return -self.encode_formula(f["arg"])
        if op == "eq":
            return self.get_eq_lit(self.intern_term(f["lhs"]), self.intern_term(f["rhs"]))
        if op == "neq":
            return -self.get_eq_lit(self.intern_term(f["lhs"]), self.intern_term(f["rhs"]))
        if op == "le":
            return self.get_le_lit(self.intern_term(f["lhs"]), self.intern_term(f["rhs"]), int(f["offset"]))
        if op == "lt":
            return self.get_le_lit(self.intern_term(f["lhs"]), self.intern_term(f["rhs"]), int(f["offset"]) - 1)
        if op == "and":
            args = [self.encode_formula(a) for a in f["args"]]
            if not args:
                return self._const_bool(True)
            if len(args) == 1:
                return args[0]
            out = self.sat.new_var()
            for a in args:
                self.sat.add_clause([-out, a])
            self.sat.add_clause([out] + [-a for a in args])
            return out
        if op == "or":
            args = [self.encode_formula(a) for a in f["args"]]
            if not args:
                return self._const_bool(False)
            if len(args) == 1:
                return args[0]
            out = self.sat.new_var()
            for a in args:
                self.sat.add_clause([out, -a])
            self.sat.add_clause([-out] + args)
            return out
        if op == "implies":
            a = self.encode_formula(f["lhs"])
            b = self.encode_formula(f["rhs"])
            out = self.sat.new_var()
            self.sat.add_clause([-out, -a, b])
            self.sat.add_clause([out, a])
            self.sat.add_clause([out, -b])
            return out
        if op == "iff":
            a = self.encode_formula(f["lhs"])
            b = self.encode_formula(f["rhs"])
            out = self.sat.new_var()
            self.sat.add_clause([-out, -a, b])
            self.sat.add_clause([-out, a, -b])
            self.sat.add_clause([out, a, b])
            self.sat.add_clause([out, -a, -b])
            return out
        raise ValueError(f"Unknown formula op: {op}")

    def _idl_check(self) -> Tuple[Optional[List[int]], Optional[List[int]]]:
        """SPFA negative-cycle detection over all currently assigned `le` literals.
        Returns (conflict_clause, None) on negative cycle, or (None, potentials) on SAT."""
        n = len(self.id_to_term)
        # Edge (src, dst, weight, reason_lit) represents dist[dst] <= dist[src] + weight
        # Note: u - v <= c  <=>  dist[u] <= dist[v] + c  (edge v -> u of weight c)
        adj: List[List[Tuple[int, int, int]]] = [[] for _ in range(n)]
        for tid, val in self.const_terms:
            adj[0].append((tid, val, 0))
            adj[tid].append((0, -val, 0))
        assign = self.sat.assign
        for sv, (u, v, c) in self.var_to_le.items():
            a = assign[sv]
            if a == 1:
                adj[v].append((u, c, sv))
            elif a == -1:
                # ¬(u - v <= c)  <=>  v - u <= -c - 1
                adj[u].append((v, -c - 1, -sv))

        dist = [0] * n
        parent = [-1] * n
        parent_reason = [0] * n
        in_q = [True] * n
        cnt = [0] * n
        q = deque(range(n))

        while q:
            u = q.popleft()
            in_q[u] = False
            du = dist[u]
            for v, w, rlit in adj[u]:
                nd = du + w
                if nd < dist[v]:
                    dist[v] = nd
                    parent[v] = u
                    parent_reason[v] = rlit
                    if not in_q[v]:
                        cnt[v] += 1
                        if cnt[v] > n:
                            # Trace back to find exact negative cycle
                            cur = v
                            for _ in range(n):
                                cur = parent[cur]
                            cycle_lits: List[int] = []
                            start = cur
                            while True:
                                r = parent_reason[cur]
                                if r != 0:
                                    cycle_lits.append(-r)
                                cur = parent[cur]
                                if cur == start:
                                    break
                            return cycle_lits, None
                        q.append(v)
                        in_q[v] = True
        # Normalize so dist[0] == 0
        z = dist[0]
        if z != 0:
            dist = [d - z for d in dist]
        return None, dist

    def _euf_check_partial(self) -> Optional[List[int]]:
        """Fast proof-producing congruence closure over currently-true `eq` atoms to catch pure EUF conflicts early."""
        if not self.app_by_fn:
            return None
        n = len(self.id_to_term)
        parent = list(range(n))
        # Store undirected proof forest edges: (other_node, reason_lits_list)
        proof_adj: List[List[Tuple[int, List[int]]]] = [[] for _ in range(n)]

        def find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def explain(a: int, b: int) -> List[int]:
            if a == b:
                return []
            # BFS in proof_adj
            prev: Dict[int, Tuple[int, List[int]]] = {a: (-1, [])}
            dq = deque([a])
            while dq:
                u = dq.popleft()
                if u == b:
                    break
                for v, rlits in proof_adj[u]:
                    if v not in prev:
                        prev[v] = (u, rlits)
                        dq.append(v)
            lits: List[int] = []
            cur = b
            while cur != a:
                p, rlits = prev[cur]
                lits.extend(rlits)
                cur = p
            return lits

        def merge(a: int, b: int, rlits: List[int]) -> bool:
            ra, rb = find(a), find(b)
            if ra == rb:
                return False
            parent[ra] = rb
            proof_adj[a].append((b, rlits))
            proof_adj[b].append((a, rlits))
            return True

        assign = self.sat.assign
        # Seed with asserted equalities
        for (a, b), ev in self.eq_to_var.items():
            if assign[ev] == 1:
                merge(a, b, [ev])

        # Congruence fixpoint
        changed = True
        while changed:
            changed = False
            for fn, apps in self.app_by_fn.items():
                sig_map: Dict[Tuple[int, ...], Tuple[int, Tuple[int, ...]]] = {}
                for tid, arg_ids in apps:
                    sig = tuple(find(a) for a in arg_ids)
                    if sig in sig_map:
                        other_tid, other_args = sig_map[sig]
                        if find(tid) != find(other_tid):
                            reason_lits: List[int] = []
                            for x, y in zip(arg_ids, other_args):
                                reason_lits.extend(explain(x, y))
                            if merge(tid, other_tid, reason_lits):
                                changed = True
                    else:
                        sig_map[sig] = (tid, arg_ids)

        # Check asserted disequalities against congruence classes
        for (a, b), ev in self.eq_to_var.items():
            if assign[ev] == -1 and find(a) == find(b):
                exp = explain(a, b)
                # Conflict: NOT (all exp lits) OR ev
                return [-l for l in exp] + [ev]
        return None

    def _model_congruence_check(self, dist: List[int]) -> Optional[List[int]]:
        """Checks concrete integer potentials against all function applications; lazily adds
        Ackermann/Nelson-Oppen congruence lemmas for any violated function pair."""
        for fn, apps in self.app_by_fn.items():
            val_map: Dict[Tuple[int, ...], Tuple[int, Tuple[int, ...]]] = {}
            for tid, arg_ids in apps:
                key = tuple(dist[a] for a in arg_ids)
                if key in val_map:
                    other_tid, other_args = val_map[key]
                    if dist[tid] != dist[other_tid]:
                        # Emit congruence lemma: (/\ eq(a_i, b_i)) => eq(tid, other_tid)
                        clause: List[int] = []
                        for x, y in zip(arg_ids, other_args):
                            if x != y:
                                clause.append(-self.get_eq_lit(x, y))
                        clause.append(self.get_eq_lit(tid, other_tid))
                        return clause
                else:
                    val_map[key] = (tid, arg_ids)
        return None

    def solve(self, assertions: List[dict]) -> dict:
        if not assertions:
            return {"status": "SAT", "model": {"bools": {}, "vars": {}, "funcs": {}}}

        sel_vars: List[int] = []
        sel_to_idx: Dict[int, int] = {}
        for idx, a in enumerate(assertions):
            sel = self.sat.new_var()
            sel_vars.append(sel)
            sel_to_idx[sel] = idx
            root = self.encode_formula(a)
            self.sat.add_clause([-sel, root])

        def theory_check(full: bool) -> Optional[List[int]]:
            # 1. Fast EUF congruence check
            euf_c = self._euf_check_partial()
            if euf_c is not None:
                return euf_c
            # 2. IDL negative-cycle check
            idl_c, dist = self._idl_check()
            if idl_c is not None:
                return idl_c
            if not full:
                return None
            assert dist is not None
            # 3. Full model congruence / Nelson-Oppen interface equality check
            cong_c = self._model_congruence_check(dist)
            if cong_c is not None:
                return cong_c
            self.last_potentials = dist
            return None

        status, confl_assumps = self.sat.solve(sel_vars, theory_check)
        if status == "SAT":
            dist = self.last_potentials
            bools = {name: (self.sat.assign[sv] == 1) for name, sv in self.bool_vars.items()}
            ivars = {name: int(dist[tid]) for name, tid in self.var_terms.items()}
            funcs: Dict[str, List[Tuple[List[int], int]]] = {}
            for fn, apps in self.app_by_fn.items():
                seen_args: Dict[Tuple[int, ...], int] = {}
                for tid, arg_ids in apps:
                    akey = tuple(int(dist[a]) for a in arg_ids)
                    seen_args[akey] = int(dist[tid])
                funcs[fn] = [(list(k), v) for k, v in sorted(seen_args.items())]
            return {"status": "SAT", "model": {"bools": bools, "vars": ivars, "funcs": funcs}}

        # Extract UNSAT core indices from MiniSat conflict assumptions
        core_set: Set[int] = set()
        for lit in confl_assumps:
            v = abs(lit)
            if v in sel_to_idx:
                core_set.add(sel_to_idx[v])
        if not core_set:
            # Pure root contradiction (e.g., `false` assertion or 0-level contradiction)
            # Identify minimal subset by checking which selectors are needed
            for idx, a in enumerate(assertions):
                sub = UFIDLSolver()
                r = sub.solve([a])
                if r["status"] == "UNSAT":
                    return {"status": "UNSAT", "unsat_core": [idx]}
            core_set = set(range(len(assertions)))
        return {"status": "UNSAT", "unsat_core": sorted(core_set)}


def solve(assertions: List[dict]) -> dict:
    return UFIDLSolver().solve(assertions)
