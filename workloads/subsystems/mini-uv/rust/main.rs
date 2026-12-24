//! One immutable index. Each project gets an empty trail and clause store.
mod index;
mod lock;
mod plan;
mod semver;
mod solver;
mod trail;

pub fn run(mode: &str, input: &[u8]) -> Result<Vec<u8>, ()> {
    if mode != "resolve" {
        return Err(());
    }
    let db = index::Index::parse(input)?;
    let mut out = Vec::new();
    for project in &db.projects {
        let mut state = solver::Solver::new(&db);
        let ok = state.solve(project)?;
        lock::write(&db, input, project, &state.trail, ok, &mut out)?;
    }
    Ok(out)
}
