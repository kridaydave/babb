#pragma once
#include <cstdint>
#include <string>
#include <vector>

struct ServiceStats {
    std::string service;
    uint64_t count = 0;
    uint64_t errors_5xx = 0;
    int64_t sum_lat_us = 0;
    int64_t max_lat_us = 0;
};

std::vector<ServiceStats> aggregate_log_file(const std::string& path, int64_t min_ts, int64_t max_ts);
