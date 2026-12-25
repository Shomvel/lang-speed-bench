package raster2d

import (
	"bench/input"
	"encoding/binary"
)

type point struct{ x, y int32 }
type edge struct{ x, y, dx, dy, end, winding, next int32 }
type crossing struct{ x, winding int32 }
type canvas struct {
	w, h                     int32
	heads, active            []int32
	edges                    []edge
	hits                     []crossing
	coverage, frame          []byte
	first, last, left, right int32
}

func (c *canvas) add(a, b point) {
	winding := int32(1)
	if a.y > b.y {
		a, b = b, a
		winding = -1
	}
	begin, end := (a.y+1)/4, (b.y+1)/4
	if begin == end {
		return
	}
	c.first, c.last = min(c.first, begin), max(c.last, end)
	c.edges = append(c.edges, edge{a.x, a.y, b.x - a.x, b.y - a.y, end, winding, c.heads[begin]})
	c.heads[begin] = int32(len(c.edges))
}

func lerp(a, b, t float32) float32 { return a + float32((b-a)*t) }
func cubic(a, b, c, d int32, t float32) int32 {
	ab := lerp(float32(a), float32(b), t)
	bc := lerp(float32(b), float32(c), t)
	cd := lerp(float32(c), float32(d), t)
	return int32(lerp(lerp(ab, bc, t), lerp(bc, cd, t), t) + 0.5)
}

func (c *canvas) crossings(y int32) {
	for link := c.heads[y]; link != 0; link = c.edges[link-1].next {
		c.active = append(c.active, link-1)
	}
	c.heads[y] = 0
	c.hits = c.hits[:0]
	live := c.active[:0]
	for _, id := range c.active {
		e := c.edges[id]
		if y >= e.end {
			continue
		}
		live = append(live, id)
		x := ((e.x+2)*e.dy + (4*y+2-e.y)*e.dx) / (4 * e.dy)
		i := len(c.hits)
		c.hits = append(c.hits, crossing{})
		for i > 0 && c.hits[i-1].x > x {
			c.hits[i] = c.hits[i-1]
			i--
		}
		c.hits[i] = crossing{x, e.winding}
	}
	c.active = live
}

func (c *canvas) span(y, begin, end int32) {
	c.left = min(c.left, begin/64)
	c.right = max(c.right, (end+63)/64)
	for begin < end {
		x := begin / 4
		stop := min(end, 4*x+4)
		c.coverage[x/16*256+(y%16)*16+x%16] += byte(stop - begin)
		begin = stop
	}
}

func over(src, dst byte, a int) byte { return byte((int(src)*a + int(dst)*(255-a) + 127) / 255) }
func (c *canvas) blend(band int32, color []byte) {
	for tile := c.left; tile < c.right; tile++ {
		for y := range int32(16) {
			base := tile*256 + y*16
			row := ((band*16+y)*c.w + tile*16) * 4
			hits := c.coverage[base : base+16]
			dst := c.frame[row : row+64]
			for x, h := range hits {
				if h == 0 {
					continue
				}
				hits[x] = 0
				a := (int(color[3])*int(h) + 8) / 16
				p := dst[4*x : 4*x+4]
				p[0] = over(color[0], p[0], a)
				p[1] = over(color[1], p[1], a)
				p[2] = over(color[2], p[2], a)
				p[3] = over(255, p[3], a)
			}
		}
	}
}

func (c *canvas) rasterize(color []byte) {
	c.active = c.active[:0]
	c.left, c.right = c.w/16, 0
	for y := c.first; y < c.last; y++ {
		c.crossings(y)
		var prev, winding int32
		for _, hit := range c.hits {
			if winding != 0 && prev < hit.x {
				c.span(y/4, prev, hit.x)
			}
			winding += hit.winding
			prev = hit.x
		}
		if y%64 == 63 || y+1 == c.last {
			c.blend(y/64, color)
			c.left, c.right = c.w/16, 0
		}
	}
}

func Run(mode string, data []byte) []byte {
	input.Require(mode == "fill" && len(data) >= 12 && string(data[:4]) == "R2D1")
	le := binary.LittleEndian
	w, h := int32(le.Uint16(data[4:])), int32(le.Uint16(data[6:]))
	paths := le.Uint32(data[8:])
	input.Require(w > 0 && h > 0 && w <= 1024 && h <= 1024 && w%16 == 0 && h%16 == 0 && paths <= 65535)
	c := canvas{w: w, h: h, heads: make([]int32, 4*h), coverage: make([]byte, 16*w), frame: make([]byte, 4*w*h)}
	pos := 12
	read := func() point {
		input.Require(pos+4 <= len(data))
		p := point{int32(le.Uint16(data[pos:])), int32(le.Uint16(data[pos+2:]))}
		pos += 4
		input.Require(p.x <= 16*w && p.y <= 16*h)
		return p
	}
	for range paths {
		input.Require(pos+12 <= len(data))
		color := data[pos : pos+4]
		count := le.Uint32(data[pos+4:])
		pos += 8
		input.Require(count <= 65535)
		c.first, c.last = 4*h, 0
		c.edges = c.edges[:0]
		start := read()
		p := start
		for range count {
			input.Require(pos < len(data))
			tag := data[pos]
			pos++
			if tag == 1 {
				q := read()
				c.add(p, q)
				p = q
			} else {
				input.Require(tag == 3)
				a, b, u, d := p, read(), read(), read()
				for step := 1; step <= 8; step++ {
					t := float32(step) * 0.125
					q := point{cubic(a.x, b.x, u.x, d.x, t), cubic(a.y, b.y, u.y, d.y, t)}
					c.add(p, q)
					p = q
				}
			}
		}
		input.Require(start == p)
		c.rasterize(color)
	}
	input.Require(pos == len(data))
	return c.frame
}
