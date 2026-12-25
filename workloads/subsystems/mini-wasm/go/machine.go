package miniwasm

import "encoding/binary"

type frame struct {
	fn       *function
	base, pc int
}
type machine struct {
	stack  []uint64
	frames [maxDepth]frame
}

func (s *store) grow(m *region, delta int) uint64 {
	old := m.size
	if delta == 0 {
		return uint64(old)
	}
	size := old + delta
	if size > m.maximum || size > 65536 {
		return 0xffffffff
	}
	base := m.offset
	if base+old*page != len(s.arena) {
		base = len(s.arena)
	}
	end := base + size*page
	if end > maxArena {
		return 0xffffffff
	}
	s.arena = append(s.arena, make([]byte, end-len(s.arena))...)
	if base != m.offset {
		copy(s.arena[base:], s.arena[m.offset:m.offset+old*page])
	}
	m.offset, m.size = base, size
	return uint64(old)
}

func (s *store) access(m *region, ins instruction, stack []uint64, sp int) int {
	writing := ins.op >= 54
	if writing {
		sp--
	}
	offset := int(stack[sp-1] + ins.arg)
	width := 1 << (ins.aux & 3)
	if offset+width > m.size*page {
		panic(trap)
	}
	data := s.arena[m.offset+offset:]
	if writing {
		x := stack[sp]
		switch width {
		case 1:
			data[0] = byte(x)
		case 2:
			binary.LittleEndian.PutUint16(data, uint16(x))
		case 4:
			binary.LittleEndian.PutUint32(data, uint32(x))
		case 8:
			binary.LittleEndian.PutUint64(data, x)
		}
		return sp - 1
	}
	var x uint64
	switch width {
	case 1:
		x = uint64(data[0])
	case 2:
		x = uint64(binary.LittleEndian.Uint16(data))
	case 4:
		x = uint64(binary.LittleEndian.Uint32(data))
	case 8:
		x = binary.LittleEndian.Uint64(data)
	}
	if ins.aux&4 != 0 {
		shift := 64 - 8*width
		x = uint64(int64(x<<shift) >> shift)
		if ins.aux>>8 == i32 {
			x = uint64(uint32(x))
		}
	}
	stack[sp-1] = x
	return sp
}

func (vm *machine) enter(fn *function, depth, sp int) int {
	base := sp - len(fn.sig.params)
	end := base + fn.locals
	if depth >= maxDepth || end > maxStack {
		panic(exhausted)
	}
	vm.frames[depth] = frame{fn, base, 0}
	clear(vm.stack[sp:end])
	return end
}

// Each frame's arguments, locals and operands share one flat stack.
// The extra slot permits checking the limit once per instruction.
func (vm *machine) execute(s *store, entry *function) value {
	stack := vm.stack
	sp := vm.enter(entry, 0, len(entry.sig.params))
	depth := 1
	for fuel := 500000000; fuel > 0 && sp <= maxStack; fuel-- {
		fr := &vm.frames[depth-1]
		f := fr.fn
		m := f.owner
		ins := f.code[fr.pc]
		fr.pc++
		op, arg := ins.op, int(ins.arg)
		switch op {
		case 0:
			panic(trap)
		case 4:
			sp--
			if stack[sp] == 0 {
				fr.pc = arg
			}
		case 5:
			fr.pc = arg
		case 12, 13, 14:
			if op == 13 {
				sp--
				if stack[sp] == 0 {
					continue
				}
			}
			if op == 14 {
				sp--
				arg = f.jumps[arg+min(int(stack[sp]), ins.aux)]
			}
			l := f.labels[arg]
			height := fr.base + f.locals + l.height
			if l.result != 0 {
				stack[height] = stack[sp-1]
				height++
			}
			sp = height
			fr.pc = l.pc
		case 15:
			result := value{ty: f.sig.result}
			if result.ty != 0 {
				result.bits = stack[sp-1]
			}
			depth--
			if depth == 0 {
				return result
			}
			sp = fr.base
			if result.ty != 0 {
				stack[sp] = result.bits
				sp++
			}
		case 16, 17:
			var callee *function
			if op == 16 {
				callee = m.funcs[arg]
			} else {
				sp--
				index := stack[sp]
				if index >= uint64(m.table.size) {
					panic(trap)
				}
				callee = m.table.elements[index]
				if callee == nil || !callee.sig.matches(m.types[arg]) {
					panic(trap)
				}
			}
			sp = vm.enter(callee, depth, sp)
			depth++
		case 26:
			sp--
		case 27:
			sp -= 2
			if stack[sp+1] == 0 {
				stack[sp-1] = stack[sp]
			}
		case 32:
			stack[sp] = stack[fr.base+arg]
			sp++
		case 33:
			sp--
			stack[fr.base+arg] = stack[sp]
		case 34:
			stack[fr.base+arg] = stack[sp-1]
		case 35:
			stack[sp] = m.globals[arg].bits
			sp++
		case 36:
			sp--
			m.globals[arg].bits = stack[sp]
		case 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 60, 61, 62:
			sp = s.access(m.mem, ins, stack, sp)
		case 63:
			stack[sp] = uint64(m.mem.size)
			sp++
		case 64:
			stack[sp-1] = s.grow(m.mem, int(stack[sp-1]))
		case 65, 66, 67, 68:
			stack[sp] = ins.arg
			sp++
		default:
			var right uint64
			if ins.aux == 2 {
				sp--
				right = stack[sp]
			}
			stack[sp-1] = numeric(op, stack[sp-1], right)
		}
	}
	panic(exhausted)
}
