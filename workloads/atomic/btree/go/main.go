package btree

import (
	"bench/input"
	"encoding/binary"
)

const width = 32
const initial uint64 = 0xcbf29ce484222325

func fold(h, v uint64) uint64 { return (h ^ v) * 0x100000001b3 }

type key8 uint64
type key16 struct{ hi, lo uint64 }

func narrow(r uint64) key8        { return key8(r<<32 | uint64(uint32(r*0x9e3779b1))) }
func wide(r uint64) key16         { return key16{r >> 8, r<<56 | (r*0x9e3779b1)&0x00ffffffffffffff} }
func (k key8) less(v key8) bool   { return k < v }
func (k key16) less(v key16) bool { return k.hi < v.hi || k.hi == v.hi && k.lo < v.lo }

type key[K any] interface {
	comparable
	less(K) bool
}
type page[K key[K]] struct {
	n, next int
	keys    [width]K
	values  [width]uint64
}
type tree[K key[K]] struct {
	pages                      []page[K]
	root, height, free, cursor int
}

func (t *tree[K]) alloc() int {
	p := t.free
	if p != 0 {
		t.free = t.pages[p].next
	} else {
		p = t.cursor
		t.cursor++
	}
	t.pages[p].n, t.pages[p].next = 0, 0
	return p
}

func (t *tree[K]) recycle(p int) {
	t.pages[p].next = t.free
	t.free = p
}

func (p *page[K]) insert(i int, k K, v uint64) {
	copy(p.keys[i+1:], p.keys[i:p.n])
	copy(p.values[i+1:], p.values[i:p.n])
	p.keys[i], p.values[i] = k, v
	p.n++
}
func (p *page[K]) remove(i int) {
	copy(p.keys[i:], p.keys[i+1:p.n])
	copy(p.values[i:], p.values[i+1:p.n])
	p.n--
}

// Search lower bound in a leaf and rightmost qualifying minimum in a branch.
func (p *page[K]) find(k K, branch bool) int {
	lo, hi := 0, p.n
	for lo < hi {
		m := (lo + hi) / 2
		q := p.keys[m]
		if branch && !k.less(q) || !branch && q.less(k) {
			lo = m + 1
		} else {
			hi = m
		}
	}
	if branch && lo > 0 {
		return lo - 1
	}
	return lo
}
func (t *tree[K]) split(id int) int {
	r := t.alloc()
	a, b := &t.pages[id], &t.pages[r]
	copy(b.keys[:], a.keys[width/2:])
	copy(b.values[:], a.values[width/2:])
	a.n, b.n = width/2, width/2
	b.next, a.next = a.next, r
	return r
}
func (t *tree[K]) leaf(k K) *page[K] {
	p := &t.pages[t.root]
	for range t.height {
		p = &t.pages[p.values[p.find(k, true)]]
	}
	return p
}
func (t *tree[K]) get(k K) uint64 {
	p := t.leaf(k)
	i := p.find(k, false)
	if i < p.n && p.keys[i] == k {
		return p.values[i]
	}
	return 0
}
func (t *tree[K]) put(k K, v uint64) uint64 {
	if t.pages[t.root].n == width {
		old := t.root
		t.root = t.alloc()
		t.pages[t.root].insert(0, t.pages[old].keys[0], uint64(old))
		t.height++
	}
	p := &t.pages[t.root]
	for range t.height {
		i := p.find(k, true)
		child := int(p.values[i])
		if t.pages[child].n == width {
			r := t.split(child)
			pivot := t.pages[r].keys[0]
			p.insert(i+1, pivot, uint64(r))
			if !k.less(pivot) {
				child = r
			}
		}
		if i == 0 && k.less(p.keys[0]) {
			p.keys[0] = k
		}
		p = &t.pages[child]
	}
	i := p.find(k, false)
	if i < p.n && p.keys[i] == k {
		old := p.values[i]
		p.values[i] = v
		return old
	}
	p.insert(i, k, v)
	return 0
}

