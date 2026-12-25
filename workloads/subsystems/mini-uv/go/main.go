package miniuv

import (
	"bench/input"
	"bytes"
	"container/heap"
	"math/bits"
)

// Ordered package IDs are also the lexical ordering of their names.
type ready []int

func (q ready) Len() int           { return len(q) }
func (q ready) Less(i, j int) bool { return q[i] < q[j] }
func (q ready) Swap(i, j int)      { q[i], q[j] = q[j], q[i] }
func (q *ready) Push(x any)        { *q = append(*q, x.(int)) }
func (q *ready) Pop() any {
	n := len(*q) - 1
	v := (*q)[n]
	*q = (*q)[:n]
	return v
}

func (s *solver) writePlan(roots span, out *bytes.Buffer) {
	db := s.db
	n := len(db.packages)
	selected := make([]*release, n)
	dependents := make([][]int, n)
	waiting := make([]int, n)
	queue := ready{}
	count := 0
	var visit []int
	for _, e := range db.edges[roots.start:roots.end] {
		input.Require(e.allowed&s.domains[e.pkg] != 0)
		visit = append(visit, e.pkg)
	}
	for len(visit) > 0 {
		i := len(visit) - 1
		p := visit[i]
		visit = visit[:i]
		if selected[p] != nil {
			continue
		}
		mask := s.domains[p]
		input.Require(mask != 0 && mask&1 == 0 && mask&(mask-1) == 0)
		selected[p] = &db.releases[db.packages[p].releases.start+bits.Len64(mask)-2]
		count++
		deps := selected[p].deps
		for _, e := range db.edges[deps.start:deps.end] {
			q := e.pkg
			input.Require(e.allowed&s.domains[q] != 0)
			dependents[q] = append(dependents[q], p)
			waiting[p]++
			visit = append(visit, q)
		}
		if waiting[p] == 0 {
			heap.Push(&queue, p)
		}
	}
	label := func(p int) {
		out.WriteString(db.packages[p].name)
		out.WriteByte('@')
		out.WriteString(selected[p].text)
	}
	for queue.Len() != 0 {
		p := heap.Pop(&queue).(int)
		count--
		label(p)
		deps := selected[p].deps
		for _, e := range db.edges[deps.start:deps.end] {
			out.WriteByte(' ')
			label(e.pkg)
		}
		out.WriteByte('\n')
		for _, q := range dependents[p] {
			waiting[q]--
			if waiting[q] == 0 {
				heap.Push(&queue, q)
			}
		}
	}
	input.Require(count == 0)
	out.WriteString(".\n")
}

func Run(mode string, data []byte) []byte {
	input.Require(mode == "resolve")
	db := parse(data)
	var out bytes.Buffer
	for _, p := range db.projects {
		s := newSolver(db)
		out.WriteString("# " + p.name + "@" + p.version + "\n")
		if s.solve(p.deps) {
			s.writePlan(p.deps, &out)
		} else {
			out.WriteString("!\n")
		}
	}
	return out.Bytes()
}
