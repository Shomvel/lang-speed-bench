package jq

import (
	"bench/input"
	"slices"
	"unicode/utf8"
)

type token struct{ kind, off, size, next uint32 }

const (
	atom uint32 = iota
	str
	escaped
	key
	escapedKey
	object
	array
	endObject
	endArray
)

type parser struct {
	src, arena, out []byte
	pos             int
	tape            []token
	stack           [512]uint32
}

func (p *parser) at() byte {
	if p.pos < len(p.src) {
		return p.src[p.pos]
	}
	return 0
}

func (p *parser) eat(b byte) bool {
	if p.at() != b {
		return false
	}
	p.pos++
	return true
}

func (p *parser) ws() {
	for {
		switch p.at() {
		case ' ', '\t', '\n', '\r':
			p.pos++
		default:
			return
		}
	}
}

func (p *parser) push(k uint32, off, size int) {
	if len(p.tape) == 4096 {
		hint := min(1<<20, max(8192, (len(p.src)+3)/4))
		p.tape = slices.Grow(p.tape, hint-4096)
	}
	p.tape = append(p.tape, token{k, uint32(off), uint32(size), uint32(len(p.tape) + 1)})
}

func digit(c byte) bool { return c >= '0' && c <= '9' }

func (p *parser) hex4() rune {
	var n rune
	for range 4 {
		c := p.at()
		p.pos++
		n *= 16
		if digit(c) {
			n += rune(c - '0')
		} else {
			c |= 32
			input.Require(c >= 'a' && c <= 'f')
			n += rune(c - 'a' + 10)
		}
	}
	return n
}

func (p *parser) escape() {
	c := p.at()
	p.pos++
	switch c {
	case '"', '\\', '/':
	case 'b':
		c = 8
	case 'f':
		c = 12
	case 'n':
		c = 10
	case 'r':
		c = 13
	case 't':
		c = 9
	case 'u':
		u := p.hex4()
		if u >= 0xd800 && u <= 0xdbff {
			input.Require(p.eat('\\') && p.eat('u'))
			lo := p.hex4()
			input.Require(lo >= 0xdc00 && lo <= 0xdfff)
			u = 0x10000 + (u-0xd800)*1024 + (lo - 0xdc00)
		} else {
			input.Require(u < 0xdc00 || u > 0xdfff)
		}
		p.arena = utf8.AppendRune(p.arena, u)
		return
	default:
		panic(input.Invalid{})
	}
	p.arena = append(p.arena, c)
}

// Plain strings remain views of src. Copy only as soon as we see an escape.
func (p *parser) quoted(kind uint32) {
	input.Require(p.eat('"'))
	start, segment, base := p.pos, p.pos, len(p.arena)
	for p.pos < len(p.src) {
		c := p.src[p.pos]
		p.pos++
		input.Require(c >= 32)
		if c == '"' || c == '\\' {
			if c == '"' && segment == start {
				p.push(kind, start, p.pos-1-start)
				return
			}
			p.arena = append(p.arena, p.src[segment:p.pos-1]...)
			if c == '"' {
				p.push(kind+1, base, len(p.arena)-base)
				return
			}
			p.escape()
			segment = p.pos
		} else if c >= 128 {
			_, size := utf8.DecodeRune(p.src[p.pos-1:])
			input.Require(size > 1)
			p.pos += size - 1
		}
	}
	panic(input.Invalid{})
}

func (p *parser) digits() {
	input.Require(digit(p.at()))
	for digit(p.at()) {
		p.pos++
	}
}

func (p *parser) scalar() {
	start := p.pos
	var lit string
	switch p.at() {
	case 't':
		lit = "true"
	case 'f':
		lit = "false"
	case 'n':
		lit = "null"
	default:
		p.eat('-')
		if !p.eat('0') {
			p.digits()
		}
		if p.eat('.') {
			p.digits()
		}
		if p.eat('e') || p.eat('E') {
			if !p.eat('-') {
				p.eat('+')
			}
			p.digits()
		}
	}
	if lit != "" {
		p.pos += len(lit)
		input.Require(p.pos <= len(p.src) && string(p.src[start:p.pos]) == lit)
	}
	p.push(atom, start, p.pos-start)
}

func (p *parser) parseValue() {
	p.tape = p.tape[:0]
	p.arena = p.arena[:0]
	depth := 0
	for {
		if depth != 0 && p.tape[p.stack[depth-1]].kind == object {
			p.quoted(key)
			p.ws()
			input.Require(p.eat(':'))
			p.ws()
		}
		switch p.at() {
		case '{', '[':
			input.Require(depth < len(p.stack))
			p.stack[depth] = uint32(len(p.tape))
			depth++
			k, close := array, byte(']')
			if p.at() == '{' {
				k, close = object, '}'
			}
			p.push(k, 0, 0)
			p.pos++
			p.ws()
			if p.at() != close {
				continue
			}
		case '"':
			p.quoted(str)
		default:
			p.scalar()
		}
		for {
			if depth == 0 {
				return
			}
			p.ws()
			if p.eat(',') {
				p.ws()
				break
			}
			depth--
			i := p.stack[depth]
			if p.tape[i].kind == object {
				input.Require(p.eat('}'))
				p.push(endObject, 0, 0)
			} else {
				input.Require(p.eat(']'))
				p.push(endArray, 0, 0)
			}
			p.tape[i].next = uint32(len(p.tape))
		}
	}
}

