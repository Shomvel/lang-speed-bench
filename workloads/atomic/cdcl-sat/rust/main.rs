use std::ops::{Index, IndexMut};

const NONE: u32 = u32::MAX;

// All arena offsets and indices are 32 bit, even on a 64-bit target.
#[derive(Default)]
struct Words(Vec<u32>);

impl Words {
    fn zeros(n: u32) -> Self { Self(vec![0; n as usize]) }
    fn len(&self) -> u32 { self.0.len() as u32 }
    fn push(&mut self, value: u32) { self.0.push(value); }
}
impl Index<u32> for Words {
    type Output = u32;
    fn index(&self, index: u32) -> &u32 { &self.0[index as usize] }
}
impl IndexMut<u32> for Words {
    fn index_mut(&mut self, index: u32) -> &mut u32 { &mut self.0[index as usize] }
}

#[derive(Default)]
struct Solver {
    cursor: u32,
    conflicts: u32,
    originals: u32,
    recent: u32,
    contradiction: bool,
    arena: Words,
    head: Words,
    value: Words,
    level: Words,
    reason: Words,
    stamp: Words,
    phase: Words,
    heap: Words,
    position: Words,
    score: Words,
    trail: Words,
    limits: Words,
    learned: Words,
}

impl Solver {
    fn new(n: u32) -> Self {
        Self {
            arena: Words(vec![0]), head: Words::zeros(n * 2),
            value: Words::zeros(n), level: Words::zeros(n), reason: Words::zeros(n),
            stamp: Words::zeros(n), phase: Words::zeros(n), score: Words::zeros(n),
            heap: Words((0..n).collect()), position: Words((0..n).collect()),
            ..Self::default()
        }
    }

    fn higher(&self, a: u32, b: u32) -> bool {
        self.score[a] > self.score[b] || (self.score[a] == self.score[b] && a < b)
    }

    fn put(&mut self, i: u32, v: u32) {
        self.heap[i] = v;
        self.position[v] = i;
    }

    fn up(&mut self, mut i: u32, v: u32) {
        while i != 0 && self.higher(v, self.heap[(i - 1) / 2]) {
            self.put(i, self.heap[(i - 1) / 2]);
            i = (i - 1) / 2;
        }
        self.put(i, v);
    }

    fn down(&mut self, mut i: u32, v: u32) {
        while i * 2 + 1 < self.heap.len() {
            let mut j = i * 2 + 1;
            if j + 1 < self.heap.len() && self.higher(self.heap[j + 1], self.heap[j]) {
                j += 1;
            }
            if !self.higher(self.heap[j], v) { break; }
            self.put(i, self.heap[j]);
            i = j;
        }
        self.put(i, v);
    }

    fn decide(&mut self) -> Option<u32> {
        while self.heap.len() != 0 {
            let v = self.heap[0];
            let last = self.heap.0.pop().unwrap();
            self.position[v] = NONE;
            if self.heap.len() != 0 { self.down(0, last); }
            if self.value[v] == 0 { return Some(v * 2 + self.phase[v]); }
        }
        None
    }

    fn state(&self, lit: u32) -> u32 {
        let val = self.value[lit / 2];
        if val == 0 { 0 } else if val == 1 + (lit & 1) { 1 } else { 2 }
    }

    fn assign(&mut self, lit: u32, cause: u32) {
        let v = lit / 2;
        self.value[v] = 1 + (lit & 1);
        self.phase[v] = lit & 1;
        self.level[v] = self.limits.len();
        self.reason[v] = cause;
        self.trail.push(lit);
    }

    fn rewind_to(&mut self, depth: u32) {
        if self.limits.len() <= depth { return; }
        while self.trail.len() > self.limits[depth] {
            let v = self.trail.0.pop().unwrap() / 2;
            self.value[v] = 0;
            if self.position[v] == NONE {
                self.heap.push(v);
                self.up(self.heap.len() - 1, v);
            }
        }
        self.cursor = self.trail.len();
        self.limits.0.truncate(depth as usize);
    }

    fn attach(&mut self, off: u32) {
        for slot in 0..2 {
            let lit = self.arena[off + 3 + slot];
            self.arena[off + 1 + slot] = self.head[lit];
            self.head[lit] = 2 * off + slot;
        }
    }

    fn append(&mut self) -> u32 {
        let off = self.arena.len();
        self.arena.push(self.learned.len());
        self.arena.push(0);
        self.arena.push(0);
        self.arena.0.extend_from_slice(&self.learned.0);
        if self.learned.len() >= 2 { self.attach(off); }
        off
    }

    fn propagate(&mut self) -> u32 {
        while self.cursor < self.trail.len() {
            let lit = self.trail[self.cursor] ^ 1;
            self.cursor += 1;
            let mut watch = self.head[lit];
            let mut prev = 0;
            while watch != 0 {
                let (off, slot) = (watch / 2, watch & 1);
                let link = off + 1 + slot;
                let next = self.arena[link];
                let base = off + 3;
                let other = self.arena[base + (1 - slot)];
                if self.state(other) != 1 {
                    let mut k = 2;
                    let length = self.arena[off];
                    while k < length && self.state(self.arena[base + k]) == 2 {
                        k += 1;
                    }
                    if k < length {
                        let fresh = self.arena[base + k];
                        self.arena[base + slot] = fresh;
                        self.arena[base + k] = lit;
                        if prev != 0 { self.arena[prev] = next; }
                        else { self.head[lit] = next; }
                        self.arena[link] = self.head[fresh];
                        self.head[fresh] = watch;
                        watch = next;
                        continue;
                    }
                    if self.state(other) == 2 { return off; }
                    self.assign(other, off);
                }
                prev = link;
                watch = next;
            }
        }
        0
    }

