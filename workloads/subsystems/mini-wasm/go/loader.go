package miniwasm

import "slices"

type signature struct {
	params []byte
	result byte
}

func (s *signature) matches(t *signature) bool {
	return s.result == t.result && slices.Equal(s.params, t.params)
}

type value struct {
	ty   byte
	bits uint64
}
type global struct {
	value
	mutable bool
}
type region struct {
	offset, size, maximum int
	elements              []*function
}
type function struct {
	sig    *signature
	owner  *module
	locals int
	code   []instruction
	labels []label
	jumps  []int
}
type instruction struct {
	op  byte
	arg uint64
	aux int
}
type label struct {
	pc, height int
	result     byte
}

type external struct {
	kind   byte
	fn     *function
	global *global
	region *region
}
type segment struct {
	at    int
	items []*function
	data  []byte
}
type module struct {
	store                                  *store
	types                                  []*signature
	funcs                                  []*function
	globals                                []*global
	importedFuncs, importedGlobals, bodies int
	mem, table                             *region
	start                                  *function
	missing                                bool
	segments                               []segment
	exports                                map[string]external
}
type store struct {
	arena   []byte
	slots   int
	modules []map[string]external
	names   map[string]map[string]external
	vm      machine
}

func (r *reader) signature() *signature {
	check(r.next() == 96)
	n := r.index()
	check(n <= 65536)
	sig := &signature{params: r.take(n)}
	for _, t := range sig.params {
		check(scalar(t))
	}
	arity := r.index()
	check(arity <= 1)
	if arity == 1 {
		sig.result = r.next()
		check(scalar(sig.result))
	}
	return sig
}
func (m *module) init(r *reader, ty byte) uint64 {
	op := r.next()
	var bits uint64
	if op == 35 {
		g := m.globals[r.ref(m.importedGlobals)]
		check(g.ty == ty && !g.mutable)
		bits = g.bits
	} else {
		check(op == 192-ty)
		bits = r.literal(op)
	}
	check(r.next() == 11)
	return bits
}

// Imported regions may still be missing. Validate their declared types
// without publishing placeholder storage to any other module.
func (m *module) region(r *reader, kind byte, importing bool, source *region) {
	mem := kind == 2
	if mem {
		check(m.mem == nil)
	} else {
		check(m.table == nil && r.next() == 112)
	}
	flag := r.next()
	check(flag <= 1)
	low, high := r.index(), 1<<32
	if flag != 0 {
		high = r.index()
	}
	check(low <= high && (!mem || low <= 65536 && (flag == 0 || high <= 65536)))
	reg := &region{size: low, maximum: high}
	s := m.store
	if importing {
		if source == nil || source.size < low || source.maximum > high {
			m.missing = true
		} else {
			reg = source
		}
	} else if mem {
		if len(s.arena)+low*page > maxArena {
			panic(exhausted)
		}
		reg.offset = len(s.arena)
		s.arena = append(s.arena, make([]byte, low*page)...)
	} else {
		if s.slots+low > 1<<20 {
			panic(exhausted)
		}
		s.slots += low
		reg.elements = make([]*function, low)
	}
	if mem {
		m.mem = reg
	} else {
		m.table = reg
	}
}

func (m *module) readImport(r *reader) {
	owner := r.name(r.index())
	key := r.name(r.index())
	kind := r.next()
	check(kind <= 3)
	e, ok := m.store.names[owner][key]
	if !ok || e.kind != kind {
		e = external{}
		m.missing = true
	}
	switch kind {
	case 0:
		sig := m.types[r.ref(len(m.types))]
		f := e.fn
		if f == nil || !sig.matches(f.sig) {
			m.missing = true
			f = &function{sig: sig}
		}
		m.funcs = append(m.funcs, f)
		m.importedFuncs++
	case 3:
		t, mut := r.next(), r.next()
		check(scalar(t) && mut <= 1)
		g := e.global
		if g == nil || g.ty != t || g.mutable != (mut == 1) {
			m.missing = true
			g = &global{value{t, 0}, mut == 1}
		}
		m.globals = append(m.globals, g)
		m.importedGlobals++
	default:
		m.region(r, kind, true, e.region)
	}
}

func (m *module) readExport(r *reader) {
	name := r.name(r.index())
	_, exists := m.exports[name]
	check(!exists)
	e := external{kind: r.next()}
	switch e.kind {
	case 0:
		e.fn = m.funcs[r.ref(len(m.funcs))]
	case 1:
		check(r.index() == 0 && m.table != nil)
		e.region = m.table
	case 2:
		check(r.index() == 0 && m.mem != nil)
		e.region = m.mem
	case 3:
		e.global = m.globals[r.ref(len(m.globals))]
	default:
		panic(invalid)
	}
	m.exports[name] = e
}

func (m *module) segment(r *reader, kind byte) {
	check(r.index() == 0)
	at := int(m.init(r, i32))
	n := r.index()
	check(n <= len(r.data))
	seg := segment{at: at}
	if kind == 9 {
		check(m.table != nil)
		if at+n > m.table.size {
			m.missing = true
		}
		seg.items = make([]*function, n)
		for i := range seg.items {
			seg.items[i] = m.funcs[r.ref(len(m.funcs))]
		}
	} else {
		check(m.mem != nil)
		if at+n > m.mem.size*page {
			m.missing = true
		}
		seg.data = r.take(n)
	}
	m.segments = append(m.segments, seg)
}

func (m *module) section(r *reader, kind byte) {
	if kind == 0 {
		r.name(r.index())
		r.data = nil
		return
	}
	if kind == 8 {
		m.start = m.funcs[r.ref(len(m.funcs))]
		check(len(m.start.sig.params) == 0 && m.start.sig.result == 0)
		return
	}
	n := r.index()
	check(n <= len(r.data) && (kind != 10 || n == len(m.funcs)-m.importedFuncs))
	for range n {
		switch kind {
		case 1:
			m.types = append(m.types, r.signature())
		case 2:
			m.readImport(r)
		case 3:
			sig := m.types[r.ref(len(m.types))]
			m.funcs = append(m.funcs, &function{sig: sig, owner: m})
		case 4, 5:
			m.region(r, kind-3, false, nil)
		case 6:
			ty, mut := r.next(), r.next()
			check(scalar(ty) && mut <= 1)
			m.globals = append(m.globals, &global{value{ty, m.init(r, ty)}, mut == 1})
		case 7:
			m.readExport(r)
		case 9, 11:
			m.segment(r, kind)
		case 10:
			f := m.funcs[m.importedFuncs+m.bodies]
			f.lower(&reader{r.blob()})
			m.bodies++
		}
	}
}

func (s *store) load(r *reader) map[string]external {
	check(r.word() == 0x6d736100 && r.word() == 1)
	m := module{store: s, exports: make(map[string]external)}
	var last byte
	for len(r.data) > 0 {
		kind := r.next()
		if kind != 0 {
			check(kind > last && kind <= 11)
			last = kind
		}
		part := reader{r.blob()}
		m.section(&part, kind)
		check(len(part.data) == 0)
	}
	check(m.bodies == len(m.funcs)-m.importedFuncs)
	if m.missing {
		panic(unlinked)
	}
	// No shared memory or table writes until all segments are in bounds.
	for _, seg := range m.segments {
		if seg.items != nil {
			copy(m.table.elements[seg.at:], seg.items)
		} else {
			copy(s.arena[m.mem.offset+seg.at:], seg.data)
		}
	}
	if m.start != nil {
		s.vm.execute(s, m.start)
	}
	return m.exports
}
