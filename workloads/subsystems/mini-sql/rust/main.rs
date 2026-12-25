#[path = "aggregate.rs"]
mod aggregate;
#[path = "catalog.rs"]
mod catalog;
#[path = "plan.rs"]
mod plan;
#[path = "syntax.rs"]
mod syntax;
#[path = "vectors.rs"]
mod vectors;

use self::{
    aggregate::Groups,
    catalog::{Catalog, Reader},
    plan::Plan,
    syntax::Query,
    vectors::Batch,
};
type Cell = i64;
type Result<T> = std::result::Result<T, ()>;
const WIDTH: usize = 1024;
const MAX_FIELDS: usize = 16;
const MAX_TABLES: usize = 8;

fn sql_execute(db: &Catalog, p: &mut Plan, b: &mut Batch, out: &mut Vec<u8>) -> Result<()> {
    for j in &mut p.joins {
        j.sql_build(db, &p.scans[j.table], b)?;
    }
    let mut groups = Groups::new(p);
    let scan = &p.scans[p.base];
    for i in (scan.first..scan.after).step_by(WIDTH) {
        b.sql_scan(db, scan, i);
        for j in &p.joins {
            if b.n == 0 {
                break;
            }
            j.sql_probe(db, b);
        }
        if b.n == 0 {
            continue;
        }
        for (k, f) in p.fields.iter().enumerate() {
            b.sql_evaluate(db, f, k)?;
        }
        groups.sql_aggregate(p, b);
    }
    groups.render(db, p, out)
}

pub fn run(mode: &str, input: &[u8]) -> Result<Vec<u8>> {
    if mode != "query" {
        return Err(());
    }
    let mut reader = Reader(input);
    let db = Catalog::load(&mut reader)?;
    let n = reader.int()?;
    if !(1..=64).contains(&n) {
        return Err(());
    }
    let mut out = Vec::new();
    let mut batch = Batch::new();
    for _ in 0..n {
        let query = Query::parse(reader.text()?)?;
        let mut plan = Plan::bind(&db, query)?;
        sql_execute(&db, &mut plan, &mut batch, &mut out)?;
    }
    if !reader.0.is_empty() {
        return Err(());
    }
    Ok(out)
}
