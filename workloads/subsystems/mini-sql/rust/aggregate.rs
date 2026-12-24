use super::{
    catalog::Catalog,
    plan::Plan,
    syntax::Agg,
    vectors::{bucket, hash_next, Batch},
    Cell, Result, MAX_FIELDS,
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
}
impl Groups {
    pub fn new(p: &Plan) -> Self {
        let mut this = Self {
            rows: Vec::new(),
            slots: vec![0; 16],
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

    fn lookup(&mut self, p: &Plan, b: &Batch, i: usize) -> &mut Group {
        if self.rows.len() * 2 >= self.slots.len() {
            self.grow();
        }
        let hash = p.keys.iter().fold(0, |h, &k| hash_next(h, b.results[k][i]));
        let mask = self.slots.len() - 1;
        let mut pos = bucket(hash, mask);
        while self.slots[pos] != 0 {
            let idx = (self.slots[pos] - 1) as usize;
            if p.keys
                .iter()
                .all(|&k| self.rows[idx].values[k] == b.results[k][i])
            {
                return &mut self.rows[idx];
            }
            pos = (pos + 1) & mask;
        }
        let mut g = Group {
            hash,
            ..Group::default()
        };
        for &k in &p.keys {
            g.values[k] = b.results[k][i];
        }
        self.rows.push(g);
        self.slots[pos] = self.rows.len() as u32;
        self.rows.last_mut().unwrap()
    }

    pub fn sql_aggregate(&mut self, p: &Plan, b: &Batch) {
        for i in 0..b.n {
            let g = self.lookup(p, b, i);
            g.count += 1;
            for ((value, column), f) in g.values.iter_mut().zip(&b.results).zip(&p.fields) {
                match f.agg {
                    Agg::Count => *value = g.count.into(),
                    Agg::Key => (),
                    _ => *value += column[i],
                }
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

    pub fn render(&self, db: &Catalog, p: &Plan, out: &mut Vec<u8>) -> Result<()> {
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