func (t *tree[K]) rebalance(parent *page[K], i int) {
	j := max(0, i-1)
	right := int(parent.values[j+1])
	a, b := &t.pages[parent.values[j]], &t.pages[right]
	if a.n+b.n >= width {
		if i == 0 {
			a.insert(a.n, b.keys[0], b.values[0])
			b.remove(0)
		} else {
			a.n--
			b.insert(0, a.keys[a.n], a.values[a.n])
		}
		parent.keys[j+1] = b.keys[0]
	} else {
		copy(a.keys[a.n:], b.keys[:b.n])
		copy(a.values[a.n:], b.values[:b.n])
		a.n += b.n
		a.next = b.next
		t.recycle(right)
		parent.remove(j + 1)
	}
	parent.keys[j] = a.keys[0]
}
func (t *tree[K]) erase(k K) uint64 {
	var path [8]*page[K]
	var slots [8]int
	p := &t.pages[t.root]
	for d := range t.height {
		i := p.find(k, true)
		path[d], slots[d] = p, i
		p = &t.pages[p.values[i]]
	}
	i := p.find(k, false)
	if i == p.n || p.keys[i] != k {
		return 0
	}
	old := p.values[i]
	p.remove(i)
	for d := t.height - 1; d >= 0; d-- {
		parent, index := path[d], slots[d]
		if p.n < width/2 {
			t.rebalance(parent, index)
		} else {
			if parent.keys[index] == p.keys[0] {
				break
			}
			parent.keys[index] = p.keys[0]
			if index != 0 {
				break
			}
		}
		p = parent
	}
	if t.height != 0 && t.pages[t.root].n == 1 {
		oldRoot := t.root
		t.root = int(t.pages[oldRoot].values[0])
		t.recycle(oldRoot)
		t.height--
	}
	return old
}
func (t *tree[K]) scan(k K, n int) uint64 {
	h := initial
	p := t.leaf(k)
	i := p.find(k, false)
	for {
		stop := min(p.n, i+n)
		for _, v := range p.values[i:stop] {
			h = fold(h, v)
		}
		n -= stop - i
		if n == 0 || p.next == 0 {
			return h
		}
		p = &t.pages[p.next]
		i = 0
	}
}

func replay[K key[K]](data []byte, makeKey func(uint64) K) []byte {
	word := func(i int) int { return int(binary.LittleEndian.Uint32(data[i*4:])) }
	input.Require(len(data) >= 24 && word(0) == 0x32335442)
	n, c, a, e, m := word(1), word(2), word(3), word(4), word(5)
	input.Require(n > 0 && n <= 10000000 && e <= 1000000 && len(data) == 4*(6+n+c+a+e+m))
	limit := n + e
	t := tree[K]{pages: make([]page[K], limit/15+18)}
	out := make([]byte, 0, 56)
	for pass := range 2 {
		t.cursor, t.height, t.free = 1, 0, 0
		t.root = t.alloc()
		for i := range n {
			rank := i
			if pass == 1 {
				rank = word(i + 6)
			}
			input.Require(rank < n && t.put(makeKey(uint64(rank)), uint64(rank+1)) == 0)
		}
		out = binary.LittleEndian.AppendUint64(out, t.scan(makeKey(0), limit))
	}
	index := n
	for _, count := range [...]int{c, a, e, m} {
		h := initial
		for range count {
			op := word(6 + index)
			rank := op & 0x0fffffff
			input.Require(rank < limit)
			k := makeKey(uint64(rank))
			var prev uint64
			switch op >> 28 {
			case 0:
				prev = t.get(k)
			case 1:
				prev = t.put(k, uint64(index+1)<<32|uint64(rank+1))
			case 2:
				prev = t.scan(k, 100)
			case 3:
				prev = t.erase(k)
			default:
				panic(input.Invalid{})
			}
			h = fold(h, prev)
			index++
		}
		out = binary.LittleEndian.AppendUint64(out, h)
	}
	return binary.LittleEndian.AppendUint64(out, t.scan(makeKey(0), limit))
}

func Run(mode string, data []byte) []byte {
	switch mode {
	case "u64":
		return replay(data, narrow)
	case "key16":
		return replay(data, wide)
	default:
		panic(input.Invalid{})
	}
}
