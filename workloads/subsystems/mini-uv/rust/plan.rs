//! Build a reverse install graph and emit a stable order independently of
//! decision order. A package is ready after all its dependencies are installed.
use super::index::{Index, Span};
use super::trail::{Trail, NONE};

#[derive(Default)]
struct Ready(Vec<usize>);

impl Ready {
    fn push(&mut self, pkg: usize) {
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

    fn pop(&mut self) -> Option<usize> {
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
    pkg: usize,
    next: usize,
}

pub(super) struct Plan {
    pub selected: Vec<usize>,
    pub order: Vec<usize>,
}

impl Plan {
    pub fn build(db: &Index, trail: &Trail, roots: Span) -> Result<Self, ()> {
        let n = db.packages.len();
        let mut selected = vec![NONE; n];
        let mut head = vec![NONE; n];
        let mut waiting = vec![0; n];
        let mut links = Vec::new();
        let mut ready = Ready::default();
        let mut count = 0;

        // Start at the original requirements. Inactive alternatives visited
        // before a backjump never appear in the installation plan.
        let mut visit = Vec::new();
        for root in &db.edges[roots.start..roots.end] {
            if root.allowed & trail.domains[root.pkg] == 0 {
                return Err(());
            }
            visit.push(root.pkg);
        }
        while let Some(p) = visit.pop() {
            if selected[p] != NONE {
                continue;
            }
            let current = trail.domains[p];
            if current & 1 != 0 || current == 0 || current & (current - 1) != 0 {
                return Err(());
            }
            selected[p] = db.packages[p].releases.start + trail.highest(p);
            count += 1;
            let deps = db.releases[selected[p]].edges;
            for d in &db.edges[deps.start..deps.end] {
                if d.allowed & trail.domains[d.pkg] == 0 {
                    return Err(());
                }
                links.push(Dependent {
                    pkg: p,
                    next: head[d.pkg],
                });
                head[d.pkg] = links.len() - 1;
                waiting[p] += 1;
                visit.push(d.pkg);
            }
            if waiting[p] == 0 {
                ready.push(p);
            }
        }

        let mut order = Vec::with_capacity(count);
        while let Some(p) = ready.pop() {
            order.push(p);
            let mut cursor = head[p];
            while cursor != NONE {
                let dependent = &links[cursor];
                let q = dependent.pkg;
                waiting[q] -= 1;
                if waiting[q] == 0 {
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
