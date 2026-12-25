#![forbid(unsafe_code)]

const B: usize = 32;
const INITIAL: u64 = 0xcbf29ce484222325;

trait Key: Copy + Default + Ord {
    fn from_rank(rank: u64) -> Self;
}

impl Key for u64 {
    #[inline(always)]
    fn from_rank(rank: u64) -> Self {
        (rank << 32) | ((rank.wrapping_mul(0x9e3779b1)) & 0xffffffff)
    }
}

impl Key for u128 {
    #[inline(always)]
    fn from_rank(rank: u64) -> Self {
        let suffix = rank.wrapping_mul(0x9e3779b1);
        let hi = rank >> 8;
        let lo = ((rank & 255) << 56) | (suffix & 0x00ffffffffffffff);
        ((hi as u128) << 64) | (lo as u128)
    }
}

#[inline(always)]
fn fold(h: u64, v: u64) -> u64 {
    (h ^ v).wrapping_mul(0x100000001b3)
}

#[repr(C, align(64))]
#[derive(Default)]
struct BranchPage<K> {
    keys: [K; B],
    children: [u32; B],
    count: u32,
}

#[repr(C, align(64))]
#[derive(Default)]
struct LeafPage<K> {
    keys: [K; B],
    values: [u64; B],
    count: u32,
    next: u32,
}

impl<K: Key> BranchPage<K> {
    #[inline]
    fn insert_at(&mut self, i: usize, k: K, child: u32) {
        let n = self.count as usize;
        assert!(i <= n && n < B);
        self.keys.copy_within(i..n, i + 1);
        self.children.copy_within(i..n, i + 1);
        self.keys[i] = k;
        self.children[i] = child;
        self.count = (n + 1) as u32;
    }

    #[inline]
    fn remove_at(&mut self, i: usize) {
        let n = self.count as usize;
        assert!(i < n && n <= B);
        self.keys.copy_within(i + 1..n, i);
        self.children.copy_within(i + 1..n, i);
        self.count = (n - 1) as u32;
    }

    // Internal keys are subtree minima: rightmost minimum <= k.
    #[inline(always)]
    fn find(&self, k: K) -> usize {
        let keys = &self.keys[..(self.count as usize).min(B)];
        let (mut lo, mut hi) = (0, keys.len());
        while lo < hi {
            let mid = (lo + hi) >> 1;
            if keys[mid] <= k {
                lo = mid + 1;
            } else {
                hi = mid;
            }
        }
        lo.saturating_sub(1)
    }
}

impl<K: Key> LeafPage<K> {
    #[inline]
    fn insert_at(&mut self, i: usize, k: K, v: u64) {
        let n = self.count as usize;
        assert!(i <= n && n < B);
        self.keys.copy_within(i..n, i + 1);
        self.values.copy_within(i..n, i + 1);
        self.keys[i] = k;
        self.values[i] = v;
        self.count = (n + 1) as u32;
    }

    #[inline]
    fn remove_at(&mut self, i: usize) {
        let n = self.count as usize;
        assert!(i < n && n <= B);
        self.keys.copy_within(i + 1..n, i);
        self.values.copy_within(i + 1..n, i);
        self.count = (n - 1) as u32;
    }

    // Leaf lower bound: first key >= k.
    #[inline(always)]
    fn find(&self, k: K) -> usize {
        let keys = &self.keys[..(self.count as usize).min(B)];
        let (mut lo, mut hi) = (0, keys.len());
        while lo < hi {
            let mid = (lo + hi) >> 1;
            if keys[mid] < k {
                lo = mid + 1;
            } else {
                hi = mid;
            }
        }
        lo
    }
}

struct Tree<K> {
    leaves: Vec<LeafPage<K>>,
    branches: Vec<BranchPage<K>>,
    root: u32,
    height: usize,
    leaf_free: u32,
    leaf_cursor: u32,
    branch_free: u32,
    branch_cursor: u32,
}

impl<K: Key> Tree<K> {
    fn new(limit: usize) -> Self {
        let mut leaves = Vec::with_capacity(limit / 16 + 10);
        leaves.push(LeafPage::default()); // null leaf ID
        let mut branches = Vec::with_capacity(limit / 224 + 18);
        branches.push(BranchPage::default()); // null branch ID
        Self {
            leaves,
            branches,
            root: 0,
            height: 0,
            leaf_free: 0,
            leaf_cursor: 1,
            branch_free: 0,
            branch_cursor: 1,
        }
    }

    fn reset(&mut self) {
        self.leaf_cursor = 1;
        self.branch_cursor = 1;
        self.leaf_free = 0;
        self.branch_free = 0;
        self.height = 0;
        self.root = self.alloc_leaf();
    }

