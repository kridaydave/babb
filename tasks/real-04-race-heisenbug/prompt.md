# Production Incident: Flaky Worker Pool Crashes & Duplicate Jobs

Our Go `scheduler` package passes its basic single-threaded test (`go test ./...`), but in production under concurrent traffic we see three sporadic failures:
1. Occasional `panic: send on closed channel` during rolling deploys when `Shutdown()` runs while handlers are still calling `Submit()`.
2. The same idempotency `Key` sometimes executes twice when two requests arrive at the same millisecond.
3. Under `-race`, the race detector fires on internal state and `Results()` sometimes drops or corrupts entries.

Fix `scheduler.go` so that:
- `Submit(job Job) error` is completely race-free, enforces strict at-most-once execution per `Key` (returning `ErrDuplicate` if the key was already accepted), and returns `ErrClosed` cleanly (never panicking!) if `Shutdown()` has begun.
- Every job accepted before `Shutdown()` completes before `Shutdown()` returns, and `Shutdown()` is idempotent (safe to call multiple times concurrently).
- `Results()` returns a safe snapshot copy of completed results without races.
- Add a deterministic concurrent regression test to `scheduler_test.go` that reproduces and verifies these invariants under `go test -race -count=5 ./...`.
