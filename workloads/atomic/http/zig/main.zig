const std = @import("std");
const posix = std.posix;
const linux = std.os.linux;
const EPOLL = linux.EPOLL;
const max_clients = 128;
const socket_flags = posix.SOCK.NONBLOCK | posix.SOCK.CLOEXEC;
const enabled: c_int = 1;

const Route = enum { bad, missing, plain, json, health, stop };

const Request = struct {
    route: Route = .bad,
    close: bool = true,
};

const char_token: u8 = 1;
const char_target: u8 = 2;
const char_value: u8 = 4;

const char_class: [256]u8 = blk: {
    @setEvalBranchQuota(10000);
    var table = [_]u8{0} ** 256;
    table['\t'] = char_value;
    table[' '] = char_value;
    for (33..127) |i| {
        const c: u8 = @intCast(i);
        var mask: u8 = char_value;
        if (c != '#') mask |= char_target;
        if (std.ascii.isAlphanumeric(c) or std.mem.indexOfScalar(u8, "!#$%&'*+-.^_\x60|~", c) != null) {
            mask |= char_token;
        }
        table[i] = mask;
    }
    for (128..256) |i| {
        table[i] = char_value;
    }
    break :blk table;
};

inline fn eq(a: []const u8, comptime b: []const u8) bool {
    return std.mem.eql(u8, a, b);
}

inline fn equal_ci(a: []const u8, comptime lower: []const u8) bool {
    if (a.len != lower.len) return false;
    for (a, lower) |c, expected| {
        if (std.ascii.toLower(c) != expected) return false;
    }
    return true;
}

inline fn trim(input: []const u8) []const u8 {
    return std.mem.trim(u8, input, " \t");
}

// An incomplete header returns zero. The next read rescans the last byte
// so a CR at the end of one fragment must be followed by LF in the next.
fn header_len(input: []const u8, scan: usize) ?usize {
    for (input[scan..], scan..) |c, i| {
        if (c <= '\r') {
            if (c == '\r') {
                if (i + 1 < input.len and input[i + 1] != '\n') return null;
            } else if (c == '\n') {
                if (i == 0 or input[i - 1] != '\r') return null;
                if (i >= 3 and input[i - 2] == '\n' and input[i - 3] == '\r') return i + 1;
            }
        }
    }
    return 0;
}

// header_len already checked CRLF framing, including the final blank line.
fn parse_request(header: []const u8) Request {
    if (!std.mem.startsWith(u8, header, "GET /")) return .{};
    var target_end: usize = 0;
    for (header[5..]) |c| {
        if ((char_class[c] & char_target) == 0) break;
        target_end += 1;
    }
    const pos = 5 + target_end;
    const path = header[4..pos];
    var rest = header[pos..];
    if (rest.len < 13 or !std.mem.startsWith(u8, rest, " HTTP/1.1\r\n"))
        return .{};
    rest = rest[11..];

    var host = false;
    var length = false;
    var close = false;
    while (rest.len > 2) {
        var name_len: usize = 0;
        for (rest) |c| {
            if ((char_class[c] & char_token) == 0) break;
            name_len += 1;
        }
        if (name_len == 0 or name_len == rest.len or rest[name_len] != ':') return .{};
        const name = rest[0..name_len];
        rest = rest[name_len + 1 ..];

        var val_len: usize = 0;
        for (rest) |c| {
            if ((char_class[c] & char_value) == 0) break;
            val_len += 1;
        }
        if (val_len + 2 > rest.len or rest[val_len] != '\r') return .{};
        const value = trim(rest[0..val_len]);
        rest = rest[val_len + 2 ..];

        switch (name.len) {
            4 => if (equal_ci(name, "host")) {
                if (host or value.len == 0) return .{};
                host = true;
            },
            10 => if (equal_ci(name, "connection") and !close) {
                var options = std.mem.splitScalar(u8, value, ',');
                while (options.next()) |option| {
                    if (equal_ci(trim(option), "close")) {
                        close = true;
                        break;
                    }
                }
            },
            14 => if (equal_ci(name, "content-length")) {
                if (length or value.len == 0) return .{};
                for (value) |c| {
                    if (c != '0') return .{};
                }
                length = true;
            },
            17 => if (equal_ci(name, "transfer-encoding")) {
                return .{};
            },
            else => {},
        }
    }
    if (!host or rest.len != 2) return .{};
    const route: Route = switch (path.len) {
        5 => if (eq(path, "/json")) .json else .missing,
        7 => if (eq(path, "/health")) .health else if (eq(path, "/__stop")) .stop else .missing,
        10 => if (eq(path, "/plaintext")) .plain else .missing,
        else => .missing,
    };
    return .{ .route = route, .close = close or route == .stop };
}

