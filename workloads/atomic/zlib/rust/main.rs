struct Bits<'a> {
    src: &'a [u8],
    pos: usize,
    word: u64,
    have: usize,
    ok: bool,
}

impl Bits<'_> {
    #[inline]
    fn refill(&mut self) {
        if self.pos + 8 <= self.src.len() {
            let chunk = u64::from_le_bytes(self.src[self.pos..self.pos + 8].try_into().unwrap());
            self.word |= chunk << self.have;
            self.pos += (63 - self.have) >> 3;
            self.have |= 56;
        } else {
            while self.have < 56 && self.pos < self.src.len() {
                self.word |= (self.src[self.pos] as u64) << self.have;
                self.pos += 1;
                self.have += 8;
            }
        }
    }

    #[inline]
    fn peek_raw(&self, n: usize) -> usize {
        self.word as usize & ((1usize << n) - 1)
    }

    #[inline]
    fn drop_raw(&mut self, n: usize) {
        if n > self.have {
            self.ok = false;
            self.have = 0;
            self.word = 0;
            return;
        }
        self.word >>= n;
        self.have -= n;
    }

    #[inline]
    fn take_raw(&mut self, n: usize) -> usize {
        let v = self.peek_raw(n);
        self.drop_raw(n);
        v
    }

    fn take(&mut self, n: usize) -> usize {
        if self.have < n {
            self.refill();
        }
        self.take_raw(n)
    }

    fn align_and_rewind(&mut self) {
        let skip = self.have & 7;
        self.word >>= skip;
        self.have -= skip;
        self.pos -= self.have >> 3;
        self.have = 0;
        self.word = 0;
    }

    fn rewind(&mut self) {
        self.pos -= self.have >> 3;
        self.have &= 7;
    }
}

struct Huff {
    primary: [u32; 512],
    secondary: Vec<u32>,
}

impl Huff {
    fn new() -> Self {
        Self {
            primary: [0; 512],
            secondary: Vec::new(),
        }
    }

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
        self.primary.fill(0);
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
                self.primary[r & 511] = self.primary[r & 511].max((n - 9) as u32);
            }
        }
        // Disjoint suffix tables live in `secondary`, indexed from 0.
        let mut end = 0u32;
        for v in &mut self.primary {
            let width = *v;
            if width > 0 {
                *v = (end << 8) | (16 + width);
                end += 1 << width;
            }
        }
        self.secondary.clear();
        self.secondary.resize(end as usize, 0);
        for (s, &len) in lengths.iter().enumerate() {
            let mut n = len as usize;
            if n == 0 {
                continue;
            }
            let mut idx = reverse[s];
            if n <= 9 {
                let entry = ((s << 8) | n) as u32;
                while idx < 512 {
                    self.primary[idx] = entry;
                    idx += 1 << n;
                }
            } else {
                let v = self.primary[idx & 511] as usize;
                let base = v >> 8;
                let size = 1 << (v & 15);
                idx >>= 9;
                n -= 9;
                let entry = ((s << 8) | n) as u32;
                while idx < size {
                    self.secondary[base + idx] = entry;
                    idx += 1 << n;
                }
            }
        }
        Ok(())
    }

    #[inline]
    fn decode(&self, b: &mut Bits) -> usize {
        let mut v = self.primary[(b.word & 511) as usize] as usize;
        if v & 16 != 0 {
            b.drop_raw(9);
            v = self.secondary[(v >> 8) + b.peek_raw(v & 15)] as usize;
        }
        if v == 0 {
            b.ok = false;
        }
        b.drop_raw(v & 15);
        v >> 8
    }
}

const LENGTHS: [(u16, u8); 29] = [
    (3, 0),
    (4, 0),
    (5, 0),
    (6, 0),
    (7, 0),
    (8, 0),
    (9, 0),
    (10, 0),
    (11, 1),
    (13, 1),
    (15, 1),
    (17, 1),
    (19, 2),
    (23, 2),
    (27, 2),
    (31, 2),
    (35, 3),
    (43, 3),
    (51, 3),
    (59, 3),
    (67, 4),
    (83, 4),
    (99, 4),
    (115, 4),
    (131, 5),
    (163, 5),
    (195, 5),
    (227, 5),
    (258, 0),
];

