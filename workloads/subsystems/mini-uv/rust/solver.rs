//! Finite-domain PubGrub. Incompatibilities are forbidden conjunctions.
//! The inverted links let a narrowing schedule only affected clauses.
use super::index::{Index, Project, Span};
use super::trail::{Term, Trail, NONE};

struct Link {
    clause: usize,
    previous: usize,
}

pub(super) struct Solver<'a> {
    db: &'a Index,
    pub trail: Trail,
    clauses: Vec<Span>,
    terms: Vec<Term>,
    links: Vec<Link>,
    heads: Vec<usize>,
    pending: Vec<usize>,
}

impl<'a> Solver<'a> {
    pub fn new(db: &'a Index) -> Self {
        Self {
            db,
            trail: Trail::new(db),
            clauses: Vec::new(),
            terms: Vec::new(),
            links: Vec::new(),
            heads: vec![NONE; db.packages.len()],
            pending: Vec::new(),
        }
    }

    fn add(&mut self, terms: &[Term]) {
        let clause = self.clauses.len();
        let start = self.terms.len();
        for &term in terms {
            let p = term.pkg;
            if term.mask == self.db.packages[p].universe() {
                continue;
            }
            self.links.push(Link {
                clause,
                previous: self.heads[p],
            });
            self.heads[p] = self.terms.len();
            self.terms.push(term);
        }
        self.clauses.push(Span {
            start,
            end: self.terms.len(),
        });
        self.pending.push(clause);
    }

    fn assign(&mut self, pkg: usize, allowed: u64, cause: usize) {
        self.trail.assign(pkg, allowed, cause);
        let mut cursor = self.heads[pkg];
        while cursor != NONE {
            let link = &self.links[cursor];
            self.pending.push(link.clause);
            cursor = link.previous;
        }
    }

    // All terms true => conflict. Exactly one inconclusive term => force
    // its complement. An impossible term makes the clause irrelevant.
    fn propagate(&mut self, clause: usize) -> bool {
        let span = self.clauses[clause];
        let mut unit = None;
        for &term in &self.terms[span.start..span.end] {
            let m = self.trail.domains[term.pkg];
            if m & term.mask == 0 {
                return true;
            }
            if m & !term.mask != 0 {
                if unit.is_some() {
                    return true;
                }
                unit = Some(term);
            }
        }
        if let Some(term) = unit {
            self.assign(term.pkg, self.trail.domains[term.pkg] & !term.mask, clause);
            true
        } else {
            false
        }
    }

    /// Resolve with the cause of the latest satisfier. On the pivot package
    /// retain the union: the cause might have removed only *part* of the
    /// complement. For other common packages both conditions must hold.
    fn derive(&self, conflict: &mut Vec<Term>, pivot: usize, cause: usize) -> Result<(), ()> {
        let span = self.clauses[cause];
        let mut found = false;
        for &t in &self.terms[span.start..span.end] {
            if t.pkg == pivot {
                found = true;
            }
            if let Some(old) = conflict.iter_mut().find(|x| x.pkg == t.pkg) {
                if t.pkg == pivot {
                    old.mask |= t.mask;
                } else {
                    old.mask &= t.mask;
                }
            } else {
                conflict.push(t);
            }
        }
        if !found {
            return Err(());
        }
        conflict.retain(|t| t.mask != self.db.packages[t.pkg].universe());
        Ok(())
    }

    fn resolve_conflict(&mut self, clause: usize) -> Result<bool, ()> {
        let span = self.clauses[clause];
        let mut conflict = self.terms[span.start..span.end].to_vec();
        let mut derived = false;
        loop {
            if conflict.is_empty() {
                return Ok(false);
            }
            let mut latest = 0;
            let mut pivot = NONE;
            let mut previous = 0;
            for &term in &conflict {
                let idx = self.trail.satisfier(term)?;
                if pivot == NONE || idx > latest {
                    if pivot != NONE {
                        previous = previous.max(self.trail.history[latest].level);
                    }
                    latest = idx;
                    pivot = term.pkg;
                } else {
                    previous = previous.max(self.trail.history[idx].level);
                }
            }
            let last = self.trail.history[latest];
            if previous < last.level {
                self.trail.backtrack(previous);
                self.pending.clear();
                self.pending.extend(0..self.clauses.len());
                if derived {
                    self.add(&conflict);
                }
                return Ok(true);
            }
            if last.cause == NONE {
                return Err(());
            }
            self.derive(&mut conflict, pivot, last.cause)?;
            derived = true;
        }
    }

    fn decide(&mut self, p: usize) {
        let version = self.trail.highest(p);
        let bit = 2u64 << version;
        if self.trail.domains[p] != bit {
            self.trail.level += 1;
            self.assign(p, bit, NONE);
        }
        // Materialized release constraints remain true across backjumps.
        if self.trail.expanded[p] & bit != 0 {
            return;
        }
        self.trail.expanded[p] |= bit;
        let idx = self.db.packages[p].releases.start + version;
        let deps = self.db.releases[idx].edges;
        for i in deps.start..deps.end {
            let e = self.db.edges[i];
            self.add(&[
                Term { pkg: p, mask: bit },
                Term {
                    pkg: e.pkg,
                    mask: self.db.packages[e.pkg].universe() ^ e.allowed,
                },
            ]);
        }
    }

    pub fn solve(&mut self, project: &Project) -> Result<bool, ()> {
        for i in project.edges.start..project.edges.end {
            let e = self.db.edges[i];
            self.add(&[Term {
                pkg: e.pkg,
                mask: self.db.packages[e.pkg].universe() ^ e.allowed,
            }]);
        }
        loop {
            while let Some(id) = self.pending.pop() {
                if !self.propagate(id) && !self.resolve_conflict(id)? {
                    return Ok(false);
                }
            }
            match self.trail.choose() {
                None => return Ok(true),
                Some(pkg) => self.decide(pkg),
            }
        }
    }
}
