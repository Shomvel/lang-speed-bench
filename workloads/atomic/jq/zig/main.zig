const std = @import("std");
const Allocator = std.mem.Allocator;
const Bytes = std.ArrayListUnmanaged(u8);
const Invalid = error.InvalidJson;
const Kind = enum(u32) { atom, str, esc, object, array, end_object, end_array, key, esc_key };
const Mode = enum { compact, name, select, entries };
const Token = struct { kind: Kind, off: u32, len: u32, next: u32 };

const ws_lut: [256]u8 = comptime blk: {
    var t = [_]u8{0} ** 256;
    t[' '] = 1;
    t['\t'] = 1;
    t['\n'] = 1;
    t['\r'] = 1;
    break :blk t;
};

// 0 = safe ASCII, 1 = '"', 2 = '\\', 3 = control (< 32), 4 = non-ASCII (>= 128)
const str_lut: [256]u8 = comptime blk: {
    var t = [_]u8{0} ** 256;
    for (0..32) |i| t[i] = 3;
    t['"'] = 1;
    t['\\'] = 2;
    for (128..256) |i| t[i] = 4;
    break :blk t;
};

// 0 = safe, 1 = \u00xx (remaining C0 + DEL), else short escape second byte
const esc_lut: [256]u8 = comptime blk: {
    var t = [_]u8{0} ** 256;
    for (0..32) |i| t[i] = 1;
    t[127] = 1;
    t['"'] = '"';
    t['\\'] = '\\';
    t[8] = 'b';
    t[9] = 't';
    t[10] = 'n';
    t[12] = 'f';
    t[13] = 'r';
    break :blk t;
};

