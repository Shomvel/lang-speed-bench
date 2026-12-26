use super::{
    catalog::Catalog,
    plan::Plan,
    syntax::Agg,
    vectors::{bucket, hash_next, Batch},
    Cell, Result, MAX_FIELDS, WIDTH,
};
use std::io::Write;

#[derive(Default)]
struct Group {
    hash: u32,
    count: u32,
    values: [Cell; MAX_FIELDS],
}
pub struct Groups {
    rows: Vec<Group>,
    slots: Vec<u32>,
    sum_fields: Vec<usize>,
    count_fields: Vec<usize>,
}
impl Groups {
    pub fn new(p: &Plan) -> Self {
        let mut sum_fields = Vec::new();
        let mut count_fields = Vec::new();
        for (k, f) in p.fields.iter().enumerate() {
            match f.agg {
                Agg::Count => count_fields.push(k),
                Agg::Key => {}
                Agg::Sum | Agg::Avg => sum_fields.push(k),
            }
        }
        let mut this = Self {
            rows: Vec::new(),
            slots: vec![0; 16],
            sum_fields,
            count_fields,
        };
        if p.keys.is_empty() {
            this.rows.push(Group::default());
            this.slots[0] = 1;
        }
        this
    }

    fn grow(&mut self) {
        self.slots = vec![0; self.slots.len() * 2];
        let mask = self.slots.len() - 1;
        for (i, g) in self.rows.iter().enumerate() {
            let mut pos = bucket(g.hash, mask);
            while self.slots[pos] != 0 {
                pos = (pos + 1) & mask;
            }
            self.slots[pos] = i as u32 + 1;
        }
    }

    fn insert_group(&mut self, p: &Plan, b: &Batch, row_i: usize, hash: u32, mut pos: usize) -> u32 {
        if self.rows.len() * 2 >= self.slots.len() {
            self.grow();
            let mask = self.slots.len() - 1;
            pos = bucket(hash, mask);
            while self.slots[pos] != 0 {
                pos = (pos + 1) & mask;
            }
        }
        let mut g = Group {
            hash,
            ..Group::default()
        };
        for &k in &p.keys {
            g.values[k] = b.results[k][row_i];
        }
        let idx = self.rows.len() as u32;
        self.rows.push(g);
        self.slots[pos] = idx + 1;
        idx
    }

    pub fn sql_aggregate(&mut self, p: &Plan, b: &Batch) {
        let n = b.n.min(WIDTH);
        if p.keys.is_empty() {
            let g = &mut self.rows[0];
            g.count += n as u32;
            for &k in &self.sum_fields {
                let mut acc: Cell = 0;
                for &val in &b.results[k][..n] {
                    acc += val;
                }
                g.values[k] += acc;
            }
            return;
        }

        let mut group_ids = [0u32; WIDTH];
        match p.keys.as_slice() {
            &[k0] => {
                let r0 = &b.results[k0][..n];
                for i in 0..n {
                    let v0 = r0[i];
                    let hash = v0 as u32;
                    let mask = self.slots.len() - 1;
                    let mut pos = bucket(hash, mask);
                    let idx = loop {
                        let slot = self.slots[pos];
                        if slot == 0 {
                            break self.insert_group(p, b, i, hash, pos);
                        }
                        let cand = slot - 1;
                        if self.rows[cand as usize].values[k0] == v0 {
                            break cand;
                        }
                        pos = (pos + 1) & mask;
                    };
                    self.rows[idx as usize].count += 1;
                    group_ids[i] = idx;
                }
            }
            &[k0, k1] => {
                let r0 = &b.results[k0][..n];
                let r1 = &b.results[k1][..n];
                for i in 0..n {
                    let v0 = r0[i];
                    let v1 = r1[i];
                    let hash = hash_next(v0 as u32, v1);
                    let mask = self.slots.len() - 1;
                    let mut pos = bucket(hash, mask);
                    let idx = loop {
                        let slot = self.slots[pos];
                        if slot == 0 {
                            break self.insert_group(p, b, i, hash, pos);
                        }
                        let cand = slot - 1;
                        let g = &self.rows[cand as usize];
                        if g.values[k0] == v0 && g.values[k1] == v1 {
                            break cand;
                        }
                        pos = (pos + 1) & mask;
                    };
                    self.rows[idx as usize].count += 1;
                    group_ids[i] = idx;
                }
            }
            &[k0, k1, k2] => {
                let r0 = &b.results[k0][..n];
                let r1 = &b.results[k1][..n];
                let r2 = &b.results[k2][..n];
                for i in 0..n {
                    let v0 = r0[i];
                    let v1 = r1[i];
                    let v2 = r2[i];
                    let hash = hash_next(hash_next(v0 as u32, v1), v2);
                    let mask = self.slots.len() - 1;
                    let mut pos = bucket(hash, mask);
                    let idx = loop {
                        let slot = self.slots[pos];
                        if slot == 0 {
                            break self.insert_group(p, b, i, hash, pos);
                        }
                        let cand = slot - 1;
                        let g = &self.rows[cand as usize];
                        if g.values[k0] == v0 && g.values[k1] == v1 && g.values[k2] == v2 {
                            break cand;
                        }
                        pos = (pos + 1) & mask;
                    };
                    self.rows[idx as usize].count += 1;
                    group_ids[i] = idx;
                }
            }
            keys => {
                for i in 0..n {
                    let hash = keys.iter().fold(0, |h, &k| hash_next(h, b.results[k][i]));
                    let mask = self.slots.len() - 1;
                    let mut pos = bucket(hash, mask);
                    let idx = loop {
                        let slot = self.slots[pos];
                        if slot == 0 {
                            break self.insert_group(p, b, i, hash, pos);
                        }
                        let cand = slot - 1;
                        if keys
                            .iter()
                            .all(|&k| self.rows[cand as usize].values[k] == b.results[k][i])
                        {
                            break cand;
                        }
                        pos = (pos + 1) & mask;
                    };
                    self.rows[idx as usize].count += 1;
                    group_ids[i] = idx;
                }
            }
        }

        let gids = &group_ids[..n];
        for &k in &self.sum_fields {
            for (&gid, &val) in gids.iter().zip(&b.results[k][..n]) {
                self.rows[gid as usize].values[k] += val;
            }
        }
    }

