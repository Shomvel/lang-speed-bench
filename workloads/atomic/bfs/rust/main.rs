#![forbid(unsafe_code)]
use std::sync::atomic::{AtomicU32, Ordering::Relaxed};
use std::sync::mpsc::{sync_channel, Receiver, SyncSender};
use std::sync::Arc;
use std::thread;

struct Graph {
    offsets: Vec<u32>,
    neighbors: Vec<u32>,
}

impl Graph {
    fn len(&self) -> usize {
        self.offsets.len() - 1
    }

    fn degree(&self, v: usize) -> usize {
        (self.offsets[v + 1] - self.offsets[v]) as usize
    }

    fn adjacent(&self, v: usize) -> &[u32] {
        &self.neighbors[self.offsets[v] as usize..self.offsets[v + 1] as usize]
    }
}

struct Level {
    marks: Vec<AtomicU32>,
    frontier: Vec<u32>,
    bits: Vec<u64>,
    depth: u32,
    bottom: bool,
}

#[repr(align(64))]
struct Batch {
    found: Vec<u32>,
    work: usize,
}

impl Level {
    fn claim<const PARALLEL: bool>(&self, v: usize) -> bool {
        let cell = &self.marks[v];
        if cell.load(Relaxed) != 0 {
            return false;
        }
        if !PARALLEL {
            cell.store(self.depth, Relaxed);
            return true;
        }
        cell.compare_exchange(0, self.depth, Relaxed, Relaxed)
            .is_ok()
    }

    fn top_down<const PARALLEL: bool>(&self, g: &Graph, lane: usize, batch: &mut Batch) {
        let threads = if PARALLEL { 4 } else { 1 };
        let size = self.frontier.len();
        let begin = size * lane / threads;
        let end = size * (lane + 1) / threads;
        let mut work = 0;
        for &u in &self.frontier[begin..end] {
            for &v in g.adjacent(u as usize) {
                if self.claim::<PARALLEL>(v as usize) {
                    batch.found.push(v);
                    work += g.degree(v as usize);
                }
            }
        }
        batch.work = work;
    }

    fn bottom_up<const PARALLEL: bool>(&self, g: &Graph, lane: usize, batch: &mut Batch) {
        let threads = if PARALLEL { 4 } else { 1 };
        let size = g.len();
        let begin = size * lane / threads;
        let end = size * (lane + 1) / threads;
        for (offset, (mark, bounds)) in self.marks[begin..end]
            .iter()
            .zip(g.offsets[begin..=end].windows(2))
            .enumerate()
        {
            if mark.load(Relaxed) != 0 {
                continue;
            }
            let adj = &g.neighbors[bounds[0] as usize..bounds[1] as usize];
            for &u in adj {
                if self.bits[u as usize / 64] >> (u % 64) & 1 != 0 {
                    let claimed = if PARALLEL {
                        mark.compare_exchange(0, self.depth, Relaxed, Relaxed)
                            .is_ok()
                    } else {
                        mark.store(self.depth, Relaxed);
                        true
                    };
                    if claimed {
                        batch.found.push((begin + offset) as u32);
                    }
                    break;
                }
            }
        }
    }

    fn bfs_step<const PARALLEL: bool>(&self, g: &Graph, lane: usize, batch: &mut Batch) {
        batch.found.clear();
        batch.work = 0;
        if self.bottom {
            self.bottom_up::<PARALLEL>(g, lane, batch);
        } else {
            self.top_down::<PARALLEL>(g, lane, batch);
        }
    }
}

#[repr(align(64))]
struct Worker {
    job: SyncSender<(Arc<Level>, Batch)>,
    done: Receiver<Batch>,
}

impl Worker {
    fn start<'s>(scope: &'s thread::Scope<'s, '_>, g: &'s Graph, lane: usize) -> Result<Self, ()> {
        let (job, jobs) = sync_channel::<(Arc<Level>, Batch)>(1);
        let (results, done) = sync_channel(1);
        thread::Builder::new()
            .spawn_scoped(scope, move || {
                while let Ok((level, mut batch)) = jobs.recv() {
                    level.bfs_step::<true>(g, lane, &mut batch);
                    // Return exclusive access to the buffers before publishing completion.
                    drop(level);
                    if results.send(batch).is_err() {
                        break;
                    }
                }
            })
            .map_err(|_| ())?;
        Ok(Self { job, done })
    }
}

