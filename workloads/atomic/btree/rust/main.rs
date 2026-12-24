#![forbid(unsafe_code)]

const B: usize = 32;
const INITIAL: u64 = 0xcbf29ce484222325;
type Key = (u64, u64);

fn fold(h: u64, v: u64) -> u64 {
    (h ^ v).wrapping_mul(0x100000001b3)
}

struct Tree {
    width: usize,
    stride: usize,
    a: Vec<u64>,
    root: usize,
    height: usize,
    free_head: usize,
    cursor: usize,
}

impl Tree {
    fn new(width: usize, limit: usize) -> Self {
        let stride = 2 + B * (width + 1);
        Self {
            width,
            stride,
            a: vec![0; (limit / 15 + 18) * stride],
            root: 0,
            height: 0,
            free_head: 0,
            cursor: stride,
        }
    }

    fn make_key(&self, rank: u64) -> Key {
        let suffix = rank * 0x9e3779b1;
        if self.width == 1 {
            ((rank << 32) | (suffix & 0xffffffff), 0)
        } else {
            (
                rank >> 8,
                ((rank & 255) << 56) | (suffix & 0x00ffffffffffffff),
            )
        }
    }

    fn reset(&mut self) {
        self.cursor = self.stride;
        self.height = 0;
        self.free_head = 0;
        self.root = self.allocate();
    }

    fn allocate(&mut self) -> usize {
        let p = if self.free_head != 0 {
            let p = self.free_head;
            self.free_head = self.a[p + 1] as usize;
            p
        } else {
            let p = self.cursor;
            self.cursor += self.stride;
            p
        };
        self.a[p] = 0;
        self.a[p + 1] = 0;
        p
    }

    fn recycle(&mut self, p: usize) {
        self.a[p + 1] = self.free_head as u64;
        self.free_head = p;
    }

    fn key(&self, p: usize, i: usize) -> Key {
        let k = p + 2 + self.width * i;
        (self.a[k], if self.width == 2 { self.a[k + 1] } else { 0 })
    }

    fn set_key(&mut self, p: usize, i: usize, k: Key) {
        let at = p + 2 + self.width * i;
        self.a[at] = k.0;
        if self.width == 2 {
            self.a[at + 1] = k.1;
        }
    }

    fn value(&self, p: usize, i: usize) -> u64 {
        self.a[p + self.stride - B + i]
    }

    fn copy(&mut self, dst: usize, i: usize, src: usize, j: usize) {
        self.set_key(dst, i, self.key(src, j));
        self.a[dst + self.stride - B + i] = self.value(src, j);
    }

    fn insert_at(&mut self, p: usize, i: usize, k: Key, v: u64) {
        for j in (i + 1..=self.a[p] as usize).rev() {
            self.copy(p, j, p, j - 1);
        }
        self.set_key(p, i, k);
        self.a[p + self.stride - B + i] = v;
        self.a[p] += 1;
    }

    fn remove_at(&mut self, p: usize, i: usize) {
        self.a[p] -= 1;
        for j in i..self.a[p] as usize {
            self.copy(p, j, p, j + 1);
        }
    }

    fn split(&mut self, p: usize) -> usize {
        let r = self.allocate();
        for j in 0..B / 2 {
            self.copy(r, j, p, B / 2 + j);
        }
        self.a[p] = (B / 2) as u64;
        self.a[r] = (B / 2) as u64;
        self.a[r + 1] = self.a[p + 1];
        self.a[p + 1] = r as u64;
        r
    }

    // Branches contain the minimum key of every child. Leaves use lower_bound.
    fn btree_find(&self, p: usize, k: Key, branch: bool) -> usize {
        let (mut lo, mut hi) = (0, self.a[p] as usize);
        while lo < hi {
            let m = (lo + hi) / 2;
            let q = self.key(p, m);
            let advance = if branch { q <= k } else { q < k };
            if advance {
                lo = m + 1;
            } else {
                hi = m;
            }
        }
        if branch && lo > 0 {
            lo - 1
        } else {
            lo
        }
    }

    fn leaf(&self, k: Key) -> usize {
        let mut p = self.root;
        for _ in 0..self.height {
            p = self.value(p, self.btree_find(p, k, true)) as usize;
        }
        p
    }

    fn get(&self, k: Key) -> u64 {
        let p = self.leaf(k);
        let i = self.btree_find(p, k, false);
        if i < self.a[p] as usize && self.key(p, i) == k {
            self.value(p, i)
        } else {
            0
        }
    }

    fn btree_put(&mut self, k: Key, v: u64) -> u64 {
        if self.a[self.root] as usize == B {
            let old = self.root;
            self.root = self.allocate();
            self.insert_at(self.root, 0, self.key(old, 0), old as u64);
            self.height += 1;
        }
        let mut p = self.root;
        for _ in 0..self.height {
            let i = self.btree_find(p, k, true);
            let mut child = self.value(p, i) as usize;
            if self.a[child] as usize == B {
                let r = self.split(child);
                let pivot = self.key(r, 0);
                self.insert_at(p, i + 1, pivot, r as u64);
                if k >= pivot {
                    child = r;
                }
            }
            if i == 0 && k < self.key(p, 0) {
                self.set_key(p, 0, k);
            }
            p = child;
        }
        let i = self.btree_find(p, k, false);
        if i < self.a[p] as usize && self.key(p, i) == k {
            let old = self.value(p, i);
            self.a[p + self.stride - B + i] = v;
            return old;
        }
        self.insert_at(p, i, k, v);
        0
    }

