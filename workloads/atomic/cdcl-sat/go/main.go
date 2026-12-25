package cdclsat

import "bench/input"

type reader struct {
	data []byte
	pos  int
}

func (r *reader) eat(c byte) bool {
	if r.pos == len(r.data) || r.data[r.pos] != c {
		return false
	}
	r.pos++
	return true
}
func (r *reader) skip() {
	for r.pos < len(r.data) {
		switch r.data[r.pos] {
		case ' ', '\t', '\r', '\n':
			r.pos++
		case 'c':
			for r.pos < len(r.data) && !r.eat('\n') {
				r.pos++
			}
		default:
			return
		}
	}
}
func (r *reader) number() uint32 {
	start := r.pos
	var x uint32
	for r.pos < len(r.data) {
		c := r.data[r.pos]
		if c < '0' || c > '9' {
			break
		}
		x = x*10 + uint32(c-'0')
		input.Require(x <= 1000000)
		r.pos++
	}
	input.Require(r.pos != start && (r.pos == len(r.data) || r.data[r.pos] <= ' '))
	return x
}

const none = ^uint32(0)

type solver struct {
	cursor, conflicts, originals, recent            uint32
	contradiction                                   bool
	arena, head, value, level, reason, stamp, phase []uint32
	heap, position, score, trail, limits, learned   []uint32
}

func newSolver(n uint32) *solver {
	vec := func() []uint32 { return make([]uint32, n) }
	s := &solver{arena: []uint32{0}, head: make([]uint32, 2*n), value: vec(), level: vec(), reason: vec(), stamp: vec(), phase: vec(), heap: vec(), position: vec(), score: vec()}
	for v := range n {
		s.heap[v], s.position[v] = v, v
	}
	return s
}
func (s *solver) higher(a, b uint32) bool {
	return s.score[a] > s.score[b] || s.score[a] == s.score[b] && a < b
}
func (s *solver) put(i, v uint32) { s.heap[i], s.position[v] = v, i }
func (s *solver) up(i, v uint32) {
	for i > 0 && s.higher(v, s.heap[(i-1)/2]) {
		s.put(i, s.heap[(i-1)/2])
		i = (i - 1) / 2
	}
	s.put(i, v)
}
func (s *solver) down(i, v uint32) {
	for j := i*2 + 1; j < uint32(len(s.heap)); j = i*2 + 1 {
		if j+1 < uint32(len(s.heap)) && s.higher(s.heap[j+1], s.heap[j]) {
			j++
		}
		if !s.higher(s.heap[j], v) {
			break
		}
		s.put(i, s.heap[j])
		i = j
	}
	s.put(i, v)
}
func (s *solver) decide() uint32 {
	for len(s.heap) > 0 {
		n := len(s.heap) - 1
		v, last := s.heap[0], s.heap[n]
		s.heap = s.heap[:n]
		s.position[v] = none
		if n > 0 {
			s.down(0, last)
		}
		if s.value[v] == 0 {
			return 2*v + s.phase[v]
		}
	}
	return none
}
func (s *solver) state(lit uint32) uint32 {
	x := s.value[lit/2]
	if x == 0 {
		return 0
	}
	if x == 1+lit%2 {
		return 1
	}
	return 2
}
func (s *solver) assign(lit, cause uint32) {
	v := lit / 2
	s.value[v] = 1 + lit%2
	s.phase[v] = lit % 2
	s.level[v] = uint32(len(s.limits))
	s.reason[v] = cause
	s.trail = append(s.trail, lit)
}
func (s *solver) rewind(depth uint32) {
	if uint32(len(s.limits)) <= depth {
		return
	}
	for uint32(len(s.trail)) > s.limits[depth] {
		n := len(s.trail) - 1
		v := s.trail[n] / 2
		s.trail = s.trail[:n]
		s.value[v] = 0
		if s.position[v] == none {
			s.heap = append(s.heap, v)
			s.up(uint32(len(s.heap)-1), v)
		}
	}
	s.cursor = uint32(len(s.trail))
	s.limits = s.limits[:depth]
}

// The arena stores length, two watch links and the literals of each clause.
func (s *solver) attach(off uint32) {
	for slot := range uint32(2) {
		lit := s.arena[off+3+slot]
		s.arena[off+1+slot] = s.head[lit]
		s.head[lit] = 2*off + slot
	}
}
func (s *solver) add(clause []uint32) uint32 {
	off := uint32(len(s.arena))
	s.arena = append(s.arena, uint32(len(clause)), 0, 0)
	s.arena = append(s.arena, clause...)
	if len(clause) >= 2 {
		s.attach(off)
	}
	return off
}

