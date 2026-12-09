# Concurrent KV & Metrics Store Performance

This Go package (`kvstore`) provides an in-memory key-value and counter store with prefix queries, TTL expiration, and atomic increments, exercised by concurrent workers.

Correctness tests pass (`go test -race ./...`), but throughput falls off a cliff under multi-goroutine contention because reads, writes, prefix scans, and snapshot exports serialize behind a global lock and scan linearly.

Optimize `kvstore` for high concurrent throughput and low latency while preserving all API signatures, exact semantics, and passing `go test -race ./...`.