    fn alloc_leaf(&mut self) -> u32 {
        let p = if self.leaf_free != 0 {
            let p = self.leaf_free;
            self.leaf_free = self.leaves[p as usize].next;
            p
        } else {
            let p = self.leaf_cursor;
            self.leaf_cursor += 1;
            if p as usize == self.leaves.len() {
                self.leaves.push(LeafPage::default());
            }
            p
        };
        let page = &mut self.leaves[p as usize];
        page.count = 0;
        page.next = 0;
        p
    }

    #[inline]
    fn recycle_leaf(&mut self, p: u32) {
        self.leaves[p as usize].next = self.leaf_free;
        self.leaf_free = p;
    }

    fn alloc_branch(&mut self) -> u32 {
        let p = if self.branch_free != 0 {
            let p = self.branch_free;
            self.branch_free = self.branches[p as usize].children[0];
            p
        } else {
            let p = self.branch_cursor;
            self.branch_cursor += 1;
            if p as usize == self.branches.len() {
                self.branches.push(BranchPage::default());
            }
            p
        };
        self.branches[p as usize].count = 0;
        p
    }

    #[inline]
    fn recycle_branch(&mut self, p: u32) {
        self.branches[p as usize].children[0] = self.branch_free;
        self.branch_free = p;
    }

    #[cold]
    fn split_leaf(&mut self, p: u32) -> u32 {
        let r = self.alloc_leaf();
        let [left, right] = self.leaves.get_disjoint_mut([p as usize, r as usize]).unwrap();
        right.keys[..B / 2].copy_from_slice(&left.keys[B / 2..]);
        right.values[..B / 2].copy_from_slice(&left.values[B / 2..]);
        left.count = (B / 2) as u32;
        right.count = (B / 2) as u32;
        right.next = left.next;
        left.next = r;
        r
    }

    #[cold]
    fn split_branch(&mut self, p: u32) -> u32 {
        let r = self.alloc_branch();
        let [left, right] = self.branches.get_disjoint_mut([p as usize, r as usize]).unwrap();
        right.keys[..B / 2].copy_from_slice(&left.keys[B / 2..]);
        right.children[..B / 2].copy_from_slice(&left.children[B / 2..]);
        left.count = (B / 2) as u32;
        right.count = (B / 2) as u32;
        r
    }

    #[inline]
    fn leaf(&self, k: K) -> u32 {
        let mut p = self.root;
        for _ in 0..self.height {
            let page = &self.branches[p as usize];
            p = page.children[page.find(k)];
        }
        p
    }

    fn get(&self, k: K) -> u64 {
        let page = &self.leaves[self.leaf(k) as usize];
        let i = page.find(k);
        if i < page.count as usize && page.keys[i] == k {
            page.values[i]
        } else {
            0
        }
    }

    fn btree_put(&mut self, k: K, v: u64) -> u64 {
        if self.height == 0 {
            if self.leaves[self.root as usize].count as usize == B {
                let old = self.root;
                let first = self.leaves[old as usize].keys[0];
                let new_root = self.alloc_branch();
                let b = &mut self.branches[new_root as usize];
                b.keys[0] = first;
                b.children[0] = old;
                b.count = 1;
                self.root = new_root;
                self.height = 1;
            }
        } else if self.branches[self.root as usize].count as usize == B {
            let old = self.root;
            let first = self.branches[old as usize].keys[0];
            let new_root = self.alloc_branch();
            let b = &mut self.branches[new_root as usize];
            b.keys[0] = first;
            b.children[0] = old;
            b.count = 1;
            self.root = new_root;
            self.height += 1;
        }

        let mut p = self.root;
        if self.height > 0 {
            for _ in 1..self.height {
                let parent = &mut self.branches[p as usize];
                let i = parent.find(k);
                if i == 0 && k < parent.keys[0] {
                    parent.keys[0] = k;
                }
                let mut child = parent.children[i];
                if self.branches[child as usize].count as usize == B {
                    let r = self.split_branch(child);
                    let pivot = self.branches[r as usize].keys[0];
                    self.branches[p as usize].insert_at(i + 1, pivot, r);
                    if k >= pivot {
                        child = r;
                    }
                }
                p = child;
            }
            let parent = &mut self.branches[p as usize];
            let i = parent.find(k);
            if i == 0 && k < parent.keys[0] {
                parent.keys[0] = k;
            }
            let mut child = parent.children[i];
            if self.leaves[child as usize].count as usize == B {
                let r = self.split_leaf(child);
                let pivot = self.leaves[r as usize].keys[0];
                self.branches[p as usize].insert_at(i + 1, pivot, r);
                if k >= pivot {
                    child = r;
                }
            }
            p = child;
        }

        let page = &mut self.leaves[p as usize];
        let i = page.find(k);
        if i < page.count as usize && page.keys[i] == k {
            return std::mem::replace(&mut page.values[i], v);
        }
        page.insert_at(i, k, v);
        0
    }

