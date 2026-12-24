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
    threads: usize,
}

struct Batch {
    found: Vec<u32>,
    work: usize,
}

impl Level {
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

    fn bfs_step(&self, g: &Graph, lane: usize) -> Batch {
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
}

struct Worker {
    job: SyncSender<Arc<Level>>,
    done: Receiver<Batch>,
}

impl Worker {
    fn start<'s>(scope: &'s thread::Scope<'s, '_>, g: &'s Graph, lane: usize) -> Result<Self, ()> {
        let (job, jobs) = sync_channel::<Arc<Level>>(1);
        let (results, done) = sync_channel(1);
        thread::Builder::new()
            .spawn_scoped(scope, move || {
                while let Ok(level) = jobs.recv() {
                    let batch = level.bfs_step(g, lane);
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

fn bfs_walk(g: &Graph, root: u32, workers: &[Worker], out: &mut Vec<u8>) -> Result<(), ()> {
    let marks: Vec<_> = (0..g.len()).map(|_| AtomicU32::new(0)).collect();
    marks[root as usize].store(1, Relaxed);
    let mut frontier = Vec::with_capacity(g.len());
    frontier.push(root);
    // One allocation per root for the shared owner; no copies of the graph,
    // queue or bitmap are made when dispatching a new level.
    let mut level = Arc::new(Level {
        marks,
        frontier,
        bits: Vec::with_capacity(g.len().div_ceil(64)),
        depth: 1,
        bottom: false,
        threads: workers.len() + 1,
    });
    let mut batches = Vec::with_capacity(level.threads);
    let mut histogram = Vec::new();
    let mut remaining = g.neighbors.len();
    let mut scout = g.adjacent(root as usize).len();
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
            current.bits.clear();
            current.bits.resize(g.len().div_ceil(64), 0);
            for &v in &current.frontier {
                current.bits[v as usize / 64] |= 1u64 << (v % 64);
            }
        } else {
            remaining -= scout;
        }
        current.depth += 1;
        for worker in workers {
            worker.job.send(Arc::clone(&level)).map_err(|_| ())?;
        }
        batches.push(level.bfs_step(g, 0));
        for worker in workers {
            batches.push(worker.done.recv().map_err(|_| ())?);
        }
        let current = Arc::get_mut(&mut level).ok_or(())?;
        current.frontier.clear();
        scout = 0;
        for batch in batches.drain(..) {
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
    let (threads, repeats) = match mode {
        "decode" => (1, 0),
        "1t" => (1, 1),
        "4t" => (4, 1),
        "1tx8" => (1, 8),
        "4tx8" => (4, 8),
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
    if repeats == 0 {
        return Ok(input[..16].to_vec());
    }
    thread::scope(|scope| {
        let mut workers = Vec::with_capacity(threads - 1);
        for lane in 1..threads {
            workers.push(Worker::start(scope, &g, lane)?);
        }
        let mut out = Vec::new();
        for _ in 0..repeats {
            for i in 0..k {
                bfs_walk(&g, word(4 + i), &workers, &mut out)?;
            }
        }
        // Dropping the job senders closes the workers; scope joins them.
        Ok(out)
    })
}
