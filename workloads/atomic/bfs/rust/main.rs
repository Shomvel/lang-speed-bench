#![forbid(unsafe_code)]
use std::sync::atomic::{AtomicU32, Ordering::Relaxed};
use std::thread;

struct Graph {
    offsets: Vec<u32>,
    neighbors: Vec<u32>,
}

impl Graph {
    fn len(&self) -> usize {
        self.offsets.len() - 1
    }

    fn adjacent(&self, v: usize) -> &[u32] {
        &self.neighbors[self.offsets[v] as usize..self.offsets[v + 1] as usize]
    }
}

struct Level<'a> {
    graph: &'a Graph,
    marks: &'a [AtomicU32],
    frontier: &'a [u32],
    bits: &'a [u64],
    depth: u32,
    bottom: bool,
    threads: usize,
}

struct Batch {
    found: Vec<u32>,
    work: usize,
}

impl Level<'_> {
    fn claim(&self, v: usize) -> bool {
        let cell = &self.marks[v];
        if cell.load(Relaxed) != 0 {
            return false;
        }
        if self.threads == 1 {
            cell.store(self.depth, Relaxed);
            return true;
        }
        cell.compare_exchange(0, self.depth, Relaxed, Relaxed)
            .is_ok()
    }

    fn bfs_step(&self, lane: usize) -> Batch {
        let g = self.graph;
        let size = if self.bottom {
            g.len()
        } else {
            self.frontier.len()
        };
        let begin = size * lane / self.threads;
        let end = size * (lane + 1) / self.threads;
        let mut found = Vec::with_capacity(256);
        let mut work = 0;
        if self.bottom {
            for v in begin..end {
                if self.marks[v].load(Relaxed) != 0 {
                    continue;
                }
                for &u in g.adjacent(v) {
                    if self.bits[u as usize / 64] >> (u % 64) & 1 != 0 {
                        if self.claim(v) {
                            found.push(v as u32);
                        }
                        break;
                    }
                }
            }
        } else {
            for &u in &self.frontier[begin..end] {
                for &v in g.adjacent(u as usize) {
                    if self.claim(v as usize) {
                        found.push(v);
                        work += g.adjacent(v as usize).len();
                    }
                }
            }
        }
        Batch { found, work }
    }

    fn batches(&self) -> Vec<Batch> {
        if self.threads == 1 {
            return vec![self.bfs_step(0)];
        }
        // Only immutable slices and the atomic visitation table are shared.
        thread::scope(|scope| {
            let handles = [1, 2, 3].map(|i| scope.spawn(move || self.bfs_step(i)));
            let mut batches = Vec::with_capacity(4);
            batches.push(self.bfs_step(0));
            for handle in handles {
                batches.push(handle.join().unwrap());
            }
            batches
        })
    }
}

fn bfs_walk(g: &Graph, root: u32, threads: usize, out: &mut Vec<u8>) {
    let marks: Vec<_> = (0..g.len()).map(|_| AtomicU32::new(0)).collect();
    marks[root as usize].store(1, Relaxed);
    let mut frontier = Vec::with_capacity(g.len());
    frontier.push(root);
    let mut bits = vec![0u64; g.len().div_ceil(64)];
    let mut histogram = Vec::new();
    let mut remaining = g.neighbors.len();
    let mut scout = g.adjacent(root as usize).len();
    let mut visited = 0;
    let mut bottom = false;
    while !frontier.is_empty() {
        let previous = frontier.len();
        histogram.push(previous as u32);
        visited += previous;
        if scout > remaining / 15 {
            bottom = true;
        }
        if bottom {
            bits.fill(0);
            for &v in &frontier {
                bits[v as usize / 64] |= 1u64 << (v % 64);
            }
        } else {
            remaining -= scout;
        }
        let level = Level {
            graph: g,
            marks: &marks,
            frontier: &frontier,
            bits: &bits,
            depth: histogram.len() as u32 + 1,
            bottom,
            threads,
        };
        let batches = level.batches();
        frontier.clear();
        scout = 0;
        for batch in batches {
            frontier.extend_from_slice(&batch.found);
            scout += batch.work;
        }
        if bottom && frontier.len() < previous && frontier.len() <= g.len() / 18 {
            bottom = false;
            scout = 1;
        }
    }
    out.extend_from_slice(&root.to_le_bytes());
    out.extend_from_slice(&((g.len() - visited) as u32).to_le_bytes());
    out.extend_from_slice(&(histogram.len() as u32).to_le_bytes());
    for count in histogram {
        out.extend_from_slice(&count.to_le_bytes());
    }
}

pub fn run(mode: &str, input: &[u8]) -> Result<Vec<u8>, ()> {
    let threads = match mode {
        "1t" => 1,
        "4t" => 4,
        _ => return Err(()),
    };
    if input.len() < 16 || &input[..4] != b"BFS1" {
        return Err(());
    }
    let word = |i: usize| u32::from_le_bytes(input[4 * i..4 * i + 4].try_into().unwrap());
    let (n, m, k) = (word(1) as usize, word(2) as usize, word(3) as usize);
    if n == 0
        || n > 1 << 22
        || m > 1 << 28
        || k == 0
        || k > 64
        || input.len() != 4 * (5 + k + n + m)
    {
        return Err(());
    }
    if (0..k).any(|i| word(4 + i) as usize >= n) {
        return Err(());
    }
    let mut offsets = Vec::with_capacity(n + 1);
    for i in 0..=n {
        let p = word(4 + k + i);
        if p as usize > m || (i == 0 && p != 0) || (i > 0 && p < offsets[i - 1]) {
            return Err(());
        }
        offsets.push(p);
    }
    if offsets[n] as usize != m {
        return Err(());
    }
    let mut neighbors = Vec::with_capacity(m);
    for i in 0..m {
        let v = word(5 + k + n + i);
        if v as usize >= n {
            return Err(());
        }
        neighbors.push(v);
    }
    let g = Graph { offsets, neighbors };
    let mut out = Vec::new();
    for i in 0..k {
        bfs_walk(&g, word(4 + i), threads, &mut out);
    }
    Ok(out)
}
