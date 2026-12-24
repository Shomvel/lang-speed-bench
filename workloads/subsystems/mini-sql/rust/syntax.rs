use super::{Result, MAX_FIELDS};

type Text<'a> = &'a [u8];
fn alpha(c: u8) -> bool {
    c == b'_' || c.is_ascii_alphabetic()
}

struct Lexer<'a> {
    sql: Text<'a>,
    token: Text<'a>,
}
impl<'a> Lexer<'a> {
    fn step(&mut self) -> Result<Text<'a>> {
        let prev = self.token;
        let s = self.sql.trim_ascii_start();
        let Some(&c) = s.first() else {
            self.token = b"";
            self.sql = b"";
            return Ok(prev);
        };
        let mut end = 1;
        if alpha(c) {
            while end < s.len() && (alpha(s[end]) || s[end].is_ascii_digit()) {
                end += 1;
            }
        } else if c.is_ascii_digit() {
            while end < s.len() && s[end].is_ascii_digit() {
                end += 1;
            }
        } else if c == b'\'' {
            while end < s.len() && s[end] != b'\'' {
                end += 1;
            }
            if end == s.len() {
                return Err(());
            }
            end += 1;
        } else if (c == b'<' || c == b'>') && s.get(end) == Some(&b'=') {
            end += 1;
        }
        (self.token, self.sql) = s.split_at(end);
        Ok(prev)
    }
    fn eat(&mut self, text: &[u8]) -> Result<bool> {
        if !self.token.eq_ignore_ascii_case(text) {
            return Ok(false);
        }
        self.step()?;
        Ok(true)
    }
    fn expect(&mut self, text: &[u8]) -> Result<()> {
        if !self.eat(text)? {
            return Err(());
        }
        Ok(())
    }
    fn name(&mut self) -> Result<Text<'a>> {
        if !alpha(*self.token.first().ok_or(())?) {
            return Err(());
        }
        self.step()
    }
    fn number(&mut self) -> Result<u32> {
        if self.token.is_empty() {
            return Err(());
        }
        let mut n = 0u32;
        for c in self.step()? {
            if !c.is_ascii_digit() {
                return Err(());
            }
            n = n
                .checked_mul(10)
                .and_then(|x| x.checked_add(u32::from(*c - b'0')))
                .ok_or(())?;
        }
        Ok(n)
    }

    fn expression(&mut self, code: &mut Vec<Op<'a>>, min_prec: u32, depth: usize) -> Result<()> {
        if depth >= MAX_FIELDS || code.len() >= 64 {
            return Err(());
        }
        if self.eat(b"(")? {
            self.expression(code, 0, depth + 1)?;
            self.expect(b")")?;
        } else if self.token.first().is_some_and(u8::is_ascii_digit) {
            code.push(Op::Literal(self.number()?));
        } else {
            code.push(Op::Name(self.name()?));
        }
        loop {
            let (op, prec) = match self.token {
                b"+" => (Op::Add, 1),
                b"-" => (Op::Sub, 1),
                b"*" => (Op::Mul, 2),
                b"/" => (Op::Quot, 2),
                _ => break,
            };
            if prec <= min_prec {
                break;
            }
            self.step()?;
            self.expression(code, prec, depth + 1)?;
            code.push(op);
        }
        if code.len() > 64 {
            return Err(());
        }
        Ok(())
    }

    fn field(&mut self) -> Result<Field<'a>> {
        let agg = if self.eat(b"sum")? {
            Agg::Sum
        } else if self.eat(b"avg")? {
            Agg::Avg
        } else if self.eat(b"count")? {
            Agg::Count
        } else {
            Agg::Key
        };
        if agg != Agg::Key {
            self.expect(b"(")?;
        }
        let mut expr = Vec::new();
        if agg == Agg::Count {
            self.expect(b"*")?;
        } else {
            self.expression(&mut expr, 0, 0)?;
        }
        if agg != Agg::Key {
            self.expect(b")")?;
        }
        let alias = if self.eat(b"as")? {
            self.name()?
        } else if let (Agg::Key, [Op::Name(name)]) = (agg, expr.as_slice()) {
            *name
        } else {
            return Err(());
        };
        Ok(Field {
            alias,
            agg,
            expr,
            text: false,
        })
    }
}

