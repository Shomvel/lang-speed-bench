use super::index::{Index, Project, Span};
use super::plan::Plan;
use super::trail::Trail;

fn label(out: &mut Vec<u8>, input: &[u8], name: Span, version: Span) {
    out.extend_from_slice(name.get(input));
    out.push(b'@');
    out.extend_from_slice(version.get(input));
}

pub(super) fn write(
    db: &Index,
    input: &[u8],
    project: &Project,
    trail: &Trail,
    solved: bool,
    out: &mut Vec<u8>,
) -> Result<(), ()> {
    out.extend_from_slice(b"# ");
    label(out, input, project.name, project.version);
    out.push(b'\n');
    if !solved {
        out.extend_from_slice(b"!\n");
        return Ok(());
    }
    let plan = Plan::build(db, trail, project.edges)?;
    for &best in &plan.order {
        let bi = best as usize;
        let release = &db.releases[plan.selected[bi] as usize];
        label(out, input, db.packages[bi].name, release.text);
        for edge in &db.edges[release.edges.range()] {
            out.push(b' ');
            let q = edge.pkg as usize;
            label(
                out,
                input,
                db.packages[q].name,
                db.releases[plan.selected[q] as usize].text,
            );
        }
        out.push(b'\n');
    }
    out.extend_from_slice(b".\n");
    Ok(())
}
