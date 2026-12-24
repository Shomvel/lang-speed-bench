struct Bits<'a> {
    src: &'a [u8],
    pos: usize,
    word: u64,
    have: usize,
    ok: bool,
}

impl Bits<'_> {
    fn peek(&mut self, n: usize) -> usize {
        while self.have < n && self.pos < self.src.len() {
            self.word |= (self.src[self.pos] as u64) << self.have;
            self.pos += 1;
            self.have += 8;
        }
        self.word as usize & ((1 << n) - 1)
    }

    // Defer the error to the next complete field or symbol. Only a peek
    // may be zero-padded; a failed consume never advances the bit cursor.
    fn take(&mut self, n: usize) -> usize {
        let v = self.peek(n);
        if self.have < n {
            self.ok = false;
            return 0;
        }
        self.word >>= n;
        self.have -= n;
        v
    }
}

#[derive(Default)]
struct Huff(Vec<u32>);

impl Huff {
    fn build(&mut self, lengths: &[u8], codes: bool) -> Result<(), ()> {
        let mut count = [0usize; 16];
        let mut next = [0usize; 16];
        let mut reverse = [0usize; 288];
        for &n in lengths {
            if n != 0 {
                count[n as usize] += 1;
            }
        }
        let mut space = 1usize;
        for i in 1..16 {
            next[i] = (next[i - 1] + count[i - 1]) * 2;
            space = (space * 2).checked_sub(count[i]).ok_or(())?;
        }
        if space != 0 && (codes || !(space == 32768 || (space == 16384 && count[1] == 1))) {
            return Err(());
        }
        self.0.clear();
        self.0.resize(512, 0);
        for (s, &len) in lengths.iter().enumerate() {
            let n = len as usize;
            if n == 0 {
                continue;
            }
            let mut c = next[n];
            next[n] += 1;
            let mut r = 0;
            for _ in 0..n {
                r = r * 2 + (c & 1);
                c >>= 1;
            }
            reverse[s] = r;
            if n > 9 {
                self.0[r & 511] = self.0[r & 511].max((n - 9) as u32);
            }
        }
        // Disjoint suffix tables follow the 512 primary slots.
        let mut end = 512;
        for v in &mut self.0 {
            let width = *v;
            if width > 0 {
                *v = (end << 8) | (16 + width);
                end += 1 << width;
            }
        }
        self.0.resize(end as usize, 0);
        for (s, &len) in lengths.iter().enumerate() {
            let mut n = len as usize;
            if n == 0 {
                continue;
            }
            let (mut idx, mut base, mut size) = (reverse[s], 0, 512);
            if n > 9 {
                let v = self.0[idx & 511] as usize;
                base = v >> 8;
                size = 1 << (v & 15);
                idx >>= 9;
                n -= 9;
            }
            while idx < size {
                self.0[base + idx] = ((s << 8) | n) as u32;
                idx += 1 << n;
            }
        }
        Ok(())
    }

    fn decode(&self, b: &mut Bits) -> usize {
        let mut v = self.0[b.peek(9)] as usize;
        if v & 16 != 0 {
            b.take(9);
            v = self.0[(v >> 8) + b.peek(v & 15)] as usize;
        }
        if v == 0 {
            b.ok = false;
        }
        b.take(v & 15);
        v >> 8
    }
}

fn trees(b: &mut Bits, kind: usize, lit: &mut Huff, dist: &mut Huff) -> Result<(), ()> {
    let mut lens = [0u8; 320];
    let (nl, nd) = if kind == 1 {
        lens[..144].fill(8);
        lens[144..256].fill(9);
        lens[256..280].fill(7);
        lens[280..288].fill(8);
        lens[288..].fill(5);
        (288, 32)
    } else {
        const ORDER: [usize; 19] = [
            16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15,
        ];
        let nl = b.take(5) + 257;
        let nd = b.take(5) + 1;
        let nc = b.take(4) + 4;
        if !b.ok || nl > 286 || nd > 30 {
            return Err(());
        }
        let mut cl = [0u8; 19];
        for i in 0..nc {
            cl[ORDER[i]] = b.take(3) as u8;
        }
        if !b.ok {
            return Err(());
        }
        let mut code = Huff::default();
        code.build(&cl, true)?;
        let mut i = 0;
        while i < nl + nd {
            let symbol = code.decode(b);
            if !b.ok {
                return Err(());
            }
            let (v, repeat) = match symbol {
                16 if i == 0 => return Err(()),
                16 => (lens[i - 1], b.take(2) + 3),
                17 => (0, b.take(3) + 3),
                18 => (0, b.take(7) + 11),
                v => (v as u8, 1),
            };
            if !b.ok || i + repeat > nl + nd {
                return Err(());
            }
            lens[i..i + repeat].fill(v);
            i += repeat;
        }
        (nl, nd)
    };
    if lens[256] == 0 {
        return Err(());
    }
    lit.build(&lens[..nl], false)?;
    dist.build(&lens[nl..nl + nd], false)
}

