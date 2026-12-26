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

const CHAR_TOKEN: u8 = 1;
const CHAR_TARGET: u8 = 2;
const CHAR_VALUE: u8 = 4;

const fn build_char_class() -> [u8; 256] {
    let mut table = [0u8; 256];
    table[b'\t' as usize] = CHAR_VALUE;
    table[b' ' as usize] = CHAR_VALUE;
    let mut c = 33usize;
    while c <= 126 {
        let b = c as u8;
        let mut mask = CHAR_VALUE;
        if b != b'#' {
            mask |= CHAR_TARGET;
        }
        if b.is_ascii_alphanumeric()
            || matches!(
                b,
                b'!' | b'#'
                    | b'$'
                    | b'%'
                    | b'&'
                    | b'\''
                    | b'*'
                    | b'+'
                    | b'-'
                    | b'.'
                    | b'^'
                    | b'_'
                    | b'`'
                    | b'|'
                    | b'~'
            )
        {
            mask |= CHAR_TOKEN;
        }
        table[c] = mask;
        c += 1;
    }
    let mut c = 128usize;
    while c < 256 {
        table[c] = CHAR_VALUE;
        c += 1;
    }
    table
}

const CHAR_CLASS: [u8; 256] = build_char_class();

#[inline]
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
    for (off, &c) in input[scan..].iter().enumerate() {
        if c <= b'\r' {
            let i = scan + off;
            if c == b'\r' {
                if i + 1 < input.len() && input[i + 1] != b'\n' {
                    return Err(());
                }
            } else if c == b'\n' {
                if i == 0 || input[i - 1] != b'\r' {
                    return Err(());
                }
                if i >= 3 && input[i - 2] == b'\n' && input[i - 3] == b'\r' {
                    return Ok(i + 1);
                }
            }
        }
    }
    Ok(0)
}

// header_len has already checked CRLF framing, including the final blank line.
fn parse_request(header: &[u8]) -> Option<(Route, bool)> {
    let rest = header.strip_prefix(b"GET /")?;
    let target_end = rest
        .iter()
        .position(|&c| (CHAR_CLASS[c as usize] & CHAR_TARGET) == 0)
        .unwrap_or(rest.len());
    let target = &header[4..5 + target_end];
    let after_target = &rest[target_end..];
    if after_target.len() < 13 {
        return None;
    }
    let mut rest = after_target.strip_prefix(b" HTTP/1.1\r\n")?;
    let (mut host, mut length, mut close) = (false, false, false);
    while rest.len() > 2 {
        let name_len = rest
            .iter()
            .position(|&c| (CHAR_CLASS[c as usize] & CHAR_TOKEN) == 0)
            .unwrap_or(rest.len());
        if name_len == 0 || rest.get(name_len) != Some(&b':') {
            return None;
        }
        let key = &rest[..name_len];
        rest = &rest[name_len + 1..];
        let val_len = rest
            .iter()
            .position(|&c| (CHAR_CLASS[c as usize] & CHAR_VALUE) == 0)
            .unwrap_or(rest.len());
        if rest.get(val_len) != Some(&b'\r') {
            return None;
        }
        let value = trim(&rest[..val_len]);
        rest = rest.get(val_len + 2..)?;
        match key.len() {
            4 if key.eq_ignore_ascii_case(b"host") => {
                if host || value.is_empty() {
                    return None;
                }
                host = true;
            }
            10 if key.eq_ignore_ascii_case(b"connection") => {
                if !close {
                    close = value
                        .split(|&c| c == b',')
                        .any(|v| trim(v).eq_ignore_ascii_case(b"close"));
                }
            }
            14 if key.eq_ignore_ascii_case(b"content-length") => {
                if length || value.is_empty() || value.iter().any(|&c| c != b'0') {
                    return None;
                }
                length = true;
            }
            17 if key.eq_ignore_ascii_case(b"transfer-encoding") => return None,
            _ => {}
        }
    }
    if !host || rest.len() != 2 {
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

struct Out<'a> {
    buf: &'a mut [u8; 256],
    pos: usize,
}

impl Out<'_> {
    #[inline(always)]
    fn append(&mut self, bytes: &[u8]) {
        let end = self.pos + bytes.len();
        self.buf[self.pos..end].copy_from_slice(bytes);
        self.pos = end;
    }
    #[inline(always)]
    fn byte(&mut self, c: u8) {
        self.buf[self.pos] = c;
        self.pos += 1;
    }
    #[inline(always)]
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
}

struct Client {
    peer: Option<TcpStream>,
    used: usize,
    queued: usize,
    sent: usize,
    scan: usize,
    close: bool,
    stop: bool,
    writing: bool,
    input: [u8; 8192],
    output: [u8; 4096],
}

impl Client {
    fn new() -> Self {
        Self {
            peer: None,
            used: 0,
            queued: 0,
            sent: 0,
            scan: 0,
            close: false,
            stop: false,
            writing: false,
            input: [0; 8192],
            output: [0; 4096],
        }
    }
    fn response(&mut self, route: Route, close: bool) {
        self.close = close;
        self.stop = route == Route::Stop;
        let buf: &mut [u8; 256] = (&mut self.output[self.queued..self.queued + 256])
            .try_into()
            .unwrap();
        let mut out = Out { buf, pos: 0 };
        out.append(match route {
            Route::Bad => b"HTTP/1.1 400 Bad Request\r\n",
            Route::Missing => b"HTTP/1.1 404 Not Found\r\n",
            _ => b"HTTP/1.1 200 OK\r\n",
        });
        out.append(if route == Route::Json {
            b"Content-Type: application/json\r\n"
        } else {
            b"Content-Type: text/plain\r\n"
        });
        out.append(b"Content-Length: ");
        out.append(match route {
            Route::Json => b"27",
            Route::Plain => b"13",
            Route::Bad => b"11",
            Route::Missing => b"9",
            _ => b"2",
        });
        out.append(if close {
            b"\r\nConnection: close\r\n\r\n"
        } else {
            b"\r\nConnection: keep-alive\r\n\r\n"
        });
        if route == Route::Json {
            out.byte(b'{');
            out.quoted(b"message");
            out.byte(b':');
            out.quoted(b"Hello, World!");
            out.byte(b'}');
        } else {
            out.append(match route {
                Route::Bad => b"Bad Request",
                Route::Missing => b"Not Found",
                Route::Plain => b"Hello, World!",
                _ => b"OK",
            });
        }
        self.queued += out.pos;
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
                match self
                    .peer
                    .as_mut()
                    .unwrap()
                    .write(&self.output[self.sent..self.queued])
                {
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