const Out = struct {
    buf: *[256]u8,
    pos: usize = 0,

    inline fn append(self: *Out, bytes: []const u8) void {
        @memcpy(self.buf[self.pos..][0..bytes.len], bytes);
        self.pos += bytes.len;
    }

    inline fn byte(self: *Out, c: u8) void {
        self.buf[self.pos] = c;
        self.pos += 1;
    }

    inline fn quote(self: *Out, comptime text: []const u8) void {
        self.byte('"');
        for (text) |c| {
            if (c == '"' or c == '\\') self.byte('\\');
            self.byte(c);
        }
        self.byte('"');
    }
};

const Client = struct {
    fd: posix.socket_t = -1,
    close: bool = false,
    stop: bool = false,
    writing: bool = false,
    used: usize = 0,
    scan: usize = 0,
    queued: usize = 0,
    sent: usize = 0,
    input: [8192]u8 = undefined,
    output: [4096]u8 = undefined,

    fn response(self: *Client, r: Request) void {
        self.close = r.close;
        self.stop = r.route == .stop;
        var out = Out{ .buf = self.output[self.queued..][0..256] };
        out.append(switch (r.route) {
            .bad => "HTTP/1.1 400 Bad Request\r\n",
            .missing => "HTTP/1.1 404 Not Found\r\n",
            else => "HTTP/1.1 200 OK\r\n",
        });
        out.append(if (r.route == .json) "Content-Type: application/json\r\n" else "Content-Type: text/plain\r\n");
        out.append("Content-Length: ");
        out.append(switch (r.route) {
            .json => "27",
            .plain => "13",
            .bad => "11",
            .missing => "9",
            else => "2",
        });
        out.append(if (r.close) "\r\nConnection: close\r\n\r\n" else "\r\nConnection: keep-alive\r\n\r\n");
        switch (r.route) {
            .json => {
                out.byte('{');
                out.quote("message");
                out.byte(':');
                out.quote("Hello, World!");
                out.byte('}');
            },
            .plain => out.append("Hello, World!"),
            .bad => out.append("Bad Request"),
            .missing => out.append("Not Found"),
            else => out.append("OK"),
        }
        self.queued += out.pos;
    }

    fn batch(self: *Client) void {
        var consumed: usize = 0;
        // Even the longest response fits in 256 bytes per slot.
        for (0..16) |_| {
            const rest = self.input[consumed..self.used];
            const end = header_len(rest, self.scan);
            self.scan = 0;
            if (end == null or (end.? == 0 and rest.len == self.input.len)) {
                self.response(.{});
                break;
            }
            if (end.? == 0) {
                self.scan = rest.len -| 1;
                break;
            }
            self.response(parse_request(rest[0..end.?]));
            consumed += end.?;
            if (self.close) break;
        }
        self.used -= consumed;
        if (self.used != 0 and consumed != 0) {
            std.mem.copyForwards(u8, self.input[0..self.used], self.input[consumed..][0..self.used]);
        }
    }

    fn service(self: *Client) bool {
        if (!self.writing) {
            const n = posix.recv(self.fd, self.input[self.used..], 0) catch |err|
                return err == error.WouldBlock;
            if (n == 0) return false;
            self.used += n;
        }
        while (true) {
            if (self.queued == 0) self.batch();
            if (self.queued == 0) {
                self.writing = false;
                return true;
            }
            while (self.sent < self.queued) {
                const n = posix.send(self.fd, self.output[self.sent..self.queued], posix.MSG.NOSIGNAL) catch |err| {
                    self.writing = err == error.WouldBlock;
                    return self.writing;
                };
                if (n == 0) return false;
                self.sent += n;
            }
            self.sent = 0;
            self.queued = 0;
            if (self.close) return false;
        }
    }
};

