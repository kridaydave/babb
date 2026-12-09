#include "parser.hpp"

namespace {
inline bool is_ws(char c) noexcept {
    return c == ' ' || c == '\t' || c == '\f' || c == '\v';
}
inline bool is_svc_char(char c) noexcept {
    return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') ||
           c == '.' || c == '_' || c == '-';
}
inline bool parse_u64(const char*& p, const char* end, int64_t& val, size_t exact_digits = 0) noexcept {
    const char* start = p;
    int64_t v = 0;
    while (p < end && *p >= '0' && *p <= '9') {
        v = v * 10 + (*p - '0');
        ++p;
    }
    size_t len = static_cast<size_t>(p - start);
    if (len == 0) return false;
    if (exact_digits != 0 && len != exact_digits) return false;
    val = v;
    return true;
}
inline bool expect_prefix(const char*& p, const char* end, std::string_view lit) noexcept {
    if (static_cast<size_t>(end - p) < lit.size()) return false;
    for (size_t i = 0; i < lit.size(); ++i) {
        if (p[i] != lit[i]) return false;
    }
    p += lit.size();
    return true;
}
inline bool skip_ws1(const char*& p, const char* end) noexcept {
    const char* s = p;
    while (p < end && is_ws(*p)) ++p;
    return p > s;
}
}  // namespace

bool parse_log_view(std::string_view line, LogRecordView& out) noexcept {
    const char* p = line.data();
    const char* end = p + line.size();
    if (!expect_prefix(p, end, "ts=")) return false;
    if (!parse_u64(p, end, out.ts)) return false;
    if (!skip_ws1(p, end)) return false;
    if (!expect_prefix(p, end, "svc=")) return false;
    const char* svc_start = p;
    while (p < end && is_svc_char(*p)) ++p;
    if (p == svc_start) return false;
    out.service = std::string_view(svc_start, static_cast<size_t>(p - svc_start));
    if (!skip_ws1(p, end)) return false;
    if (!expect_prefix(p, end, "status=")) return false;
    int64_t st = 0;
    if (!parse_u64(p, end, st, 3)) return false;
    out.status = static_cast<int>(st);
    if (!skip_ws1(p, end)) return false;
    if (!expect_prefix(p, end, "lat_us=")) return false;
    if (!parse_u64(p, end, out.lat_us)) return false;
    if (p == end) return true;
    if (!skip_ws1(p, end)) return false;
    if (!expect_prefix(p, end, "msg=\"")) return false;
    while (p < end && *p != '"') ++p;
    if (p == end || *p != '"') return false;
    ++p;
    return p == end;
}

std::optional<LogRecord> parse_log_line(const std::string& line) {
    LogRecordView v{};
    if (!parse_log_view(line, v)) return std::nullopt;
    return LogRecord{v.ts, std::string(v.service), v.status, v.lat_us};
}
