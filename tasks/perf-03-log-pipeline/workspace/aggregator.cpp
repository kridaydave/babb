#include "aggregator.hpp"
#include "parser.hpp"
#include <algorithm>
#include <fstream>
#include <map>

std::vector<ServiceStats> aggregate_log_file(const std::string& path, int64_t min_ts, int64_t max_ts) {
    std::ifstream in(path);
    std::map<std::string, ServiceStats> by_service;
    std::string line;
    while (std::getline(in, line)) {
        if (!line.empty() && line.back() == '\r') line.pop_back();
        auto rec = parse_log_line(line);
        if (!rec.has_value()) continue;
        if (rec->ts < min_ts || rec->ts > max_ts) continue;
        auto& st = by_service[rec->service];
        if (st.service.empty()) st.service = rec->service;
        st.count += 1;
        if (rec->status >= 500 && rec->status <= 599) st.errors_5xx += 1;
        st.sum_lat_us += rec->lat_us;
        if (rec->lat_us > st.max_lat_us) st.max_lat_us = rec->lat_us;
    }
    std::vector<ServiceStats> out;
    out.reserve(by_service.size());
    for (auto& kv : by_service) out.push_back(std::move(kv.second));
    std::sort(out.begin(), out.end(), [](const ServiceStats& a, const ServiceStats& b) {
        if (a.count != b.count) return a.count > b.count;
        return a.service < b.service;
    });
    return out;
}
