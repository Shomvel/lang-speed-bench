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
        let n = WIDTH.min(s.after - start);
        self.n = n;
        for (i, slot) in self.active[..n].iter_mut().enumerate() {
            *slot = i as u32;
        }
        let rows = &mut self.rows[s.table][..n];
        match s.index {
            Some(id) => rows.copy_from_slice(&db.columns[id].index.rows[start..start + n]),
            None => {
                for (i, slot) in rows.iter_mut().enumerate() {
                    *slot = (start + i) as u32;
                }
            }
        }
        let rows = &self.rows[s.table];
        for f in &s.filters {
            let cur = self.n.min(WIDTH);
            if cur == 0 {
                break;
            }
            let cells = &db.columns[f.column].cells[..];
            let val = f.value;
            let mut keep = 0;
            match f.op {
                Test::Lt => {
                    for i in 0..cur {
                        let lane = self.active[i];
                        if cells[rows[lane as usize] as usize] < val {
                            self.active[keep] = lane;
                            keep += 1;
                        }
                    }
                }
                Test::Le => {
                    for i in 0..cur {
                        let lane = self.active[i];
                        if cells[rows[lane as usize] as usize] <= val {
                            self.active[keep] = lane;
                            keep += 1;
                        }
                    }
                }
                Test::Gt => {
                    for i in 0..cur {
                        let lane = self.active[i];
                        if cells[rows[lane as usize] as usize] > val {
                            self.active[keep] = lane;
                            keep += 1;
                        }
                    }
                }
                Test::Ge => {
                    for i in 0..cur {
                        let lane = self.active[i];
                        if cells[rows[lane as usize] as usize] >= val {
                            self.active[keep] = lane;
                            keep += 1;
                        }
                    }
                }
                Test::Eq => {
                    for i in 0..cur {
                        let lane = self.active[i];
                        if cells[rows[lane as usize] as usize] == val {
                            self.active[keep] = lane;
                            keep += 1;
                        }
                    }
                }
                Test::Contains => {
                    let dict = &db.dict[..];
                    let part = f.part;
                    for i in 0..cur {
                        let lane = self.active[i];
                        if dict[cells[rows[lane as usize] as usize] as usize].contains(part) {
                            self.active[keep] = lane;
                            keep += 1;
                        }
                    }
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
        let n = self.n.min(WIDTH);
        if let [single] = f.expr.as_slice() {
            match *single {
                Op::Column(id) => {
                    let c = &db.columns[id];
                    let cells = &c.cells[..];
                    let trows = &self.rows[c.table];
                    for (result, &lane) in self.results[index][..n]
                        .iter_mut()
                        .zip(&self.active[..n])
                    {
                        *result = cells[trows[lane as usize] as usize].into();
                    }
                    return Ok(());
                }
                Op::Literal(v) => {
                    self.results[index][..n].fill(v.into());
                    return Ok(());
                }
                _ => return Err(()),
            }
        }
        let (&last_op, prefix) = f.expr.split_last().ok_or(())?;
        let mut top = 0;
        for &op in prefix {
            match op {
                Op::Column(id) => {
                    let c = &db.columns[id];
                    let cells = &c.cells[..];
                    let trows = &self.rows[c.table];
                    for (result, &lane) in
                        self.stack[top][..n].iter_mut().zip(&self.active[..n])
                    {
                        *result = cells[trows[lane as usize] as usize].into();
                    }
                    top += 1;
                }
                Op::Literal(v) => {
                    self.stack[top][..n].fill(v.into());
                    top += 1;
                }
                _ => {
                    top -= 1;
                    let (stack, tail) = self.stack.split_at_mut(top);
                    let pairs = stack[top - 1][..n].iter_mut().zip(&tail[0][..n]);
                    match op {
                        Op::Add => {
                            for (a, &b) in pairs {
                                *a += b;
                            }
                        }
                        Op::Sub => {
                            for (a, &b) in pairs {
                                *a -= b;
                            }
                        }
                        Op::Mul => {
                            for (a, &b) in pairs {
                                *a *= b;
                            }
                        }
                        Op::Quot => {
                            for (a, &b) in pairs {
                                if b == 0 {
                                    return Err(());
                                }
                                *a /= b;
                            }
                        }
                        _ => return Err(()),
                    }
                }
            }
        }
        if top != 2 {
            return Err(());
        }
        let left = &self.stack[0][..n];
        let right = &self.stack[1][..n];
        let out = &mut self.results[index][..n];
        match last_op {
            Op::Add => {
                for ((dst, &a), &b) in out.iter_mut().zip(left).zip(right) {
                    *dst = a + b;
                }
            }
            Op::Sub => {
                for ((dst, &a), &b) in out.iter_mut().zip(left).zip(right) {
                    *dst = a - b;
                }
            }
            Op::Mul => {
                for ((dst, &a), &b) in out.iter_mut().zip(left).zip(right) {
                    *dst = a * b;
                }
            }
            Op::Quot => {
                for ((dst, &a), &b) in out.iter_mut().zip(left).zip(right) {
                    if b == 0 {
                        return Err(());
                    }
                    *dst = a / b;
                }
            }
            _ => return Err(()),
        }
        Ok(())
    }
}

impl Join {
    pub fn sql_build(&mut self, db: &Catalog, s: &Scan, b: &mut Batch) -> Result<()> {
        let capacity = (2 * db.tables[s.table].count).next_power_of_two();
        self.slots.clear();
        self.slots.resize(capacity, 0);
        let mask = capacity - 1;
        let slots = &mut self.slots[..];
        let b0 = &db.columns[self.build[0]].cells[..];
        if self.keys == 1 {
            for start in (s.first..s.after).step_by(WIDTH) {
                b.sql_scan(db, s, start);
                let n = b.n.min(WIDTH);
                let trows = &b.rows[s.table];
                for &lane in &b.active[..n] {
                    let row = trows[lane as usize] as usize;
                    let a = b0[row];
                    let mut pos = bucket(a, mask);
                    while slots[pos] != 0 {
                        if b0[(slots[pos] - 1) as usize] == a {
                            return Err(());
                        }
                        pos = (pos + 1) & mask;
                    }
                    slots[pos] = row as u32 + 1;
                }
            }
        } else {
            let b1 = &db.columns[self.build[1]].cells[..];
            for start in (s.first..s.after).step_by(WIDTH) {
                b.sql_scan(db, s, start);
                let n = b.n.min(WIDTH);
                let trows = &b.rows[s.table];
                for &lane in &b.active[..n] {
                    let row = trows[lane as usize] as usize;
                    let a = b0[row];
                    let z = b1[row];
                    let mut pos = bucket(hash_next(a, z.into()), mask);
                    while slots[pos] != 0 {
                        let prev = (slots[pos] - 1) as usize;
                        if b0[prev] == a && b1[prev] == z {
                            return Err(());
                        }
                        pos = (pos + 1) & mask;
                    }
                    slots[pos] = row as u32 + 1;
                }
            }
        }
        Ok(())
    }

    pub fn sql_probe(&self, db: &Catalog, b: &mut Batch) {
        let slots = &self.slots[..];
        if slots.is_empty() {
            b.n = 0;
            return;
        }
        let n = b.n.min(WIDTH);
        let mask = slots.len() - 1;
        let mut keep = 0;
        let left = &db.columns[self.probe[0]];
        let p0 = &left.cells[..];
        let p0_table = left.table;
        let b0 = &db.columns[self.build[0]].cells[..];
        let dst_table = self.table;
        if self.keys == 1 {
            for i in 0..n {
                let lane = b.active[i] as usize;
                let a = p0[b.rows[p0_table][lane] as usize];
                let mut pos = bucket(a, mask);
                let mut found = 0u32;
                while slots[pos] != 0 {
                    let slot = slots[pos];
                    if b0[(slot - 1) as usize] == a {
                        found = slot;
                        break;
                    }
                    pos = (pos + 1) & mask;
                }
                if found != 0 {
                    b.rows[dst_table][lane] = found - 1;
                    b.active[keep] = lane as u32;
                    keep += 1;
                }
            }
        } else {
            let right = &db.columns[self.probe[1]];
            let p1 = &right.cells[..];
            let p1_table = right.table;
            let b1 = &db.columns[self.build[1]].cells[..];
            for i in 0..n {
                let lane = b.active[i] as usize;
                let a = p0[b.rows[p0_table][lane] as usize];
                let z = p1[b.rows[p1_table][lane] as usize];
                let mut pos = bucket(hash_next(a, z.into()), mask);
                let mut found = 0u32;
                while slots[pos] != 0 {
                    let slot = slots[pos];
                    let row = (slot - 1) as usize;
                    if b0[row] == a && b1[row] == z {
                        found = slot;
                        break;
                    }
                    pos = (pos + 1) & mask;
                }
                if found != 0 {
                    b.rows[dst_table][lane] = found - 1;
                    b.active[keep] = lane as u32;
                    keep += 1;
                }
            }
        }
        b.n = keep;
    }
}
