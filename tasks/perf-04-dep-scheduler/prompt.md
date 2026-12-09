# Monorepo Build-Graph Planner (Time + Peak RSS)

This Rust crate (`dep_planner`) reads a build DAG (`nodes.tsv`, `edges.tsv`, `changed.txt`) and outputs:
- `critical_path_ms`: longest weighted dependency chain in the DAG (sum of node build_ms along the chain)
- `max_depth`: maximum dependency depth (number of nodes in the longest unweighted chain)
- `impacted_count`: number of unique nodes that must be rebuilt when any node in `changed.txt` changes (a node is impacted if it is changed or transitively depends on a changed node)
- `impacted_build_ms`: sum of `build_ms` across all impacted nodes

The naive implementation passes `cargo test`, but explodes in both latency and peak RAM on large monorepos.

Optimize both runtime AND peak memory (RSS) while keeping the exact CLI (`dep_planner <nodes.tsv> <edges.tsv> <changed.txt>`) and exact output format.
