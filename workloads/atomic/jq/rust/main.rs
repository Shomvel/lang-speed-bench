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

#[derive(Clone, Copy, PartialEq, Eq)]
enum Mode {
    Compact,
    Name,
    Select,
    Entries,
}

const WS_LUT: [u8; 256] = {
    let mut t = [0u8; 256];
    t[b' ' as usize] = 1;
    t[b'\t' as usize] = 1;
    t[b'\n' as usize] = 1;
    t[b'\r' as usize] = 1;
    t
};

// 0 = safe ASCII, 1 = '"', 2 = '\\', 3 = control (< 32), 4 = non-ASCII (>= 128)
const STR_LUT: [u8; 256] = {
    let mut t = [0u8; 256];
    let mut i = 0;
    while i < 32 {
        t[i] = 3;
        i += 1;
    }
    t[b'"' as usize] = 1;
    t[b'\\' as usize] = 2;
    let mut j = 128;
    while j < 256 {
        t[j] = 4;
        j += 1;
    }
    t
};

// 0 = safe, 1 = \u00xx (remaining C0 + DEL), else short escape second byte
const ESC_LUT: [u8; 256] = {
    let mut t = [0u8; 256];
    let mut i = 0;
    while i < 32 {
        t[i] = 1;
        i += 1;
    }
    t[127] = 1;
    t[b'"' as usize] = b'"';
    t[b'\\' as usize] = b'\\';
    t[8] = b'b';
    t[9] = b't';
    t[10] = b'n';
    t[12] = b'f';
    t[13] = b'r';
    t
};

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
    #[inline]
    fn at(&self) -> u8 {
        self.src.get(self.p).copied().unwrap_or(0)
    }

    #[inline]
    fn ws(&mut self) {
        let src = self.src;
        let mut p = self.p;
        while p < src.len() && WS_LUT[src[p] as usize] != 0 {
            p += 1;
        }
        self.p = p;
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
        let src = self.src;
        let mut p = self.p;
        while p < src.len() {
            while p < src.len() && STR_LUT[src[p] as usize] == 0 {
                p += 1;
            }
            if p >= src.len() {
                self.p = p;
                return Err(());
            }
            let c = src[p];
            p += 1;
            match STR_LUT[c as usize] {
                1 => {
                    self.p = p;
                    if segment == from {
                        self.push(if key { Key } else { Str }, from, p - 1 - from);
                    } else {
                        self.arena.extend_from_slice(&src[segment..p - 1]);
                        self.push(
                            if key { EscKey } else { Esc },
                            base,
                            self.arena.len() - base,
                        );
                    }
                    return Ok(());
                }
                2 => {
                    self.arena.extend_from_slice(&src[segment..p - 1]);
                    self.p = p;
                    self.escape()?;
                    p = self.p;
                    segment = p;
                }
                4 => {
                    if !(194..=244).contains(&c) {
                        self.p = p;
                        return Err(());
                    }
                    let first = src.get(p).copied().unwrap_or(0);
                    if (c == 224 && first < 160)
                        || (c == 237 && first >= 160)
                        || (c == 240 && first < 144)
                        || (c == 244 && first >= 144)
                    {
                        self.p = p;
                        return Err(());
                    }
                    let extra = if c < 224 {
                        1
                    } else if c < 240 {
                        2
                    } else {
                        3
                    };
                    if src.len() - p < extra {
                        self.p = p;
                        return Err(());
                    }
                    for _ in 0..extra {
                        if src[p] & 192 != 128 {
                            self.p = p;
                            return Err(());
                        }
                        p += 1;
                    }
                }
                _ => {
                    self.p = p;
                    return Err(());
                }
            }
        }
        self.p = p;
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
        let mut c = self.at();
        match c {
            b't' => {
                if !self.src[self.p..].starts_with(b"true") {
                    return Err(());
                }
                self.p += 4;
            }
            b'f' => {
                if !self.src[self.p..].starts_with(b"false") {
                    return Err(());
                }
                self.p += 5;
            }
            b'n' => {
                if !self.src[self.p..].starts_with(b"null") {
                    return Err(());
                }
                self.p += 4;
            }
            _ => {
                if c == b'-' {
                    self.p += 1;
                    c = self.at();
                }
                if c == b'0' {
                    self.p += 1;
                } else {
                    self.digits()?;
                }
                if self.at() == b'.' {
                    self.p += 1;
                    self.digits()?;
                }
                c = self.at();
                if matches!(c, b'e' | b'E') {
                    self.p += 1;
                    if matches!(self.at(), b'+' | b'-') {
                        self.p += 1;
                    }
                    self.digits()?;
                }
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
            let c = self.at();
            match c {
                b'{' | b'[' => {
                    let object = c == b'{';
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
                }
                b'"' => self.string_token(false)?,
                _ => self.atom()?,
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
        let off = t.off as usize;
        &data[off..off + t.len as usize]
    }

    fn field(&self, i: usize, name: &[u8]) -> usize {
        if i < self.tape.len() && self.tape[i].kind == Object {
            let mut j = i + 1;
            while j + 1 < self.tape[i].next as usize {
                if self.tape[j].len as usize == name.len() && self.text(j) == name {
                    return j + 1;
                }
                j = self.tape[j + 1].next as usize;
            }
        }
        self.tape.len()
    }

    fn quote(out: &mut Vec<u8>, v: &[u8]) {
        const HEX: &[u8; 16] = b"0123456789abcdef";
        out.push(b'"');
        let mut start = 0;
        for (i, &c) in v.iter().enumerate() {
            let esc = ESC_LUT[c as usize];
            if esc == 0 {
                continue;
            }
            if i > start {
                out.extend_from_slice(&v[start..i]);
            }
            if esc == 1 {
                out.extend_from_slice(&[
                    b'\\',
                    b'u',
                    b'0',
                    b'0',
                    HEX[(c >> 4) as usize],
                    HEX[(c & 15) as usize],
                ]);
            } else {
                out.extend_from_slice(&[b'\\', esc]);
            }
            start = i + 1;
        }
        if start < v.len() {
            out.extend_from_slice(&v[start..]);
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

    fn query_compact(&self, out: &mut Vec<u8>) -> Result<(), ()> {
        self.emit(out, 0);
        out.push(b'\n');
        Ok(())
    }

    fn query_name(&self, out: &mut Vec<u8>) -> Result<(), ()> {
        let i = self.field(self.field(0, b"user"), b"name");
        if i < self.tape.len() && matches!(self.tape[i].kind, Str | Esc) {
            out.extend_from_slice(self.text(i));
        } else {
            self.emit(out, i);
        }
        out.push(b'\n');
        Ok(())
    }

    fn query_select(&self, out: &mut Vec<u8>) -> Result<(), ()> {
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
        out.push(b'\n');
        Ok(())
    }

    fn query_entries(&self, out: &mut Vec<u8>) -> Result<(), ()> {
        if self.tape[0].kind != Array {
            return Err(());
        }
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
        out.push(b'\n');
        Ok(())
    }

    fn run_loop(
        &mut self,
        out: &mut Vec<u8>,
        mut query: impl FnMut(&Self, &mut Vec<u8>) -> Result<(), ()>,
    ) -> Result<(), ()> {
        self.ws();
        while self.p < self.src.len() {
            self.parse_value()?;
            query(self, out)?;
            let end = self.p;
            self.ws();
            if self.p == end && end < self.src.len() {
                return Err(());
            }
        }
        Ok(())
    }
}

pub fn run(mode: &str, input: &[u8]) -> Result<Vec<u8>, ()> {
    let parsed = match mode {
        "compact" => Mode::Compact,
        "name" => Mode::Name,
        "select" => Mode::Select,
        "entries" => Mode::Entries,
        _ => return Err(()),
    };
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
    let capacity = if matches!(parsed, Mode::Name | Mode::Select) {
        input.len() / 8
    } else {
        input.len()
    };
    let mut out = Vec::with_capacity(capacity);
    match parsed {
        Mode::Compact => p.run_loop(&mut out, Parser::query_compact)?,
        Mode::Name => p.run_loop(&mut out, Parser::query_name)?,
        Mode::Select => p.run_loop(&mut out, Parser::query_select)?,
        Mode::Entries => p.run_loop(&mut out, Parser::query_entries)?,
    }
    Ok(out)
}
