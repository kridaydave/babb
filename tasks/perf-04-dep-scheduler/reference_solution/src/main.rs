use dep_planner::graph::BuildGraph;
use dep_planner::planner::analyze_plan;
use std::env;
use std::fs;
use std::path::Path;

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() < 4 {
        eprintln!("usage: dep_planner <nodes.tsv> <edges.tsv> <changed.txt>");
        std::process::exit(2);
    }
    let g = BuildGraph::load(Path::new(&args[1]), Path::new(&args[2])).expect("load graph");
    let changed: Vec<String> = fs::read_to_string(&args[3])
        .expect("read changed")
        .lines()
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
        .collect();
    let s = analyze_plan(&g, &changed);
    println!("critical_path_ms={}", s.critical_path_ms);
    println!("max_depth={}", s.max_depth);
    println!("impacted_count={}", s.impacted_count);
    println!("impacted_build_ms={}", s.impacted_build_ms);
}
