#![forbid(unsafe_code)]

#[derive(Clone, Copy, PartialEq)]
struct Point {
    x: i32,
    y: i32,
}

struct Reader<'a> {
    src: &'a [u8],
    pos: usize,
}

impl Reader<'_> {
    fn bytes<const N: usize>(&mut self) -> Result<[u8; N], ()> {
        let bytes = self.src.get(self.pos..self.pos + N).ok_or(())?;
        self.pos += N;
        bytes.try_into().map_err(|_| ())
    }

    fn u16(&mut self) -> Result<i32, ()> {
        Ok(u16::from_le_bytes(self.bytes()?) as i32)
    }

    fn count(&mut self) -> Result<u32, ()> {
        let n = u32::from_le_bytes(self.bytes()?);
        if n > 65535 {
            return Err(());
        }
        Ok(n)
    }

    fn point(&mut self, width: u32, height: u32) -> Result<Point, ()> {
        let x = self.u16()?;
        let y = self.u16()?;
        if x as u32 > width * 16 || y as u32 > height * 16 {
            return Err(());
        }
        Ok(Point { x, y })
    }
}

fn lerp(a: f32, b: f32, t: f32) -> f32 {
    a + (b - a) * t
}

// Binary t in eighths keeps the three levels of de Casteljau exact.
fn cubic(a: f32, b: f32, c: f32, d: f32, t: f32) -> i32 {
    let ab = lerp(a, b, t);
    let bc = lerp(b, c, t);
    let cd = lerp(c, d, t);
    (lerp(lerp(ab, bc, t), lerp(bc, cd, t), t) + 0.5) as i32
}

// Bit-exact floor((n + 127) / 255) for all n in 0..=65025.
fn div255(n: u32) -> u8 {
    let t = n + 128;
    ((t + (t >> 8)) >> 8) as u8
}

fn over(src: u8, dst: u8, a: u32) -> u8 {
    div255(src as u32 * a + dst as u32 * (255 - a))
}

struct Edge {
    x0: i32,
    y0: i32,
    dx: i32,
    dy: i32,
    end: u32,
    winding: i32,
    next: u32,
}

#[derive(Clone, Copy)]
struct Crossing {
    x: u32,
    winding: i32,
}

struct Canvas {
    width: u32,
    height: u32,
    heads: Vec<u32>,
    edges: Vec<Edge>,
    active: Vec<u32>,
    events: Vec<Crossing>,
    coverage: Vec<u8>,
    first: u32,
    last: u32,
    left: u32,
    right: u32,
}

impl Canvas {
    fn new(width: u32, height: u32) -> Self {
        Self {
            width,
            height,
            heads: vec![0; height as usize * 4],
            edges: Vec::new(),
            active: Vec::new(),
            events: Vec::new(),
            coverage: vec![0; width as usize * 16],
            first: 0,
            last: 0,
            left: 0,
            right: 0,
        }
    }

    fn add(&mut self, a: Point, b: Point) {
        let (a, b, winding) = if a.y < b.y { (a, b, 1) } else { (b, a, -1) };
        let begin = ((a.y + 1) / 4) as u32;
        let end = ((b.y + 1) / 4) as u32;
        if begin == end {
            return;
        }
        self.first = self.first.min(begin);
        self.last = self.last.max(end);
        self.edges.push(Edge {
            x0: a.x, y0: a.y, dx: b.x - a.x, dy: b.y - a.y,
            end, winding, next: self.heads[begin as usize],
        });
        self.heads[begin as usize] = self.edges.len() as u32;
    }

    fn subdivide(&mut self, a: Point, b: Point, c: Point, d: Point) {
        let (ax, bx, cx, dx) = (a.x as f32, b.x as f32, c.x as f32, d.x as f32);
        let (ay, by, cy, dy) = (a.y as f32, b.y as f32, c.y as f32, d.y as f32);
        let mut p = a;
        for step in 1..=8 {
            let t = step as f32 * 0.125;
            let q = Point {
                x: cubic(ax, bx, cx, dx, t),
                y: cubic(ay, by, cy, dy, t),
            };
            self.add(p, q);
            p = q;
        }
    }

    fn path(&mut self, r: &mut Reader, count: u32) -> Result<(), ()> {
        self.edges.clear();
        self.first = self.height * 4;
        self.last = 0;
        let start = r.point(self.width, self.height)?;
        let mut p = start;
        for _ in 0..count {
            match r.bytes::<1>()?[0] {
                1 => {
                    let q = r.point(self.width, self.height)?;
                    self.add(p, q);
                    p = q;
                }
                3 => {
                    let b = r.point(self.width, self.height)?;
                    let c = r.point(self.width, self.height)?;
                    let d = r.point(self.width, self.height)?;
                    self.subdivide(p, b, c, d);
                    p = d;
                }
                _ => return Err(()),
            }
        }
        if p != start {
            return Err(());
        }
        Ok(())
    }

