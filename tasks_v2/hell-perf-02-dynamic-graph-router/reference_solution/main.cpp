#include "router.hpp"
#include <cstdio>
#include <fstream>
#include <iostream>
#include <string>
#include <vector>

int main(int argc, char** argv) {
    if (argc != 3) {
        std::fprintf(stderr, "usage: router <graph.txt> <ops.txt>\n");
        return 2;
    }
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);

    std::ifstream gf(argv[1]);
    if (!gf) return 1;
    uint32_t n = 0, m = 0;
    gf >> n >> m;
    std::vector<EdgeInput> edges(m);
    for (uint32_t i = 0; i < m; ++i) {
        uint32_t u, v, tw, cw, tag;
        gf >> u >> v >> tw >> cw >> tag;
        edges[i] = EdgeInput{u, v, tw, cw, static_cast<uint16_t>(tag)};
    }

    GraphRouter router(n, edges);
    std::ifstream of(argv[2]);
    if (!of) return 1;

    std::string cmd, out_buf;
    out_buf.reserve(1 << 18);
    while (of >> cmd) {
        if (cmd == "RCSP") {
            uint32_t s, t, mask;
            uint64_t budget;
            of >> s >> t >> budget >> mask;
            int64_t ans = router.rcsp(s, t, budget, static_cast<uint16_t>(mask));
            out_buf += std::to_string(ans);
            out_buf.push_back('\n');
        } else if (cmd == "UPD") {
            uint32_t eid, tw, cw;
            of >> eid >> tw >> cw;
            router.update_edge(eid, tw, cw);
        } else if (cmd == "TOGGLE") {
            uint32_t eid, act;
            of >> eid >> act;
            router.toggle_edge(eid, act != 0);
        }
    }
    std::fwrite(out_buf.data(), 1, out_buf.size(), stdout);
    return 0;
}