    fn rebalance(&mut self, parent: usize, i: usize) {
        let j = i.saturating_sub(1);
        let l = self.value(parent, j) as usize;
        let r = self.value(parent, j + 1) as usize;
        if self.a[l] + self.a[r] >= B as u64 {
            if i == 0 {
                self.insert_at(l, self.a[l] as usize, self.key(r, 0), self.value(r, 0));
                self.remove_at(r, 0);
            } else {
                self.a[l] -= 1;
                let last = self.a[l] as usize;
                self.insert_at(r, 0, self.key(l, last), self.value(l, last));
            }
            self.set_key(parent, j + 1, self.key(r, 0));
        } else {
            let first = self.a[l] as usize;
            for t in 0..self.a[r] as usize {
                self.copy(l, first + t, r, t);
            }
            self.a[l] += self.a[r];
            self.a[l + 1] = self.a[r + 1];
            self.recycle(r);
            self.remove_at(parent, j + 1);
        }
        self.set_key(parent, j, self.key(l, 0));
    }

    fn erase(&mut self, k: Key) -> u64 {
        let mut path = [(0usize, 0usize); 8];
        let mut p = self.root;
        for step in &mut path[..self.height] {
            let i = self.btree_find(p, k, true);
            *step = (p, i);
            p = self.value(p, i) as usize;
        }
        let i = self.btree_find(p, k, false);
        if i == self.a[p] as usize || self.key(p, i) != k {
            return 0;
        }
        let old = self.value(p, i);
        self.remove_at(p, i);
        for &(parent, pos) in path[..self.height].iter().rev() {
            if self.a[p] < (B / 2) as u64 {
                self.rebalance(parent, pos);
            } else {
                if self.key(parent, pos) == self.key(p, 0) {
                    break;
                }
                self.set_key(parent, pos, self.key(p, 0));
                if pos != 0 {
                    break;
                }
            }
            p = parent;
        }
        if self.height != 0 && self.a[self.root] == 1 {
            let old_root = self.root;
            self.root = self.value(old_root, 0) as usize;
            self.recycle(old_root);
            self.height -= 1;
        }
        old
    }

    fn scan(&self, k: Key, mut limit: usize) -> u64 {
        let mut p = self.leaf(k);
        let mut i = self.btree_find(p, k, false);
        let mut h = INITIAL;
        while p != 0 && limit != 0 {
            while i < self.a[p] as usize && limit != 0 {
                h = fold(h, self.value(p, i));
                i += 1;
                limit -= 1;
            }
            p = self.a[p + 1] as usize;
            i = 0;
        }
        h
    }
}

pub fn run(mode: &str, input: &[u8]) -> Result<Vec<u8>, ()> {
    let width = match mode {
        "u64" => 1,
        "key16" => 2,
        _ => return Err(()),
    };
    if input.len() < 24 || &input[..4] != b"BT32" {
        return Err(());
    }
    let word = |i: usize| u32::from_le_bytes(input[4 * i..4 * i + 4].try_into().unwrap()) as usize;
    let n = word(1);
    let counts = [word(2), word(3), word(4), word(5)];
    if n == 0
        || n > 10_000_000
        || counts[2] > 1_000_000
        || input.len() != 4 * (6 + n + counts.iter().sum::<usize>())
    {
        return Err(());
    }
    let limit = n + counts[2];
    let mut tree = Tree::new(width, limit);
    let mut out = Vec::with_capacity(56);
    for order in 0..2 {
        tree.reset();
        for i in 0..n {
            let rank = if order == 0 { i } else { word(6 + i) };
            if rank >= n || tree.btree_put(tree.make_key(rank as u64), rank as u64 + 1) != 0 {
                return Err(());
            }
        }
        out.extend_from_slice(&tree.scan(tree.make_key(0), limit).to_le_bytes());
    }
    let mut index = n;
    for count in counts {
        let mut h = INITIAL;
        for _ in 0..count {
            let op = word(6 + index);
            let rank = op & 0x0fffffff;
            if rank >= limit {
                return Err(());
            }
            let k = tree.make_key(rank as u64);
            let old = match op >> 28 {
                0 => tree.get(k),
                1 => tree.btree_put(k, ((index as u64 + 1) << 32) | (rank as u64 + 1)),
                2 => tree.scan(k, 100),
                3 => tree.erase(k),
                _ => return Err(()),
            };
            h = fold(h, old);
            index += 1;
        }
        out.extend_from_slice(&h.to_le_bytes());
    }
    out.extend_from_slice(&tree.scan(tree.make_key(0), limit).to_le_bytes());
    Ok(out)
}
