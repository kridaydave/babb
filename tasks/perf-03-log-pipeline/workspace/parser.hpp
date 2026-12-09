#pragma once
#include <cstdint>
#include <optional>
#include <string>

struct LogRecord {
    int64_t ts;
    std::string service;
    int status;
    int64_t lat_us;
};

std::optional<LogRecord> parse_log_line(const std::string& line);
