package minisql

import (
	"bench/input"
	"math"
	"slices"
	"strings"
)

type filter struct {
	col      *column
	op, part string
	value    int64
}
type scan struct {
	table, first, after int
	index               *column
	filters             []filter
}
type join struct {
	table        int
	build, probe [2]*column
	slots        []uint32
}
type plan struct {
	*query
	db     *catalog
	baseID int
	scans  [maxTables]*scan
	joins  []join
	keys   []int
}

func (p *plan) addTable(name string) int {
	t, ok := p.db.tables[name]
	input.Require(ok && p.scans[t] == nil)
	p.scans[t] = &scan{table: t, after: p.db.sizes[t]}
	return t
}
func (p *plan) bindJoin(link link) {
	j := join{table: p.addTable(link.name)}
	for k, key := range link.keys {
		a, b := p.db.columns[key[0]], p.db.columns[key[1]]
		input.Require(a != nil && b != nil)
		if b.table == j.table {
			a, b = b, a
		}
		input.Require(a.table == j.table && b.table != j.table && p.scans[b.table] != nil && (a.kind == 1) == (b.kind == 1))
		j.build[k], j.probe[k] = a, b
	}
	p.joins = append(p.joins, j)
}
func (p *plan) bindFilter(pred predicate) {
	c := p.db.columns[pred.name]
	input.Require(c != nil && p.scans[c.table] != nil && (c.kind == 1) == (pred.literal != ""))
	s := p.scans[c.table]
	f := filter{col: c, op: pred.op, value: pred.value}
	if c.kind == 1 {
		text := pred.literal[1 : len(pred.literal)-1]
		if pred.op == "like" {
			input.Require(len(text) >= 2 && text[0] == '%' && text[len(text)-1] == '%')
			f.part = text[1 : len(text)-1]
			input.Require(!strings.ContainsAny(f.part, "%_"))
		} else {
			input.Require(pred.op == "=")
			f.value = int64(slices.Index(p.db.dict, text))
		}
	} else {
		input.Require(pred.op != "like")
	}
	if c.kind != 2 || s.index != nil && s.index != c {
		s.filters = append(s.filters, f)
		return
	}
	s.index = c
	lo, hi := f.value, f.value
	if f.op == ">" {
		lo++
	}
	if f.op != "<" {
		hi++
	}
	switch f.op {
	case "=", ">", ">=":
		s.first = max(s.first, c.seek(lo))
	}
	switch f.op {
	case "=", "<", "<=":
		s.after = min(s.after, c.seek(hi))
	}
}

// Track absolute bounds even for subtraction. Unique build keys ensure
// SUM and AVG will see at most one result per base row.
func (p *plan) bindField(f *field) {
	if f.agg == "count" {
		return
	}
	var bounds [maxFields]int64
	top := 0
	for i := range f.code {
		op := &f.code[i]
		if op.op == "column" || op.op == "literal" {
			input.Require(top < maxFields)
			if op.op == "column" {
				c := p.db.columns[op.name]
				input.Require(c != nil && p.scans[c.table] != nil)
				if c.kind == 1 {
					input.Require(f.agg == "" && len(f.code) == 1)
					f.text = true
				}
				op.col = c
				bounds[top] = int64(c.high)
			} else {
				bounds[top] = op.value
			}
			top++
		} else {
			input.Require(top >= 2)
			top--
			a, b := bounds[top-1], bounds[top]
			switch op.op {
			case "*":
				input.Require(b == 0 || a <= math.MaxInt64/b)
				bounds[top-1] = a * b
			case "+", "-":
				input.Require(a <= math.MaxInt64-b)
				bounds[top-1] = a + b
			}
		}
	}
	input.Require(top == 1 && (f.agg == "" || bounds[0] <= math.MaxInt64/int64(p.db.sizes[p.baseID])))
}
func (q *query) bind(db *catalog) *plan {
	p := &plan{query: q, db: db}
	p.baseID = p.addTable(q.base)
	for _, link := range q.joins {
		p.bindJoin(link)
	}
	for _, f := range q.filters {
		p.bindFilter(f)
	}
	aliases := make(map[string]int)
	for i := range q.fields {
		f := &q.fields[i]
		_, exists := aliases[f.alias]
		input.Require(!exists)
		aliases[f.alias] = i
		p.bindField(f)
	}
	var grouped [maxFields]bool
	for _, name := range q.groups {
		i, ok := aliases[name]
		input.Require(ok && !grouped[i])
		grouped[i] = true
		p.keys = append(p.keys, i)
	}
	for i, f := range q.fields {
		input.Require(grouped[i] == (f.agg == ""))
	}
	for k, key := range q.order {
		i, ok := aliases[key.alias]
		input.Require(ok && q.fields[i].agg != "avg")
		q.order[k].field = i
	}
	return p
}
