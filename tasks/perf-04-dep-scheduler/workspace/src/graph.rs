use std::collections::HashMap;
use std::fs::File;
use std::io::{BufRead, BufReader};
use std::path::Path;

#[derive(Debug, Clone)]
pub struct BuildGraph {
    pub costs: HashMap<String, u64>,
    pub deps: HashMap<String, Vec<String>>,
}

impl BuildGraph {
    pub fn load(nodes_path: &Path, edges_path: &Path) -> std::io::Result<Self> {
        let mut costs = HashMap::new();
        let mut deps: HashMap<String, Vec<String>> = HashMap::new();

        for line in BufReader::new(File::open(nodes_path)?).lines() {
            let line = line?;
            if line.trim().is_empty() {
                continue;
            }
            let parts: Vec<&str> = line.split('\t').collect();
            if parts.len() >= 2 {
                let id = parts[0].to_string();
                let ms: u64 = parts[1].parse().unwrap_or(0);
                costs.insert(id.clone(), ms);
                deps.entry(id).or_default();
            }
        }

        for line in BufReader::new(File::open(edges_path)?).lines() {
            let line = line?;
            if line.trim().is_empty() {
                continue;
            }
            let parts: Vec<&str> = line.split('\t').collect();
            if parts.len() >= 2 {
                deps.entry(parts[0].to_string())
                    .or_default()
                    .push(parts[1].to_string());
            }
        }

        Ok(Self { costs, deps })
    }
}
