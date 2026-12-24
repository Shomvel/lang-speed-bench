use super::{catalog::Catalog, syntax::*, Cell, Result, MAX_FIELDS, MAX_TABLES};

pub struct Filter<'a> {
    pub column: usize,
    pub op: Test,
    pub value: Cell,
    pub part: &'a str,
}
pub struct Scan<'a> {
    pub table: usize,
    pub index: Option<usize>,
    pub first: usize,
    pub after: usize,
    pub filters: Vec<Filter<'a>>,
}
pub struct Join {
    pub table: usize,
    pub keys: usize,
    pub build: [usize; 2],
    pub probe: [usize; 2],
    pub slots: Vec<u32>,
}
pub struct Plan<'a> {
    pub fields: Vec<Field<'a>>,
    pub base: usize,
    pub scans: Vec<Scan<'a>>,
    pub joins: Vec<Join>,
    pub keys: Vec<usize>,
    pub order: Vec<(usize, bool)>,
    pub limit: usize,
}

impl Catalog<'_> {
    fn table(&self, name: &[u8]) -> Result<usize> {
        self.tables
            .iter()
            .position(|t| t.name.eq_ignore_ascii_case(name))
            .ok_or(())
    }
    fn column(&self, name: &[u8]) -> Result<usize> {
        self.columns
            .iter()
            .position(|c| c.name.eq_ignore_ascii_case(name))
            .ok_or(())
    }

    // Prove the worst-case expression magnitude safe before the first scan.
    fn bind_expr(&self, f: &mut Field, used: &[bool], rows: usize) -> Result<()> {
        if f.agg == Agg::Count {
            return Ok(());
        }
        let simple = f.expr.len() == 1;
        let mut bounds = [0i64; MAX_FIELDS];
        let mut top = 0;
        for op in &mut f.expr {
            match *op {
                Op::Name(name) => {
                    let id = self.column(name)?;
                    let c = &self.columns[id];
                    if !used[c.table] || top == MAX_FIELDS {
                        return Err(());
                    }
                    if c.kind == 1 {
                        if f.agg != Agg::Key || !simple {
                            return Err(());
                        }
                        f.text = true;
                    }
                    *op = Op::Column(id);
                    bounds[top] = c.high.into();
                    top += 1;
                }
                Op::Literal(n) => {
                    if top == MAX_FIELDS {
                        return Err(());
                    }
                    bounds[top] = n.into();
                    top += 1;
                }
                _ => {
                    if top < 2 {
                        return Err(());
                    }
                    top -= 1;
                    let (a, b) = (bounds[top - 1], bounds[top]);
                    bounds[top - 1] = match op {
                        Op::Mul => a.checked_mul(b),
                        Op::Add | Op::Sub => a.checked_add(b),
                        Op::Quot => Some(a),
                        _ => None,
                    }
                    .ok_or(())?;
                }
            }
        }
        if top != 1 || (f.agg != Agg::Key && bounds[0] > Cell::MAX / rows as Cell) {
            return Err(());
        }
        Ok(())
    }
}

impl<'a> Plan<'a> {
    pub fn bind(db: &Catalog, mut q: Query<'a>) -> Result<Self> {
        let base = db.table(q.from)?;
        let mut used = [false; MAX_TABLES];
        used[base] = true;
        let mut scans: Vec<_> = db
            .tables
            .iter()
            .enumerate()
            .map(|(table, t)| Scan {
                table,
                first: 0,
                after: t.count,
                index: None,
                filters: Vec::new(),
            })
            .collect();

        let mut joins = Vec::new();
        for link in q.joins {
            let table = db.table(link.name)?;
            if used[table] {
                return Err(());
            }
            let mut j = Join {
                table,
                keys: link.pairs.len(),
                build: [0; 2],
                probe: [0; 2],
                slots: Vec::new(),
            };
            for (k, (left, right)) in link.pairs.iter().enumerate() {
                let (mut a, mut b) = (db.column(left)?, db.column(right)?);
                if db.columns[b].table == table {
                    std::mem::swap(&mut a, &mut b);
                }
                if db.columns[a].table != table
                    || !used[db.columns[b].table]
                    || (db.columns[a].kind == 1) != (db.columns[b].kind == 1)
                {
                    return Err(());
                }
                j.build[k] = a;
                j.probe[k] = b;
            }
            used[table] = true;
            joins.push(j);
        }

        // Push every single-table predicate to its scan. Restrictions on
        // an indexed column intersect a single half-open leaf interval.
        for p in q.filters {
            let id = db.column(p.name)?;
            let c = &db.columns[id];
            if !used[c.table] || (c.kind == 1) != p.literal.is_some() {
                return Err(());
            }
            let s = &mut scans[c.table];
            let value = if let Some(text) = p.literal {
                if p.op == Test::Contains {
                    let part = text
                        .strip_prefix(b"%")
                        .and_then(|x| x.strip_suffix(b"%"))
                        .ok_or(())?;
                    if part.contains(&b'%') || part.contains(&b'_') {
                        return Err(());
                    }
                    s.filters.push(Filter {
                        column: id,
                        op: p.op,
                        value: 0,
                        part: std::str::from_utf8(part).map_err(|_| ())?,
                    });
                    continue;
                }
                if p.op != Test::Eq {
                    return Err(());
                }
                db.dict
                    .iter()
                    .position(|x| x.as_bytes() == text)
                    .unwrap_or(db.dict.len()) as Cell
            } else {
                if p.op == Test::Contains {
                    return Err(());
                }
                Cell::from(p.number)
            };
            if c.kind == 2 && (s.index.is_none() || s.index == Some(id)) {
                s.index = Some(id);
                if matches!(p.op, Test::Eq | Test::Gt | Test::Ge) {
                    s.first = s
                        .first
                        .max(c.index.seek(&c.cells, value + Cell::from(p.op == Test::Gt)));
                }
                if matches!(p.op, Test::Eq | Test::Lt | Test::Le) {
                    s.after = s
                        .after
                        .min(c.index.seek(&c.cells, value + Cell::from(p.op != Test::Lt)));
                }
            } else {
                s.filters.push(Filter {
                    column: id,
                    op: p.op,
                    value,
                    part: "",
                });
            }
        }

        for field in &mut q.fields {
            db.bind_expr(field, &used, db.tables[base].count)?;
        }
        let alias = |name: &[u8]| {
            q.fields
                .iter()
                .position(|f| f.alias.eq_ignore_ascii_case(name))
                .ok_or(())
        };
        let mut keys = Vec::new();
        let mut grouped = [false; MAX_FIELDS];
        for name in q.groups {
            let k = alias(name)?;
            if grouped[k] || q.fields[k].agg != Agg::Key {
                return Err(());
            }
            grouped[k] = true;
            keys.push(k);
        }
        for (i, f) in q.fields.iter().enumerate() {
            if grouped[i] != (f.agg == Agg::Key) {
                return Err(());
            }
        }
        let mut order = Vec::new();
        for (name, desc) in q.order {
            let k = alias(name)?;
            if q.fields[k].agg == Agg::Avg {
                return Err(());
            }
            order.push((k, desc));
        }
        Ok(Self {
            fields: q.fields,
            base,
            scans,
            joins,
            keys,
            order,
            limit: q.limit,
        })
    }
}
