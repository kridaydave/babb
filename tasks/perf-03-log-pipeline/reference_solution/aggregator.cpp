#include "aggregator.hpp"
#include "parser.hpp"
#include <algorithm>
#include <cstdio>
#include <cstring>
#include <string_view>
#include <unordered_map>

namespace {
struct SvHash {
    using is_transparent = void;
    size_t operator()(std::string_view sv) const noexcept {
        size_t h = 14695981039346656037ULL;
        for (unsigned char c : sv) {
            h ^= c;
            h *= 1099511628211ULL;
        }
        return h;
    }
};
struct SvEq {
    using is_transparent = void;
    bool operator()(std::string_view a, std::string_view b) const noexcept { return a == b; }
};
}  // namespace

std::vector<ServiceStats> aggregate_log_file(const std::string& path, int64_t min_ts, int64_t max_ts) {
    FILE* f = std::fopen(path.c_str(), "rb");
    if (!f) return {};
    std::unordered_map<std::string, ServiceStats, SvHash, SvEq> by_service;
    by_service.reserve(64);

    constexpr size_t CHUNK = 1 << 20;
    std::vector<char> buf(CHUNK);
    std::string carry;
    LogRecordView rec{};

    auto process_line = [&](std::string_view line) {
        if (!line.empty() && line.back() == '\r') line.remove_suffix(1);
        if (!parse_log_view(line, rec)) return;
        if (rec.ts < min_ts || rec.ts > max_ts) return;
        auto it = by_service.find(rec.service);
        if (it == by_service.end()) {
            std::string key(rec.service);
            ServiceStats st;
            st.service = key;
            it = by_service.emplace(std::move(key), std::move(st)).first;
        }
        auto& st = it->second;
        st.count += 1;
        if (rec.status >= 500 && rec.status <= 599) st.errors_5xx += 1;
        st.sum_lat_us += rec.lat_us;
        if (rec.lat_us > st.max_lat_us) st.max_lat_us = rec.lat_us;
    };

    while (true) {
        size_t n = std::fread(buf.data(), 1, CHUNK, f);
        if (n == 0) break;
        const char* cur = buf.data();
        const char* end = cur + n;
        if (!carry.empty()) {
            const char* nl = static_cast<const char*>(std::memchr(cur, '\n', static_cast<size_t>(end - cur)));
            if (!nl) {
                carry.append(cur, static_cast<size_t>(end - cur));
                continue;
            }
            carry.append(cur, static_cast<size_t>(nl - cur));
            process_line(carry);
            carry.clear();
            cur = nl + 1;
        }
        while (cur < end) {
            const char* nl = static_cast<const char*>(std::memchr(cur, '\n', static_cast<size_t>(end - cur)));
            if (!nl) {
                carry.assign(cur, static_cast<size_t>(end - cur));
                break;
            }
            process_line(std::string_view(cur, static_cast<size_t>(nl - cur)));
            cur = nl + 1;
        }
    }
    if (!carry.empty()) process_line(carry);
    std::fclose(f);

    std::vector<ServiceStats> out;
    out.reserve(by_service.size());
    for (auto& kv : by_service) out.push_back(std::move(kv.second));
    std::sort(out.begin(), out.end(), [](const ServiceStats& a, const ServiceStats& b) {
        if (a.count != b.count) return a.count > b.count;
        return a.service < b.service;
    });
    return out;
}