    fn rebalance_leaf(&mut self, parent: u32, i: usize) {
        let j = i.saturating_sub(1);
        let branch = &mut self.branches[parent as usize];
        let l = branch.children[j];
        let r = branch.children[j + 1];
        let [left, right] = self.leaves.get_disjoint_mut([l as usize, r as usize]).unwrap();
        if (left.count + right.count) as usize >= B {
            if i == 0 {
                left.insert_at(left.count as usize, right.keys[0], right.values[0]);
                right.remove_at(0);
            } else {
                left.count -= 1;
                let last = left.count as usize;
                right.insert_at(0, left.keys[last], left.values[last]);
            }
            branch.keys[j + 1] = right.keys[0];
            branch.keys[j] = left.keys[0];
        } else {
            let first = left.count as usize;
            let rcount = right.count as usize;
            let end = first + rcount;
            left.keys[first..end].copy_from_slice(&right.keys[..rcount]);
            left.values[first..end].copy_from_slice(&right.values[..rcount]);
            left.count = end as u32;
            left.next = right.next;
            branch.keys[j] = left.keys[0];
            branch.remove_at(j + 1);
            self.recycle_leaf(r);
        }
    }

    fn rebalance_branch(&mut self, parent: u32, i: usize) {
        let j = i.saturating_sub(1);
        let l = self.branches[parent as usize].children[j];
        let r = self.branches[parent as usize].children[j + 1];
        let [left, right, branch] = self
            .branches
            .get_disjoint_mut([l as usize, r as usize, parent as usize])
            .unwrap();
        if (left.count + right.count) as usize >= B {
            if i == 0 {
                left.insert_at(left.count as usize, right.keys[0], right.children[0]);
                right.remove_at(0);
            } else {
                left.count -= 1;
                let last = left.count as usize;
                right.insert_at(0, left.keys[last], left.children[last]);
            }
            branch.keys[j + 1] = right.keys[0];
            branch.keys[j] = left.keys[0];
        } else {
            let first = left.count as usize;
            let rcount = right.count as usize;
            let end = first + rcount;
            left.keys[first..end].copy_from_slice(&right.keys[..rcount]);
            left.children[first..end].copy_from_slice(&right.children[..rcount]);
            left.count = end as u32;
            branch.keys[j] = left.keys[0];
            branch.remove_at(j + 1);
            self.recycle_branch(r);
        }
    }

    fn erase(&mut self, k: K) -> u64 {
        let mut path = [(0u32, 0usize); 8];
        let mut p = self.root;
        for step in &mut path[..self.height] {
            let page = &self.branches[p as usize];
            let i = page.find(k);
            *step = (p, i);
            p = page.children[i];
        }
        let page = &mut self.leaves[p as usize];
        let i = page.find(k);
        if i == page.count as usize || page.keys[i] != k {
            return 0;
        }
        let old = page.values[i];
        page.remove_at(i);

        if self.height > 0 {
            let mut d = self.height - 1;
            let (parent, pos) = path[d];
            let mut climb = true;
            if (self.leaves[p as usize].count as usize) < B / 2 {
                self.rebalance_leaf(parent, pos);
            } else {
                let first = self.leaves[p as usize].keys[0];
                let branch = &mut self.branches[parent as usize];
                if branch.keys[pos] == first {
                    climb = false;
                } else {
                    branch.keys[pos] = first;
                    if pos != 0 {
                        climb = false;
                    }
                }
            }
            if climb {
                p = parent;
                while d > 0 {
                    d -= 1;
                    let (parent, pos) = path[d];
                    if (self.branches[p as usize].count as usize) < B / 2 {
                        self.rebalance_branch(parent, pos);
                    } else {
                        let first = self.branches[p as usize].keys[0];
                        let branch = &mut self.branches[parent as usize];
                        if branch.keys[pos] == first {
                            break;
                        }
                        branch.keys[pos] = first;
                        if pos != 0 {
                            break;
                        }
                    }
                    p = parent;
                }
            }
            if self.branches[self.root as usize].count == 1 {
                let old_root = self.root;
                self.root = self.branches[old_root as usize].children[0];
                self.recycle_branch(old_root);
                self.height -= 1;
            }
        }
        old
    }

    fn scan(&self, k: K, mut limit: usize) -> u64 {
        let mut p = self.leaf(k);
        let mut i = self.leaves[p as usize].find(k);
        let mut h = INITIAL;
        while p != 0 && limit != 0 {
            let page = &self.leaves[p as usize];
            let count = (page.count as usize).min(B);
            let take = (count - i).min(limit);
            for &v in &page.values[i..i + take] {
                h = fold(h, v);
            }
            limit -= take;
            p = page.next;
            i = 0;
        }
        h
    }
}

pub fn run(mode: &str, input: &[u8]) -> Result<Vec<u8>, ()> {
    match mode {
        "u64" => replay::<u64>(input),
        "key16" => replay::<u128>(input),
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