func (s *solver) propagate() uint32 {
	for s.cursor < uint32(len(s.trail)) {
		lit := s.trail[s.cursor] ^ 1
		s.cursor++
		watch, prev := s.head[lit], uint32(0)
		for watch != 0 {
			off, slot := watch/2, watch%2
			link, base := off+1+slot, off+3
			next, other := s.arena[link], s.arena[base+1-slot]
			state := s.state(other)
			if state != 1 {
				k, n := uint32(2), s.arena[off]
				for k < n && s.state(s.arena[base+k]) == 2 {
					k++
				}
				if k < n {
					fresh := s.arena[base+k]
					s.arena[base+slot], s.arena[base+k] = fresh, lit
					if prev == 0 {
						s.head[lit] = next
					} else {
						s.arena[prev] = next
					}
					s.arena[link] = s.head[fresh]
					s.head[fresh] = watch
					watch = next
					continue
				}
				if state == 2 {
					return off
				}
				s.assign(other, off)
			}
			prev, watch = link, next
		}
	}
	return 0
}

// Resolve in reverse trail order to the first unique implication point.
func (s *solver) analyze(off uint32) {
	s.conflicts++
	s.learned = append(s.learned[:0], 0)
	idx := len(s.trail)
	var count, back, pivot uint32
	for {
		for _, lit := range s.arena[off+3 : off+3+s.arena[off]] {
			v := lit / 2
			if s.level[v] == 0 || s.stamp[v] == s.conflicts {
				continue
			}
			s.stamp[v] = s.conflicts
			s.score[v] += 65536
			if s.position[v] != none {
				s.up(s.position[v], v)
			}
			if s.level[v] == uint32(len(s.limits)) {
				count++
				continue
			}
			s.learned = append(s.learned, lit)
			if s.level[v] > back {
				back = s.level[v]
				last := len(s.learned) - 1
				s.learned[1], s.learned[last] = lit, s.learned[1]
			}
		}
		for {
			idx--
			pivot = s.trail[idx]
			if s.stamp[pivot/2] == s.conflicts {
				break
			}
		}
		off = s.reason[pivot/2]
		count--
		if count == 0 {
			break
		}
	}
	s.learned[0] = pivot ^ 1
	s.rewind(back)
	s.assign(s.learned[0], s.add(s.learned))
	if s.conflicts%32 == 0 {
		for i := range s.score {
			s.score[i] >>= 1
		}
		for i := len(s.heap)/2 - 1; i >= 0; i-- {
			s.down(uint32(i), s.heap[i])
		}
	}
}
func (s *solver) restart() {
	s.rewind(0)
	if s.conflicts%512 == 384 {
		s.recent = uint32(len(s.arena))
	}
	if s.conflicts%512 != 0 {
		return
	}
	dst := s.originals
	for src := s.originals; src < uint32(len(s.arena)); {
		n := s.arena[src] + 3
		if n <= 6 || src >= s.recent {
			copy(s.arena[dst:], s.arena[src:src+n])
			dst += n
		}
		src += n
	}
	s.arena = s.arena[:dst]
	clear(s.head)
	for p := uint32(1); p < dst; p += s.arena[p] + 3 {
		if s.arena[p] >= 2 {
			s.attach(p)
		}
	}
	s.cursor = 0
}
func (s *solver) solve() bool {
	if s.contradiction {
		return false
	}
	for {
		if why := s.propagate(); why != 0 {
			if len(s.limits) == 0 {
				return false
			}
			s.analyze(why)
			if s.conflicts%128 == 0 {
				s.restart()
			}
		} else {
			lit := s.decide()
			if lit == none {
				return true
			}
			s.limits = append(s.limits, uint32(len(s.trail)))
			s.assign(lit, 0)
		}
	}
}

func Run(mode string, data []byte) []byte {
	r := reader{data: data}
	r.skip()
	input.Require(mode == "solve" && len(data)-r.pos >= 6 && string(data[r.pos:r.pos+6]) == "p cnf ")
	r.pos += 6
	n := r.number()
	input.Require(n > 0)
	r.skip()
	count := r.number()
	s := newSolver(n)
	seen := make([]uint32, n)
	var clause []uint32
	for i := uint32(1); i <= count; i++ {
		clause = clause[:0]
		for {
			r.skip()
			neg := r.eat('-')
			x := r.number()
			input.Require(x <= n && (!neg || x != 0))
			if x == 0 {
				break
			}
			input.Require(seen[x-1] != i)
			seen[x-1] = i
			lit := 2 * (x - 1)
			if neg {
				lit++
			}
			clause = append(clause, lit)
		}
		switch len(clause) {
		case 0:
			s.contradiction = true
		case 1:
			switch s.state(clause[0]) {
			case 2:
				s.contradiction = true
			case 0:
				s.assign(clause[0], 0)
			}
		default:
			s.add(clause)
		}
	}
	r.skip()
	input.Require(r.pos == len(data))
	s.originals = uint32(len(s.arena))
	if !s.solve() {
		return []byte("UNSAT\n")
	}
	out := []byte("SAT\n")
	for _, x := range s.value {
		if x == 1 {
			out = append(out, '1')
		} else {
			out = append(out, '0')
		}
	}
	return append(out, '\n')
}
