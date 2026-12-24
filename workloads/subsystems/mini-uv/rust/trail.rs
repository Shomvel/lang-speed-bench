use super::index::Index;
pub(super) const NONE: usize = usize::MAX;

#[derive(Clone, Copy)]
pub(super) struct Term {
    pub pkg: usize,
    pub mask: u64,
}

#[derive(Clone, Copy)]
pub(super) struct Change {
    pkg: usize,
    previous: usize,
    before: u64,
    pub cause: usize,
    pub level: usize,
}

pub(super) struct Trail {
    pub domains: Vec<u64>,
    pub expanded: Vec<u64>,
    pub touched: Vec<usize>,
    seen: Vec<bool>,
    heads: Vec<usize>,
    pub history: Vec<Change>,
    pub level: usize,
}

impl Trail {
    pub fn new(db: &Index) -> Self {
        let n = db.packages.len();
        Self {
            domains: db.packages.iter().map(|p| p.universe()).collect(),
            expanded: vec![0; n],
            touched: Vec::new(),
            seen: vec![false; n],
            heads: vec![NONE; n],
            history: Vec::new(),
            level: 0,
        }
    }

    pub fn assign(&mut self, pkg: usize, mask: u64, cause: usize) {
        if !self.seen[pkg] {
            self.touched.push(pkg);
            self.seen[pkg] = true;
        }
        let entry = Change {
            pkg,
            previous: self.heads[pkg],
            before: self.domains[pkg],
            cause,
            level: self.level,
        };
        self.heads[pkg] = self.history.len();
        self.history.push(entry);
        self.domains[pkg] = mask;
    }

    pub fn backtrack(&mut self, level: usize) {
        while let Some(&change) = self.history.last() {
            if change.level <= level {
                break;
            }
            self.domains[change.pkg] = change.before;
            self.heads[change.pkg] = change.previous;
            self.history.pop();
        }
        self.level = level;
    }

    /// First narrowing after which all remaining choices satisfy this term.
    pub fn satisfier(&self, term: Term) -> Result<usize, ()> {
        let mut cursor = self.heads[term.pkg];
        while cursor != NONE {
            let change = self.history[cursor];
            if change.before & !term.mask != 0 {
                return Ok(cursor);
            }
            cursor = change.previous;
        }
        Err(()) // Universal terms are removed when adding or deriving clauses.
    }

    pub fn choose(&self) -> Option<usize> {
        let mut best = NONE;
        for &p in &self.touched {
            let m = self.domains[p];
            if m & 1 != 0 || (m & (m - 1) == 0 && self.expanded[p] & m != 0) {
                continue;
            }
            best = best.min(p);
        }
        (best != NONE).then_some(best)
    }

    pub fn highest(&self, pkg: usize) -> usize {
        let mut m = self.domains[pkg] >> 1;
        let mut index = 0;
        while m > 1 {
            m >>= 1;
            index += 1;
        }
        index
    }
}
