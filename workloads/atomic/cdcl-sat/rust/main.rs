#![forbid(unsafe_code)]
use std::ops::{Index, IndexMut};

const NONE: u32 = u32::MAX;

// All arena offsets and indices are 32 bit, even on a 64-bit target.
#[derive(Default)]
struct Words(Vec<u32>);

impl Words {
    fn zeros(n: u32) -> Self { Self(vec![0; n as usize]) }
    fn with_capacity(cap: usize) -> Self { Self(Vec::with_capacity(cap)) }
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

#[inline]
fn heap_key(score: &[u32], v: u32) -> u64 {
    ((score[v as usize] as u64) << 32) | ((!v) as u64)
}

fn heap_up(heap: &mut [u32], position: &mut [u32], score: &[u32], mut i: usize, v: u32) {
    let vk = heap_key(score, v);
    while i != 0 {
        let p = (i - 1) / 2;
        let pv = heap[p];
        if vk <= heap_key(score, pv) {
            break;
        }
        heap[i] = pv;
        position[pv as usize] = i as u32;
        i = p;
    }
    heap[i] = v;
    position[v as usize] = i as u32;
}

fn heap_down(heap: &mut [u32], position: &mut [u32], score: &[u32], mut i: usize, v: u32) {
    let vk = heap_key(score, v);
    let n = heap.len();
    loop {
        let mut j = i * 2 + 1;
        if j >= n {
            break;
        }
        let mut child = heap[j];
        let mut ck = heap_key(score, child);
        if j + 1 < n {
            let right = heap[j + 1];
            let rk = heap_key(score, right);
            if rk > ck {
                j += 1;
                child = right;
                ck = rk;
            }
        }
        if ck <= vk {
            break;
        }
        heap[i] = child;
        position[child as usize] = i as u32;
        i = j;
    }
    heap[i] = v;
    position[v as usize] = i as u32;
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
    vals: Vec<i8>,
    phase: Vec<u8>,
    level: Words,
    reason: Words,
    stamp: Words,
    heap: Words,
    position: Words,
    score: Words,
    trail: Words,
    limits: Words,
    learned: Words,
}

impl Solver {
    fn new(n: u32, clauses: u32) -> Self {
        let mut arena = Words::with_capacity(clauses as usize * 6 + 64);
        arena.push(0);
        Self {
            arena,
            head: Words::zeros(n * 2),
            vals: vec![0i8; n as usize * 2],
            phase: vec![0u8; n as usize],
            level: Words::zeros(n),
            reason: Words::zeros(n),
            stamp: Words::zeros(n),
            score: Words::zeros(n),
            heap: Words((0..n).collect()),
            position: Words((0..n).collect()),
            trail: Words::with_capacity(n as usize),
            limits: Words::with_capacity(n as usize),
            learned: Words::with_capacity(n as usize),
            ..Self::default()
        }
    }

    fn decide(&mut self) -> Option<u32> {
        while let Some(last) = self.heap.0.pop() {
            let v = if self.heap.0.is_empty() {
                last
            } else {
                let top = self.heap.0[0];
                heap_down(&mut self.heap.0, &mut self.position.0, &self.score.0, 0, last);
                top
            };
            self.position[v] = NONE;
            if self.vals[v as usize * 2] == 0 {
                return Some(v * 2 + self.phase[v as usize] as u32);
            }
        }
        None
    }

    fn assign(&mut self, lit: u32, cause: u32) {
        self.vals[lit as usize] = 1;
        self.vals[(lit ^ 1) as usize] = -1;
        let v = lit / 2;
        self.phase[v as usize] = (lit & 1) as u8;
        self.level[v] = self.limits.len();
        self.reason[v] = cause;
        self.trail.push(lit);
    }

