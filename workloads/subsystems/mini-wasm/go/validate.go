package miniwasm

// Type in the high byte; log2(width) and sign extension in the low byte.
var memoryShape = [...]int{
	0x7f02, 0x7e03, 0x7d02, 0x7c03, 0x7f04, 0x7f00, 0x7f05,
	0x7f01, 0x7e04, 0x7e00, 0x7e05, 0x7e01, 0x7e06, 0x7e02,
	0x7f02, 0x7e03, 0x7d02, 0x7c03, 0x7f00, 0x7f01, 0x7e00,
	0x7e01, 0x7e02,
}

// Conversion and reinterpretation opcodes, in order from i32.wrap_i64.
var convertFrom = [...]byte{
	i64, f32, f32, f64, f64,
	i32, i32, f32, f32, f64,
	f64, i32, i32, i64, i64,
	f64, i32, i32, i64, i64,
	f32, f32, f64, i32, i64,
}
var convertTo = [...]byte{
	i32, i32, i32, i32, i32,
	i64, i64, i64, i64, i64,
	i64, f32, f32, f32, f32,
	f32, f64, f64, f64, f64,
	f64, i32, i64, f32, f64,
}

func numericShape(op byte) (byte, int, byte) {
	check(op >= 69 && op <= 191)
	var ty byte
	arity := 2
	if op <= 102 {
		switch {
		case op <= 79:
			ty = i32
		case op <= 90:
			ty = i64
		case op <= 96:
			ty = f32
		default:
			ty = f64
		}
		if op == 69 || op == 80 {
			arity = 1
		}
		return ty, arity, i32
	}
	if op <= 166 {
		switch {
		case op <= 120:
			ty = i32
		case op <= 138:
			ty = i64
		case op <= 152:
			ty = f32
		default:
			ty = f64
		}
		if op <= 105 || op >= 121 && op <= 123 || op >= 139 && op <= 145 || op >= 153 && op <= 159 {
			arity = 1
		}
		return ty, arity, ty
	}
	return convertFrom[op-167], 1, convertTo[op-167]
}

type control struct {
	kind, result          byte
	label, branch, height int
	dead                  bool
}
type validator struct {
	*function
	types, localTypes []byte
	controls          []control
}

func (v *validator) pop() byte {
	frame := v.controls[len(v.controls)-1]
	if len(v.types) == frame.height {
		check(frame.dead)
		return 0 // Polymorphic operand after unreachable code.
	}
	i := len(v.types) - 1
	t := v.types[i]
	v.types = v.types[:i]
	return t
}
func (v *validator) expect(want byte) {
	if want != 0 {
		got := v.pop()
		check(got == 0 || got == want)
	}
}
func (v *validator) push(t byte) {
	if t != 0 {
		v.types = append(v.types, t)
	}
}
func (v *validator) diverge() {
	c := &v.controls[len(v.controls)-1]
	c.dead = true
	v.types = v.types[:c.height]
}
func (v *validator) open(kind, ty byte) {
	pc, height := len(v.code), len(v.types)
	v.controls = append(v.controls, control{kind, ty, len(v.labels), pc, height, false})
	if kind == 3 {
		ty = 0
	} // Loop branches target the entry, not the result.
	v.labels = append(v.labels, label{pc, height, ty})
	if kind == 4 {
		v.code = append(v.code, instruction{op: 4})
	}
}
func (v *validator) close(op byte) {
	i := len(v.controls) - 1
	c := &v.controls[i]
	v.expect(c.result)
	check(len(v.types) == c.height)
	pc := len(v.code)
	if op == 5 {
		check(c.kind == 4)
		v.code[c.branch].arg = uint64(pc + 1)
		v.code = append(v.code, instruction{op: 5})
		c.kind, c.branch, c.dead = 5, pc, false
		return
	}
	check(c.kind != 4 || c.result == 0)
	if c.kind == 4 || c.kind == 5 {
		v.code[c.branch].arg = uint64(pc)
	}
	if c.kind != 3 {
		v.labels[c.label].pc = pc
	}
	if c.kind == 0 {
		v.code = append(v.code, instruction{op: 15})
	}
	v.controls = v.controls[:i]
	v.push(c.result)
}
func (v *validator) branch(r *reader, op byte) {
	if op != 12 {
		v.expect(i32)
	}
	start, n, id := len(v.jumps), 0, 0
	if op == 14 {
		n = r.index()
		check(n < len(r.data))
	}
	var result byte
	for i := 0; i <= n; i++ {
		depth := r.ref(len(v.controls))
		id = v.controls[len(v.controls)-1-depth].label
		check(i == 0 || result == v.labels[id].result)
		result = v.labels[id].result
		if op == 14 {
			v.jumps = append(v.jumps, id)
		}
	}
	v.expect(result)
	if op == 13 {
		v.push(result)
	} else {
		v.diverge()
	}
	if op == 14 {
		id = start
	}
	v.code = append(v.code, instruction{op, uint64(id), n})
}
func (v *validator) call(sig *signature) {
	for i := len(sig.params) - 1; i >= 0; i-- {
		v.expect(sig.params[i])
	}
	v.push(sig.result)
}

