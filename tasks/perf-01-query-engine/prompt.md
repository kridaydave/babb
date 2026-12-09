# Analytical Query Engine Performance

The query engine in this Rust crate loads `orders.csv` and `customers.csv`, filters orders by region, status, and minimum amount, joins against active customers, and computes per-(region, tier) revenue summaries.

It produces exact results on our smoke dataset (`cargo test`), but collapses at production scale — a 150k-row join takes seconds instead of milliseconds.

Optimize the engine so `query_engine <customers.csv> <orders.csv> <min_amount_cents>` runs dramatically faster in release mode while preserving exact output formatting, sorting, tie-breaking, and edge-case behavior (including quoted CSV fields, empty results, and missing/inactive customer rows).

Run `cargo test` and `cargo run --release -- data/customers_smoke.csv data/orders_smoke.csv 1000` to inspect baseline behavior.
