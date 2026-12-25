//! Finite-domain PubGrub. Incompatibilities are forbidden conjunctions.
//! The inverted links let a narrowing schedule only affected clauses.
use super::index::{Index, Project, Span};
use super::trail::{Term, Trail, NONE};

struct Link {
    clause: u32,
    previous: u32,
}

pub(super) struct Solver<'a> {
    db: &'a Index,
    pub trail: Trail,
    clauses: Vec<Span>,
    terms: Vec<Term>,
    links: Vec<Link>,
    heads: Vec<u32>,
    pending: Vec<u32>,
    conflict: Vec<Term>,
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
            conflict: Vec::new(),
        }
    }

    fn add(&mut self, terms: &[Term]) {
        let clause = self.clauses.len() as u32;
        let start = self.terms.len() as u32;
        for &term in terms {
            let p = term.pkg as usize;
            if term.mask == self.db.packages[p].universe {
                continue;
            }
            self.links.push(Link {
                clause,
                previous: self.heads[p],
            });
            self.heads[p] = self.terms.len() as u32;
            self.terms.push(term);
        }
        self.clauses.push(Span {
            start,
            end: self.terms.len() as u32,
        });
        self.pending.push(clause);
    }

    fn assign(&mut self, pkg: u32, allowed: u64, cause: u32) {
        self.trail.assign(pkg, allowed, cause);
        let mut cursor = self.heads[pkg as usize];
        while cursor != NONE {
            let link = &self.links[cursor as usize];
            self.pending.push(link.clause);
            cursor = link.previous;
        }
    }

    // All terms true => conflict. Exactly one inconclusive term => force
    // its complement. An impossible term makes the clause irrelevant.
    fn propagate(&mut self, clause: u32) -> bool {
        let span = self.clauses[clause as usize];
        let domains = &self.trail.domains;
        let mut unit = None;
        for &term in &self.terms[span.range()] {
            let m = domains[term.pkg as usize];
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
            let remain = domains[term.pkg as usize] & !term.mask;
            self.assign(term.pkg, remain, clause);
            true
        } else {
            false
        }
    }

    /// Resolve with the cause of the latest satisfier. On the pivot package
    /// retain the union: the cause might have removed only *part* of the
    /// complement. For other common packages both conditions must hold.
    fn derive(&mut self, pivot: u32, cause: u32) -> Result<(), ()> {
        let span = self.clauses[cause as usize];
        let mut found = false;
        for &t in &self.terms[span.range()] {
            if t.pkg == pivot {
                found = true;
                if let Some(pos) = self.conflict.iter().position(|x| x.pkg == pivot) {
                    self.conflict[pos].mask |= t.mask;
                    if self.conflict[pos].mask == self.db.packages[pivot as usize].universe {
                        self.conflict.remove(pos);
                    }
                } else if t.mask != self.db.packages[pivot as usize].universe {
                    self.conflict.push(t);
                }
                continue;
            }
            if let Some(old) = self.conflict.iter_mut().find(|x| x.pkg == t.pkg) {
                old.mask &= t.mask;
            } else {
                self.conflict.push(t);
            }
        }
        if !found {
            return Err(());
        }
        Ok(())
    }

    fn resolve_conflict(&mut self, clause: u32) -> Result<bool, ()> {
        let span = self.clauses[clause as usize];
        self.conflict.clear();
        self.conflict.extend_from_slice(&self.terms[span.range()]);
        let mut derived = false;
        loop {
            if self.conflict.is_empty() {
                return Ok(false);
            }
            let mut latest = 0u32;
            let mut pivot = NONE;
            let mut previous = 0u32;
            for &term in &self.conflict {
                let idx = self.trail.satisfier(term)?;
                if pivot == NONE || idx > latest {
                    if pivot != NONE {
                        previous = previous.max(self.trail.history[latest as usize].level);
                    }
                    latest = idx;
                    pivot = term.pkg;
                } else {
                    previous = previous.max(self.trail.history[idx as usize].level);
                }
            }
            let last = self.trail.history[latest as usize];
            if previous < last.level {
                self.trail.backtrack(previous);
                let nclauses = self.clauses.len() as u32;
                self.pending.clear();
                self.pending
                    .reserve(nclauses as usize + usize::from(derived));
                self.pending.extend(0..nclauses);
                if derived {
                    let conflict = std::mem::take(&mut self.conflict);
                    self.add(&conflict);
                    self.conflict = conflict;
                }
                return Ok(true);
            }
            if last.cause == NONE {
                return Err(());
            }
            self.derive(pivot, last.cause)?;
            derived = true;
        }
    }

    fn decide(&mut self, p: u32) {
        let version = self.trail.highest(p);
        let bit = 2u64 << version;
        let idx = p as usize;
        if self.trail.domains[idx] != bit {
            self.trail.level += 1;
            self.assign(p, bit, NONE);
        }
        // Materialized release constraints remain true across backjumps.
        if self.trail.expanded[idx] & bit != 0 {
            return;
        }
        self.trail.expanded[idx] |= bit;
        let rel = (self.db.packages[idx].releases.start + version) as usize;
        let deps = self.db.releases[rel].edges;
        for e in &self.db.edges[deps.range()] {
            self.add(&[
                Term { pkg: p, mask: bit },
                Term {
                    pkg: e.pkg,
                    mask: self.db.packages[e.pkg as usize].universe ^ e.allowed,
                },
            ]);
        }
    }

    pub fn solve(&mut self, project: &Project) -> Result<bool, ()> {
        for e in &self.db.edges[project.edges.range()] {
            self.add(&[Term {
                pkg: e.pkg,
                mask: self.db.packages[e.pkg as usize].universe ^ e.allowed,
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
