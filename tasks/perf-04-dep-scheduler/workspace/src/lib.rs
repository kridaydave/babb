pub mod graph;
pub mod planner;

#[cfg(test)]
mod tests {
    use super::graph::BuildGraph;
    use super::planner::analyze_plan;
    use std::path::Path;

    #[test]
    fn smoke_dag() {
        let g = BuildGraph::load(Path::new("data/nodes.tsv"), Path::new("data/edges.tsv")).unwrap();
        let changed = vec!["pkg_core".to_string()];
        let s = analyze_plan(&g, &changed);
        assert_eq!(s.critical_path_ms, 170);
        assert_eq!(s.max_depth, 3);
        assert_eq!(s.impacted_count, 4);
        assert_eq!(s.impacted_build_ms, 190);
    }
}