    fn crossings(&mut self, y: u32) {
        let Self { heads, edges, active, events, .. } = self;
        let mut link = heads[y as usize];
        heads[y as usize] = 0;
        while link != 0 {
            active.push(link - 1);
            link = edges[link as usize - 1].next;
        }
        events.clear();
        events.reserve(active.len());
        let sy = (y * 4 + 2) as i32;
        let mut keep = 0;
        for i in 0..active.len() {
            let id = active[i];
            let e = &edges[id as usize];
            if y >= e.end {
                continue;
            }
            active[keep] = id;
            keep += 1;
            let num = (e.x0 + 2) * e.dy + (sy - e.y0) * e.dx;
            let hit = Crossing {
                x: (num as u32) / ((e.dy as u32) * 4),
                winding: e.winding,
            };
            let mut j = events.len();
            events.push(hit);
            while j > 0 && events[j - 1].x > hit.x {
                events[j] = events[j - 1];
                j -= 1;
            }
            events[j] = hit;
        }
        active.truncate(keep);
    }

    fn span(&mut self, y: u32, begin: u32, end: u32) {
        self.left = self.left.min(begin / 64);
        self.right = self.right.max((end + 63) / 64);
        let ty_off = ((y % 16) * 16) as usize;
        let px0 = begin / 4;
        let rem0 = begin % 4;
        let px1 = end / 4;
        let rem1 = end % 4;
        if px0 == px1 {
            let idx = (px0 / 16) as usize * 256 + ty_off + (px0 % 16) as usize;
            self.coverage[idx] += (end - begin) as u8;
            return;
        }
        let mut px = px0;
        if rem0 != 0 {
            let idx = (px0 / 16) as usize * 256 + ty_off + (px0 % 16) as usize;
            self.coverage[idx] += (4 - rem0) as u8;
            px = px0 + 1;
        }
        while px < px1 {
            let tile = (px / 16) as usize;
            let tx = (px % 16) as usize;
            let run = ((px1 - px) as usize).min(16 - tx);
            let base = tile * 256 + ty_off + tx;
            for c in &mut self.coverage[base..base + run] {
                *c += 4;
            }
            px += run as u32;
        }
        if rem1 != 0 {
            let idx = (px1 / 16) as usize * 256 + ty_off + (px1 % 16) as usize;
            self.coverage[idx] += rem1 as u8;
        }
    }

    fn blend_tiles_impl<const OPAQUE: bool>(&mut self, band: u32, color: [u8; 4], frame: &mut [u8]) {
        for tile in self.left..self.right {
            for y in 0..16 {
                let base = (tile * 256 + y * 16) as usize;
                let samples: &mut [u8; 16] = (&mut self.coverage[base..base + 16])
                    .try_into()
                    .unwrap();
                if *samples == [0u8; 16] {
                    continue;
                }
                let row = ((band * 16 + y) * self.width + tile * 16) as usize * 4;
                let pixels: &mut [u8; 64] = (&mut frame[row..row + 64]).try_into().unwrap();
                for (sample, pixel) in samples.iter_mut().zip(pixels.chunks_exact_mut(4)) {
                    let hits = *sample;
                    if hits == 0 {
                        continue;
                    }
                    *sample = 0;
                    if OPAQUE && hits == 16 {
                        pixel[0] = color[0];
                        pixel[1] = color[1];
                        pixel[2] = color[2];
                        pixel[3] = 255;
                        continue;
                    }
                    let alpha = (color[3] as u32 * hits as u32 + 8) / 16;
                    pixel[0] = over(color[0], pixel[0], alpha);
                    pixel[1] = over(color[1], pixel[1], alpha);
                    pixel[2] = over(color[2], pixel[2], alpha);
                    pixel[3] = over(255, pixel[3], alpha);
                }
            }
        }
    }

    fn blend_tiles(&mut self, band: u32, color: [u8; 4], frame: &mut [u8]) {
        if self.left >= self.right {
            return;
        }
        if color[3] == 255 {
            self.blend_tiles_impl::<true>(band, color, frame);
        } else {
            self.blend_tiles_impl::<false>(band, color, frame);
        }
    }

    fn rasterize(&mut self, color: [u8; 4], frame: &mut [u8]) {
        if self.first >= self.last {
            return;
        }
        self.active.clear();
        self.left = self.width / 16;
        self.right = 0;
        for y in self.first..self.last {
            self.crossings(y);
            let (mut prev, mut winding) = (0, 0);
            for j in 0..self.events.len() {
                let hit = self.events[j];
                if winding != 0 && prev < hit.x {
                    self.span(y / 4, prev, hit.x);
                }
                winding += hit.winding;
                prev = hit.x;
            }
            if y % 64 == 63 || y + 1 == self.last {
                self.blend_tiles(y / 64, color, frame);
                self.left = self.width / 16;
                self.right = 0;
            }
        }
    }
}

pub fn run(mode: &str, input: &[u8]) -> Result<Vec<u8>, ()> {
    if mode != "fill" || !input.starts_with(b"R2D1") {
        return Err(());
    }
    let mut r = Reader { src: input, pos: 4 };
    let w = r.u16()? as u32;
    let h = r.u16()? as u32;
    let n = r.count()?;
    if w == 0 || h == 0 || w > 1024 || h > 1024 || w % 16 != 0 || h % 16 != 0 {
        return Err(());
    }
    let mut canvas = Canvas::new(w, h);
    let bytes = (w * h * 4) as usize;
    let mut out = Vec::with_capacity(bytes);
    out.resize(bytes, 0);
    for _ in 0..n {
        let color = r.bytes()?;
        let count = r.count()?;
        canvas.path(&mut r, count)?;
        canvas.rasterize(color, &mut out);
    }
    if r.pos != input.len() {
        return Err(());
    }
    Ok(out)
}