func (f *function) lower(r *reader) {
	v := validator{function: f, localTypes: append([]byte(nil), f.sig.params...)}
	groups := r.index()
	check(groups <= len(r.data))
	for range groups {
		n, t := r.index(), r.next()
		check(scalar(t) && n <= 65536-len(v.localTypes))
		for range n {
			v.localTypes = append(v.localTypes, t)
		}
	}
	f.locals = len(v.localTypes)
	m := f.owner
	v.open(0, f.sig.result)
	for len(v.controls) > 0 {
		op := r.next()
		ins := instruction{op: op}
		switch {
		case op == 0:
			v.diverge()
		case op == 1:
			continue
		case op >= 2 && op <= 4:
			if op == 4 {
				v.expect(i32)
			}
			t := r.next()
			if t == 64 {
				t = 0
			} else {
				check(scalar(t))
			}
			v.open(op, t)
			continue
		case op == 5 || op == 11:
			v.close(op)
			continue
		case op >= 12 && op <= 14:
			v.branch(r, op)
			continue
		case op == 15:
			v.expect(f.sig.result)
			v.diverge()
		case op == 16:
			i := r.ref(len(m.funcs))
			ins.arg = uint64(i)
			v.call(m.funcs[i].sig)
		case op == 17:
			i := r.ref(len(m.types))
			ins.arg = uint64(i)
			check(m.table != nil && r.next() == 0)
			v.expect(i32)
			v.call(m.types[i])
		case op == 26:
			v.pop()
		case op == 27:
			v.expect(i32)
			b, a := v.pop(), v.pop()
			check(a == 0 || b == 0 || a == b)
			// A polymorphic select can itself leave an unknown operand.
			v.types = append(v.types, a|b)
		case op >= 32 && op <= 34:
			i := r.ref(len(v.localTypes))
			ins.arg = uint64(i)
			ty := v.localTypes[i]
			if op != 32 {
				v.expect(ty)
			}
			if op != 33 {
				v.push(ty)
			}
		case op == 35 || op == 36:
			i := r.ref(len(m.globals))
			ins.arg = uint64(i)
			g := m.globals[i]
			if op == 35 {
				v.push(g.ty)
			} else {
				check(g.mutable)
				v.expect(g.ty)
			}
		case op >= 40 && op <= 62:
			ins.aux = memoryShape[op-40]
			check(m.mem != nil && r.index() <= ins.aux&3)
			ins.arg = uint64(r.index())
			t := byte(ins.aux >> 8)
			if op >= 54 {
				v.expect(t)
			}
			v.expect(i32)
			if op < 54 {
				v.push(t)
			}
		case op == 63 || op == 64:
			check(m.mem != nil && r.next() == 0)
			if op == 64 {
				v.expect(i32)
			}
			v.push(i32)
		case op >= 65 && op <= 68:
			ins.arg = r.literal(op)
			v.push(192 - op)
		default:
			from, n, to := numericShape(op)
			for range n {
				v.expect(from)
			}
			v.push(to)
			ins.aux = n
		}
		f.code = append(f.code, ins)
	}
	check(len(r.data) == 0)
}