#[derive(Clone, Copy)]
pub enum Op<'a> {
    Name(Text<'a>),
    Column(usize),
    Literal(u32),
    Add,
    Sub,
    Mul,
    Quot,
}
#[derive(Clone, Copy, PartialEq)]
pub enum Agg {
    Key,
    Sum,
    Avg,
    Count,
}
#[derive(Clone, Copy, PartialEq)]
pub enum Test {
    Eq,
    Lt,
    Le,
    Gt,
    Ge,
    Contains,
}

pub struct Field<'a> {
    pub alias: Text<'a>,
    pub agg: Agg,
    pub expr: Vec<Op<'a>>,
    pub text: bool,
}
pub struct Link<'a> {
    pub name: Text<'a>,
    pub pairs: Vec<(Text<'a>, Text<'a>)>,
}
pub struct Predicate<'a> {
    pub name: Text<'a>,
    pub op: Test,
    pub literal: Option<Text<'a>>,
    pub number: u32,
}
pub struct Query<'a> {
    pub fields: Vec<Field<'a>>,
    pub from: Text<'a>,
    pub joins: Vec<Link<'a>>,
    pub filters: Vec<Predicate<'a>>,
    pub groups: Vec<Text<'a>>,
    pub order: Vec<(Text<'a>, bool)>,
    pub limit: usize,
}

impl<'a> Query<'a> {
    pub fn parse(sql: Text<'a>) -> Result<Self> {
        let mut l = Lexer { sql, token: b"" };
        l.step()?;
        l.expect(b"select")?;
        let mut fields = Vec::<Field>::new();
        loop {
            let f = l.field()?;
            if fields.len() == MAX_FIELDS
                || fields.iter().any(|p| p.alias.eq_ignore_ascii_case(f.alias))
            {
                return Err(());
            }
            fields.push(f);
            if !l.eat(b",")? {
                break;
            }
        }
        l.expect(b"from")?;
        let from = l.name()?;
        let mut joins = Vec::new();
        while l.eat(b"join")? {
            let name = l.name()?;
            l.expect(b"on")?;
            let mut pairs = Vec::new();
            loop {
                if pairs.len() == 2 {
                    return Err(());
                }
                let a = l.name()?;
                l.expect(b"=")?;
                pairs.push((a, l.name()?));
                if !l.eat(b"and")? {
                    break;
                }
            }
            joins.push(Link { name, pairs });
        }
        let mut filters = Vec::new();
        if l.eat(b"where")? {
            loop {
                let name = l.name()?;
                let op = match l.step()? {
                    b"=" => Test::Eq,
                    b"<" => Test::Lt,
                    b"<=" => Test::Le,
                    b">" => Test::Gt,
                    b">=" => Test::Ge,
                    t if t.eq_ignore_ascii_case(b"like") => Test::Contains,
                    _ => return Err(()),
                };
                let (literal, number) = if l.token.starts_with(b"'") {
                    let text = l.step()?;
                    (Some(&text[1..text.len() - 1]), 0)
                } else {
                    (None, l.number()?)
                };
                filters.push(Predicate {
                    name,
                    op,
                    literal,
                    number,
                });
                if !l.eat(b"and")? {
                    break;
                }
            }
        }
        let mut groups = Vec::new();
        if l.eat(b"group")? {
            l.expect(b"by")?;
            loop {
                groups.push(l.name()?);
                if !l.eat(b",")? {
                    break;
                }
            }
        }
        let mut order = Vec::new();
        if l.eat(b"order")? {
            l.expect(b"by")?;
            loop {
                let key = l.name()?;
                let desc = l.eat(b"desc")?;
                if !desc {
                    l.eat(b"asc")?;
                }
                order.push((key, desc));
                if !l.eat(b",")? {
                    break;
                }
            }
        }
        let limit = if l.eat(b"limit")? {
            l.number()? as usize
        } else {
            1_000_000
        };
        l.eat(b";")?;
        if !l.token.is_empty() {
            return Err(());
        }
        Ok(Self {
            fields,
            from,
            joins,
            filters,
            groups,
            order,
            limit,
        })
    }
}
