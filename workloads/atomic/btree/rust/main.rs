#![forbid(unsafe_code)]

const B: usize = 32;
const INITIAL: u64 = 0xcbf29ce484222325;
trait Key: Copy + Default + Ord {
    fn from_rank(rank: u64) -> Self;
}

impl Key for u64 {
    fn from_rank(rank: u64) -> Self {
        (rank << 32) | ((rank * 0x9e3779b1) & 0xffffffff)
    }
}

impl Key for (u64, u64) {
    fn from_rank(rank: u64) -> Self {
        let suffix = rank * 0x9e3779b1;
        (rank >> 8, ((rank & 255) << 56) | (suffix & 0x00ffffffffffffff))
    }
}

fn fold(h: u64, v: u64) -> u64 {
    (h ^ v).wrapping_mul(0x100000001b3)
}

#[derive(Default)]
struct Page<K> {
    count: usize,
    next: usize,
    keys: [K; B],
    values: [u64; B],
}

impl<K: Key> Page<K> {
    fn insert_at(&mut self, i: usize, k: K, v: u64) {
        self.keys.copy_within(i..self.count, i + 1);
        self.values.copy_within(i..self.count, i + 1);
        self.keys[i] = k;
        self.values[i] = v;
        self.count += 1;
    }

    fn remove_at(&mut self, i: usize) {
        self.keys.copy_within(i + 1..self.count, i);
        self.values.copy_within(i + 1..self.count, i);
        self.count -= 1;
    }

    // Internal keys are subtree minima; a leaf returns its lower bound.
    fn btree_find(&self, k: K, branch: bool) -> usize {
        let (mut lo, mut hi) = (0, self.count);
        while lo < hi {
            let mid = (lo + hi) / 2;
            let q = self.keys[mid];
            let advance = if branch { q <= k } else { q < k };
            if advance {
                lo = mid + 1;
            } else {
                hi = mid;
            }
        }
        if branch { lo.saturating_sub(1) } else { lo }
    }
}

struct Tree<K> {
    pages: Vec<Page<K>>,
    root: usize,
    height: usize,
    free_head: usize,
    cursor: usize,
}

impl<K: Key> Tree<K> {
    fn new(limit: usize) -> Self {
        let mut pages = Vec::with_capacity(limit / 15 + 18);
        pages.push(Page::default()); // null page ID
        Self { pages, root: 0, height: 0, free_head: 0, cursor: 1 }
    }

    fn reset(&mut self) {
        self.cursor = 1;
        self.height = 0;
        self.free_head = 0;
        self.root = self.allocate();
    }

    fn allocate(&mut self) -> usize {
        let p = if self.free_head != 0 {
            let p = self.free_head;
            self.free_head = self.pages[p].next;
            p
        } else {
            let p = self.cursor;
            self.cursor += 1;
            if p == self.pages.len() {
                self.pages.push(Page::default());
            }
            p
        };
        self.pages[p].count = 0;
        self.pages[p].next = 0;
        p
    }

    fn recycle(&mut self, p: usize) {
        self.pages[p].next = self.free_head;
        self.free_head = p;
    }

    fn split(&mut self, p: usize) -> usize {
        let r = self.allocate();
        let [left, right] = self.pages.get_disjoint_mut([p, r]).unwrap();
        right.keys[..B / 2].copy_from_slice(&left.keys[B / 2..]);
        right.values[..B / 2].copy_from_slice(&left.values[B / 2..]);
        left.count = B / 2;
        right.count = B / 2;
        right.next = left.next;
        left.next = r;
        r
    }

    fn leaf(&self, k: K) -> usize {
        let mut p = self.root;
        for _ in 0..self.height {
            let page = &self.pages[p];
            p = page.values[page.btree_find(k, true)] as usize;
        }
        p
    }

    fn get(&self, k: K) -> u64 {
        let page = &self.pages[self.leaf(k)];
        let i = page.btree_find(k, false);
        if i < page.count && page.keys[i] == k {
            page.values[i]
        } else {
            0
        }
    }

