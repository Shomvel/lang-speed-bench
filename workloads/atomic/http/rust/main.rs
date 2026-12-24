use rustix::buffer::spare_capacity;
use rustix::event::epoll::{self, EventData, EventFlags};
use rustix::net::{self, sockopt, AddressFamily, SocketFlags, SocketType};
use std::io::{self, ErrorKind, Read, Write};
use std::net::{Ipv4Addr, SocketAddrV4, TcpListener, TcpStream};

#[derive(PartialEq, Eq)]
enum Route {
    Bad,
    Missing,
    Plain,
    Json,
    Health,
    Stop,
}

fn trim(mut b: &[u8]) -> &[u8] {
    while matches!(b.first(), Some(b' ' | b'\t')) {
        b = &b[1..];
    }
    while matches!(b.last(), Some(b' ' | b'\t')) {
        b = &b[..b.len() - 1];
    }
    b
}

fn header_len(input: &[u8], scan: usize) -> Result<usize, ()> {
    for i in scan..input.len() {
        if input[i] == b'\r' && i + 1 < input.len() && input[i + 1] != b'\n' {
            return Err(());
        }
        if input[i] == b'\n' {
            if i == 0 || input[i - 1] != b'\r' {
                return Err(());
            }
            if i >= 3 && input[i - 2] == b'\n' && input[i - 3] == b'\r' {
                return Ok(i + 1);
            }
        }
    }
    Ok(0)
}

fn token(c: u8) -> bool {
    c.is_ascii_alphanumeric() || b"!#$%&'*+-.^_\x60|~".contains(&c)
}

// header_len has already checked CRLF framing, including the final blank line.
fn parse_request(header: &[u8]) -> Option<(Route, bool)> {
    if !header.starts_with(b"GET /") {
        return None;
    }
    let mut pos = 5;
    while pos < header.len() && header[pos] != b' ' {
        let c = header[pos];
        if !c.is_ascii_graphic() || c == b'#' {
            return None;
        }
        pos += 1;
    }
    let target = &header[4..pos];
    if header.len() - pos < 13 || !header[pos..].starts_with(b" HTTP/1.1\r\n") {
        return None;
    }
    pos += 11;
    let (mut host, mut length, mut close) = (false, false, false);
    while pos < header.len() - 2 {
        let start = pos;
        while pos < header.len() && token(header[pos]) {
            pos += 1;
        }
        if pos == start || header.get(pos) != Some(&b':') {
            return None;
        }
        let key = &header[start..pos];
        pos += 1;
        let first = pos;
        while pos < header.len() && header[pos] != b'\r' {
            let c = header[pos];
            if (c < 32 && c != 9) || c == 127 {
                return None;
            }
            pos += 1;
        }
        let value = trim(&header[first..pos]);
        pos += 2;
        if key.eq_ignore_ascii_case(b"host") {
            if host || value.is_empty() {
                return None;
            }
            host = true;
        } else if key.eq_ignore_ascii_case(b"transfer-encoding") {
            return None;
        } else if key.eq_ignore_ascii_case(b"content-length") {
            if length || value.is_empty() || value.iter().any(|&c| c != b'0') {
                return None;
            }
            length = true;
        } else if key.eq_ignore_ascii_case(b"connection") && !close {
            close = value
                .split(|&c| c == b',')
                .any(|v| trim(v).eq_ignore_ascii_case(b"close"));
        }
    }
    if !host || pos != header.len() - 2 {
        return None;
    }
    let route = match target {
        b"/plaintext" => Route::Plain,
        b"/json" => Route::Json,
        b"/health" => Route::Health,
        b"/__stop" => Route::Stop,
        _ => Route::Missing,
    };
    close |= route == Route::Stop;
    Some((route, close))
}

struct Client {
    peer: Option<TcpStream>,
    input: [u8; 8192],
    output: [u8; 4096],
    queued: usize,
    used: usize,
    scan: usize,
    sent: usize,
    close: bool,
    stop: bool,
    writing: bool,
}

