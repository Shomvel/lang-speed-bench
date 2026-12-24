use super::{Cell, Result, MAX_TABLES};

pub struct Reader<'a>(pub &'a [u8]);
impl<'a> Reader<'a> {
    fn take(&mut self, n: usize) -> Result<&'a [u8]> {
        let (bytes, tail) = self.0.split_at_checked(n).ok_or(())?;
        self.0 = tail;
        Ok(bytes)
    }

    pub fn int(&mut self) -> Result<usize> {
        Ok(u32::from_le_bytes(self.take(4)?.try_into().unwrap()) as usize)
    }

    pub fn text(&mut self) -> Result<&'a [u8]> {
        let n = self.int()?;
        if n > 65536 {
            return Err(());
        }
        self.take(n)
    }
}

#[derive(Default)]
pub struct BPlus {
    pub rows: Vec<u32>,
    nodes: Vec<Fence>,
    leaves: usize,
}
struct Fence {
    high: u32,
    begin: u32,
    count: u32,
}

impl BPlus {
    // Stable counting pass for dense unsigned keys. Leaves are contiguous;
    // parent entries store high fences and child ranges, ending at the root.
    fn build(values: &[u32], high: u32) -> Result<Self> {
        let low = *values.iter().min().ok_or(())?;
        if high - low > 1_000_000 {
            return Err(());
        }
        let mut offsets = vec![0u32; (high - low) as usize + 1];
        for &x in values {
            offsets[(x - low) as usize] += 1;
        }
        let mut sum = 0;
        for n in &mut offsets {
            let next = sum + *n;
            *n = sum;
            sum = next;
        }
        let mut rows = vec![0; values.len()];
        for (i, x) in values.iter().enumerate() {
            let next = &mut offsets[(*x - low) as usize];
            rows[*next as usize] = i as u32;
            *next += 1;
        }
        let mut nodes = Vec::new();
        for begin in (0..rows.len()).step_by(64) {
            let end = (begin + 64).min(rows.len());
            nodes.push(Fence {
                high: values[rows[end - 1] as usize],
                begin: begin as u32,
                count: (end - begin) as u32,
            });
        }
        let leaves = nodes.len();
        let mut first = 0;
        while nodes.len() - first > 1 {
            let end = nodes.len();
            for begin in (first..end).step_by(32) {
                let after = end.min(begin + 32);
                nodes.push(Fence {
                    high: nodes[after - 1].high,
                    begin: begin as u32,
                    count: (after - begin) as u32,
                });
            }
            first = end;
        }
        Ok(Self {
            rows,
            nodes,
            leaves,
        })
    }

    pub fn seek(&self, values: &[u32], lower: Cell) -> usize {
        let mut at = self.nodes.len() - 1;
        if Cell::from(self.nodes[at].high) < lower {
            return self.rows.len();
        }
        while at >= self.leaves {
            let node = &self.nodes[at];
            at = node.begin as usize;
            while Cell::from(self.nodes[at].high) < lower {
                at += 1;
            }
            debug_assert!(at < (node.begin + node.count) as usize);
        }
        let mut i = self.nodes[at].begin as usize;
        while Cell::from(values[self.rows[i] as usize]) < lower {
            i += 1;
        }
        i
    }
}

pub struct Column<'a> {
    pub name: &'a [u8],
    pub table: usize,
    pub kind: usize,
    pub high: u32,
    pub cells: Vec<u32>,
    pub index: BPlus,
}

pub struct Table<'a> {
    pub name: &'a [u8],
    pub count: usize,
}
#[derive(Default)]
pub struct Catalog<'a> {
    pub dict: Vec<&'a str>,
    pub tables: Vec<Table<'a>>,
    pub columns: Vec<Column<'a>>,
}

impl<'a> Catalog<'a> {
    pub fn load(r: &mut Reader<'a>) -> Result<Self> {
        let mut db = Self::default();
        if r.take(4)? != b"SQL1" {
            return Err(());
        }
        let nd = r.int()?;
        if nd > 100_000 {
            return Err(());
        }
        db.dict.reserve_exact(nd);
        for _ in 0..nd {
            let word = std::str::from_utf8(r.text()?).map_err(|_| ())?;
            if db.dict.last().is_some_and(|prev| *prev >= word) {
                return Err(());
            }
            db.dict.push(word);
        }
        let nt = r.int()?;
        if !(1..=MAX_TABLES).contains(&nt) {
            return Err(());
        }
        for table in 0..nt {
            let name = r.text()?;
            let rows = r.int()?;
            let count = r.int()?;
            if name.is_empty()
                || !(1..=1_000_000).contains(&rows)
                || !(1..=32).contains(&count)
                || db.columns.len() + count > 64
                || db.tables.iter().any(|t| t.name.eq_ignore_ascii_case(name))
            {
                return Err(());
            }
            db.tables.push(Table { name, count: rows });
            for _ in 0..count {
                let name = r.text()?;
                let kind = r.int()?;
                if name.is_empty()
                    || kind > 2
                    || db.columns.iter().any(|c| c.name.eq_ignore_ascii_case(name))
                {
                    return Err(());
                }
                let mut cells = Vec::with_capacity(rows);
                let mut high = 0;
                for bytes in r.take(4 * rows)?.chunks_exact(4) {
                    let value = u32::from_le_bytes(bytes.try_into().unwrap());
                    high = high.max(value);
                    cells.push(value);
                }
                if kind == 1 && high as usize >= nd {
                    return Err(());
                }
                let index = if kind == 2 {
                    BPlus::build(&cells, high)?
                } else {
                    BPlus::default()
                };
                db.columns.push(Column {
                    name,
                    table,
                    kind,
                    high,
                    cells,
                    index,
                });
            }
        }
        Ok(db)
    }
}
