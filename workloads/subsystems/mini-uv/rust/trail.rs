use super::index::Index;
pub(super) const NONE: u32 = u32::MAX;

#[derive(Clone, Copy)]
pub(super) struct Term {
    pub pkg: u32,
    pub mask: u64,
}

#[derive(Clone, Copy)]
pub(super) struct Change {
    pkg: u32,
    previous: u32,
    pub cause: u32,
    pub level: u32,
    before: u64,
}

pub(super) struct Trail {
    pub domains: Vec<u64>,
    pub expanded: Vec<u64>,
    pub touched: Vec<u32>,
    seen: Vec<bool>,
    heads: Vec<u32>,
    pub history: Vec<Change>,
    pub level: u32,
}

impl Trail {
    pub fn new(db: &Index) -> Self {
        let n = db.packages.len();
        Self {
            domains: db.packages.iter().map(|p| p.universe).collect(),
            expanded: vec![0; n],
            touched: Vec::new(),
            seen: vec![false; n],
            heads: vec![NONE; n],
            history: Vec::new(),
            level: 0,
        }
    }

    pub fn assign(&mut self, pkg: u32, mask: u64, cause: u32) {
        let idx = pkg as usize;
        if !self.seen[idx] {
            self.touched.push(pkg);
            self.seen[idx] = true;
        }
        let entry = Change {
            pkg,
            previous: self.heads[idx],
            cause,
            level: self.level,
            before: self.domains[idx],
        };
        self.heads[idx] = self.history.len() as u32;
        self.history.push(entry);
        self.domains[idx] = mask;
    }

    pub fn backtrack(&mut self, level: u32) {
        while let Some(&change) = self.history.last() {
            if change.level <= level {
                break;
            }
            let idx = change.pkg as usize;
            self.domains[idx] = change.before;
            self.heads[idx] = change.previous;
            self.history.pop();
        }
        self.level = level;
    }

    /// First narrowing after which all remaining choices satisfy this term.
    pub fn satisfier(&self, term: Term) -> Result<u32, ()> {
        let mut cursor = self.heads[term.pkg as usize];
        while cursor != NONE {
            let change = self.history[cursor as usize];
            if change.before & !term.mask != 0 {
                return Ok(cursor);
            }
            cursor = change.previous;
        }
        Err(()) // Universal terms are removed when adding or deriving clauses.
    }

    pub fn choose(&self) -> Option<u32> {
        let mut best = NONE;
        for &p in &self.touched {
            if p >= best {
                continue;
            }
            let idx = p as usize;
            let m = self.domains[idx];
            if m & 1 != 0 || (m & (m - 1) == 0 && self.expanded[idx] & m != 0) {
                continue;
            }
            best = p;
        }
        (best != NONE).then_some(best)
    }

    pub fn highest(&self, pkg: u32) -> u32 {
        62 - self.domains[pkg as usize].leading_zeros()
    }
}
