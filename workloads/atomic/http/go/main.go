//go:build linux && amd64

package http

import (
	"bench/input"
	"bytes"
	"strconv"
	"syscall"
)

const (
	bad = iota
	missing
	plain
	json
	health
	stop
)

func equalCI(a []byte, b string) bool {
	if len(a) != len(b) {
		return false
	}
	for i, c := range a {
		if c >= 'A' && c <= 'Z' {
			c += 32
		}
		if c != b[i] {
			return false
		}
	}
	return true
}

func token(c byte) bool {
	return c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z' || c >= '0' && c <= '9' || bytes.IndexByte([]byte("!#$%&'*+-.^_\x60|~"), c) >= 0
}

func headerLen(data []byte, scan int) int {
	for i := scan; i < len(data); i++ {
		if data[i] == '\r' && i+1 < len(data) && data[i+1] != '\n' {
			return -1
		}
		if data[i] == '\n' {
			if i == 0 || data[i-1] != '\r' {
				return -1
			}
			if i >= 3 && data[i-2] == '\n' && data[i-3] == '\r' {
				return i + 1
			}
		}
	}
	return 0
}

func parseRequest(h []byte) (int, bool) {
	if !bytes.HasPrefix(h, []byte("GET /")) {
		return bad, true
	}
	p := 5
	for p < len(h) && h[p] != ' ' {
		c := h[p]
		if c < 33 || c > 126 || c == '#' {
			return bad, true
		}
		p++
	}
	path := h[4:p]
	if len(h)-p < 13 || string(h[p:p+11]) != " HTTP/1.1\r\n" {
		return bad, true
	}
	p += 11
	host, length, close := false, false, false
	for p < len(h)-2 {
		start := p
		for p < len(h) && token(h[p]) {
			p++
		}
		if start == p || p == len(h) || h[p] != ':' {
			return bad, true
		}
		name := h[start:p]
		p++
		start = p
		for p < len(h) && h[p] != '\r' {
			c := h[p]
			p++
			if c < 32 && c != 9 || c == 127 {
				return bad, true
			}
		}
		value := bytes.Trim(h[start:p], " \t")
		p += 2
		switch {
		case equalCI(name, "host"):
			if host || len(value) == 0 {
				return bad, true
			}
			host = true
		case equalCI(name, "transfer-encoding"):
			return bad, true
		case equalCI(name, "content-length"):
			if length || len(value) == 0 {
				return bad, true
			}
			for _, b := range value {
				if b != '0' {
					return bad, true
				}
			}
			length = true
		case equalCI(name, "connection"):
			for !close && len(value) > 0 {
				v, rest, _ := bytes.Cut(value, []byte(","))
				close = equalCI(bytes.Trim(v, " \t"), "close")
				value = rest
			}
		}
	}
	if !host || p != len(h)-2 {
		return bad, true
	}
	switch string(path) {
	case "/plaintext":
		return plain, close
	case "/json":
		return json, close
	case "/health":
		return health, close
	case "/__stop":
		return stop, true
	default:
		return missing, close
	}
}

type client struct {
	fd                       int
	in                       [8192]byte
	out                      [4096]byte
	used, queued, sent, scan int
	close, stop, writing     bool
}

func (c *client) append(s string) { c.queued += copy(c.out[c.queued:], s) }
func (c *client) quote(s string) {
	c.append("\"")
	for i := 0; i < len(s); i++ {
		if s[i] == '\\' || s[i] == '"' {
			c.append("\\")
		}
		c.out[c.queued] = s[i]
		c.queued++
	}
	c.append("\"")
}

func (c *client) response(route int, close bool) {
	c.close, c.stop = close, route == stop
	switch route {
	case bad:
		c.append("HTTP/1.1 400 Bad Request\r\n")
	case missing:
		c.append("HTTP/1.1 404 Not Found\r\n")
	default:
		c.append("HTTP/1.1 200 OK\r\n")
	}
	if route == json {
		c.append("Content-Type: application/json\r\n")
	} else {
		c.append("Content-Type: text/plain\r\n")
	}
	c.append("Content-Length: ")
	c.append([...]string{"11", "9", "13", "27", "2", "2"}[route])
	if close {
		c.append("\r\nConnection: close\r\n\r\n")
	} else {
		c.append("\r\nConnection: keep-alive\r\n\r\n")
	}
	if route == json {
		c.append("{")
		c.quote("message")
		c.append(":")
		c.quote("Hello, World!")
		c.append("}")
	} else {
		c.append([...]string{"Bad Request", "Not Found", "Hello, World!", "", "OK", "OK"}[route])
	}
}

