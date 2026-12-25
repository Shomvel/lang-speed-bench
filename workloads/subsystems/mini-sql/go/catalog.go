package minisql

import (
	"bench/input"
	"encoding/binary"
	"slices"
	"strings"
)

const (
	width     = 1024
	maxFields = 16
	maxTables = 8
)

type reader struct{ data []byte }

func (r *reader) take(n int) []byte {
	input.Require(n <= len(r.data))
	a := r.data[:n]
	r.data = r.data[n:]
	return a
}
func (r *reader) number() int { return int(binary.LittleEndian.Uint32(r.take(4))) }
func (r *reader) text() string {
	n := r.number()
	input.Require(n <= 65536)
	s := r.take(n)
	for _, b := range s {
		input.Require(b < 128)
	}
	return string(s)
}

type fence struct {
	high  uint32
	first int
}
type index struct {
	rows   []uint32
	nodes  []fence
	leaves int
}
type column struct {
	table, kind int
	high        uint32
	cells       []uint32
	tree        index
}
type catalog struct {
	dict    []string
	tables  map[string]int
	sizes   [maxTables]int
	columns map[string]*column
}

// Stable counting sort gives contiguous leaves of 64 rows. Each fence
// stores the last key and the first child of the corresponding node.
func (c *column) buildIndex() {
	low := slices.Min(c.cells)
	input.Require(c.high-low <= 1000000)
	offsets := make([]uint32, c.high-low+1)
	for _, v := range c.cells {
		offsets[v-low]++
	}
	var sum uint32
	for i, n := range offsets {
		offsets[i] = sum
		sum += n
	}
	t := &c.tree
	t.rows = make([]uint32, len(c.cells))
	for i, v := range c.cells {
		t.rows[offsets[v-low]] = uint32(i)
		offsets[v-low]++
	}
	for i := 0; i < len(t.rows); i += 64 {
		last := min(i+64, len(t.rows)) - 1
		t.nodes = append(t.nodes, fence{c.cells[t.rows[last]], i})
	}
	t.leaves = len(t.nodes)
	for first := 0; len(t.nodes)-first > 1; {
		end := len(t.nodes)
		for i := first; i < end; i += 32 {
			last := min(i+32, end) - 1
			t.nodes = append(t.nodes, fence{t.nodes[last].high, i})
		}
		first = end
	}
}
func (c *column) seek(key int64) int {
	t := &c.tree
	at := len(t.nodes) - 1
	if int64(t.nodes[at].high) < key {
		return len(t.rows)
	}
	for at >= t.leaves {
		at = t.nodes[at].first
		for int64(t.nodes[at].high) < key {
			at++
		}
	}
	i := t.nodes[at].first
	for int64(c.cells[t.rows[i]]) < key {
		i++
	}
	return i
}

func (r *reader) catalog() *catalog {
	input.Require(string(r.take(4)) == "SQL1")
	n := r.number()
	input.Require(n <= 100000)
	db := &catalog{dict: make([]string, n), tables: make(map[string]int), columns: make(map[string]*column)}
	for i := range db.dict {
		db.dict[i] = r.text()
		input.Require(i == 0 || db.dict[i-1] < db.dict[i])
	}
	nt := r.number()
	input.Require(nt >= 1 && nt <= maxTables)
	for t := range nt {
		name := strings.ToLower(r.text())
		_, exists := db.tables[name]
		input.Require(name != "" && !exists)
		db.tables[name] = t
		rows, count := r.number(), r.number()
		input.Require(rows >= 1 && rows <= 1000000 && count >= 1 && count <= 32 && len(db.columns)+count <= 64)
		db.sizes[t] = rows
		for range count {
			name := strings.ToLower(r.text())
			kind := r.number()
			input.Require(name != "" && db.columns[name] == nil && kind <= 2)
			data := r.take(4 * rows)
			c := &column{kind: kind, table: t, cells: make([]uint32, rows)}
			for i := range c.cells {
				v := binary.LittleEndian.Uint32(data[4*i:])
				c.cells[i] = v
				c.high = max(c.high, v)
			}
			if kind == 1 {
				input.Require(int(c.high) < n)
			}
			if kind == 2 {
				c.buildIndex()
			}
			db.columns[name] = c
		}
	}
	return db
}
