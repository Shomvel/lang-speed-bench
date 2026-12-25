package bfs

import (
	"bench/input"
	"encoding/binary"
	"sync"
	"sync/atomic"
)

type graph struct{ offsets, neighbors []uint32 }

func (g *graph) degree(v uint32) int { return int(g.offsets[v+1] - g.offsets[v]) }

type batch struct {
	found []uint32
	work  int
}
type level struct {
	*graph
	marks    []atomic.Uint32
	frontier []uint32
	bits     []uint64
	depth    uint32
	bottom   bool
	lanes    int
}

func (l *level) claim(v uint32) bool {
	cell := &l.marks[v]
	if cell.Load() != 0 {
		return false
	}
	if l.lanes == 1 {
		cell.Store(l.depth)
		return true
	}
	return cell.CompareAndSwap(0, l.depth)
}

func (l *level) step(lane int) batch {
	size := len(l.frontier)
	if l.bottom {
		size = len(l.marks)
	}
	begin, end := size*lane/l.lanes, size*(lane+1)/l.lanes
	b := batch{found: make([]uint32, 0, 256)}
	if l.bottom {
		for v := begin; v < end; v++ {
			if l.marks[v].Load() != 0 {
				continue
			}
			for _, u := range l.neighbors[l.offsets[v]:l.offsets[v+1]] {
				if l.bits[u/64]&(1<<(u%64)) != 0 {
					if l.claim(uint32(v)) {
						b.found = append(b.found, uint32(v))
					}
					break
				}
			}
		}
	} else {
		for _, u := range l.frontier[begin:end] {
			for _, v := range l.neighbors[l.offsets[u]:l.offsets[u+1]] {
				if l.claim(v) {
					b.found = append(b.found, v)
					b.work += l.degree(v)
				}
			}
		}
	}
	return b
}

type worker struct {
	jobs    chan *level
	results chan batch
}

func (g *graph) walk(root uint32, helpers []worker, out []byte) []byte {
	n := len(g.offsets) - 1
	l := level{graph: g, marks: make([]atomic.Uint32, n), frontier: make([]uint32, 1, n),
		bits: make([]uint64, (n+63)/64), lanes: len(helpers) + 1}
	l.marks[root].Store(1)
	l.frontier[0] = root
	remaining, scout, visited := len(g.neighbors), g.degree(root), 0
	var hist []uint32

	for len(l.frontier) != 0 {
		previous := len(l.frontier)
		hist = append(hist, uint32(previous))
		visited += previous
		if scout > remaining/15 {
			l.bottom = true
		}
		if l.bottom {
			clear(l.bits)
			for _, v := range l.frontier {
				l.bits[v/64] |= 1 << (v % 64)
			}
		} else {
			remaining -= scout
		}
		l.depth = uint32(len(hist) + 1)
		var batches [4]batch
		for _, w := range helpers {
			w.jobs <- &l
		}
		batches[0] = l.step(0)
		for i, w := range helpers {
			batches[i+1] = <-w.results
		}
		// Every reader has joined; the shared queue can now be overwritten.
		l.frontier = l.frontier[:0]
		scout = 0
		for _, b := range batches[:l.lanes] {
			l.frontier = append(l.frontier, b.found...)
			scout += b.work
		}
		if l.bottom && len(l.frontier) < previous && len(l.frontier) <= n/18 {
			l.bottom = false
			scout = 1
		}
	}
	emit := binary.LittleEndian.AppendUint32
	out = emit(out, root)
	out = emit(out, uint32(n-visited))
	out = emit(out, uint32(len(hist)))
	for _, v := range hist {
		out = emit(out, v)
	}
	return out
}

func Run(mode string, data []byte) []byte {
	parallel := mode == "4t" || mode == "4tx8"
	input.Require(parallel || mode == "1t" || mode == "1tx8" || mode == "decode")
	word := func(i int) uint32 { return binary.LittleEndian.Uint32(data[4*i:]) }
	input.Require(len(data) >= 16 && word(0) == 0x31534642)
	n, m, k := int(word(1)), int(word(2)), int(word(3))
	input.Require(n > 0 && n <= 1<<22 && m <= 1<<28 && k > 0 && k <= 64 && len(data) == 4*(5+k+n+m))

	roots := make([]uint32, k)
	for i := range roots {
		roots[i] = word(4 + i)
		input.Require(int(roots[i]) < n)
	}
	g := graph{make([]uint32, n+1), make([]uint32, m)}
	for i := range g.offsets {
		x := word(4 + k + i)
		input.Require(int(x) <= m && (i == 0 && x == 0 || i > 0 && x >= g.offsets[i-1]))
		g.offsets[i] = x
	}
	input.Require(int(g.offsets[n]) == m)
	for i := range g.neighbors {
		v := word(5 + k + n + i)
		input.Require(int(v) < n)
		g.neighbors[i] = v
	}
	if mode == "decode" {
		return data[:16]
	}
	var helpers []worker
	var wg sync.WaitGroup
	if parallel {
		for lane := 1; lane < 4; lane++ {
			w := worker{make(chan *level), make(chan batch)}
			helpers = append(helpers, w)
			wg.Add(1)
			go func() {
				defer wg.Done()
				for job := range w.jobs {
					w.results <- job.step(lane)
				}
			}()
		}
	}
	passes := 1
	if mode == "1tx8" || mode == "4tx8" {
		passes = 8
	}
	var out []byte
	for range passes {
		for _, r := range roots {
			out = g.walk(r, helpers, out)
		}
	}
	for _, w := range helpers {
		close(w.jobs)
	}
	wg.Wait()
	return out
}
