use query_engine::engine::run_query;
use std::env;
use std::path::Path;

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() < 4 {
        eprintln!("usage: query_engine <customers.csv> <orders.csv> <min_amount_cents>");
        std::process::exit(2);
    }
    let min_amount: i64 = args[3].parse().expect("valid min_amount_cents");
    let rows = run_query(Path::new(&args[1]), Path::new(&args[2]), min_amount).expect("query failed");
    println!("region,tier,order_count,total_cents,max_cents");
    for r in rows {
        println!("{},{},{},{},{}", r.region, r.tier, r.order_count, r.total_cents, r.max_cents);
    }
}
