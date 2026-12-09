use crate::graph::BuildGraph;
use std::collections::{HashMap, HashSet};

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PlanSummary {
    pub critical_path_ms: u64,
    pub max_depth: usize,
    pub impacted_count: usize,
    pub impacted_build_ms: u64,
}

fn transitive_deps(
    node: &str,
    graph: &BuildGraph,
    memo: &mut HashMap<String, HashSet<String>>,
) -> HashSet<String> {
    if let Some(cached) = memo.get(node) {
        return cached.clone();
    }
    let mut set = HashSet::new();
    set.insert(node.to_string());
    if let Some(children) = graph.deps.get(node) {
        for ch in children {
            let sub = transitive_deps(ch, graph, memo);
            for item in sub {
                set.insert(item);
            }
        }
    }
    memo.insert(node.to_string(), set.clone());
    set
}

fn longest_from(
    node: &str,
    graph: &BuildGraph,
    memo: &mut HashMap<String, (u64, usize)>,
) -> (u64, usize) {
    if let Some(&v) = memo.get(node) {
        return v;
    }
    let my_cost = *graph.costs.get(node).unwrap_or(&0);
    let mut best_ms = 0u64;
    let mut best_depth = 0usize;
    if let Some(children) = graph.deps.get(node) {
        for ch in children {
            let (cm, cd) = longest_from(ch, graph, memo);
            if cm > best_ms {
                best_ms = cm;
            }
            if cd > best_depth {
                best_depth = cd;
            }
        }
    }
    let res = (my_cost + best_ms, 1 + best_depth);
    memo.insert(node.to_string(), res);
    res
}

pub fn analyze_plan(graph: &BuildGraph, changed: &[String]) -> PlanSummary {
    let changed_set: HashSet<&str> = changed.iter().map(|s| s.as_str()).collect();
    let mut cp_memo = HashMap::new();
    let mut trans_memo = HashMap::new();

    let mut critical_path_ms = 0u64;
    let mut max_depth = 0usize;
    let mut impacted_count = 0usize;
    let mut impacted_build_ms = 0u64;

    for (node, &cost) in &graph.costs {
        let (ms, depth) = longest_from(node, graph, &mut cp_memo);
        if ms > critical_path_ms {
            critical_path_ms = ms;
        }
        if depth > max_depth {
            max_depth = depth;
        }
        let all_deps = transitive_deps(node, graph, &mut trans_memo);
        if all_deps.iter().any(|d| changed_set.contains(d.as_str())) {
            impacted_count += 1;
            impacted_build_ms += cost;
        }
    }

    PlanSummary { critical_path_ms, max_depth, impacted_count, impacted_build_ms }
}
