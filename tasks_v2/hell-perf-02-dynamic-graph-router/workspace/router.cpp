#include "router.hpp"
#include <algorithm>
#include <limits>
#include <queue>
#include <vector>

struct AdjEdge {
    uint32_t to;
    uint32_t id;
    uint16_t tag;
};

struct GraphRouter::Impl {
    uint32_t n;
    std::vector<std::vector<AdjEdge>> adj;
    std::vector<uint32_t> time_w;
    std::vector<uint32_t> toll_w;
    std::vector<uint8_t> active;
};

GraphRouter::GraphRouter(uint32_t n, const std::vector<EdgeInput>& edges) : impl_(new Impl()) {
    impl_->n = n;
    impl_->adj.resize(n);
    impl_->time_w.resize(edges.size());
    impl_->toll_w.resize(edges.size());
    impl_->active.assign(edges.size(), 1);
    for (uint32_t i = 0; i < edges.size(); ++i) {
        impl_->time_w[i] = edges[i].time_w;
        impl_->toll_w[i] = edges[i].toll_w;
        impl_->adj[edges[i].u].push_back(AdjEdge{edges[i].v, i, edges[i].tag_mask});
    }
}

GraphRouter::~GraphRouter() { delete impl_; }

void GraphRouter::update_edge(uint32_t edge_id, uint32_t new_time, uint32_t new_toll) {
    impl_->time_w[edge_id] = new_time;
    impl_->toll_w[edge_id] = new_toll;
}

void GraphRouter::toggle_edge(uint32_t edge_id, bool active) {
    impl_->active[edge_id] = active ? 1 : 0;
}

int64_t GraphRouter::rcsp(uint32_t src, uint32_t dst, uint64_t max_toll, uint16_t forbidden_mask) {
    if (src == dst) return 0;
    struct State {
        uint64_t time;
        uint64_t toll;
        uint32_t u;
        bool operator>(const State& o) const {
            return time > o.time || (time == o.time && toll > o.toll);
        }
    };
    // Because we pop in non-decreasing order of time, any previously settled label at u had time <= cur.time;
    // so cur is dominated iff there was a previously settled label at u with toll <= cur.toll -> just track min_toll[u]!
    const uint64_t INF = std::numeric_limits<uint64_t>::max();
    std::vector<uint64_t> min_toll(impl_->n, INF);
    std::priority_queue<State, std::vector<State>, std::greater<State>> pq;
    pq.push({0, 0, src});

    while (!pq.empty()) {
        State s = pq.top();
        pq.pop();
        if (s.toll >= min_toll[s.u]) continue;
        min_toll[s.u] = s.toll;
        if (s.u == dst) return static_cast<int64_t>(s.time);

        for (const auto& e : impl_->adj[s.u]) {
            if (!impl_->active[e.id] || (e.tag & forbidden_mask)) continue;
            uint64_t ntoll = s.toll + impl_->toll_w[e.id];
            if (ntoll > max_toll || ntoll >= min_toll[e.to]) continue;
            uint64_t ntime = s.time + impl_->time_w[e.id];
            pq.push({ntime, ntoll, e.to});
        }
    }
    return -1;
}