func (p *parser) text(i int) []byte {
	t := p.tape[i]
	data := p.src
	if t.kind == escaped || t.kind == escapedKey {
		data = p.arena
	}
	return data[t.off : t.off+t.size]
}

func (p *parser) field(i int, name string) int {
	if i >= 0 && p.tape[i].kind == object {
		for j := i + 1; j+1 < int(p.tape[i].next); j = int(p.tape[j+1].next) {
			if int(p.tape[j].size) == len(name) && string(p.text(j)) == name {
				return j + 1
			}
		}
	}
	return -1
}

func (p *parser) quote(value []byte) {
	const hex = "0123456789abcdef"
	p.out = append(p.out, '"')
	for _, c := range value {
		switch c {
		case '"', '\\':
			p.out = append(p.out, '\\', c)
		case '\n':
			p.out = append(p.out, '\\', 'n')
		case '\t':
			p.out = append(p.out, '\\', 't')
		case '\r':
			p.out = append(p.out, '\\', 'r')
		case '\b':
			p.out = append(p.out, '\\', 'b')
		case '\f':
			p.out = append(p.out, '\\', 'f')
		default:
			if c < 32 || c == 127 {
				p.out = append(p.out, '\\', 'u', '0', '0', hex[c>>4], hex[c&15])
			} else {
				p.out = append(p.out, c)
			}
		}
	}
	p.out = append(p.out, '"')
}

func (p *parser) emit(i int) {
	if i < 0 {
		p.out = append(p.out, "null"...)
		return
	}
	comma := false
	for end := int(p.tape[i].next); i < end; i++ {
		k := p.tape[i].kind
		if comma && k != endObject && k != endArray {
			p.out = append(p.out, ',')
		}
		comma = k != object && k != array && k != key && k != escapedKey
		switch k {
		case object:
			p.out = append(p.out, '{')
		case array:
			p.out = append(p.out, '[')
		case endObject:
			p.out = append(p.out, '}')
		case endArray:
			p.out = append(p.out, ']')
		case atom:
			p.out = append(p.out, p.text(i)...)
		default:
			p.quote(p.text(i))
			if k == key || k == escapedKey {
				p.out = append(p.out, ':')
			}
		}
	}
}

func (p *parser) isString(i int) bool {
	return i >= 0 && (p.tape[i].kind == str || p.tape[i].kind == escaped)
}

func (p *parser) query(mode string) {
	switch mode {
	case "compact":
		p.emit(0)
	case "name":
		i := p.field(p.field(0, "user"), "name")
		if p.isString(i) {
			p.out = append(p.out, p.text(i)...)
		} else {
			p.emit(i)
		}
	case "select":
		i := p.field(0, "status")
		if i < 0 {
			return
		}
		v := p.text(i)
		if len(v) < 3 || len(v) == 3 && v[0] < '4' {
			return
		}
		p.out = append(p.out, "{\"id\":"...)
		p.emit(p.field(p.field(0, "user"), "id"))
		p.out = append(p.out, ",\"path\":"...)
		p.emit(p.field(0, "path"))
		p.out = append(p.out, ",\"ms\":"...)
		p.emit(p.field(0, "ms"))
		p.out = append(p.out, '}')
	case "entries":
		input.Require(p.tape[0].kind == array)
		p.out = append(p.out, '{')
		for i := 1; i+1 < len(p.tape); i = int(p.tape[i].next) {
			if i != 1 {
				p.out = append(p.out, ',')
			}
			k := p.field(i, "key")
			input.Require(p.isString(k))
			p.emit(k)
			p.out = append(p.out, ':')
			p.emit(p.field(i, "value"))
		}
		p.out = append(p.out, '}')
	default:
		panic(input.Invalid{})
	}
	p.out = append(p.out, '\n')
}

func Run(mode string, src []byte) []byte {
	input.Require(len(src) <= 0x7fffffff)
	hint := len(src)
	if mode == "select" || mode == "name" {
		hint /= 8
	}
	p := parser{src: src, arena: make([]byte, 0, 4096), out: make([]byte, 0, hint), tape: make([]token, 0, 4096)}
	p.ws()
	for p.pos < len(src) {
		p.parseValue()
		p.query(mode)
		end := p.pos
		p.ws()
		input.Require(p.pos > end || p.pos == len(src))
	}
	return p.out
}
