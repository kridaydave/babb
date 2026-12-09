#pragma once
#include <cstdint>
#include <optional>
#include <string>
#include <string_view>

struct LogRecord {
    int64_t ts;
    std::string service;
    int status;
    int64_t lat_us;
};

struct LogRecordView {
    int64_t ts;
    std::string_view service;
    int status;
    int64_t lat_us;
};

bool parse_log_view(std::string_view line, LogRecordView& out) noexcept;
std::optional<LogRecord> parse_log_line(const std::string& line);
