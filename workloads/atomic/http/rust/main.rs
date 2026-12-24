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

fn parse_request(header: &[u8]) -> Option<(Route, bool)> {
    let mut lines = header.split(|&c| c == b'\n');
    let target = lines
        .next()?
        .strip_prefix(b"GET ")?
        .strip_suffix(b" HTTP/1.1\r")?;
    if !target.starts_with(b"/") || target.iter().any(|c| !c.is_ascii_graphic() || *c == b'#') {
        return None;
    }
    let route = match target {
        b"/plaintext" => Route::Plain,
        b"/json" => Route::Json,
        b"/health" => Route::Health,
        b"/__stop" => Route::Stop,
        _ => Route::Missing,
    };
    let mut close = route == Route::Stop;
    let (mut host, mut length) = (false, false);
    for rest in lines {
        let line = rest.strip_suffix(b"\r")?;
        if line.is_empty() {
            return host.then_some((route, close));
        }
        let colon = line.iter().position(|&c| c == b':')?;
        let (key, value) = (&line[..colon], trim(&line[colon + 1..]));
        if key.is_empty()
            || key
                .iter()
                .any(|c| !c.is_ascii_alphanumeric() && !b"!#$%&'*+-.^_\x60|~".contains(c))
            || value.iter().any(|&c| (c < 32 && c != 9) || c == 127)
        {
            return None;
        }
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
        } else if key.eq_ignore_ascii_case(b"connection") {
            close |= value
                .split(|&c| c == b',')
                .any(|v| trim(v).eq_ignore_ascii_case(b"close"));
        }
    }
    None
}

struct Client {
    peer: Option<TcpStream>,
    input: [u8; 8192],
    output: Vec<u8>,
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
            output: Vec::with_capacity(4096),
            used: 0,
            scan: 0,
            sent: 0,
            close: false,
            stop: false,
            writing: false,
        }
    }
    fn quoted(&mut self, value: &[u8]) {
        self.output.push(b'"');
        for &c in value {
            if c == b'"' || c == b'\\' {
                self.output.push(b'\\');
            }
            self.output.push(c);
        }
        self.output.push(b'"');
    }
    fn response(&mut self, route: Route, close: bool) {
        self.close = close;
        self.stop = route == Route::Stop;
        self.output.extend_from_slice(match route {
            Route::Bad => b"HTTP/1.1 400 Bad Request\r\n",
            Route::Missing => b"HTTP/1.1 404 Not Found\r\n",
            _ => b"HTTP/1.1 200 OK\r\n",
        });
        self.output.extend_from_slice(if route == Route::Json {
            b"Content-Type: application/json\r\n"
        } else {
            b"Content-Type: text/plain\r\n"
        });
        self.output.extend_from_slice(b"Content-Length: ");
        self.output.extend_from_slice(match route {
            Route::Json => b"27",
            Route::Plain => b"13",
            Route::Bad => b"11",
            Route::Missing => b"9",
            _ => b"2",
        });
        self.output.extend_from_slice(if close {
            b"\r\nConnection: close\r\n\r\n"
        } else {
            b"\r\nConnection: keep-alive\r\n\r\n"
        });
        if route == Route::Json {
            self.output.push(b'{');
            self.quoted(b"message");
            self.output.push(b':');
            self.quoted(b"Hello, World!");
            self.output.push(b'}');
        } else {
            self.output.extend_from_slice(match route {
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
            if self.output.is_empty() {
                self.batch();
            }
            if self.output.is_empty() {
                self.writing = false;
                return true;
            }
            while self.sent < self.output.len() {
                match self.peer.as_mut().unwrap().write(&self.output[self.sent..]) {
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
            self.output.clear();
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
                if c.stop {
                    return Ok(());
                }
                c.used = 0;
                c.scan = 0;
                c.sent = 0;
                c.close = false;
                c.writing = false;
                c.output.clear();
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
