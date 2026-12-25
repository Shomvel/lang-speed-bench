package miniuv

import (
	"bench/input"
	"math/bits"
	"slices"
)

type term struct {
	pkg  int
	mask uint64
}
type change struct {
	pkg, previous int
	before        uint64
	cause, level  int
}
type link struct{ clause, previous int }
type solver struct {
	db                *index
	domains, expanded []uint64
	touched           []int
	seen              []bool
	history           []change
	latest, heads     []int
	level             int
	clauses           []span
	terms             []term
	links             []link
	pending           []int
}

func newSolver(db *index) *solver {
	n := len(db.packages)
	s := &solver{db: db, domains: make([]uint64, n), expanded: make([]uint64, n), seen: make([]bool, n),
		latest: make([]int, n), heads: make([]int, n)}
	for i, p := range db.packages {
		s.domains[i] = p.universe()
		s.latest[i], s.heads[i] = -1, -1
	}
	return s
}
func (s *solver) add(terms ...term) {
	id, start := len(s.clauses), len(s.terms)
	for _, t := range terms {
		if t.mask == s.db.packages[t.pkg].universe() {
			continue
		}
		s.links = append(s.links, link{id, s.heads[t.pkg]})
		s.heads[t.pkg] = len(s.terms)
		s.terms = append(s.terms, t)
	}
	s.clauses = append(s.clauses, span{start, len(s.terms)})
	s.pending = append(s.pending, id)
}
func (s *solver) assign(p int, mask uint64, cause int) {
	if !s.seen[p] {
		s.touched = append(s.touched, p)
		s.seen[p] = true
	}
	s.history = append(s.history, change{p, s.latest[p], s.domains[p], cause, s.level})
	s.latest[p] = len(s.history) - 1
	s.domains[p] = mask
	for i := s.heads[p]; i >= 0; i = s.links[i].previous {
		s.pending = append(s.pending, s.links[i].clause)
	}
}
func (s *solver) clause(id int) []term {
	span := s.clauses[id]
	return s.terms[span.start:span.end]
}
func (s *solver) propagate(id int) bool {
	unit := term{pkg: -1}
	for _, t := range s.clause(id) {
		m := s.domains[t.pkg]
		if m&t.mask == 0 {
			return true
		}
		if m&^t.mask != 0 {
			if unit.pkg != -1 {
				return true
			}
			unit = t
		}
	}
	if unit.pkg < 0 {
		return false
	}
	s.assign(unit.pkg, s.domains[unit.pkg]&^unit.mask, id)
	return true
}

func (s *solver) derive(conflict []term, pivot, cause int) []term {
	found := false
	for _, t := range s.clause(cause) {
		found = found || t.pkg == pivot
		i := slices.IndexFunc(conflict, func(old term) bool { return old.pkg == t.pkg })
		if i < 0 {
			conflict = append(conflict, t)
		} else if t.pkg == pivot {
			conflict[i].mask |= t.mask
		} else {
			conflict[i].mask &= t.mask
		}
	}
	input.Require(found)
	return slices.DeleteFunc(conflict, func(t term) bool { return t.mask == s.db.packages[t.pkg].universe() })
}
func (s *solver) backtrack(level int) {
	for len(s.history) > 0 {
		i := len(s.history) - 1
		c := s.history[i]
		if c.level <= level {
			break
		}
		s.history = s.history[:i]
		s.domains[c.pkg], s.latest[c.pkg] = c.before, c.previous
	}
	s.level = level
	s.pending = slices.Grow(s.pending[:0], len(s.clauses))[:len(s.clauses)]
	for i := range s.pending {
		s.pending[i] = i
	}
}

// Walk each package's change chain to its first satisfying assignment.
func (s *solver) resolve(id int) bool {
	conflict := slices.Clone(s.clause(id))
	derived := false
	for len(conflict) != 0 {
		pivot, latest, previous := -1, -1, 0
		for _, t := range conflict {
			i := s.latest[t.pkg]
			for i >= 0 && s.history[i].before&^t.mask == 0 {
				i = s.history[i].previous
			}
			input.Require(i >= 0)
			if i > latest {
				if latest >= 0 {
					previous = max(previous, s.history[latest].level)
				}
				latest, pivot = i, t.pkg
			} else {
				previous = max(previous, s.history[i].level)
			}
		}
		last := s.history[latest]
		if previous < last.level {
			s.backtrack(previous)
			if derived {
				s.add(conflict...)
			}
			return true
		}
		input.Require(last.cause >= 0)
		conflict = s.derive(conflict, pivot, last.cause)
		derived = true
	}
	return false
}
func (s *solver) forbid(e edge) term { return term{e.pkg, s.db.packages[e.pkg].universe() ^ e.allowed} }
func (s *solver) solve(roots span) bool {
	for _, e := range s.db.edges[roots.start:roots.end] {
		s.add(s.forbid(e))
	}
	for {
		for len(s.pending) != 0 {
			i := len(s.pending) - 1
			id := s.pending[i]
			s.pending = s.pending[:i]
			if !s.propagate(id) && !s.resolve(id) {
				return false
			}
		}
		p := len(s.domains)
		for _, q := range s.touched {
			m := s.domains[q]
			if m&1 == 0 && (m&(m-1) != 0 || s.expanded[q]&m == 0) {
				p = min(p, q)
			}
		}
		if p == len(s.domains) {
			return true
		}
		version := bits.Len64(s.domains[p]) - 2
		bit := uint64(2) << version
		if s.domains[p] != bit {
			s.level++
			s.assign(p, bit, -1)
		}
		if s.expanded[p]&bit != 0 {
			continue
		}
		s.expanded[p] |= bit
		r := s.db.releases[s.db.packages[p].releases.start+version]
		for _, e := range s.db.edges[r.deps.start:r.deps.end] {
			s.add(term{p, bit}, s.forbid(e))
		}
	}
}
