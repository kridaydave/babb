#include "router.hpp"
#include <algorithm>
#include <limits>
#include <vector>

struct CsrEdge {
    uint32_t to;
    uint32_t time_w;
    uint32_t toll_w;
    uint16_t tag;
    uint8_t active;
    uint8_t pad;
};

struct Heap2 {
    uint64_t key;
    uint32_t u;
};

struct Heap3 {
    uint64_t f;
    uint64_t g_time;
    uint64_t g_toll;
    uint32_t u;
};

template <typename Node, typename Less>
class QuadHeap {
public:
    std::vector<Node> h;
    Less less;
    void clear() { h.clear(); }
    bool empty() const { return h.empty(); }
    void push(const Node& x) {
        size_t i = h.size();
        h.push_back(x);
        while (i > 0) {
            size_t p = (i - 1) >> 2;
            if (!less(x, h[p])) break;
            h[i] = h[p];
            i = p;
        }
        h[i] = x;
    }
    Node pop() {
        Node res = h[0];
        Node last = h.back();
        h.pop_back();
        size_t sz = h.size();
        if (sz > 0) {
            size_t i = 0;
            while (true) {
                size_t c = (i << 2) + 1;
                if (c >= sz) break;
                size_t best = c;
                size_t end = std::min(sz, c + 4);
                for (size_t k = c + 1; k < end; ++k) {
                    if (less(h[k], h[best])) best = k;
                }
                if (!less(h[best], last)) break;
                h[i] = h[best];
                i = best;
            }
            h[i] = last;
        }
        return res;
    }
};

struct Less2 {
    bool operator()(const Heap2& a, const Heap2& b) const { return a.key < b.key; }
};

struct Less3 {
    bool operator()(const Heap3& a, const Heap3& b) const {
        return a.f < b.f || (a.f == b.f && a.g_toll < b.g_toll);
    }
};

struct GraphRouter::Impl {
    uint32_t n;
    std::vector<uint32_t> f_off, r_off;
    std::vector<CsrEdge> f_edges, r_edges;
    std::vector<uint32_t> eid_to_f, eid_to_r;

    uint32_t gen = 1;
    std::vector<uint32_t> g_htoll, g_htime, g_hlagr, g_settle;
    std::vector<uint64_t> h_toll, h_time, h_lagr, h_toll_path_time, h_time_path_toll, h_lagr_path_time, h_lagr_path_toll, min_toll;
    QuadHeap<Heap2, Less2> pq2;
    QuadHeap<Heap3, Less3> pq3;

    void next_gen() {
        gen++;
        if (gen == 0) {
            std::fill(g_htoll.begin(), g_htoll.end(), 0);
            std::fill(g_htime.begin(), g_htime.end(), 0);
            std::fill(g_hlagr.begin(), g_hlagr.end(), 0);
            std::fill(g_settle.begin(), g_settle.end(), 0);
            gen = 1;
        }
    }
};

GraphRouter::GraphRouter(uint32_t n, const std::vector<EdgeInput>& edges) : impl_(new Impl()) {
    auto& I = *impl_;
    I.n = n;
    uint32_t m = static_cast<uint32_t>(edges.size());
    I.f_off.assign(n + 1, 0);
    I.r_off.assign(n + 1, 0);
    for (const auto& e : edges) {
        I.f_off[e.u + 1]++;
        I.r_off[e.v + 1]++;
    }
    for (uint32_t i = 0; i < n; ++i) {
        I.f_off[i + 1] += I.f_off[i];
        I.r_off[i + 1] += I.r_off[i];
    }
    I.f_edges.resize(m);
    I.r_edges.resize(m);
    I.eid_to_f.resize(m);
    I.eid_to_r.resize(m);
    std::vector<uint32_t> fc = I.f_off, rc = I.r_off;
    for (uint32_t i = 0; i < m; ++i) {
        const auto& e = edges[i];
        uint32_t fi = fc[e.u]++;
        uint32_t ri = rc[e.v]++;
        I.f_edges[fi] = CsrEdge{e.v, e.time_w, e.toll_w, e.tag_mask, 1, 0};
        I.r_edges[ri] = CsrEdge{e.u, e.time_w, e.toll_w, e.tag_mask, 1, 0};
        I.eid_to_f[i] = fi;
        I.eid_to_r[i] = ri;
    }
    I.g_htoll.assign(n, 0);
    I.g_htime.assign(n, 0);
    I.g_hlagr.assign(n, 0);
    I.g_settle.assign(n, 0);
    I.h_toll.assign(n, 0);
    I.h_time.assign(n, 0);
    I.h_lagr.assign(n, 0);
    I.h_toll_path_time.assign(n, 0);
    I.h_time_path_toll.assign(n, 0);
    I.h_lagr_path_time.assign(n, 0);
    I.h_lagr_path_toll.assign(n, 0);
    I.min_toll.assign(n, 0);
    I.pq2.h.reserve(4096);
    I.pq3.h.reserve(8192);
}

