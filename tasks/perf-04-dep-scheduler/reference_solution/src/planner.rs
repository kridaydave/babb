use crate::graph::BuildGraph;
use std::collections::VecDeque;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PlanSummary {
    pub critical_path_ms: u64,
    pub max_depth: usize,
    pub impacted_count: usize,
    pub impacted_build_ms: u64,
}

pub fn analyze_plan(graph: &BuildGraph, changed: &[String]) -> PlanSummary {
    let n = graph.costs.len();
    if n == 0 {
        return PlanSummary { critical_path_ms: 0, max_depth: 0, impacted_count: 0, impacted_build_ms: 0 };
    }

    let mut rem_deps = vec![0u32; n];
    let mut queue = VecDeque::with_capacity(n);
    for u in 0..n {
        let deg = graph.fwd_offsets[u + 1] - graph.fwd_offsets[u];
        rem_deps[u] = deg;
        if deg == 0 {
            queue.push_back(u as u32);
        }
    }

    let mut best_ms = vec![0u64; n];
    let mut best_depth = vec![0usize; n];
    let mut critical_path_ms = 0u64;
    let mut max_depth = 0usize;

    while let Some(u) = queue.pop_front() {
        let ui = u as usize;
        let my_ms = best_ms[ui] + graph.costs[ui];
        let my_depth = best_depth[ui] + 1;
        if my_ms > critical_path_ms {
            critical_path_ms = my_ms;
        }
        if my_depth > max_depth {
            max_depth = my_depth;
        }
        let rs = graph.rev_offsets[ui] as usize;
        let re = graph.rev_offsets[ui + 1] as usize;
        for &parent in &graph.rev_targets[rs..re] {
            let pi = parent as usize;
            if my_ms > best_ms[pi] {
                best_ms[pi] = my_ms;
            }
            if my_depth > best_depth[pi] {
                best_depth[pi] = my_depth;
            }
            rem_deps[pi] -= 1;
            if rem_deps[pi] == 0 {
                queue.push_back(parent);
            }
        }
    }

    let mut visited = vec![false; n];
    let mut bfs = VecDeque::new();
    for name in changed {
        if let Some(&idx) = graph.id_map.get(name.as_str()) {
            if !visited[idx as usize] {
                visited[idx as usize] = true;
                bfs.push_back(idx);
            }
        }
    }
    let mut impacted_count = 0usize;
    let mut impacted_build_ms = 0u64;
    while let Some(u) = bfs.pop_front() {
        let ui = u as usize;
        impacted_count += 1;
        impacted_build_ms += graph.costs[ui];
        let rs = graph.rev_offsets[ui] as usize;
        let re = graph.rev_offsets[ui + 1] as usize;
        for &parent in &graph.rev_targets[rs..re] {
            let pi = parent as usize;
            if !visited[pi] {
                visited[pi] = true;
                bfs.push_back(parent);
            }
        }
    }

    PlanSummary { critical_path_ms, max_depth, impacted_count, impacted_build_ms }
}
