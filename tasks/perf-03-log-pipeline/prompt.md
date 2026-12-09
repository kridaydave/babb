# Structured Log Ingestion Pipeline Performance

This C++20 tool (`logagg`) ingests structured key-value telemetry log files (`ts=<epoch_s> svc=<name> status=<code> lat_us=<int> msg="..."`), skips malformed lines, and aggregates per-service request counts, 5xx error counts, sum of latency, and max latency for records within a timestamp window `[min_ts, max_ts]`.

It builds with `make` and passes `make test`, but processes logs at only a few MB/s because of regex parsing, stringstream overhead, and constant heap allocations.

Optimize `logagg` while preserving exact CLI interface (`./logagg <logfile> <min_ts> <max_ts>`), malformed-line handling, quoted message handling, and exact sorted output.