fn register(poll: i32, op: u32, fd: posix.socket_t, index: usize, writing: bool) !void {
    var event = linux.epoll_event{
        .events = if (writing) EPOLL.OUT else EPOLL.IN,
        .data = .{ .u64 = index },
    };
    try posix.epoll_ctl(poll, op, fd, &event);
}

fn acceptClients(server: posix.socket_t, poll: i32, clients: []Client) !void {
    while (true) {
        const fd = posix.accept(server, null, null, socket_flags) catch |err| switch (err) {
            error.WouldBlock => return,
            else => return err,
        };
        errdefer posix.close(fd);
        for (clients, 0..) |*client, j| {
            if (client.fd != -1) continue;
            try posix.setsockopt(fd, posix.IPPROTO.TCP, posix.TCP.NODELAY, std.mem.asBytes(&enabled));
            try register(poll, EPOLL.CTL_ADD, fd, j, false);
            client.fd = fd;
            break;
        } else posix.close(fd);
    }
}

pub fn serve(port: []const u8) !void {
    for (port) |c| {
        if (!std.ascii.isDigit(c)) return error.InvalidPort;
    }
    const number = try std.fmt.parseUnsigned(u16, port, 10);
    if (number == 0) return error.InvalidPort;
    const address = std.net.Address.initIp4(.{ 127, 0, 0, 1 }, number);
    const server = try posix.socket(posix.AF.INET, posix.SOCK.STREAM | socket_flags, 0);
    defer posix.close(server);
    const poll = try posix.epoll_create1(EPOLL.CLOEXEC);
    defer posix.close(poll);
    try posix.setsockopt(server, posix.SOL.SOCKET, posix.SO.REUSEADDR, std.mem.asBytes(&enabled));
    try posix.setsockopt(server, posix.SOL.SOCKET, posix.SO.REUSEPORT, std.mem.asBytes(&enabled));
    try posix.bind(server, &address.any, address.getOsSockLen());
    try posix.listen(server, max_clients);
    try register(poll, EPOLL.CTL_ADD, server, max_clients, false);

    const clients = try std.heap.c_allocator.alloc(Client, max_clients);
    defer std.heap.c_allocator.free(clients);
    for (clients) |*client| client.* = .{};
    defer for (clients) |*client| {
        if (client.fd >= 0) posix.close(client.fd);
    };

    var events: [max_clients + 1]linux.epoll_event = undefined;
    while (true) {
        const n = posix.epoll_wait(poll, &events, -1);
        for (events[0..n]) |event| {
            const index: usize = @intCast(event.data.u64);
            if (index == max_clients) {
                try acceptClients(server, poll, clients);
                continue;
            }
            const client = &clients[index];
            const writing = client.writing;
            if (!client.service()) {
                posix.close(client.fd);
                client.fd = -1;
                if (client.stop and client.queued == 0) return;
                client.used = 0;
                client.scan = 0;
                client.queued = 0;
                client.sent = 0;
                client.stop = false;
                client.close = false;
                client.writing = false;
            } else if (writing != client.writing) {
                try register(poll, EPOLL.CTL_MOD, client.fd, index, client.writing);
            }
        }
    }
}
