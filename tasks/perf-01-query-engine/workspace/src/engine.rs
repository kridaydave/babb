use crate::csv_loader::{load_table, Row};
use std::collections::HashMap;
use std::path::Path;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct GroupSummary {
    pub region: String,
    pub tier: String,
    pub order_count: u64,
    pub total_cents: i64,
    pub max_cents: i64,
}

fn find_customer<'a>(customers: &'a [Row], customer_id: &str) -> Option<&'a Row> {
    // Deliberate O(M) linear scan per order!
    for c in customers {
        if c.get("customer_id").map(|s| s.as_str()) == Some(customer_id) {
            return Some(c);
        }
    }
    None
}

pub fn run_query(
    customers_path: &Path,
    orders_path: &Path,
    min_amount_cents: i64,
) -> std::io::Result<Vec<GroupSummary>> {
    let customers = load_table(customers_path)?;
    let orders = load_table(orders_path)?;

    let mut groups: HashMap<(String, String), (u64, i64, i64)> = HashMap::new();

    for order in &orders {
        let status = order.get("status").cloned().unwrap_or_default();
        if status != "completed" && status != "settled" {
            continue;
        }
        let amount: i64 = order
            .get("amount_cents")
            .and_then(|s| s.parse::<i64>().ok())
            .unwrap_or(0);
        if amount < min_amount_cents {
            continue;
        }
        let cid = match order.get("customer_id") {
            Some(c) => c.clone(),
            None => continue,
        };
        let cust = match find_customer(&customers, &cid) {
            Some(c) => c,
            None => continue,
        };
        if cust.get("active").map(|s| s.as_str()) != Some("true") {
            continue;
        }
        let region = cust.get("region").cloned().unwrap_or_default();
        let tier = cust.get("tier").cloned().unwrap_or_default();

        let entry = groups.entry((region, tier)).or_insert((0, 0, i64::MIN));
        entry.0 += 1;
        entry.1 += amount;
        if amount > entry.2 {
            entry.2 = amount;
        }
    }

    let mut out: Vec<GroupSummary> = groups
        .into_iter()
        .map(|((region, tier), (order_count, total_cents, max_cents))| GroupSummary {
            region,
            tier,
            order_count,
            total_cents,
            max_cents,
        })
        .collect();

    out.sort_by(|a, b| {
        b.total_cents
            .cmp(&a.total_cents)
            .then_with(|| a.region.cmp(&b.region))
            .then_with(|| a.tier.cmp(&b.tier))
    });
    Ok(out)
}
