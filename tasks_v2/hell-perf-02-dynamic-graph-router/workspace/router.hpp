#pragma once
#include <cstdint>
#include <vector>

struct EdgeInput {
    uint32_t u;
    uint32_t v;
    uint32_t time_w;
    uint32_t toll_w;
    uint16_t tag_mask;
};

class GraphRouter {
public:
    GraphRouter(uint32_t n, const std::vector<EdgeInput>& edges);
    ~GraphRouter();

    int64_t rcsp(uint32_t src, uint32_t dst, uint64_t max_toll, uint16_t forbidden_mask);
    void update_edge(uint32_t edge_id, uint32_t new_time, uint32_t new_toll);
    void toggle_edge(uint32_t edge_id, bool active);

private:
    struct Impl;
    Impl* impl_;
};
