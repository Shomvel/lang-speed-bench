package minisql

import (
	"bench/input"
	"strconv"
	"strings"
)

type lexer struct{ rest, tok string }

func alpha(c byte) bool { return c == '_' || c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z' }
func digit(c byte) bool { return c >= '0' && c <= '9' }
func (l *lexer) step() {
	s := strings.TrimLeft(l.rest, " \t\r\n")
	if len(s) == 0 {
		l.tok = ""
		l.rest = ""
		return
	}
	c := s[0]
	end := 1
	switch {
	case alpha(c):
		for end < len(s) && (alpha(s[end]) || digit(s[end])) {
			end++
		}
	case digit(c):
		for end < len(s) && digit(s[end]) {
			end++
		}
	case c == '\'':
		i := strings.IndexByte(s[1:], '\'')
		input.Require(i >= 0)
		end = i + 2
	case (c == '<' || c == '>') && len(s) > 1 && s[1] == '=':
		end++
	}
	l.tok, l.rest = s[:end], s[end:]
	if alpha(c) {
		l.tok = strings.ToLower(l.tok)
	}
}
func (l *lexer) eat(token string) bool {
	if l.tok != token {
		return false
	}
	l.step()
	return true
}
func (l *lexer) expect(token string) { input.Require(l.eat(token)) }
func (l *lexer) name() string {
	s := l.tok
	input.Require(len(s) > 0 && alpha(s[0]))
	l.step()
	return s
}
func (l *lexer) number() int64 {
	input.Require(len(l.tok) > 0 && digit(l.tok[0]))
	x, err := strconv.ParseUint(l.tok, 10, 32)
	input.Require(err == nil)
	l.step()
	return int64(x)
}

type node struct {
	op, name string
	value    int64
	col      *column
}
type field struct {
	alias, agg string
	code       []node
	text       bool
}
type link struct {
	name string
	keys [][2]string
}
type predicate struct {
	name, op, literal string
	value             int64
}
type order struct {
	alias string
	desc  bool
	field int
}
type query struct {
	fields  []field
	base    string
	joins   []link
	filters []predicate
	groups  []string
	order   []order
	limit   int
}

// Emit a postfix program while climbing operator precedence.
func (l *lexer) expr(f *field, prec, depth int) {
	input.Require(depth < 16 && len(f.code) < 64)
	if l.eat("(") {
		l.expr(f, 0, depth+1)
		l.expect(")")
	} else if len(l.tok) > 0 && digit(l.tok[0]) {
		f.code = append(f.code, node{op: "literal", value: l.number()})
	} else {
		f.code = append(f.code, node{op: "column", name: l.name()})
	}
	for {
		op := l.tok
		p := 0
		switch op {
		case "+", "-":
			p = 1
		case "*", "/":
			p = 2
		}
		if p <= prec {
			return
		}
		l.step()
		l.expr(f, p, depth+1)
		input.Require(len(f.code) < 64)
		f.code = append(f.code, node{op: op})
	}
}
func (l *lexer) field() field {
	var f field
	switch l.tok {
	case "sum", "avg", "count":
		f.agg = l.tok
		l.step()
		l.expect("(")
	}
	if f.agg == "count" {
		l.expect("*")
	} else {
		l.expr(&f, 0, 0)
	}
	if f.agg != "" {
		l.expect(")")
	}
	if l.eat("as") {
		f.alias = l.name()
	} else {
		input.Require(f.agg == "" && len(f.code) == 1 && f.code[0].op == "column")
		f.alias = f.code[0].name
	}
	return f
}
func parse(sql string) *query {
	l := lexer{rest: sql}
	l.step()
	q := &query{limit: 1000000}
	l.expect("select")
	for {
		input.Require(len(q.fields) < maxFields)
		q.fields = append(q.fields, l.field())
		if !l.eat(",") {
			break
		}
	}
	l.expect("from")
	q.base = l.name()
	for l.eat("join") {
		j := link{name: l.name()}
		l.expect("on")
		for {
			input.Require(len(j.keys) < 2)
			a := l.name()
			l.expect("=")
			j.keys = append(j.keys, [2]string{a, l.name()})
			if !l.eat("and") {
				break
			}
		}
		q.joins = append(q.joins, j)
	}
	if l.eat("where") {
		for {
			p := predicate{name: l.name(), op: l.tok}
			switch p.op {
			case "=", "<", "<=", ">", ">=", "like":
				l.step()
			default:
				panic(input.Invalid{})
			}
			if strings.HasPrefix(l.tok, "'") {
				p.literal = l.tok
				l.step()
			} else {
				p.value = l.number()
			}
			q.filters = append(q.filters, p)
			if !l.eat("and") {
				break
			}
		}
	}
	if l.eat("group") {
		l.expect("by")
		for {
			q.groups = append(q.groups, l.name())
			if !l.eat(",") {
				break
			}
		}
	}
	if l.eat("order") {
		l.expect("by")
		for {
			k := order{alias: l.name(), desc: l.eat("desc")}
			if !k.desc {
				l.eat("asc")
			}
			q.order = append(q.order, k)
			if !l.eat(",") {
				break
			}
		}
	}
	if l.eat("limit") {
		q.limit = int(l.number())
	}
	l.eat(";")
	input.Require(l.tok == "")
	return q
}
