#include "parser.hpp"
#include <regex>

std::optional<LogRecord> parse_log_line(const std::string& line) {
    static const std::regex re(
        R"re(ts=([0-9]+)\s+svc=([A-Za-z0-9._-]+)\s+status=([0-9]{3})\s+lat_us=([0-9]+)(?:\s+msg="([^"]*)")?)re"
    );
    std::smatch m;
    if (!std::regex_match(line, m, re)) {
        return std::nullopt;
    }
    try {
        LogRecord r;
        r.ts = std::stoll(m[1].str());
        r.service = m[2].str();
        r.status = std::stoi(m[3].str());
        r.lat_us = std::stoll(m[4].str());
        return r;
    } catch (...) {
        return std::nullopt;
    }
}
