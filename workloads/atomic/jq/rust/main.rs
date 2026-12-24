use Kind::*;

#[derive(Clone, Copy, PartialEq, Eq)]
#[repr(u32)]
enum Kind {
    Atom,
    Str,
    Esc,
    Object,
    Array,
    EndObject,
    EndArray,
    Key,
    EscKey,
}

struct Token {
    kind: Kind,
    off: u32,
    len: u32,
    next: u32,
}

struct Parser<'a> {
    src: &'a [u8],
    p: usize,
    tape: Vec<Token>,
    arena: Vec<u8>,
    stack: [u32; 512],
}

impl Parser<'_> {
    fn at(&self) -> u8 {
        self.src.get(self.p).copied().unwrap_or(0)
    }
    fn ws(&mut self) {
        while matches!(self.at(), b' ' | 9 | 10 | 13) {
            self.p += 1;
        }
    }
    #[cold]
    fn reserve_document(&mut self) {
        let slots = self.src.len().div_ceil(4).clamp(8192, 1 << 20);
        self.tape.reserve_exact(slots - self.tape.len());
    }
    #[inline]
    fn push(&mut self, kind: Kind, off: usize, len: usize) {
        if self.tape.len() == 4096 {
            self.reserve_document();
        }
        self.tape.push(Token {
            kind,
            off: off as u32,
            len: len as u32,
            next: (self.tape.len() + 1) as u32,
        });
    }
    fn hex4(&mut self) -> Result<u32, ()> {
        let mut u = 0;
        for _ in 0..4 {
            let c = self.at();
            let val = match c {
                b'0'..=b'9' => c - b'0',
                b'a'..=b'f' | b'A'..=b'F' => (c | 32) - b'a' + 10,
                _ => return Err(()),
            };
            u = u * 16 + val as u32;
            self.p += 1;
        }
        Ok(u)
    }
    fn escape(&mut self) -> Result<(), ()> {
        let c = self.at();
        self.p += 1;
        let val = match c {
            b'"' | b'\\' | b'/' => c,
            b'b' => 8,
            b'f' => 12,
            b'n' => 10,
            b'r' => 13,
            b't' => 9,
            b'u' => {
                let mut u = self.hex4()?;
                if (0xd800..=0xdbff).contains(&u) {
                    if self.src.get(self.p..self.p + 2) != Some(b"\\u") {
                        return Err(());
                    }
                    self.p += 2;
                    let low = self.hex4()?;
                    if !(0xdc00..=0xdfff).contains(&low) {
                        return Err(());
                    }
                    u = 65536 + (u - 0xd800) * 1024 + (low - 0xdc00);
                }
                let mut buf = [0u8; 4];
                let s = char::from_u32(u).ok_or(())?.encode_utf8(&mut buf);
                self.arena.extend_from_slice(s.as_bytes());
                return Ok(());
            }
            _ => return Err(()),
        };
        self.arena.push(val);
        Ok(())
    }
    fn string_token(&mut self, key: bool) -> Result<(), ()> {
        if self.at() != b'"' {
            return Err(());
        }
        self.p += 1;
        let from = self.p;
        let mut segment = from;
        let base = self.arena.len();
        while self.p < self.src.len() {
            let c = self.src[self.p];
            self.p += 1;
            if c < 32 {
                return Err(());
            }
            if c == b'"' || c == b'\\' {
                if c == b'"' && segment == from {
                    self.push(if key { Key } else { Str }, from, self.p - 1 - from);
                    return Ok(());
                }
                self.arena.extend_from_slice(&self.src[segment..self.p - 1]);
                if c == b'"' {
                    self.push(
                        if key { EscKey } else { Esc },
                        base,
                        self.arena.len() - base,
                    );
                    return Ok(());
                }
                self.escape()?;
                segment = self.p;
            } else if c >= 128 {
                if !(194..=244).contains(&c) {
                    return Err(());
                }
                let first = self.at();
                if (c == 224 && first < 160)
                    || (c == 237 && first >= 160)
                    || (c == 240 && first < 144)
                    || (c == 244 && first >= 144)
                {
                    return Err(());
                }
                let extra = if c < 224 {
                    1
                } else if c < 240 {
                    2
                } else {
                    3
                };
                for _ in 0..extra {
                    if self.at() & 192 != 128 {
                        return Err(());
                    }
                    self.p += 1;
                }
            }
        }
        Err(())
    }
    fn digits(&mut self) -> Result<(), ()> {
        if !self.at().is_ascii_digit() {
            return Err(());
        }
        while self.at().is_ascii_digit() {
            self.p += 1;
        }
        Ok(())
    }
    fn atom(&mut self) -> Result<(), ()> {
        let start = self.p;
        let literal: &[u8] = match self.at() {
            b't' => b"true",
            b'f' => b"false",
            b'n' => b"null",
            _ => b"",
        };
        if !literal.is_empty() {
            for c in literal {
                if *c != self.at() {
                    return Err(());
                }
                self.p += 1;
            }
        } else {
            if self.at() == b'-' {
                self.p += 1;
            }
            if self.at() == b'0' {
                self.p += 1;
            } else {
                self.digits()?;
            }
            if self.at() == b'.' {
                self.p += 1;
                self.digits()?;
            }
            if matches!(self.at(), b'e' | b'E') {
                self.p += 1;
                if matches!(self.at(), b'+' | b'-') {
                    self.p += 1;
                }
                self.digits()?;
            }
        }
        self.push(Atom, start, self.p - start);
        Ok(())
    }
    fn parse_value(&mut self) -> Result<(), ()> {
        let mut depth = 0;
        self.tape.clear();
        self.arena.clear();
        loop {
            if depth > 0 && self.tape[self.stack[depth - 1] as usize].kind == Object {
                self.string_token(true)?;
                self.ws();
                if self.at() != b':' {
                    return Err(());
                }
                self.p += 1;
                self.ws();
            }
            if matches!(self.at(), b'{' | b'[') {
                let object = self.at() == b'{';
                if depth == self.stack.len() {
                    return Err(());
                }
                self.stack[depth] = self.tape.len() as u32;
                depth += 1;
                self.push(if object { Object } else { Array }, 0, 0);
                self.p += 1;
                self.ws();
                if self.at() != if object { b'}' } else { b']' } {
                    continue;
                }
            } else if self.at() == b'"' {
                self.string_token(false)?;
            } else {
                self.atom()?;
            }
            loop {
                if depth == 0 {
                    return Ok(());
                }
                self.ws();
                if self.at() == b',' {
                    self.p += 1;
                    self.ws();
                    break;
                }
                depth -= 1;
                let open = self.stack[depth] as usize;
                let object = self.tape[open].kind == Object;
                if self.at() != if object { b'}' } else { b']' } {
                    return Err(());
                }
                self.p += 1;
                self.push(if object { EndObject } else { EndArray }, 0, 0);
                self.tape[open].next = self.tape.len() as u32;
            }
        }
    }
    fn text(&self, i: usize) -> &[u8] {
        let t = &self.tape[i];
        let data = if matches!(t.kind, Esc | EscKey) {
            &self.arena[..]
        } else {
            self.src
        };
        &data[t.off as usize..(t.off + t.len) as usize]
    }
    fn field(&self, i: usize, name: &[u8]) -> usize {
        if i < self.tape.len() && self.tape[i].kind == Object {
            let mut j = i + 1;
            while j + 1 < self.tape[i].next as usize {
                if self.text(j) == name {
                    return j + 1;
                }
                j = self.tape[j + 1].next as usize;
            }
        }
        self.tape.len()
    }
    fn quote(out: &mut Vec<u8>, v: &[u8]) {
        const HEX: &[u8] = b"0123456789abcdef";
        out.push(b'"');
        for &c in v {
            match c {
                b'"' | b'\\' => {
                    out.push(b'\\');
                    out.push(c);
                }
                8 => out.extend_from_slice(b"\\b"),
                9 => out.extend_from_slice(b"\\t"),
                10 => out.extend_from_slice(b"\\n"),
                12 => out.extend_from_slice(b"\\f"),
                13 => out.extend_from_slice(b"\\r"),
                0..=31 | 127 => {
                    out.extend_from_slice(b"\\u00");
                    out.push(HEX[(c / 16) as usize]);
                    out.push(HEX[(c % 16) as usize]);
                }
                _ => out.push(c),
            }
        }
        out.push(b'"');
    }
    fn emit(&self, out: &mut Vec<u8>, i: usize) {
        if i >= self.tape.len() {
            out.extend_from_slice(b"null");
            return;
        }
        let mut comma = false;
        for j in i..self.tape[i].next as usize {
            let k = self.tape[j].kind;
            if comma && !matches!(k, EndObject | EndArray) {
                out.push(b',');
            }
            comma = !matches!(k, Object | Array | Key | EscKey);
            match k {
                Object => out.push(b'{'),
                Array => out.push(b'['),
                EndObject => out.push(b'}'),
                EndArray => out.push(b']'),
                Atom => out.extend_from_slice(self.text(j)),
                _ => {
                    Self::quote(out, self.text(j));
                    if matches!(k, Key | EscKey) {
                        out.push(b':');
                    }
                }
            }
        }
    }
    fn query(&self, mode: &str, out: &mut Vec<u8>) -> Result<(), ()> {
        match mode {
            "compact" => self.emit(out, 0),
            "name" => {
                let i = self.field(self.field(0, b"user"), b"name");
                if i < self.tape.len() && matches!(self.tape[i].kind, Str | Esc) {
                    out.extend_from_slice(self.text(i));
                } else {
                    self.emit(out, i);
                }
            }
            "select" => {
                let i = self.field(0, b"status");
                if i >= self.tape.len() {
                    return Ok(());
                }
                let v = self.text(i);
                if v.len() < 3 || (v.len() == 3 && v[0] < b'4') {
                    return Ok(());
                }
                out.extend_from_slice(b"{\"id\":");
                self.emit(out, self.field(self.field(0, b"user"), b"id"));
                out.extend_from_slice(b",\"path\":");
                self.emit(out, self.field(0, b"path"));
                out.extend_from_slice(b",\"ms\":");
                self.emit(out, self.field(0, b"ms"));
                out.push(b'}');
            }
            "entries" if self.tape[0].kind == Array => {
                out.push(b'{');
                let mut i = 1;
                while i + 1 < self.tape.len() {
                    if i != 1 {
                        out.push(b',');
                    }
                    let key = self.field(i, b"key");
                    if key >= self.tape.len() || !matches!(self.tape[key].kind, Str | Esc) {
                        return Err(());
                    }
                    self.emit(out, key);
                    out.push(b':');
                    self.emit(out, self.field(i, b"value"));
                    i = self.tape[i].next as usize;
                }
                out.push(b'}');
            }
            _ => return Err(()),
        }
        out.push(10);
        Ok(())
    }
}

pub fn run(mode: &str, input: &[u8]) -> Result<Vec<u8>, ()> {
    if input.len() > 0x7fffffff {
        return Err(());
    }
    let mut p = Parser {
        src: input,
        p: 0,
        tape: Vec::with_capacity(4096),
        arena: Vec::with_capacity(4096),
        stack: [0; 512],
    };
    let capacity = if matches!(mode, "name" | "select") { input.len() / 8 } else { input.len() };
    let mut out = Vec::with_capacity(capacity);
    p.ws();
    while p.p < input.len() {
        p.parse_value()?;
        p.query(mode, &mut out)?;
        let end = p.p;
        p.ws();
        if p.p == end && end < input.len() {
            return Err(());
        }
    }
    Ok(out)
}