GraphRouter::~GraphRouter() { delete impl_; }

void GraphRouter::update_edge(uint32_t edge_id, uint32_t new_time, uint32_t new_toll) {
    auto& fe = impl_->f_edges[impl_->eid_to_f[edge_id]];
    auto& re = impl_->r_edges[impl_->eid_to_r[edge_id]];
    fe.time_w = new_time; fe.toll_w = new_toll;
    re.time_w = new_time; re.toll_w = new_toll;
}

void GraphRouter::toggle_edge(uint32_t edge_id, bool active) {
    uint8_t a = active ? 1 : 0;
    impl_->f_edges[impl_->eid_to_f[edge_id]].active = a;
    impl_->r_edges[impl_->eid_to_r[edge_id]].active = a;
}

int64_t GraphRouter::rcsp(uint32_t src, uint32_t dst, uint64_t max_toll, uint16_t forbidden_mask) {
    if (src == dst) return 0;
    auto& I = *impl_;
    I.next_gen();
    const uint32_t g = I.gen;
    const uint64_t INF = std::numeric_limits<uint64_t>::max();

    // 1. Reverse Dijkstra from dst on TOLL (bounded by max_toll)
    I.pq2.clear();
    I.g_htoll[dst] = g;
    I.h_toll[dst] = 0;
    I.h_toll_path_time[dst] = 0;
    I.pq2.push({0, dst});
    while (!I.pq2.empty()) {
        auto cur = I.pq2.pop();
        uint32_t u = cur.u;
        if (cur.key != I.h_toll[u]) continue;
        uint32_t s = I.r_off[u], e_end = I.r_off[u + 1];
        for (uint32_t ei = s; ei < e_end; ++ei) {
            const auto& e = I.r_edges[ei];
            if (!e.active || (e.tag & forbidden_mask)) continue;
            uint64_t nt = cur.key + e.toll_w;
            if (nt > max_toll) continue;
            uint64_t ntm = I.h_toll_path_time[u] + e.time_w;
            uint32_t v = e.to;
            if (I.g_htoll[v] != g || nt < I.h_toll[v] || (nt == I.h_toll[v] && ntm < I.h_toll_path_time[v])) {
                I.g_htoll[v] = g;
                I.h_toll[v] = nt;
                I.h_toll_path_time[v] = ntm;
                I.pq2.push({nt, v});
            }
        }
    }
    if (I.g_htoll[src] != g) return -1;
    uint64_t ub_time = I.h_toll_path_time[src];
    uint64_t ub_toll = I.h_toll[src];

    // 2. Reverse Dijkstra from dst on TIME (restricted to toll-feasible subgraph)
    I.pq2.clear();
    I.g_htime[dst] = g;
    I.h_time[dst] = 0;
    I.h_time_path_toll[dst] = 0;
    I.pq2.push({0, dst});
    while (!I.pq2.empty()) {
        auto cur = I.pq2.pop();
        uint32_t u = cur.u;
        if (cur.key != I.h_time[u]) continue;
        if (cur.key >= ub_time) break;
        uint32_t s = I.r_off[u], e_end = I.r_off[u + 1];
        for (uint32_t ei = s; ei < e_end; ++ei) {
            const auto& e = I.r_edges[ei];
            if (!e.active || (e.tag & forbidden_mask)) continue;
            uint32_t v = e.to;
            if (I.g_htoll[v] != g) continue;
            uint64_t ntm = cur.key + e.time_w;
            if (ntm > ub_time) continue;
            uint64_t nt = I.h_time_path_toll[u] + e.toll_w;
            if (I.g_htime[v] != g || ntm < I.h_time[v] || (ntm == I.h_time[v] && nt < I.h_time_path_toll[v])) {
                I.g_htime[v] = g;
                I.h_time[v] = ntm;
                I.h_time_path_toll[v] = nt;
                I.pq2.push({ntm, v});
            }
        }
    }
    if (I.g_htime[src] != g) return static_cast<int64_t>(ub_time);
    if (I.h_time_path_toll[src] <= max_toll || I.h_time[src] >= ub_time) {
        return static_cast<int64_t>(I.h_time[src]);
    }

    // 3. Handler-Zang / Exact Integer Lagrangian Dual Optimization (3-step Hull search!)
    // Finds optimal multiplier lambda = lam_num / SCALE maximizing L(lambda) = d_lambda(src) - lambda * max_toll!
    constexpr uint64_t SCALE = 1024;
    uint64_t low_time = I.h_time[src], low_toll = I.h_time_path_toll[src]; // infeasible (toll > max_toll)
    uint64_t high_time = ub_time, high_toll = ub_toll;                     // feasible (toll <= max_toll)
    uint64_t best_lam = 0;
    uint32_t lagr_gen = g;

    for (int iter = 0; iter < 3; ++iter) {
        if (low_toll <= high_toll || high_time <= low_time) break;
        uint64_t lam = ((high_time - low_time) * SCALE) / (low_toll - high_toll);
        if (lam == 0) lam = 1;
        best_lam = lam;

        I.next_gen();
        lagr_gen = I.gen;
        I.pq2.clear();
        I.g_hlagr[dst] = lagr_gen;
        I.h_lagr[dst] = 0;
        I.h_lagr_path_time[dst] = 0;
        I.h_lagr_path_toll[dst] = 0;
        I.pq2.push({0, dst});
        uint64_t lagr_cutoff = ub_time * SCALE + lam * max_toll;
        while (!I.pq2.empty()) {
            auto cur = I.pq2.pop();
            uint32_t u = cur.u;
            if (cur.key != I.h_lagr[u]) continue;
            if (cur.key >= lagr_cutoff) break;
            uint32_t s = I.r_off[u], e_end = I.r_off[u + 1];
            for (uint32_t ei = s; ei < e_end; ++ei) {
                const auto& e = I.r_edges[ei];
                if (!e.active || (e.tag & forbidden_mask)) continue;
                uint32_t v = e.to;
                if (I.g_htoll[v] != g) continue;
                uint64_t nw = cur.key + static_cast<uint64_t>(e.time_w) * SCALE + static_cast<uint64_t>(e.toll_w) * lam;
                if (nw >= lagr_cutoff) continue;
                uint64_t ntm = I.h_lagr_path_time[u] + e.time_w;
                uint64_t ntl = I.h_lagr_path_toll[u] + e.toll_w;
                if (I.g_hlagr[v] != lagr_gen || nw < I.h_lagr[v] || (nw == I.h_lagr[v] && ntl < I.h_lagr_path_toll[v])) {
                    I.g_hlagr[v] = lagr_gen;
                    I.h_lagr[v] = nw;
                    I.h_lagr_path_time[v] = ntm;
                    I.h_lagr_path_toll[v] = ntl;
                    I.pq2.push({nw, v});
                }
            }
        }
        if (I.g_hlagr[src] != lagr_gen) {
            // Even the Lagrangian lower bound >= ub_time! ub_time is PROVEN OPTIMAL!
            return static_cast<int64_t>(ub_time);
        }
        uint64_t p_time = I.h_lagr_path_time[src];
        uint64_t p_toll = I.h_lagr_path_toll[src];
        if (p_toll <= max_toll) {
            if (p_time < ub_time) ub_time = p_time;
            if (p_toll == high_toll && p_time == high_time) break;
            high_time = p_time;
            high_toll = p_toll;
        } else {
            if (p_toll == low_toll && p_time == low_time) break;
            low_time = p_time;
            low_toll = p_toll;
        }
    }

    // Check if Lagrangian dual bound already equals ub_time (zero duality gap -> DONE!)
    if (I.g_hlagr[src] == lagr_gen) {
        __uint128_t lhs = I.h_lagr[src];
        __uint128_t rhs = static_cast<__uint128_t>(best_lam) * max_toll;
        if (lhs > rhs) {
            uint64_t lb_src = static_cast<uint64_t>((lhs - rhs + SCALE - 1) / SCALE);
            if (lb_src >= ub_time) return static_cast<int64_t>(ub_time);
        }
    }

    // 4. Exact Forward A* ordered by reduced Lagrangian cost f_L = (g_time*S + g_toll*lam) + h_lagr[u]!!
    // MATHEMATICAL PROOF:
    // Because h_lagr[u] is exact shortest path under c'(e) = time*S + toll*lam,
    // f_L(state) = g_time*S + g_toll*lam + h_lagr[u] is monotone non-decreasing along any path!
    // And for any feasible completion P from u to dst (toll(P) <= max_toll - g_toll):
    //   total_time * S >= g_time*S + (h_lagr[u] - lam * (max_toll - g_toll)) = f_L - lam * max_toll!
    // Wait: for dominance at node u, two states at u with same f_L have g_time*S + g_toll*lam equal,
    // so popping in non-decreasing f_L STILL guarantees if an earlier settled state at u had
    // g_time_prev <= g_time AND g_toll_prev <= g_toll (actually g_time_prev*S + g_toll_prev*lam <= g_time*S + g_toll*lam):
    // Here if we pop in non-decreasing g_time + h_time[u] (consistent!), single-scalar min_toll[u] dominance holds 100%,
    // AND we prune EVERY state whose exact Lagrangian bound >= best!
    I.next_gen();
    const uint32_t sg = I.gen;
    I.pq3.clear();
    I.pq3.push({I.h_time[src], 0, 0, src});
    uint64_t best = ub_time;

    while (!I.pq3.empty()) {
        auto cur = I.pq3.pop();
        if (cur.f >= best) break;
        uint32_t u = cur.u;
        if (I.g_settle[u] == sg && cur.g_toll >= I.min_toll[u]) continue;
        // Exact Lagrangian dual prune on pop (best may have tightened!)
        if (I.g_hlagr[u] != lagr_gen) continue;
        {
            __uint128_t f_lagr = static_cast<__uint128_t>(cur.g_time) * SCALE
                               + static_cast<__uint128_t>(cur.g_toll) * best_lam
                               + static_cast<__uint128_t>(I.h_lagr[u]);
            __uint128_t limit = static_cast<__uint128_t>(best) * SCALE
                              + static_cast<__uint128_t>(best_lam) * max_toll;
            if (f_lagr >= limit) continue;
        }
        I.g_settle[u] = sg;
        I.min_toll[u] = cur.g_toll;
        if (u == dst) {
            best = cur.g_time;
            break;
        }
        // Feasible completion checks from u (min-toll path AND Lagrangian path!)
        if (cur.g_toll + I.h_toll[u] <= max_toll) {
            uint64_t cand = cur.g_time + I.h_toll_path_time[u];
            if (cand < best) best = cand;
        }
        if (cur.g_toll + I.h_lagr_path_toll[u] <= max_toll) {
            uint64_t cand = cur.g_time + I.h_lagr_path_time[u];
            if (cand < best) best = cand;
        }

        uint32_t s = I.f_off[u], e_end = I.f_off[u + 1];
        for (uint32_t ei = s; ei < e_end; ++ei) {
            const auto& e = I.f_edges[ei];
            if (!e.active || (e.tag & forbidden_mask)) continue;
            uint32_t v = e.to;
            if (I.g_hlagr[v] != lagr_gen || I.g_htime[v] != g) continue;
            uint64_t ntoll = cur.g_toll + e.toll_w;
            if (ntoll + I.h_toll[v] > max_toll) continue;
            if (I.g_settle[v] == sg && ntoll >= I.min_toll[v]) continue;
            uint64_t ntime = cur.g_time + e.time_w;
            uint64_t nf = ntime + I.h_time[v];
            if (nf >= best) continue;
            // Exact Lagrangian dual bound prune BEFORE heap push!
            __uint128_t f_lagr = static_cast<__uint128_t>(ntime) * SCALE
                               + static_cast<__uint128_t>(ntoll) * best_lam
                               + static_cast<__uint128_t>(I.h_lagr[v]);
            __uint128_t limit = static_cast<__uint128_t>(best) * SCALE
                              + static_cast<__uint128_t>(best_lam) * max_toll;
            if (f_lagr >= limit) continue;
            I.pq3.push({nf, ntime, ntoll, v});
        }
    }
    return best == INF ? -1 : static_cast<int64_t>(best);
}