const DISTANCES: [(u16, u8); 30] = [
    (1, 0),
    (2, 0),
    (3, 0),
    (4, 0),
    (5, 1),
    (7, 1),
    (9, 2),
    (13, 2),
    (17, 3),
    (25, 3),
    (33, 4),
    (49, 4),
    (65, 5),
    (97, 5),
    (129, 6),
    (193, 6),
    (257, 7),
    (385, 7),
    (513, 8),
    (769, 8),
    (1025, 9),
    (1537, 9),
    (2049, 10),
    (3073, 10),
    (4097, 11),
    (6145, 11),
    (8193, 12),
    (12289, 12),
    (16385, 13),
    (24577, 13),
];

const CRC_TABLE: [u32; 256] = {
    let mut table = [0u32; 256];
    let mut i = 0;
    while i < 256 {
        let mut x = i as u32;
        let mut j = 0;
        while j < 8 {
            x = (x >> 1) ^ if x & 1 != 0 { 0xedb88320 } else { 0 };
            j += 1;
        }
        table[i] = x;
        i += 1;
    }
    table
};

fn trees(
    b: &mut Bits,
    kind: usize,
    lit: &mut Huff,
    dist: &mut Huff,
    code: &mut Huff,
) -> Result<(), ()> {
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
        code.build(&cl, true)?;
        let mut i = 0;
        while i < nl + nd {
            b.refill();
            let symbol = code.decode(b);
            if !b.ok {
                return Err(());
            }
            let (v, repeat) = match symbol {
                16 if i == 0 => return Err(()),
                16 => (lens[i - 1], b.take_raw(2) + 3),
                17 => (0, b.take_raw(3) + 3),
                18 => (0, b.take_raw(7) + 11),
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
    loop {
        b.refill();
        let s = lit.decode(b);
        if !b.ok {
            return Err(());
        }
        if s < 256 {
            if pos >= out.len() {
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
        let (len_base, len_extra) = LENGTHS[s - 257];
        let n = len_base as usize + b.take_raw(len_extra as usize);
        let d = dist.decode(b);
        if d > 29 {
            return Err(());
        }
        let (dist_base, dist_extra) = DISTANCES[d];
        let back = dist_base as usize + b.take_raw(dist_extra as usize);
        if !b.ok || back > pos || n > out.len() - pos {
            return Err(());
        }
        let stop = pos + n;
        if back >= n {
            out.copy_within(pos - back..pos - back + n, pos);
        } else if back == 1 {
            let byte = out[pos - 1];
            out[pos..stop].fill(byte);
        } else {
            let mut chunk = back;
            let mut written = 0;
            while written < n {
                let step = chunk.min(n - written);
                out.copy_within(pos - back..pos - back + step, pos + written);
                written += step;
                chunk *= 2;
            }
        }
        pos = stop;
    }
}

fn crc32(input: &[u8]) -> u32 {
    let mut crc = u32::MAX;
    for &c in input {
        crc = CRC_TABLE[(crc as u8 ^ c) as usize] ^ (crc >> 8);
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
    let mut out = vec![0; n];
    let mut b = Bits {
        src: &input[10..end],
        pos: 0,
        word: 0,
        have: 0,
        ok: true,
    };
    let (mut lit, mut dist, mut code) = (Huff::new(), Huff::new(), Huff::new());
    let mut pos = 0;
    loop {
        let last = b.take(1);
        let kind = b.take(2);
        if !b.ok {
            return Err(());
        }
        match kind {
            0 => {
                b.align_and_rewind();
                if b.src.len() - b.pos < 4 {
                    return Err(());
                }
                let count = u16::from_le_bytes([b.src[b.pos], b.src[b.pos + 1]]) as usize;
                let ncount = u16::from_le_bytes([b.src[b.pos + 2], b.src[b.pos + 3]]) as usize;
                b.pos += 4;
                if count ^ ncount != 65535 || count > n - pos || count > b.src.len() - b.pos {
                    return Err(());
                }
                out[pos..pos + count].copy_from_slice(&b.src[b.pos..b.pos + count]);
                b.pos += count;
                pos += count;
            }
            3 => return Err(()),
            kind => {
                trees(&mut b, kind, &mut lit, &mut dist, &mut code)?;
                pos = inflate_block(&mut b, &lit, &dist, &mut out, pos)?;
            }
        }
        if last != 0 {
            break;
        }
    }
    b.rewind();
    if b.pos != b.src.len() || pos != n || crc32(&out).to_le_bytes() != input[end..end + 4] {
        return Err(());
    }
    Ok(out)
}

pub fn run(mode: &str, input: &[u8]) -> Result<Vec<u8>, ()> {
    if mode != "inflate" {
        return Err(());
    }
    inflate_gzip(input)
}