const Parser = struct {
    a: Allocator,
    src: []const u8,
    p: usize = 0,
    tape: std.ArrayListUnmanaged(Token) = .{},
    arena: Bytes = .{},
    stack: [512]u32 = @splat(0),

    inline fn at(s: *const Parser) u8 {
        return if (s.p < s.src.len) s.src[s.p] else 0;
    }

    inline fn ws(s: *Parser) void {
        const src = s.src;
        var p = s.p;
        while (p < src.len and ws_lut[src[p]] != 0) p += 1;
        s.p = p;
    }

    inline fn push(s: *Parser, kind: Kind, off: usize, len: usize) !void {
        if (s.tape.items.len == 4096) {
            @branchHint(.unlikely);
            const slots = std.math.clamp((s.src.len + 3) / 4, 8192, 1 << 20);
            try s.tape.ensureTotalCapacityPrecise(s.a, slots);
        }
        try s.tape.append(s.a, .{
            .kind = kind,
            .off = @intCast(off),
            .len = @intCast(len),
            .next = @intCast(s.tape.items.len + 1),
        });
    }

    fn hex4(s: *Parser) !u32 {
        var u: u32 = 0;
        for (0..4) |_| {
            const c = s.at();
            const val = switch (c) {
                '0'...'9' => c - '0',
                'a'...'f', 'A'...'F' => (c | 32) - 'a' + 10,
                else => return Invalid,
            };
            u = u * 16 + val;
            s.p += 1;
        }
        return u;
    }

    fn escape(s: *Parser) !void {
        const c = s.at();
        s.p += 1;
        const val: u8 = switch (c) {
            '"', '\\', '/' => c,
            'b' => 8,
            't' => 9,
            'n' => 10,
            'f' => 12,
            'r' => 13,
            'u' => {
                var u = try s.hex4();
                if (u >= 0xd800 and u <= 0xdbff) {
                    if (s.at() != '\\') return Invalid;
                    s.p += 1;
                    if (s.at() != 'u') return Invalid;
                    s.p += 1;
                    const lo = try s.hex4();
                    if (lo < 0xdc00 or lo > 0xdfff) return Invalid;
                    u = 65536 + (u - 0xd800) * 1024 + (lo - 0xdc00);
                }
                var buf: [4]u8 = undefined;
                const n = try std.unicode.utf8Encode(@intCast(u), &buf);
                try s.arena.appendSlice(s.a, buf[0..n]);
                return;
            },
            else => return Invalid,
        };
        try s.arena.append(s.a, val);
    }

    fn stringToken(s: *Parser, key: bool) !void {
        if (s.at() != '"') return Invalid;
        s.p += 1;
        const from = s.p;
        var segment = from;
        const base = s.arena.items.len;
        const src = s.src;
        var p = s.p;
        while (p < src.len) {
            while (p < src.len and str_lut[src[p]] == 0) p += 1;
            if (p >= src.len) {
                s.p = p;
                return Invalid;
            }
            const c = src[p];
            p += 1;
            switch (str_lut[c]) {
                1 => {
                    s.p = p;
                    if (segment == from) {
                        try s.push(if (key) .key else .str, from, p - 1 - from);
                    } else {
                        try s.arena.appendSlice(s.a, src[segment .. p - 1]);
                        try s.push(if (key) .esc_key else .esc, base, s.arena.items.len - base);
                    }
                    return;
                },
                2 => {
                    try s.arena.appendSlice(s.a, src[segment .. p - 1]);
                    s.p = p;
                    try s.escape();
                    p = s.p;
                    segment = p;
                },
                4 => {
                    if (c < 194 or c > 244) {
                        s.p = p;
                        return Invalid;
                    }
                    const first = if (p < src.len) src[p] else 0;
                    if ((c == 224 and first < 160) or (c == 237 and first >= 160) or
                        (c == 240 and first < 144) or (c == 244 and first >= 144))
                    {
                        s.p = p;
                        return Invalid;
                    }
                    const extra: usize = if (c < 224) 1 else if (c < 240) 2 else 3;
                    if (src.len - p < extra) {
                        s.p = p;
                        return Invalid;
                    }
                    for (0..extra) |_| {
                        if (src[p] & 192 != 128) {
                            s.p = p;
                            return Invalid;
                        }
                        p += 1;
                    }
                },
                else => {
                    s.p = p;
                    return Invalid;
                },
            }
        }
        s.p = p;
        return Invalid;
    }

    fn digits(s: *Parser) !void {
        if (!std.ascii.isDigit(s.at())) return Invalid;
        while (std.ascii.isDigit(s.at())) s.p += 1;
    }

    fn atom(s: *Parser) !void {
        const start = s.p;
        var c = s.at();
        switch (c) {
            't' => {
                if (!std.mem.startsWith(u8, s.src[s.p..], "true")) return Invalid;
                s.p += 4;
            },
            'f' => {
                if (!std.mem.startsWith(u8, s.src[s.p..], "false")) return Invalid;
                s.p += 5;
            },
            'n' => {
                if (!std.mem.startsWith(u8, s.src[s.p..], "null")) return Invalid;
                s.p += 4;
            },
            else => {
                if (c == '-') {
                    s.p += 1;
                    c = s.at();
                }
                if (c == '0') {
                    s.p += 1;
                } else try s.digits();
                if (s.at() == '.') {
                    s.p += 1;
                    try s.digits();
                }
                c = s.at();
                if (c == 'e' or c == 'E') {
                    s.p += 1;
                    c = s.at();
                    if (c == '+' or c == '-') s.p += 1;
                    try s.digits();
                }
            },
        }
        try s.push(.atom, start, s.p - start);
    }

    fn parseValue(s: *Parser) !void {
        var depth: usize = 0;
        s.tape.clearRetainingCapacity();
        s.arena.clearRetainingCapacity();
        while (true) {
            if (depth > 0 and s.tape.items[s.stack[depth - 1]].kind == .object) {
                try s.stringToken(true);
                s.ws();
                if (s.at() != ':') return Invalid;
                s.p += 1;
                s.ws();
            }
            const c = s.at();
            switch (c) {
                '{', '[' => {
                    const obj = c == '{';
                    if (depth == s.stack.len) return Invalid;
                    s.stack[depth] = @intCast(s.tape.items.len);
                    depth += 1;
                    try s.push(if (obj) .object else .array, 0, 0);
                    s.p += 1;
                    s.ws();
                    if (s.at() != if (obj) @as(u8, '}') else ']') continue;
                },
                '"' => try s.stringToken(false),
                else => try s.atom(),
            }
            while (true) {
                if (depth == 0) return;
                s.ws();
                if (s.at() == ',') {
                    s.p += 1;
                    s.ws();
                    break;
                }
                depth -= 1;
                const open = s.stack[depth];
                const obj = s.tape.items[open].kind == .object;
                if (s.at() != if (obj) @as(u8, '}') else ']') return Invalid;
                s.p += 1;
                try s.push(if (obj) .end_object else .end_array, 0, 0);
                s.tape.items[open].next = @intCast(s.tape.items.len);
            }
        }
    }

    inline fn text(s: *const Parser, i: usize) []const u8 {
        const t = s.tape.items[i];
        const data = if (t.kind == .esc or t.kind == .esc_key) s.arena.items else s.src;
        const off: usize = t.off;
        return data[off .. off + t.len];
    }

    fn field(s: *const Parser, i: usize, name: []const u8) usize {
        const tape = s.tape.items;
        if (i < tape.len and tape[i].kind == .object) {
            var j = i + 1;
            while (j + 1 < tape[i].next) : (j = tape[j + 1].next) {
                if (tape[j].len == name.len and std.mem.eql(u8, s.text(j), name)) return j + 1;
            }
        }
        return tape.len;
    }

    fn quote(a: Allocator, out: *Bytes, v: []const u8) !void {
        const hex = "0123456789abcdef";
        try out.append(a, '"');
        var start: usize = 0;
        for (v, 0..) |c, i| {
            const esc = esc_lut[c];
            if (esc == 0) continue;
            if (i > start) try out.appendSlice(a, v[start..i]);
            if (esc == 1) {
                try out.appendSlice(a, &[_]u8{ '\\', 'u', '0', '0', hex[c >> 4], hex[c & 15] });
            } else {
                try out.appendSlice(a, &[_]u8{ '\\', esc });
            }
            start = i + 1;
        }
        if (start < v.len) try out.appendSlice(a, v[start..]);
        try out.append(a, '"');
    }

    fn emit(s: *const Parser, out: *Bytes, i: usize) !void {
        const tape = s.tape.items;
        if (i >= tape.len) return out.appendSlice(s.a, "null");
        var comma = false;
        for (i..tape[i].next) |j| {
            const k = tape[j].kind;
            if (comma and k != .end_object and k != .end_array) try out.append(s.a, ',');
            comma = k != .object and k != .array and k != .key and k != .esc_key;
            switch (k) {
                .object => try out.append(s.a, '{'),
                .array => try out.append(s.a, '['),
                .end_object => try out.append(s.a, '}'),
                .end_array => try out.append(s.a, ']'),
                .atom => try out.appendSlice(s.a, s.text(j)),
                else => {
                    try quote(s.a, out, s.text(j));
                    if (k == .key or k == .esc_key) try out.append(s.a, ':');
                },
            }
        }
    }

    fn queryMode(s: *const Parser, comptime mode: Mode, out: *Bytes) !void {
        const tape = s.tape.items;
        switch (mode) {
            .compact => try s.emit(out, 0),
            .name => {
                const i = s.field(s.field(0, "user"), "name");
                if (i < tape.len and (tape[i].kind == .str or tape[i].kind == .esc)) {
                    try out.appendSlice(s.a, s.text(i));
                } else try s.emit(out, i);
            },
            .select => {
                const i = s.field(0, "status");
                if (i >= tape.len) return;
                const v = s.text(i);
                if (v.len < 3 or (v.len == 3 and v[0] < '4')) return;
                try out.appendSlice(s.a, "{\"id\":");
                try s.emit(out, s.field(s.field(0, "user"), "id"));
                try out.appendSlice(s.a, ",\"path\":");
                try s.emit(out, s.field(0, "path"));
                try out.appendSlice(s.a, ",\"ms\":");
                try s.emit(out, s.field(0, "ms"));
                try out.append(s.a, '}');
            },
            .entries => {
                if (tape[0].kind != .array) return Invalid;
                try out.append(s.a, '{');
                var i: usize = 1;
                while (i + 1 < tape.len) : (i = tape[i].next) {
                    if (i != 1) try out.append(s.a, ',');
                    const k = s.field(i, "key");
                    if (k >= tape.len or (tape[k].kind != .str and tape[k].kind != .esc)) return Invalid;
                    try s.emit(out, k);
                    try out.append(s.a, ':');
                    try s.emit(out, s.field(i, "value"));
                }
                try out.append(s.a, '}');
            },
        }
        try out.append(s.a, '\n');
    }

    fn runMode(s: *Parser, comptime mode: Mode, out: *Bytes) !void {
        s.ws();
        while (s.p < s.src.len) {
            try s.parseValue();
            try s.queryMode(mode, out);
            const end = s.p;
            s.ws();
            if (end == s.p and s.p < s.src.len) return Invalid;
        }
    }
};

pub fn run(a: Allocator, mode: []const u8, input: []const u8) !std.ArrayList(u8) {
    const parsed: Mode = if (std.mem.eql(u8, mode, "compact"))
        .compact
    else if (std.mem.eql(u8, mode, "name"))
        .name
    else if (std.mem.eql(u8, mode, "select"))
        .select
    else if (std.mem.eql(u8, mode, "entries"))
        .entries
    else
        return Invalid;

    if (input.len > 0x7fffffff) return Invalid;
    var s = Parser{ .a = a, .src = input };
    defer s.tape.deinit(a);
    defer s.arena.deinit(a);
    try s.tape.ensureTotalCapacityPrecise(a, 4096);
    try s.arena.ensureTotalCapacityPrecise(a, 4096);
    const cap = if (parsed == .name or parsed == .select) input.len / 8 else input.len;
    var out = try Bytes.initCapacity(a, cap);
    errdefer out.deinit(a);
    switch (parsed) {
        .compact => try s.runMode(.compact, &out),
        .name => try s.runMode(.name, &out),
        .select => try s.runMode(.select, &out),
        .entries => try s.runMode(.entries, &out),
    }
    return out.toManaged(a);
}