fn bfs_walk<const PARALLEL: bool>(
    g: &Graph,
    root: u32,
    workers: &[Worker],
    out: &mut Vec<u8>,
) -> Result<(), ()> {
    let threads = if PARALLEL { 4 } else { 1 };
    let marks: Vec<_> = (0..g.len()).map(|_| AtomicU32::new(0)).collect();
    marks[root as usize].store(1, Relaxed);
    let mut frontier = Vec::with_capacity(g.len());
    frontier.push(root);
    // One allocation per root for the shared owner; no copies of the graph,
    // queue or bitmap are made when dispatching a new level.
    let mut level = Arc::new(Level {
        marks,
        frontier,
        bits: vec![0u64; g.len().div_ceil(64)],
        depth: 1,
        bottom: false,
    });
    let mut used_bits = false;
    let mut batches: Vec<Batch> = (0..threads)
        .map(|_| Batch {
            found: Vec::with_capacity(256),
            work: 0,
        })
        .collect();
    let mut histogram = Vec::new();
    let mut remaining = g.neighbors.len();
    let mut scout = g.degree(root as usize);
    let mut visited = 0;
    while !level.frontier.is_empty() {
        let current = Arc::get_mut(&mut level).ok_or(())?;
        let previous = current.frontier.len();
        histogram.push(previous as u32);
        visited += previous;
        if scout > remaining / 15 {
            current.bottom = true;
        }
        if current.bottom {
            if used_bits {
                current.bits.fill(0);
            }
            used_bits = true;
            for &v in &current.frontier {
                current.bits[v as usize / 64] |= 1u64 << (v % 64);
            }
        } else {
            remaining -= scout;
        }
        current.depth += 1;
        if PARALLEL {
            let mut drain = batches.drain(..);
            let mut local = drain.next().ok_or(())?;
            for (worker, batch) in workers.iter().zip(drain) {
                worker
                    .job
                    .send((Arc::clone(&level), batch))
                    .map_err(|_| ())?;
            }
            level.bfs_step::<true>(g, 0, &mut local);
            batches.push(local);
            for worker in workers {
                batches.push(worker.done.recv().map_err(|_| ())?);
            }
        } else {
            level.bfs_step::<false>(g, 0, &mut batches[0]);
        }
        let current = Arc::get_mut(&mut level).ok_or(())?;
        current.frontier.clear();
        scout = 0;
        for batch in &batches {
            current.frontier.extend_from_slice(&batch.found);
            scout += batch.work;
        }
        if current.bottom
            && current.frontier.len() < previous
            && current.frontier.len() <= g.len() / 18
        {
            current.bottom = false;
            scout = 1;
        }
    }
    out.extend_from_slice(&root.to_le_bytes());
    out.extend_from_slice(&((g.len() - visited) as u32).to_le_bytes());
    out.extend_from_slice(&(histogram.len() as u32).to_le_bytes());
    for count in histogram {
        out.extend_from_slice(&count.to_le_bytes());
    }
    Ok(())
}

pub fn run(mode: &str, input: &[u8]) -> Result<Vec<u8>, ()> {
    let (parallel, repeats) = match mode {
        "decode" => (false, 0),
        "1t" => (false, 1),
        "4t" => (true, 1),
        "1tx8" => (false, 8),
        "4tx8" => (true, 8),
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
    let offsets: Vec<u32> = input[4 * (4 + k)..4 * (5 + k + n)]
        .chunks_exact(4)
        .map(|b| u32::from_le_bytes(b.try_into().unwrap()))
        .collect();
    if offsets[0] != 0
        || offsets[n] as usize != m
        || offsets.windows(2).any(|w| w[1] < w[0])
    {
        return Err(());
    }
    let neighbors: Vec<u32> = input[4 * (5 + k + n)..]
        .chunks_exact(4)
        .map(|b| u32::from_le_bytes(b.try_into().unwrap()))
        .collect();
    if neighbors.iter().any(|&v| v as usize >= n) {
        return Err(());
    }
    let g = Graph { offsets, neighbors };
    if repeats == 0 {
        return Ok(input[..16].to_vec());
    }
    let mut out = Vec::new();
    if parallel {
        thread::scope(|scope| {
            let mut workers = Vec::with_capacity(3);
            for lane in 1..4 {
                workers.push(Worker::start(scope, &g, lane)?);
            }
            for _ in 0..repeats {
                for i in 0..k {
                    bfs_walk::<true>(&g, word(4 + i), &workers, &mut out)?;
                }
            }
            // Dropping the job senders closes the workers; scope joins them.
            Ok(out)
        })
    } else {
        for _ in 0..repeats {
            for i in 0..k {
                bfs_walk::<false>(&g, word(4 + i), &[], &mut out)?;
            }
        }
        Ok(out)
    }
}
