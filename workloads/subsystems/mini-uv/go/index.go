package miniuv

import (
	"bench/input"
	"sort"
	"strings"
)

type version [3]int

func (v version) less(w version) bool {
	for i, x := range v {
		if x != w[i] {
			return x < w[i]
		}
	}
	return false
}
func (v version) after(i int) version {
	v[i]++
	clear(v[i+1:])
	return v
}
func parseVersion(s string) (version, int) {
	var v version
	n := 0
	for part := range strings.SplitSeq(s, ".") {
		input.Require(n < 3 && len(part) > 0 && len(part) <= 8 && (len(part) == 1 || part[0] != '0'))
		for i := 0; i < len(part); i++ {
			c := part[i]
			input.Require(c >= '0' && c <= '9')
			v[n] = v[n]*10 + int(c-'0')
		}
		n++
	}
	return v, n
}
func releaseVersion(s string) version {
	v, n := parseVersion(s)
	input.Require(n == 3)
	return v
}

func interval(req string) (version, version) {
	lo, hi := version{}, version{100000000, 0, 0}
	if req == "*" {
		return lo, hi
	}
	for part := range strings.SplitSeq(req, ",") {
		i := 0
		for i < len(part) && (part[i] < '0' || part[i] > '9') {
			i++
		}
		v, n := parseVersion(part[i:])
		a, b := lo, hi
		switch part[:i] {
		case "", "^":
			stable := 0
			for stable < n-1 && v[stable] == 0 {
				stable++
			}
			a, b = v, v.after(stable)
		case "~":
			a, b = v, v.after(min(1, n-1))
		case "=":
			a, b = v, v.after(n-1)
		case ">=":
			a = v
		case ">":
			a = v.after(n - 1)
		case "<":
			b = v
		case "<=":
			b = v.after(n - 1)
		default:
			panic(input.Invalid{})
		}
		if lo.less(a) {
			lo = a
		}
		if b.less(hi) {
			hi = b
		}
	}
	return lo, hi
}

type span struct{ start, end int }
type edge struct {
	name, req string
	pkg       int
	allowed   uint64
}
type release struct {
	text string
	ver  version
	deps span
}
type pkg struct {
	name     string
	releases span
}

func (p pkg) universe() uint64 { return uint64(2)<<(p.releases.end-p.releases.start) - 1 }

type project struct {
	name, version string
	deps          span
}
type index struct {
	packages []pkg
	releases []release
	edges    []edge
	projects []project
}

type reader struct {
	text string
	pos  int
	db   *index
}

func (r *reader) eat(c byte) bool {
	if r.pos >= len(r.text) || r.text[r.pos] != c {
		return false
	}
	r.pos++
	return true
}
func (r *reader) expect(c byte) { input.Require(r.eat(c)) }
func (r *reader) token(name bool) string {
	r.expect('"')
	start := r.pos
	for r.pos < len(r.text) && r.text[r.pos] != '"' {
		c := r.text[r.pos]
		if name {
			input.Require(c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z' || c >= '0' && c <= '9' || c == '-' || c == '_')
		} else {
			input.Require(c >= 33 && c <= 126 && c != '\\')
		}
		r.pos++
	}
	text := r.text[start:r.pos]
	input.Require(text != "")
	r.expect('"')
	return text
}
func (r *reader) deps(owner string) span {
	db := r.db
	start := len(db.edges)
	r.expect('[')
	prev := ""
	for !r.eat(']') {
		if prev != "" {
			r.expect(',')
		}
		r.expect('[')
		name := r.token(true)
		input.Require(name != owner && name > prev)
		r.expect(',')
		req := r.token(false)
		r.expect(']')
		db.edges = append(db.edges, edge{name: name, req: req})
		prev = name
	}
	return span{start, len(db.edges)}
}
func (r *reader) readPackage() {
	db := r.db
	r.expect('[')
	owner := r.token(true)
	input.Require(len(db.packages) == 0 || owner > db.packages[len(db.packages)-1].name)
	r.expect(',')
	r.expect('[')
	start := len(db.releases)
	for !r.eat(']') {
		n := len(db.releases) - start
		input.Require(n < 62)
		if n > 0 {
			r.expect(',')
		}
		r.expect('[')
		text := r.token(false)
		ver := releaseVersion(text)
		input.Require(n == 0 || db.releases[start+n-1].ver.less(ver))
		r.expect(',')
		deps := r.deps(owner)
		r.expect(']')
		db.releases = append(db.releases, release{text, ver, deps})
	}
	input.Require(len(db.releases) > start)
	r.expect(']')
	db.packages = append(db.packages, pkg{owner, span{start, len(db.releases)}})
}

func parse(data []byte) *index {
	b := min(len(data), 24<<20)
	db := &index{
		packages: make([]pkg, 0, b/512), releases: make([]release, 0, b/96), edges: make([]edge, 0, b/24),
	}
	r := reader{text: string(data), db: db}
	r.expect('[')
	r.expect('[')
	for !r.eat(']') {
		if len(db.packages) > 0 {
			r.expect(',')
		}
		r.readPackage()
	}
	r.expect(',')
	r.expect('[')
	for !r.eat(']') {
		if len(db.projects) > 0 {
			r.expect(',')
		}
		r.expect('[')
		name := r.token(true)
		r.expect(',')
		text := r.token(false)
		releaseVersion(text)
		r.expect(',')
		deps := r.deps("")
		r.expect(']')
		db.projects = append(db.projects, project{name, text, deps})
	}
	r.expect(']')
	input.Require(r.pos == len(data) && len(db.projects) > 0 && len(db.packages) > 0)
	for i := range db.edges {
		e := &db.edges[i]
		p := sort.Search(len(db.packages), func(j int) bool { return db.packages[j].name >= e.name })
		input.Require(p < len(db.packages) && db.packages[p].name == e.name)
		e.pkg = p
		lo, hi := interval(e.req)
		rel := db.packages[p].releases
		for j, v := range db.releases[rel.start:rel.end] {
			if !v.ver.less(lo) && v.ver.less(hi) {
				e.allowed |= uint64(2) << j
			}
		}
	}
	return db
}