func (c *client) batch() {
	used := 0
	for i := 0; i < 16 && !c.close; i++ {
		rest := c.in[used:c.used]
		end := headerLen(rest, c.scan)
		c.scan = 0
		if end < 0 || end == 0 && len(rest) == len(c.in) {
			c.response(bad, true)
			break
		}
		if end == 0 {
			c.scan = max(0, len(rest)-1)
			break
		}
		c.response(parseRequest(rest[:end]))
		used += end
	}
	if used > 0 {
		c.used = copy(c.in[:], c.in[used:c.used])
	}
}

func (c *client) service() bool {
	if !c.writing {
		n, err := syscall.Read(c.fd, c.in[c.used:])
		if err != nil {
			return err == syscall.EAGAIN || err == syscall.EINTR
		}
		if n == 0 {
			return false
		}
		c.used += n
	}
	for {
		if c.queued == 0 {
			c.batch()
		}
		if c.queued == 0 {
			c.writing = false
			return true
		}
		for c.sent < c.queued {
			n, err := syscall.Write(c.fd, c.out[c.sent:c.queued])
			if err == syscall.EINTR {
				continue
			}
			if err == syscall.EAGAIN {
				c.writing = true
				return true
			}
			if n <= 0 {
				return false
			}
			c.sent += n
		}
		c.sent, c.queued = 0, 0
		if c.close {
			return false
		}
	}
}

func Serve(port string) {
	number, err := strconv.ParseUint(port, 10, 16)
	input.Require(err == nil && number > 0)
	const flags = syscall.SOCK_NONBLOCK | syscall.SOCK_CLOEXEC
	server, err := syscall.Socket(syscall.AF_INET, syscall.SOCK_STREAM|flags, 0)
	input.Require(err == nil)
	defer syscall.Close(server)
	poll, err := syscall.EpollCreate1(syscall.EPOLL_CLOEXEC)
	input.Require(err == nil)
	defer syscall.Close(poll)
	// SO_REUSEPORT on Linux amd64 (not exported by the frozen syscall package).
	const reusePort = 15
	for _, opt := range []int{syscall.SO_REUSEADDR, reusePort} {
		input.Require(syscall.SetsockoptInt(server, syscall.SOL_SOCKET, opt, 1) == nil)
	}
	input.Require(syscall.Bind(server, &syscall.SockaddrInet4{Port: int(number), Addr: [4]byte{127, 0, 0, 1}}) == nil)
	input.Require(syscall.Listen(server, 128) == nil)
	reg := func(op, fd, index int, writing bool) {
		ev := syscall.EpollEvent{Fd: int32(index), Events: syscall.EPOLLIN}
		if writing {
			ev.Events = syscall.EPOLLOUT
		}
		input.Require(syscall.EpollCtl(poll, op, fd, &ev) == nil)
	}
	clients := make([]client, 128)
	for i := range clients {
		clients[i].fd = -1
	}
	reg(syscall.EPOLL_CTL_ADD, server, len(clients), false)
	events := make([]syscall.EpollEvent, 129)
	for {
		n, err := syscall.EpollWait(poll, events, -1)
		if err == syscall.EINTR {
			continue
		}
		input.Require(err == nil)
		for _, ev := range events[:n] {
			index := int(ev.Fd)
			if index == len(clients) {
				for {
					fd, _, err := syscall.Accept4(server, flags)
					if err == syscall.EINTR {
						continue
					}
					if err == syscall.EAGAIN {
						break
					}
					input.Require(err == nil)
					i := 0
					for i < len(clients) && clients[i].fd >= 0 {
						i++
					}
					if i == len(clients) {
						syscall.Close(fd)
						continue
					}
					input.Require(syscall.SetsockoptInt(fd, syscall.IPPROTO_TCP, syscall.TCP_NODELAY, 1) == nil)
					reg(syscall.EPOLL_CTL_ADD, fd, i, false)
					clients[i].fd = fd
				}
				continue
			}
			c := &clients[index]
			writing := c.writing
			if !c.service() {
				syscall.Close(c.fd)
				if c.stop && c.queued == 0 {
					return
				}
				c.fd, c.used, c.queued, c.sent, c.scan = -1, 0, 0, 0, 0
				c.close, c.stop, c.writing = false, false, false
			} else if writing != c.writing {
				reg(syscall.EPOLL_CTL_MOD, c.fd, index, c.writing)
			}
		}
	}
}
