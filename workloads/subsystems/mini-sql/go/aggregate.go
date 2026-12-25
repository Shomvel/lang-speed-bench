package minisql

import (
	"bench/input"
	"math"
	"strconv"
)

type group struct {
	hash   uint32
	count  int64
	values [maxFields]int64
}
type groups struct {
	*plan
	rows  []group
	slots []int
}

func (g *groups) lookup(b *batch, i int) *group {
	if len(g.rows)*2 >= len(g.slots) {
		g.slots = make([]int, len(g.slots)*2)
		mask := len(g.slots) - 1
		for id := range g.rows {
			pos := bucket(g.rows[id].hash, mask)
			for g.slots[pos] != 0 {
				pos = (pos + 1) & mask
			}
			g.slots[pos] = id + 1
		}
	}
	var h uint32
	for _, k := range g.keys {
		h = h*65599 ^ uint32(b.results[k][i])
	}
	mask := len(g.slots) - 1
	pos := bucket(h, mask)
	for g.slots[pos] != 0 {
		row := &g.rows[g.slots[pos]-1]
		same := true
		for _, k := range g.keys {
			if row.values[k] != b.results[k][i] {
				same = false
				break
			}
		}
		if same {
			return row
		}
		pos = (pos + 1) & mask
	}
	g.rows = append(g.rows, group{hash: h})
	row := &g.rows[len(g.rows)-1]
	for _, k := range g.keys {
		row.values[k] = b.results[k][i]
	}
	g.slots[pos] = len(g.rows)
	return row
}
func (g *groups) aggregate(b *batch) {
	for i := range b.n {
		row := g.lookup(b, i)
		row.count++
		for k, f := range g.fields {
			switch f.agg {
			case "count":
				row.values[k] = row.count
			case "sum", "avg":
				row.values[k] += b.results[k][i]
			}
		}
	}
}

func (g *groups) before(a, b int) bool {
	for _, key := range g.order {
		x, y := g.rows[a].values[key.field], g.rows[b].values[key.field]
		if x != y {
			return (x > y) == key.desc
		}
	}
	return a < b
}
func (g *groups) sift(h []int) {
	i := 0
	for i*2+1 < len(h) {
		child := i*2 + 1
		if child+1 < len(h) && g.before(h[child], h[child+1]) {
			child++
		}
		if !g.before(h[i], h[child]) {
			break
		}
		h[i], h[child] = h[child], h[i]
		i = child
	}
}

// Keep the worst retained row at the root and drain in place.
func (g *groups) top() []int {
	if g.limit == 0 {
		return nil
	}
	h := make([]int, 0, min(g.limit, len(g.rows)))
	for i := range g.rows {
		if len(h) < g.limit {
			j := len(h)
			h = append(h, i)
			for j > 0 && g.before(h[(j-1)/2], h[j]) {
				parent := (j - 1) / 2
				h[parent], h[j] = h[j], h[parent]
				j = parent
			}
		} else if g.before(i, h[0]) {
			h[0] = i
			g.sift(h)
		}
	}
	for n := len(h) - 1; n > 0; n-- {
		h[0], h[n] = h[n], h[0]
		g.sift(h[:n])
	}
	return h
}
func (g *groups) render(out []byte) []byte {
	for _, id := range g.top() {
		row := &g.rows[id]
		for k, f := range g.fields {
			if k != 0 {
				out = append(out, '|')
			}
			x := row.values[k]
			switch {
			case row.count == 0 && f.agg != "count":
				out = append(out, "NULL"...)
			case f.text:
				out = append(out, g.db.dict[x]...)
			case f.agg == "avg":
				scaled := float64(x)/float64(row.count)*10000 + 0.5
				input.Require(x >= 0 && scaled < float64(math.MaxInt64))
				v := int64(scaled)
				out = strconv.AppendInt(out, v/10000, 10)
				out = append(out, '.')
				for d := int64(1000); d > 0; d /= 10 {
					out = append(out, '0'+byte(v/d%10))
				}
			default:
				out = strconv.AppendInt(out, x, 10)
			}
		}
		out = append(out, '\n')
	}
	return append(out, '\n')
}
func (p *plan) execute(b *batch, out []byte) []byte {
	for i := range p.joins {
		j := &p.joins[i]
		j.buildTable(p.db, p.scans[j.table], b)
	}
	g := groups{plan: p, slots: make([]int, 16)}
	if len(p.keys) == 0 {
		// Scalar aggregates yield a row even when all lanes are filtered out.
		g.rows = append(g.rows, group{})
		g.slots[0] = 1
	}
	s := p.scans[p.baseID]
	for i := s.first; i < s.after; i += width {
		b.scan(p.db, s, i)
		for j := range p.joins {
			p.joins[j].apply(b)
		}
		if b.n == 0 {
			continue
		}
		for k := range p.fields {
			b.evaluate(k, &p.fields[k])
		}
		g.aggregate(b)
	}
	return g.render(out)
}

func Run(mode string, data []byte) []byte {
	input.Require(mode == "query")
	r := reader{data}
	db := r.catalog()
	n := r.number()
	input.Require(n >= 1 && n <= 64)
	var out []byte
	b := new(batch)
	for range n {
		q := parse(r.text())
		out = q.bind(db).execute(b, out)
	}
	input.Require(len(r.data) == 0)
	return out
}