    fn analyze(&mut self, mut off: u32) {
        self.conflicts += 1;
        self.learned.0.clear();
        self.learned.push(0);
        let mut count = 0;
        let mut idx = self.trail.len();
        let mut back = 0;
        let pivot = loop {
            for j in 0..self.arena[off] {
                let lit = self.arena[off + 3 + j];
                let v = lit / 2;
                if self.level[v] == 0 || self.stamp[v] == self.conflicts { continue; }
                self.stamp[v] = self.conflicts;
                self.score[v] += 65536;
                if self.position[v] != NONE { self.up(self.position[v], v); }
                if self.level[v] == self.limits.len() { count += 1; }
                else {
                    self.learned.push(lit);
                    if self.level[v] > back {
                        back = self.level[v];
                        let end = self.learned.0.len() - 1;
                        self.learned.0.swap(1, end);
                    }
                }
            }
            idx -= 1;
            while self.stamp[self.trail[idx] / 2] != self.conflicts { idx -= 1; }
            count -= 1;
            if count == 0 { break self.trail[idx]; }
            off = self.reason[self.trail[idx] / 2];
        };
        self.learned[0] = pivot ^ 1;
        self.rewind_to(back);
        let why = self.append();
        self.assign(self.learned[0], why);
        if self.conflicts % 32 == 0 {
            for x in &mut self.score.0 { *x >>= 1; }
            for i in (0..self.heap.len() / 2).rev() { self.down(i, self.heap[i]); }
        }
    }

    fn restart(&mut self) {
        self.rewind_to(0);
        if self.conflicts % 512 == 384 { self.recent = self.arena.len(); }
        if self.conflicts % 512 != 0 { return; }
        let mut dst = self.originals;
        let mut src = dst;
        while src < self.arena.len() {
            let size = self.arena[src] + 3;
            if size <= 6 || src >= self.recent {
                for j in 0..size {
                    self.arena[dst] = self.arena[src + j];
                    dst += 1;
                }
            }
            src += size;
        }
        self.arena.0.truncate(dst as usize);
        self.head.0.fill(0);
        let mut p = 1;
        while p < dst {
            if self.arena[p] >= 2 { self.attach(p); }
            p += self.arena[p] + 3;
        }
        self.cursor = 0;
    }

    fn solve(&mut self) -> bool {
        if self.contradiction { return false; }
        loop {
            let why = self.propagate();
            if why != 0 {
                if self.limits.len() == 0 { return false; }
                self.analyze(why);
                if self.conflicts % 128 == 0 { self.restart(); }
            } else {
                let Some(lit) = self.decide() else { return true };
                self.limits.push(self.trail.len());
                self.assign(lit, 0);
            }
        }
    }
}

struct Reader<'a>(&'a [u8]);

impl Reader<'_> {
    fn skip(&mut self) {
        loop {
            while matches!(self.0.first(), Some(b' ' | b'\t' | b'\r' | b'\n')) {
                self.0 = &self.0[1..];
            }
            if !self.0.starts_with(b"c") { break; }
            let end = self.0.iter().position(|&b| b == b'\n').unwrap_or(self.0.len());
            self.0 = &self.0[end..];
        }
    }

    fn number(&mut self) -> Result<u32, ()> {
        let mut value = 0;
        if !self.0.first().is_some_and(u8::is_ascii_digit) { return Err(()); }
        while let Some(&b) = self.0.first() {
            if b <= b' ' { break; }
            if !b.is_ascii_digit() { return Err(()); }
            value = value * 10 + u32::from(b - b'0');
            if value > 1_000_000 { return Err(()); }
            self.0 = &self.0[1..];
        }
        Ok(value)
    }
}

pub fn run(mode: &str, input: &[u8]) -> Result<Vec<u8>, ()> {
    if mode != "solve" { return Err(()); }
    let mut reader = Reader(input);
    reader.skip();
    reader.0 = reader.0.strip_prefix(b"p cnf ").ok_or(())?;
    let vars = reader.number()?;
    if vars == 0 { return Err(()); }
    reader.skip();
    let clauses = reader.number()?;
    let mut s = Solver::new(vars);
    let mut seen = Words::zeros(vars);
    for i in 1..=clauses {
        s.learned.0.clear();
        loop {
            reader.skip();
            let neg = reader.0.starts_with(b"-");
            if neg { reader.0 = &reader.0[1..]; }
            let x = reader.number()?;
            if x > vars || (neg && x == 0) { return Err(()); }
            if x == 0 { break; }
            if seen[x - 1] == i { return Err(()); }
            seen[x - 1] = i;
            s.learned.push(2 * (x - 1) + u32::from(neg));
        }
        match s.learned.len() {
            0 => s.contradiction = true,
            1 => {
                let lit = s.learned[0];
                match s.state(lit) {
                    2 => s.contradiction = true,
                    0 => s.assign(lit, 0),
                    _ => {}
                }
            }
            _ => { s.append(); }
        }
    }
    reader.skip();
    if !reader.0.is_empty() { return Err(()); }
    s.originals = s.arena.len();
    if !s.solve() { return Ok(b"UNSAT\n".to_vec()); }
    let mut out = b"SAT\n".to_vec();
    for &x in &s.value.0 { out.push(if x == 1 { b'1' } else { b'0' }); }
    out.push(b'\n');
    Ok(out)
}