    fn btree_put(&mut self, k: K, v: u64) -> u64 {
        if self.pages[self.root].count == B {
            let old = self.root;
            let first = self.pages[old].keys[0];
            self.root = self.allocate();
            self.pages[self.root].insert_at(0, first, old as u64);
            self.height += 1;
        }
        let mut p = self.root;
        for _ in 0..self.height {
            let i = self.pages[p].btree_find(k, true);
            let mut child = self.pages[p].values[i] as usize;
            if self.pages[child].count == B {
                let r = self.split(child);
                let pivot = self.pages[r].keys[0];
                self.pages[p].insert_at(i + 1, pivot, r as u64);
                if k >= pivot {
                    child = r;
                }
            }
            if i == 0 && k < self.pages[p].keys[0] {
                self.pages[p].keys[0] = k;
            }
            p = child;
        }
        let page = &mut self.pages[p];
        let i = page.btree_find(k, false);
        if i < page.count && page.keys[i] == k {
            return std::mem::replace(&mut page.values[i], v);
        }
        page.insert_at(i, k, v);
        0
    }

    fn rebalance(&mut self, parent: usize, i: usize) {
        let j = i.saturating_sub(1);
        let l = self.pages[parent].values[j] as usize;
        let r = self.pages[parent].values[j + 1] as usize;
        let [left, right, branch] = self.pages.get_disjoint_mut([l, r, parent]).unwrap();
        if left.count + right.count >= B {
            if i == 0 {
                left.insert_at(left.count, right.keys[0], right.values[0]);
                right.remove_at(0);
            } else {
                left.count -= 1;
                right.insert_at(0, left.keys[left.count], left.values[left.count]);
            }
            branch.keys[j + 1] = right.keys[0];
            branch.keys[j] = left.keys[0];
        } else {
            let end = left.count + right.count;
            left.keys[left.count..end].copy_from_slice(&right.keys[..right.count]);
            left.values[left.count..end].copy_from_slice(&right.values[..right.count]);
            left.count = end;
            left.next = right.next;
            branch.keys[j] = left.keys[0];
            branch.remove_at(j + 1);
            self.recycle(r);
        }
    }

    fn erase(&mut self, k: K) -> u64 {
        let mut path = [(0usize, 0usize); 8];
        let mut p = self.root;
        for step in &mut path[..self.height] {
            let page = &self.pages[p];
            let i = page.btree_find(k, true);
            *step = (p, i);
            p = page.values[i] as usize;
        }
        let page = &mut self.pages[p];
        let i = page.btree_find(k, false);
        if i == page.count || page.keys[i] != k {
            return 0;
        }
        let old = page.values[i];
        page.remove_at(i);
        for &(parent, pos) in path[..self.height].iter().rev() {
            if self.pages[p].count < B / 2 {
                self.rebalance(parent, pos);
            } else {
                let first = self.pages[p].keys[0];
                if self.pages[parent].keys[pos] == first {
                    break;
                }
                self.pages[parent].keys[pos] = first;
                if pos != 0 {
                    break;
                }
            }
            p = parent;
        }
        if self.height != 0 && self.pages[self.root].count == 1 {
            let old_root = self.root;
            self.root = self.pages[old_root].values[0] as usize;
            self.recycle(old_root);
            self.height -= 1;
        }
        old
    }

    fn scan(&self, k: K, mut limit: usize) -> u64 {
        let mut p = self.leaf(k);
        let mut i = self.pages[p].btree_find(k, false);
        let mut h = INITIAL;
        while p != 0 && limit != 0 {
            let page = &self.pages[p];
            let end = page.count.min(i + limit);
            for &v in &page.values[i..end] {
                h = fold(h, v);
            }
            limit -= end - i;
            p = page.next;
            i = 0;
        }
        h
    }
}

pub fn run(mode: &str, input: &[u8]) -> Result<Vec<u8>, ()> {
    match mode {
        "u64" => replay::<u64>(input),
        "key16" => replay::<(u64, u64)>(input),
        _ => Err(()),
    }
}

fn replay<K: Key>(input: &[u8]) -> Result<Vec<u8>, ()> {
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
    let mut tree = Tree::<K>::new(limit);
    let mut out = Vec::with_capacity(56);
    for order in 0..2 {
        tree.reset();
        for i in 0..n {
            let rank = if order == 0 { i } else { word(6 + i) };
            if rank >= n || tree.btree_put(K::from_rank(rank as u64), rank as u64 + 1) != 0 {
                return Err(());
            }
        }
        out.extend_from_slice(&tree.scan(K::from_rank(0), limit).to_le_bytes());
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
            let k = K::from_rank(rank as u64);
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
    out.extend_from_slice(&tree.scan(K::from_rank(0), limit).to_le_bytes());
    Ok(out)
}
