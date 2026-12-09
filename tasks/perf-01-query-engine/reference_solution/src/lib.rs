pub mod csv_loader;
pub mod engine;

#[cfg(test)]
mod tests {
    use super::engine::run_query;
    use std::path::Path;

    #[test]
    fn smoke_query_exact() {
        let res = run_query(
            Path::new("data/customers_smoke.csv"),
            Path::new("data/orders_smoke.csv"),
            1000,
        )
        .expect("query runs");
        assert_eq!(res.len(), 3);
        assert_eq!(res[0].region, "us-east");
        assert_eq!(res[0].tier, "enterprise");
        assert_eq!(res[0].order_count, 2);
        assert_eq!(res[0].total_cents, 9500);
        assert_eq!(res[0].max_cents, 6000);
    }
}
