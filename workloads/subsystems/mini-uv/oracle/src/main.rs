//! Independent reference: external SemVer and PubGrub, deterministic priority.
use pubgrub::{
    resolve, Dependencies, DependencyProvider, OfflineDependencyProvider,
    PackageResolutionStatistics, PubGrubError, Ranges,
};
use semver::{Version, VersionReq};
use std::cmp::Reverse;
use std::collections::{BTreeMap, BTreeSet};
use std::convert::Infallible;
use std::io;

type Requires = Vec<(String, String)>;
type Graph = Vec<(String, Vec<(String, Requires)>)>;
type Queries = Vec<(String, String, Requires)>;
type Domain = Ranges<u32>;
struct Index(OfflineDependencyProvider<usize, Domain>);

impl DependencyProvider for Index {
    type P = usize;
    type V = u32;
    type VS = Domain;
    type Priority = Reverse<usize>;
    type M = String;
    type Err = Infallible;

    fn prioritize(&self, p: &usize, _: &Domain, _: &PackageResolutionStatistics) -> Self::Priority {
        Reverse(*p)
    }
    fn choose_version(&self, p: &usize, range: &Domain) -> Result<Option<u32>, Infallible> {
        self.0.choose_version(p, range)
    }
    fn get_dependencies(
        &self,
        p: &usize,
        v: &u32,
    ) -> Result<Dependencies<usize, Domain, String>, Infallible> {
        self.0.get_dependencies(p, v)
    }
}

fn main() {
    let (graph, projects): (Graph, Queries) = serde_json::from_reader(io::stdin()).unwrap();
    let n = graph.len();
    let ids: BTreeMap<_, _> = graph
        .iter()
        .enumerate()
        .map(|(i, (name, _))| (name, i))
        .collect();
    let versions: Vec<Vec<_>> = graph
        .iter()
        .map(|(_, rows)| {
            rows.iter()
                .map(|(version, _)| Version::parse(version).unwrap())
                .collect()
        })
        .collect();
    let constraints = |reqs: &Requires| {
        reqs.iter()
            .map(|(name, req)| {
                let p = ids[name];
                let parsed = VersionReq::parse(req).unwrap();
                let set = versions[p]
                    .iter()
                    .enumerate()
                    .filter(|(_, v)| parsed.matches(v))
                    .fold(Domain::empty(), |set, (i, _)| {
                        set.union(&Domain::singleton(i as u32 + 1))
                    });
                (p, set)
            })
            .collect::<Vec<_>>()
    };
    let mut index = Index(OfflineDependencyProvider::new());
    for (p, (_, rows)) in graph.iter().enumerate() {
        for (i, (_, reqs)) in rows.iter().enumerate() {
            index.0.add_dependencies(p, i as u32 + 1, constraints(reqs));
        }
    }
    for (name, version, deps) in projects {
        index.0.add_dependencies(n, 1u32, constraints(&deps));
        println!("# {name}@{version}");
        match resolve(&index, n, 1u32) {
            Err(PubGrubError::NoSolution(_)) => println!("!"),
            Err(e) => panic!("resolver failure: {e}"),
            Ok(solution) => {
                let mut todo = solution
                    .into_iter()
                    .filter(|(p, _)| *p != n)
                    .map(|(p, v)| (p, v as usize - 1))
                    .collect::<BTreeMap<_, _>>();
                let selected = todo.clone();
                let mut done = BTreeSet::new();
                let label = |p: usize| format!("{}@{}", graph[p].0, versions[p][selected[&p]]);
                while !todo.is_empty() {
                    let (&p, &v) = todo
                        .iter()
                        .find(|&(&p, &v)| {
                            graph[p].1[v].1.iter().all(|(q, _)| done.contains(&ids[q]))
                        })
                        .expect("cycle");
                    print!("{}", label(p));
                    for (q, _) in &graph[p].1[v].1 {
                        print!(" {}", label(ids[q]));
                    }
                    println!();
                    todo.remove(&p);
                    done.insert(p);
                }
                println!(".");
            }
        }
    }
}
