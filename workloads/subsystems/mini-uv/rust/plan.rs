//! Build a reverse install graph and emit a stable order independently of
//! decision order. A package is ready after all its dependencies are installed.
use super::index::{Index, Span};
use super::trail::{Trail, NONE};

#[derive(Default)]
struct Ready(Vec<u32>);

impl Ready {
    fn push(&mut self, pkg: u32) {
        let mut i = self.0.len();
        self.0.push(pkg);
        while i != 0 {
            let parent = (i - 1) / 2;
            if self.0[parent] <= pkg {
                break;
            }
            self.0[i] = self.0[parent];
            i = parent;
        }
        self.0[i] = pkg;
    }

    fn pop(&mut self) -> Option<u32> {
        let result = *self.0.first()?;
        let last = self.0.pop()?;
        if self.0.is_empty() {
            return Some(result);
        }
        let mut i = 0;
        while i * 2 + 1 < self.0.len() {
            let mut child = i * 2 + 1;
            if child + 1 < self.0.len() && self.0[child + 1] < self.0[child] {
                child += 1;
            }
            if last <= self.0[child] {
                break;
            }
            self.0[i] = self.0[child];
            i = child;
        }
        self.0[i] = last;
        Some(result)
    }
}

struct Dependent {
    pkg: u32,
    next: u32,
}

pub(super) struct Plan {
    pub selected: Vec<u32>,
    pub order: Vec<u32>,
}

impl Plan {
    pub fn build(db: &Index, trail: &Trail, roots: Span) -> Result<Self, ()> {
        let n = db.packages.len();
        let mut selected = vec![NONE; n];
        let mut head = vec![NONE; n];
        let mut waiting = vec![0u32; n];
        let mut links = Vec::new();
        let mut ready = Ready::default();
        let mut count = 0usize;

        // Start at the original requirements. Inactive alternatives visited
        // before a backjump never appear in the installation plan.
        let mut visit = Vec::new();
        for root in &db.edges[roots.range()] {
            if root.allowed & trail.domains[root.pkg as usize] == 0 {
                return Err(());
            }
            visit.push(root.pkg);
        }
        while let Some(p) = visit.pop() {
            let pi = p as usize;
            if selected[pi] != NONE {
                continue;
            }
            let current = trail.domains[pi];
            if current & 1 != 0 || current == 0 || current & (current - 1) != 0 {
                return Err(());
            }
            let rel = db.packages[pi].releases.start + trail.highest(p);
            selected[pi] = rel;
            count += 1;
            let deps = db.releases[rel as usize].edges;
            for d in &db.edges[deps.range()] {
                let qi = d.pkg as usize;
                if d.allowed & trail.domains[qi] == 0 {
                    return Err(());
                }
                links.push(Dependent {
                    pkg: p,
                    next: head[qi],
                });
                head[qi] = (links.len() - 1) as u32;
                waiting[pi] += 1;
                visit.push(d.pkg);
            }
            if waiting[pi] == 0 {
                ready.push(p);
            }
        }

        let mut order = Vec::with_capacity(count);
        while let Some(p) = ready.pop() {
            order.push(p);
            let mut cursor = head[p as usize];
            while cursor != NONE {
                let dependent = &links[cursor as usize];
                let q = dependent.pkg;
                let qi = q as usize;
                waiting[qi] -= 1;
                if waiting[qi] == 0 {
                    ready.push(q);
                }
                cursor = dependent.next;
            }
        }
        if order.len() != count {
            return Err(());
        }
        Ok(Self { selected, order })
    }
}