impl Client {
    fn new() -> Self {
        Self {
            peer: None,
            input: [0; 8192],
            output: [0; 4096],
            queued: 0,
            used: 0,
            scan: 0,
            sent: 0,
            close: false,
            stop: false,
            writing: false,
        }
    }
    fn append(&mut self, bytes: &[u8]) {
        let end = self.queued + bytes.len();
        self.output[self.queued..end].copy_from_slice(bytes);
        self.queued = end;
    }
    fn byte(&mut self, c: u8) {
        self.output[self.queued] = c;
        self.queued += 1;
    }
    #[inline]
    fn quoted<const N: usize>(&mut self, value: &[u8; N]) {
        self.byte(b'"');
        for &c in value {
            if c == b'"' || c == b'\\' {
                self.byte(b'\\');
            }
            self.byte(c);
        }
        self.byte(b'"');
    }
    fn response(&mut self, route: Route, close: bool) {
        self.close = close;
        self.stop = route == Route::Stop;
        self.append(match route {
            Route::Bad => b"HTTP/1.1 400 Bad Request\r\n",
            Route::Missing => b"HTTP/1.1 404 Not Found\r\n",
            _ => b"HTTP/1.1 200 OK\r\n",
        });
        self.append(if route == Route::Json {
            b"Content-Type: application/json\r\n"
        } else {
            b"Content-Type: text/plain\r\n"
        });
        self.append(b"Content-Length: ");
        self.append(match route {
            Route::Json => b"27",
            Route::Plain => b"13",
            Route::Bad => b"11",
            Route::Missing => b"9",
            _ => b"2",
        });
        self.append(if close {
            b"\r\nConnection: close\r\n\r\n"
        } else {
            b"\r\nConnection: keep-alive\r\n\r\n"
        });
        if route == Route::Json {
            self.byte(b'{');
            self.quoted(b"message");
            self.byte(b':');
            self.quoted(b"Hello, World!");
            self.byte(b'}');
        } else {
            self.append(match route {
                Route::Bad => b"Bad Request",
                Route::Missing => b"Not Found",
                Route::Plain => b"Hello, World!",
                _ => b"OK",
            });
        }
    }
    fn batch(&mut self) {
        let mut consumed = 0;
        for _ in 0..16 {
            if self.close {
                break;
            }
            let rest = &self.input[consumed..self.used];
            let end = header_len(rest, self.scan);
            self.scan = 0;
            match end {
                Ok(0) if rest.len() < self.input.len() => {
                    self.scan = rest.len().saturating_sub(1);
                    break;
                }
                Err(()) | Ok(0) => {
                    self.response(Route::Bad, true);
                    break;
                }
                Ok(n) => {
                    let (route, close) = parse_request(&rest[..n]).unwrap_or((Route::Bad, true));
                    self.response(route, close);
                    consumed += n;
                }
            }
        }
        if consumed != 0 {
            self.input.copy_within(consumed..self.used, 0);
            self.used -= consumed;
        }
    }
    fn service(&mut self) -> bool {
        if !self.writing {
            match self
                .peer
                .as_mut()
                .unwrap()
                .read(&mut self.input[self.used..])
            {
                Ok(0) => return false,
                Err(e) => {
                    return matches!(e.kind(), ErrorKind::WouldBlock | ErrorKind::Interrupted)
                }
                Ok(n) => self.used += n,
            }
        }
        loop {
            if self.queued == 0 {
                self.batch();
            }
            if self.queued == 0 {
                self.writing = false;
                return true;
            }
            while self.sent < self.queued {
                match self.peer.as_mut().unwrap().write(&self.output[self.sent..self.queued]) {
                    Ok(0) => return false,
                    Ok(n) => self.sent += n,
                    Err(e) if e.kind() == ErrorKind::Interrupted => continue,
                    Err(e) if e.kind() == ErrorKind::WouldBlock => {
                        self.writing = true;
                        return true;
                    }
                    Err(_) => return false,
                }
            }
            self.sent = 0;
            self.queued = 0;
            if self.close {
                return false;
            }
        }
    }
}

fn event_loop(port: u16) -> io::Result<()> {
    let fd = net::socket_with(
        AddressFamily::INET,
        SocketType::STREAM,
        SocketFlags::CLOEXEC | SocketFlags::NONBLOCK,
        None,
    )?;
    sockopt::set_socket_reuseaddr(&fd, true)?;
    sockopt::set_socket_reuseport(&fd, true)?;
    net::bind(&fd, &SocketAddrV4::new(Ipv4Addr::LOCALHOST, port))?;
    net::listen(&fd, 128)?;
    let listener = TcpListener::from(fd);
    let poll = epoll::create(epoll::CreateFlags::CLOEXEC)?;
    epoll::add(&poll, &listener, EventData::new_u64(128), EventFlags::IN)?;
    let mut clients: Vec<Client> = (0..128).map(|_| Client::new()).collect();
    let mut events = Vec::with_capacity(129);
    loop {
        match epoll::wait(&poll, spare_capacity(&mut events), None) {
            Err(rustix::io::Errno::INTR) => continue,
            Err(e) => return Err(e.into()),
            Ok(_) => (),
        }
        for event in events.drain(..) {
            let data = event.data;
            let index = data.u64() as usize;
            if index == 128 {
                loop {
                    let (peer, _) = match listener.accept() {
                        Ok(r) => r,
                        Err(e) if e.kind() == ErrorKind::WouldBlock => break,
                        Err(e) if e.kind() == ErrorKind::Interrupted => continue,
                        Err(e) => return Err(e),
                    };
                    let Some(j) = clients.iter().position(|x| x.peer.is_none()) else {
                        continue;
                    };
                    peer.set_nonblocking(true)?;
                    peer.set_nodelay(true)?;
                    epoll::add(&poll, &peer, EventData::new_u64(j as u64), EventFlags::IN)?;
                    clients[j].peer = Some(peer);
                }
                continue;
            }
            let c = &mut clients[index];
            let writing = c.writing;
            if !c.service() {
                c.peer = None;
                if c.stop && c.queued == 0 {
                    return Ok(());
                }
                c.used = 0;
                c.scan = 0;
                c.sent = 0;
                c.stop = false;
                c.close = false;
                c.writing = false;
                c.queued = 0;
            } else if writing != c.writing {
                epoll::modify(
                    &poll,
                    c.peer.as_ref().unwrap(),
                    data,
                    if c.writing {
                        EventFlags::OUT
                    } else {
                        EventFlags::IN
                    },
                )?;
            }
        }
    }
}

pub fn serve(port: &str) -> Result<(), ()> {
    let port = port.parse().map_err(|_| ())?;
    if port == 0 {
        return Err(());
    }
    event_loop(port).map_err(|_| ())
}
