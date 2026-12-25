package minisql

import (
	"bench/input"
	"strings"
)

// Filters compact only the lane list. Joined row IDs stay in their
// original lanes; expression operands are dense.
type batch struct {
	n              int
	active         [width]int
	rows           [maxTables][width]uint32
	stack, results [maxFields][width]int64
}

func (f *filter) matches(db *catalog, v int64) bool {
	switch f.op {
	case "=":
		return v == f.value
	case "<":
		return v < f.value
	case "<=":
		return v <= f.value
	case ">":
		return v > f.value
	case ">=":
		return v >= f.value
	case "like":
		return strings.Contains(db.dict[v], f.part)
	}
	panic(input.Invalid{})
}

func (b *batch) scan(db *catalog, s *scan, start int) {
	b.n = min(width, s.after-start)
	rows := &b.rows[s.table]
	for i := range b.n {
		b.active[i] = i
		if s.index == nil {
			rows[i] = uint32(start + i)
		} else {
			rows[i] = s.index.tree.rows[start+i]
		}
	}
	for _, f := range s.filters {
		keep := 0
		for _, lane := range b.active[:b.n] {
			if f.matches(db, int64(f.col.cells[rows[lane]])) {
				b.active[keep] = lane
				keep++
			}
		}
		b.n = keep
	}
}

func bucket(hash uint32, mask int) int {
	z := hash * 2654435761
	return int(z^(z>>16)) & mask
}
func (j *join) locate(a, z uint32) int {
	h := a
	if j.build[1] != nil {
		h = h*65599 ^ z
	}
	mask := len(j.slots) - 1
	pos := bucket(h, mask)
	for j.slots[pos] != 0 {
		row := j.slots[pos] - 1
		if j.build[0].cells[row] == a && (j.build[1] == nil || j.build[1].cells[row] == z) {
			break
		}
		pos = (pos + 1) & mask
	}
	return pos
}
func (j *join) buildTable(db *catalog, s *scan, b *batch) {
	size := 2
	for size < 2*db.sizes[s.table] {
		size *= 2
	}
	j.slots = make([]uint32, size)
	for start := s.first; start < s.after; start += width {
		b.scan(db, s, start)
		for _, lane := range b.active[:b.n] {
			row := b.rows[j.table][lane]
			var z uint32
			if j.build[1] != nil {
				z = j.build[1].cells[row]
			}
			pos := j.locate(j.build[0].cells[row], z)
			input.Require(j.slots[pos] == 0)
			j.slots[pos] = row + 1
		}
	}
}
func (j *join) apply(b *batch) {
	left, right := j.probe[0], j.probe[1]
	keep := 0
	for _, lane := range b.active[:b.n] {
		a := left.cells[b.rows[left.table][lane]]
		var z uint32
		if right != nil {
			z = right.cells[b.rows[right.table][lane]]
		}
		id := j.slots[j.locate(a, z)]
		if id != 0 {
			b.rows[j.table][lane] = id - 1
			b.active[keep] = lane
			keep++
		}
	}
	b.n = keep
}
func (b *batch) evaluate(k int, f *field) {
	top := 0
	for _, op := range f.code {
		switch op.op {
		case "column":
			c := op.col
			for i, lane := range b.active[:b.n] {
				b.stack[top][i] = int64(c.cells[b.rows[c.table][lane]])
			}
			top++
		case "literal":
			for i := range b.n {
				b.stack[top][i] = op.value
			}
			top++
		default:
			top--
			x, y := &b.stack[top-1], &b.stack[top]
			switch op.op {
			case "+":
				for i := range b.n {
					x[i] += y[i]
				}
			case "-":
				for i := range b.n {
					x[i] -= y[i]
				}
			case "*":
				for i := range b.n {
					x[i] *= y[i]
				}
			case "/":
				for i := range b.n {
					input.Require(y[i] != 0)
					x[i] /= y[i]
				}
			}
		}
	}
	if f.agg != "count" {
		copy(b.results[k][:b.n], b.stack[0][:b.n])
	}
}
