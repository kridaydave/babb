#include "aggregator.hpp"
#include <cstdlib>
#include <iostream>

int main(int argc, char** argv) {
    if (argc < 4) {
        std::cerr << "usage: logagg <file> <min_ts> <max_ts>\n";
        return 2;
    }
    int64_t min_ts = std::stoll(argv[2]);
    int64_t max_ts = std::stoll(argv[3]);
    auto rows = aggregate_log_file(argv[1], min_ts, max_ts);
    std::cout << "service,count,errors_5xx,sum_lat_us,max_lat_us\n";
    for (const auto& r : rows) {
        std::cout << r.service << "," << r.count << "," << r.errors_5xx << ","
                  << r.sum_lat_us << "," << r.max_lat_us << "\n";
    }
    return 0;
}
