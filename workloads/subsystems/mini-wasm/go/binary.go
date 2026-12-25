package miniwasm

import (
	"encoding/binary"
	"unicode/utf8"
)

const (
	i32      = 127
	i64      = 126
	f32      = 125
	f64      = 124
	page     = 65536
	maxArena = 256 << 20
	maxStack = 262144
	maxDepth = 1024
)

type status byte

const (
	invalid status = iota + 1
	unlinked
	trap
	exhausted
)

func check(ok bool) {
	if !ok {
		panic(invalid)
	}
}
func scalar(t byte) bool { return t >= f64 && t <= i32 }

type reader struct{ data []byte }

func (r *reader) take(n int) []byte {
	check(n <= len(r.data))
	x := r.data[:n]
	r.data = r.data[n:]
	return x
}
func (r *reader) next() byte   { return r.take(1)[0] }
func (r *reader) word() int    { return int(binary.LittleEndian.Uint32(r.take(4))) }
func (r *reader) bits() uint64 { return binary.LittleEndian.Uint64(r.take(8)) }

func (r *reader) leb(width int, signed bool) uint64 {
	var value uint64
	for shift := 0; shift < width; shift += 7 {
		b := r.next()
		part := b & 127
		if left := width - shift; left < 7 {
			// Unused bits must extend the sign, or be zero for an unsigned index.
			top := byte(1 << (left - 1))
			if signed {
				check(part < top || part >= 128-top)
			} else {
				check(part < 2*top)
			}
		}
		value |= uint64(part) << shift
		if b < 128 {
			if signed && b&64 != 0 {
				value |= ^uint64(0) << (shift + 7)
			}
			if width == 32 {
				return uint64(uint32(value))
			}
			return value
		}
	}
	panic(invalid)
}
func (r *reader) index() int        { return int(r.leb(32, false)) }
func (r *reader) ref(bound int) int { i := r.index(); check(i < bound); return i }
func (r *reader) blob() []byte      { return r.take(r.index()) }
func (r *reader) name(n int) string {
	s := r.take(n)
	check(utf8.Valid(s))
	return string(s)
}
func (r *reader) literal(op byte) uint64 {
	switch op {
	case 65:
		return r.leb(32, true)
	case 66:
		return r.leb(64, true)
	case 67:
		return uint64(r.word())
	default:
		return r.bits()
	}
}
