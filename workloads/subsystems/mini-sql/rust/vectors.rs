use super::{
    catalog::Catalog,
    plan::{Join, Scan},
    syntax::*,
    Cell, Result, MAX_FIELDS, MAX_TABLES, WIDTH,
};

pub fn hash_next(hash: u32, x: Cell) -> u32 {
    hash.wrapping_mul(65599) ^ x as u32
}
pub fn bucket(hash: u32, mask: usize) -> usize {
    let h = hash.wrapping_mul(2654435761);
    (h ^ (h >> 16)) as usize & mask
}

pub struct Batch {
    pub n: usize,
    active: [u32; WIDTH],
    rows: [[u32; WIDTH]; MAX_TABLES],
    stack: [[Cell; WIDTH]; MAX_FIELDS],
    pub results: [[Cell; WIDTH]; MAX_FIELDS],
}
impl Batch {
    pub fn new() -> Self {
        Self {
            n: 0,
            active: [0; WIDTH],
            rows: [[0; WIDTH]; MAX_TABLES],
            stack: [[0; WIDTH]; MAX_FIELDS],
            results: [[0; WIDTH]; MAX_FIELDS],
        }
    }

    pub fn sql_scan(&mut self, db: &Catalog, s: &Scan, start: usize) {
        self.n = WIDTH.min(s.after - start);
        let rows = &mut self.rows[s.table];
        for i in 0..self.n {
            self.active[i] = i as u32;
            rows[i] = match s.index {
                Some(id) => db.columns[id].index.rows[start + i],
                None => (start + i) as u32,
            };
        }
        for f in &s.filters {
            let col = &db.columns[f.column];
            let mut keep = 0;
            for i in 0..self.n {
                let lane = self.active[i];
                let x = Cell::from(col.cells[rows[lane as usize] as usize]);
                let selected = match f.op {
                    Test::Lt => x < f.value,
                    Test::Le => x <= f.value,
                    Test::Gt => x > f.value,
                    Test::Ge => x >= f.value,
                    Test::Eq => x == f.value,
                    Test::Contains => {
                        f.part.is_empty()
                            || db.dict[x as usize]
                                .windows(f.part.len())
                                .any(|s| s == f.part)
                    }
                };
                if selected {
                    self.active[keep] = lane;
                    keep += 1;
                }
            }
            self.n = keep;
        }
    }

    // One instruction dispatch for a column vector, not one per tuple.
    pub fn sql_evaluate(&mut self, db: &Catalog, f: &Field, index: usize) -> Result<()> {
        if f.agg == Agg::Count {
            return Ok(());
        }
        let mut top = 0;
        for &op in &f.expr {
            match op {
                Op::Column(id) => {
                    let c = &db.columns[id];
                    for (result, lane) in self.stack[top][..self.n].iter_mut().zip(&self.active) {
                        let row = self.rows[c.table][*lane as usize];
                        *result = c.cells[row as usize].into();
                    }
                    top += 1;
                }
                Op::Literal(n) => {
                    self.stack[top][..self.n].fill(n.into());
                    top += 1;
                }
                _ => {
                    top -= 1;
                    let (stack, tail) = self.stack.split_at_mut(top);
                    let pairs = stack[top - 1][..self.n].iter_mut().zip(&tail[0]);
                    match op {
                        Op::Add => {
                            for (a, b) in pairs {
                                *a += *b;
                            }
                        }
                        Op::Sub => {
                            for (a, b) in pairs {
                                *a -= *b;
                            }
                        }
                        Op::Mul => {
                            for (a, b) in pairs {
                                *a *= *b;
                            }
                        }
                        Op::Quot => {
                            for (a, b) in pairs {
                                if *b == 0 {
                                    return Err(());
                                }
                                *a /= *b;
                            }
                        }
                        _ => return Err(()),
                    }
                }
            }
        }
        self.results[index][..self.n].copy_from_slice(&self.stack[0][..self.n]);
        Ok(())
    }
}

impl Join {
    fn locate(&self, db: &Catalog, a: u32, b: u32) -> usize {
        let hash = if self.keys == 1 {
            a
        } else {
            hash_next(a, b.into())
        };
        let mask = self.slots.len() - 1;
        let mut pos = bucket(hash, mask);
        while self.slots[pos] != 0 {
            let row = (self.slots[pos] - 1) as usize;
            if db.columns[self.build[0]].cells[row] == a
                && (self.keys == 1 || db.columns[self.build[1]].cells[row] == b)
            {
                break;
            }
            pos = (pos + 1) & mask;
        }
        pos
    }

    pub fn sql_build(&mut self, db: &Catalog, s: &Scan, b: &mut Batch) -> Result<()> {
        let capacity = (2 * db.tables[s.table].count).next_power_of_two();
        self.slots.resize(capacity, 0);
        for start in (s.first..s.after).step_by(WIDTH) {
            b.sql_scan(db, s, start);
            for &lane in &b.active[..b.n] {
                let row = b.rows[s.table][lane as usize] as usize;
                let a = db.columns[self.build[0]].cells[row];
                let z = if self.keys == 1 {
                    0
                } else {
                    db.columns[self.build[1]].cells[row]
                };
                let pos = self.locate(db, a, z);
                if self.slots[pos] != 0 {
                    return Err(());
                }
                self.slots[pos] = row as u32 + 1;
            }
        }
        Ok(())
    }

    pub fn sql_probe(&self, db: &Catalog, b: &mut Batch) {
        let mut keep = 0;
        let left = &db.columns[self.probe[0]];
        let right = &db.columns[self.probe[1]];
        for i in 0..b.n {
            let lane = b.active[i] as usize;
            let a = left.cells[b.rows[left.table][lane] as usize];
            let z = if self.keys == 1 {
                0
            } else {
                right.cells[b.rows[right.table][lane] as usize]
            };
            let found = self.slots[self.locate(db, a, z)];
            if found != 0 {
                b.rows[self.table][lane] = found - 1;
                b.active[keep] = lane as u32;
                keep += 1;
            }
        }
        b.n = keep;
    }
}