    fn materialize_counts(&mut self) {
        if self.count_fields.is_empty() {
            return;
        }
        for g in &mut self.rows {
            let c = Cell::from(g.count);
            for &k in &self.count_fields {
                g.values[k] = c;
            }
        }
    }

    fn before(&self, p: &Plan, a: u32, b: u32) -> bool {
        for &(k, desc) in &p.order {
            let (x, y) = (
                self.rows[a as usize].values[k],
                self.rows[b as usize].values[k],
            );
            if x != y {
                return if desc { x > y } else { x < y };
            }
        }
        a < b
    }

    fn sift(&self, p: &Plan, heap: &mut [u32]) {
        let mut i = 0;
        while 2 * i + 1 < heap.len() {
            let mut k = 2 * i + 1;
            if k + 1 < heap.len() && self.before(p, heap[k], heap[k + 1]) {
                k += 1;
            }
            if !self.before(p, heap[i], heap[k]) {
                break;
            }
            heap.swap(i, k);
            i = k;
        }
    }

    fn top_n(&self, p: &Plan) -> Vec<u32> {
        let mut heap = Vec::new();
        if p.limit == 0 {
            return heap;
        }
        for i in 0..self.rows.len() as u32 {
            if heap.len() < p.limit {
                let mut j = heap.len();
                heap.push(i);
                while j > 0 && self.before(p, heap[(j - 1) / 2], heap[j]) {
                    heap.swap((j - 1) / 2, j);
                    j = (j - 1) / 2;
                }
            } else if self.before(p, i, heap[0]) {
                heap[0] = i;
                self.sift(p, &mut heap);
            }
        }
        for n in (1..heap.len()).rev() {
            heap.swap(0, n);
            self.sift(p, &mut heap[..n]);
        }
        heap
    }

    pub fn render(&mut self, db: &Catalog, p: &Plan, out: &mut Vec<u8>) -> Result<()> {
        self.materialize_counts();
        for id in self.top_n(p) {
            let g = &self.rows[id as usize];
            for (k, f) in p.fields.iter().enumerate() {
                if k > 0 {
                    out.push(b'|');
                }
                let x = g.values[k];
                if g.count == 0 && f.agg != Agg::Count {
                    out.extend_from_slice(b"NULL");
                } else if f.text {
                    out.extend_from_slice(db.dict[x as usize].as_bytes());
                } else if f.agg == Agg::Avg {
                    let scaled = x as f64 / g.count as f64 * 10000.0 + 0.5;
                    if x < 0 || scaled >= Cell::MAX as f64 {
                        return Err(());
                    }
                    let v = scaled as Cell;
                    write!(out, "{}.{:04}", v / 10000, v % 10000).map_err(|_| ())?;
                } else {
                    write!(out, "{x}").map_err(|_| ())?;
                }
            }
            out.push(b'\n');
        }
        out.push(b'\n');
        Ok(())
    }
}
