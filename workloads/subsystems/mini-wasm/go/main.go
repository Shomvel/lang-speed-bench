package miniwasm

import (
	"bench/input"
	"encoding/binary"
)

// Only module loading and invocation can produce a script status. Errors
// reading the script itself always reject the whole input.
func capture(code *status) {
	if e := recover(); e != nil {
		if s, ok := e.(status); ok {
			*code = s
			return
		}
		panic(e)
	}
}
func (s *store) instantiate(blob []byte) (code status) {
	id := len(s.modules)
	s.modules = append(s.modules, nil)
	defer capture(&code)
	s.modules[id] = s.load(&reader{blob})
	return 0
}
func (s *store) invoke(fn *function) (answer value, code status) {
	defer capture(&code)
	return s.vm.execute(s, fn), 0
}
func Run(mode string, data []byte) []byte {
	defer func() {
		if e := recover(); e != nil {
			if _, ok := e.(status); ok {
				panic(input.Invalid{})
			}
			panic(e)
		}
	}()
	r := reader{data}
	check((mode == "run" || mode == "spec") && r.word() == 0x31574d)
	s := store{names: make(map[string]map[string]external)}
	s.vm.stack = make([]uint64, maxStack+1)
	var out []byte
	for len(r.data) != 0 {
		tag := r.next()
		var result value
		var code status
		switch tag {
		case 0:
			clear(s.names)
			clear(s.modules)
			s.modules = s.modules[:0]
			s.arena = s.arena[:0]
			s.slots = 0
			continue
		case 1:
			code = s.instantiate(r.take(r.word()))
		default:
			id := r.word()
			check(id < len(s.modules))
			key := r.name(r.word())
			if tag == 2 {
				s.names[key] = s.modules[id]
				continue
			}
			e, ok := s.modules[id][key]
			check(ok)
			switch tag {
			case 3, 6:
				check(e.kind == 0 && r.word() == len(e.fn.sig.params))
				for i, t := range e.fn.sig.params {
					check(r.next() == t)
					bits := r.bits()
					check(t != i32 && t != f32 || bits <= 0xffffffff)
					s.vm.stack[i] = bits
				}
				result, code = s.invoke(e.fn)
				if tag == 6 {
					result = value{}
				}
			case 4:
				check(e.kind == 3)
				result = e.global.value
			case 5:
				check(e.kind == 2)
				m := e.region
				out = binary.LittleEndian.AppendUint32(out, uint32(m.size*page))
				out = append(out, s.arena[m.offset:m.offset+m.size*page]...)
				continue
			default:
				panic(invalid)
			}
		}
		check(mode == "spec" || code == 0)
		out = append(out, byte(code), result.ty)
		out = binary.LittleEndian.AppendUint64(out, result.bits)
	}
	return out
}
