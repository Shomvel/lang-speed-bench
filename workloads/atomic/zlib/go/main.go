package zlib

import (
	"bench/input"
	"encoding/binary"
)

type bits struct {
	data      []byte
	pos, have int
	word      uint64
}

func (b *bits) peek(n int) int {
	for b.have < n && b.pos < len(b.data) {
		b.word |= uint64(b.data[b.pos]) << b.have
		b.pos++
		b.have += 8
	}
	return int(b.word) & (1<<n - 1)
}

func (b *bits) take(n int) int {
	v := b.peek(n)
	input.Require(n <= b.have)
	b.have -= n
	b.word >>= n
	return v
}

type huff []uint32

// Leaves store symbol:width; the 0x10 bit marks a secondary table.
func build(lengths []int, codes bool) huff {
	var counts, next [16]int
	for _, n := range lengths {
		if n > 0 {
			counts[n]++
		}
	}
	space := 1
	for k := 1; k <= 15; k++ {
		next[k] = (next[k-1] + counts[k-1]) * 2
		space = space*2 - counts[k]
		input.Require(space >= 0)
	}
	input.Require(space == 0 || !codes && (space == 32768 || space == 16384 && counts[1] == 1))
	table := make(huff, 512)
	var reversed [288]int
	for s, n := range lengths {
		if n == 0 {
			continue
		}
		c, r := next[n], 0
		next[n]++
		for range n {
			r = r*2 + (c & 1)
			c >>= 1
		}
		reversed[s] = r
		if n > 9 {
			table[r&511] = max(table[r&511], uint32(n-9))
		}
	}

	end := 512
	for i, w := range table {
		if w == 0 {
			continue
		}
		table[i] = uint32(end)<<8 | 16 | w
		end += 1 << w
	}
	table = append(table, make(huff, end-512)...)
	for s, n := range lengths {
		if n == 0 {
			continue
		}
		i, base, size := reversed[s], 0, 512
		if n > 9 {
			branch := table[i&511]
			base, size = int(branch>>8), 1<<(branch&15)
			i >>= 9
			n -= 9
		}
		for ; i < size; i += 1 << n {
			table[base+i] = uint32(s<<8 | n)
		}
	}
	return table
}

func (t huff) decode(b *bits) int {
	v := t[b.peek(9)]
	if v&16 != 0 {
		b.take(9)
		v = t[int(v>>8)+b.peek(int(v&15))]
	}
	input.Require(v != 0)
	b.take(int(v & 15))
	return int(v >> 8)
}

func (b *bits) trees(kind int) (huff, huff) {
	var lens [320]int
	nl, nd := 288, 32
	if kind == 1 {
		for i := range lens {
			switch {
			case i < 144:
				lens[i] = 8
			case i < 256:
				lens[i] = 9
			case i < 280:
				lens[i] = 7
			case i < 288:
				lens[i] = 8
			default:
				lens[i] = 5
			}
		}
	} else {
		nl, nd = b.take(5)+257, b.take(5)+1
		input.Require(nl <= 286 && nd <= 30)
		order := [...]int{16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15}
		var cl [19]int
		for _, index := range order[:b.take(4)+4] {
			cl[index] = b.take(3)
		}
		code := build(cl[:], true)
		for i := 0; i < nl+nd; {
			v, n := code.decode(b), 1
			switch v {
			case 16:
				input.Require(i > 0)
				v, n = lens[i-1], b.take(2)+3
			case 17:
				v, n = 0, b.take(3)+3
			case 18:
				v, n = 0, b.take(7)+11
			}
			input.Require(i+n <= nl+nd)
			for range n {
				lens[i] = v
				i++
			}
		}
	}
	input.Require(lens[256] > 0)
	return build(lens[:nl], false), build(lens[nl:nl+nd], false)
}

var lengths = [...]int{3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43, 51, 59, 67, 83, 99, 115, 131, 163, 195, 227, 258}
var distances = [...]int{1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513, 769, 1025, 1537, 2049, 3073, 4097, 6145, 8193, 12289, 16385, 24577}

func (b *bits) inflateBlock(kind int, out []byte, pos int) int {
	lit, dist := b.trees(kind)
	for {
		sym := lit.decode(b)
		if sym < 256 {
			input.Require(pos < len(out))
			out[pos] = byte(sym)
			pos++
			continue
		}
		if sym == 256 {
			return pos
		}
		input.Require(sym <= 285)
		k := sym - 257
		n := lengths[k]
		if k >= 8 && k != 28 {
			n += b.take(k/4 - 1)
		}
		d := dist.decode(b)
		input.Require(d < 30)
		back := distances[d] + b.take(max(0, d/2-1))
		stop := pos + n
		input.Require(back <= pos && stop <= len(out))
		// Overlapping matches must read the bytes just written.
		for ; pos < stop; pos++ {
			out[pos] = out[pos-back]
		}
	}
}

func crc32(data []byte) uint32 {
	var table [256]uint32
	for i := range table {
		x := uint32(i)
		for range 8 {
			x = x>>1 ^ ((0 - (x & 1)) & 0xedb88320)
		}
		table[i] = x
	}
	crc := ^uint32(0)
	for _, x := range data {
		crc = table[byte(crc)^x] ^ crc>>8
	}
	return ^crc
}

func Run(mode string, data []byte) []byte {
	le := binary.LittleEndian
	input.Require(mode == "inflate" && len(data) >= 18 && le.Uint32(data) == 0x00088b1f)
	n := int(le.Uint32(data[len(data)-4:]))
	input.Require(n <= 64<<20)
	out := make([]byte, n)
	b := bits{data: data[10 : len(data)-8]}
	pos := 0
	for {
		last, kind := b.take(1), b.take(2)
		input.Require(kind != 3)
		if kind == 0 {
			b.take(b.have % 8)
			count := b.take(16)
			input.Require(count^b.take(16) == 65535 && b.have == 0 && count <= n-pos && count <= len(b.data)-b.pos)
			copy(out[pos:], b.data[b.pos:b.pos+count])
			b.pos += count
			pos += count
		} else {
			pos = b.inflateBlock(kind, out, pos)
		}
		if last == 1 {
			break
		}
	}
	input.Require(b.pos == len(b.data) && b.have < 8 && pos == n && crc32(out) == le.Uint32(data[len(data)-8:]))
	return out
}