fn inflate_block(
    b: &mut Bits,
    lit: &Huff,
    dist: &Huff,
    out: &mut [u8],
    mut pos: usize,
) -> Result<usize, ()> {
    const LENGTHS: [usize; 29] = [
        3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43, 51, 59, 67, 83, 99, 115,
        131, 163, 195, 227, 258,
    ];
    const DISTANCES: [usize; 30] = [
        1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513, 769, 1025, 1537,
        2049, 3073, 4097, 6145, 8193, 12289, 16385, 24577,
    ];
    loop {
        let s = lit.decode(b);
        if !b.ok {
            return Err(());
        }
        if s < 256 {
            if pos == out.len() {
                return Err(());
            }
            out[pos] = s as u8;
            pos += 1;
            continue;
        }
        if s == 256 {
            return Ok(pos);
        }
        if s > 285 {
            return Err(());
        }
        let k = s - 257;
        let n = LENGTHS[k] + b.take(if k < 8 || k == 28 { 0 } else { k / 4 - 1 });
        let d = dist.decode(b);
        if d > 29 {
            return Err(());
        }
        let back = DISTANCES[d] + b.take(if d < 4 { 0 } else { d / 2 - 1 });
        let stop = pos.checked_add(n).ok_or(())?;
        if !b.ok || back > pos || stop > out.len() {
            return Err(());
        }
        for i in pos..stop {
            out[i] = out[i - back];
        }
        pos = stop;
    }
}

fn crc32(input: &[u8]) -> u32 {
    let mut table = [0u32; 256];
    for (i, slot) in table.iter_mut().enumerate() {
        let mut x = i as u32;
        for _ in 0..8 {
            x = (x >> 1) ^ if x & 1 != 0 { 0xedb88320 } else { 0 };
        }
        *slot = x;
    }
    let mut crc = u32::MAX;
    for &c in input {
        crc = table[(crc as u8 ^ c) as usize] ^ (crc >> 8);
    }
    !crc
}

pub fn inflate_gzip(input: &[u8]) -> Result<Vec<u8>, ()> {
    if input.len() < 18 || input[..4] != [31, 139, 8, 0] {
        return Err(());
    }
    let end = input.len() - 8;
    let n = u32::from_le_bytes(input[end + 4..].try_into().unwrap()) as usize;
    if n > 64 << 20 {
        return Err(());
    }
    // Reserve one buffer, then initialize all ISIZE bytes as in the other ports.
    let mut out = Vec::with_capacity(n);
    out.resize(n, 0);
    let mut b = Bits {
        src: &input[10..end],
        pos: 0,
        word: 0,
        have: 0,
        ok: true,
    };
    let (mut lit, mut dist) = (Huff::default(), Huff::default());
    let mut pos = 0;
    loop {
        let last = b.take(1);
        let kind = b.take(2);
        if !b.ok {
            return Err(());
        }
        match kind {
            0 => {
                b.take(b.have % 8);
                let count = b.take(16);
                if count ^ b.take(16) != 65535
                    || !b.ok
                    || b.have != 0
                    || count > n - pos
                    || count > b.src.len() - b.pos
                {
                    return Err(());
                }
                out[pos..pos + count].copy_from_slice(&b.src[b.pos..b.pos + count]);
                b.pos += count;
                pos += count;
            }
            3 => return Err(()),
            kind => {
                trees(&mut b, kind, &mut lit, &mut dist)?;
                pos = inflate_block(&mut b, &lit, &dist, &mut out, pos)?;
            }
        }
        if last != 0 {
            break;
        }
    }
    if b.pos != b.src.len()
        || b.have >= 8
        || pos != n
        || crc32(&out).to_le_bytes() != input[end..end + 4]
    {
        return Err(());
    }
    Ok(out)
}

pub fn run(mode: &str, input: &[u8]) -> Result<Vec<u8>, ()> {
    if mode != "inflate" { return Err(()); }
    inflate_gzip(input)
}