    fn rewind_to(&mut self, depth: u32) {
        if self.limits.len() <= depth { return; }
        let target = self.limits[depth] as usize;
        while self.trail.0.len() > target {
            let lit = self.trail.0.pop().unwrap();
            self.vals[lit as usize] = 0;
            self.vals[(lit ^ 1) as usize] = 0;
            let v = lit / 2;
            if self.position[v] == NONE {
                self.heap.push(v);
                let end = self.heap.0.len() - 1;
                heap_up(&mut self.heap.0, &mut self.position.0, &self.score.0, end, v);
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
        let Self {
            arena, head, vals, phase, level, reason, trail, limits, cursor, ..
        } = self;
        let words = &mut arena.0;
        let heads = &mut head.0;
        let cur_level = limits.len();
        while (*cursor as usize) < trail.0.len() {
            let lit = trail.0[*cursor as usize] ^ 1;
            *cursor += 1;
            let mut watch = heads[lit as usize];
            let mut prev = 0usize;
            while watch != 0 {
                let off = (watch / 2) as usize;
                let slot = (watch & 1) as usize;
                let link = off + 1 + slot;
                let next = words[link];
                let base = off + 3;
                let other = words[base + (1 - slot)];
                let other_val = vals[other as usize];
                if other_val != 1 {
                    let length = words[off] as usize;
                    if length > 2 {
                        let clause = &mut words[base..base + length];
                        if let Some(rel) = clause[2..].iter().position(|&l| vals[l as usize] != -1) {
                            let fresh = clause[2 + rel];
                            clause[slot] = fresh;
                            clause[2 + rel] = lit;
                            if prev != 0 {
                                words[prev] = next;
                            } else {
                                heads[lit as usize] = next;
                            }
                            words[link] = heads[fresh as usize];
                            heads[fresh as usize] = watch;
                            watch = next;
                            continue;
                        }
                    }
                    if other_val == -1 {
                        return off as u32;
                    }
                    vals[other as usize] = 1;
                    vals[(other ^ 1) as usize] = -1;
                    let v = (other / 2) as usize;
                    phase[v] = (other & 1) as u8;
                    level.0[v] = cur_level;
                    reason.0[v] = off as u32;
                    trail.0.push(other);
                }
                prev = link;
                watch = next;
            }
        }
        0
    }

    fn analyze(&mut self, mut off: u32) {
        self.conflicts += 1;
        let cur_conflict = self.conflicts;
        let cur_level = self.limits.len();
        self.learned.0.clear();
        self.learned.push(0);
        let mut count = 0u32;
        let mut idx = self.trail.0.len();
        let mut back = 0u32;
        let pivot = {
            let Self {
                arena, level, stamp, score, position, heap, learned, trail, reason, ..
            } = self;
            loop {
                let len = arena.0[off as usize] as usize;
                let base = off as usize + 3;
                for &lit in &arena.0[base..base + len] {
                    let v = lit / 2;
                    let vi = v as usize;
                    let lvl = level.0[vi];
                    if lvl == 0 || stamp.0[vi] == cur_conflict { continue; }
                    stamp.0[vi] = cur_conflict;
                    score.0[vi] += 65536;
                    let pos = position.0[vi];
                    if pos != NONE {
                        heap_up(&mut heap.0, &mut position.0, &score.0, pos as usize, v);
                    }
                    if lvl == cur_level {
                        count += 1;
                    } else {
                        learned.0.push(lit);
                        if lvl > back {
                            back = lvl;
                            let end = learned.0.len() - 1;
                            learned.0.swap(1, end);
                        }
                    }
                }
                idx -= 1;
                while stamp.0[(trail.0[idx] / 2) as usize] != cur_conflict { idx -= 1; }
                count -= 1;
                if count == 0 { break trail.0[idx]; }
                off = reason.0[(trail.0[idx] / 2) as usize];
            }
        };
        self.learned[0] = pivot ^ 1;
        self.rewind_to(back);
        let why = self.append();
        self.assign(self.learned[0], why);
        if cur_conflict % 32 == 0 {
            for x in &mut self.score.0 { *x >>= 1; }
            for i in (0..self.heap.0.len() / 2).rev() {
                let v = self.heap.0[i];
                heap_down(&mut self.heap.0, &mut self.position.0, &self.score.0, i, v);
            }
        }
    }

    fn restart(&mut self) {
        self.rewind_to(0);
        if self.conflicts % 512 == 384 { self.recent = self.arena.len(); }
        if self.conflicts % 512 != 0 { return; }
        let mut dst = self.originals as usize;
        let mut src = dst;
        let total = self.arena.0.len();
        let recent = self.recent as usize;
        while src < total {
            let size = self.arena.0[src] as usize + 3;
            if size <= 6 || src >= recent {
                if dst != src {
                    self.arena.0.copy_within(src..src + size, dst);
                }
                dst += size;
            }
            src += size;
        }
        self.arena.0.truncate(dst);
        self.head.0.fill(0);
        let mut p = 1u32;
        while (p as usize) < dst {
            let len = self.arena[p];
            if len >= 2 { self.attach(p); }
            p += len + 3;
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
    let mut s = Solver::new(vars, clauses);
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
                match s.vals[lit as usize] {
                    -1 => s.contradiction = true,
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
    let mut out = Vec::with_capacity(vars as usize + 5);
    out.extend_from_slice(b"SAT\n");
    for v in 0..vars as usize {
        out.push(if s.vals[v * 2] == 1 { b'1' } else { b'0' });
    }
    out.push(b'\n');
    Ok(out)
}
