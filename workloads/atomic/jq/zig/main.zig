const std = @import("std");
const Bytes = std.ArrayList(u8);
const Invalid = error.InvalidJson;
const Kind = enum(u32) { atom, str, esc, object, array, end_object, end_array, key, esc_key };
const Token = struct { kind: Kind, off: u32, len: u32, next: u32 };

const Parser = struct {
    src: []const u8,
    p: usize = 0,
    tape: std.ArrayList(Token),
    arena: Bytes,
    stack: [512]u32 = @splat(0),

    fn at(s: *const Parser) u8 {
        return if (s.p < s.src.len) s.src[s.p] else 0;
    }
    fn ws(s: *Parser) void {
        while (s.at() == ' ' or s.at() == '\t' or s.at() == '\n' or s.at() == '\r') s.p += 1;
    }
    fn push(s: *Parser, kind: Kind, off: usize, len: usize) !void {
        if (s.tape.items.len == 4096) {
            const slots = std.math.clamp((s.src.len + 3) / 4, 8192, 1 << 20);
            try s.tape.ensureTotalCapacityPrecise(slots);
        }
        try s.tape.append(.{ .kind = kind, .off = @intCast(off), .len = @intCast(len), .next = @intCast(s.tape.items.len + 1) });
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
                try s.arena.appendSlice(buf[0..n]);
                return;
            },
            else => return Invalid,
        };
        try s.arena.append(val);
    }
    fn stringToken(s: *Parser, key: bool) !void {
        if (s.at() != '"') return Invalid;
        s.p += 1;
        const from = s.p;
        var segment = from;
        const base = s.arena.items.len;
        while (s.p < s.src.len) {
            const c = s.src[s.p];
            s.p += 1;
            if (c < 32) return Invalid;
            if (c == '"' or c == '\\') {
                if (c == '"' and segment == from) {
                    try s.push(if (key) .key else .str, from, s.p - 1 - from);
                    return;
                }
                try s.arena.appendSlice(s.src[segment .. s.p - 1]);
                if (c == '"') {
                    try s.push(if (key) .esc_key else .esc, base, s.arena.items.len - base);
                    return;
                }
                try s.escape();
                segment = s.p;
            } else if (c >= 128) {
                if (c < 194 or c > 244) return Invalid;
                const first = s.at();
                if ((c == 224 and first < 160) or (c == 237 and first >= 160) or
                    (c == 240 and first < 144) or (c == 244 and first >= 144)) return Invalid;
                const extra: usize = if (c < 224) 1 else if (c < 240) 2 else 3;
                for (0..extra) |_| {
                    if (s.at() & 192 != 128) return Invalid;
                    s.p += 1;
                }
            }
        }
        return Invalid;
    }
    fn digits(s: *Parser) !void {
        if (!std.ascii.isDigit(s.at())) return Invalid;
        while (std.ascii.isDigit(s.at())) s.p += 1;
    }
    fn atom(s: *Parser) !void {
        const start = s.p;
        const literal: []const u8 = switch (s.at()) {
            't' => "true",
            'n' => "null",
            'f' => "false",
            else => "",
        };
        if (literal.len > 0) {
            for (literal) |c| {
                if (s.at() != c) return Invalid;
                s.p += 1;
            }
        } else {
            if (s.at() == '-') s.p += 1;
            if (s.at() == '0') {
                s.p += 1;
            } else try s.digits();
            if (s.at() == '.') {
                s.p += 1;
                try s.digits();
            }
            if (s.at() == 'e' or s.at() == 'E') {
                s.p += 1;
                if (s.at() == '+' or s.at() == '-') s.p += 1;
                try s.digits();
            }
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
            if (s.at() == '{' or s.at() == '[') {
                const obj = s.at() == '{';
                if (depth == s.stack.len) return Invalid;
                s.stack[depth] = @intCast(s.tape.items.len);
                depth += 1;
                try s.push(if (obj) .object else .array, 0, 0);
                s.p += 1;
                s.ws();
                if (s.at() != if (obj) @as(u8, '}') else ']') continue;
            } else if (s.at() == '"') {
                try s.stringToken(false);
            } else try s.atom();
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
    fn text(s: *const Parser, i: usize) []const u8 {
        const t = s.tape.items[i];
        const data = if (t.kind == .esc or t.kind == .esc_key) s.arena.items else s.src;
        return data[t.off .. t.off + t.len];
    }
    fn field(s: *const Parser, i: usize, name: []const u8) usize {
        const tape = s.tape.items;
        if (i < tape.len and tape[i].kind == .object) {
            var j = i + 1;
            while (j + 1 < tape[i].next) : (j = tape[j + 1].next) {
                if (std.mem.eql(u8, s.text(j), name)) return j + 1;
            }
        }
        return tape.len;
    }
    fn quote(out: *Bytes, v: []const u8) !void {
        const hex = "0123456789abcdef";
        try out.append('"');
        for (v) |c| {
            switch (c) {
                '"', '\\' => {
                    try out.append('\\');
                    try out.append(c);
                },
                8 => try out.appendSlice("\\b"),
                9 => try out.appendSlice("\\t"),
                10 => try out.appendSlice("\\n"),
                12 => try out.appendSlice("\\f"),
                13 => try out.appendSlice("\\r"),
                else => if (c < 32 or c == 127) {
                    try out.appendSlice("\\u00");
                    try out.append(hex[c / 16]);
                    try out.append(hex[c % 16]);
                } else try out.append(c),
            }
        }
        try out.append('"');
    }
    fn emit(s: *const Parser, out: *Bytes, i: usize) !void {
        const tape = s.tape.items;
        if (i >= tape.len) return out.appendSlice("null");
        var comma = false;
        for (i..tape[i].next) |j| {
            const k = tape[j].kind;
            if (comma and k != .end_object and k != .end_array) try out.append(',');
            comma = k != .object and k != .array and k != .key and k != .esc_key;
            switch (k) {
                .object => try out.append('{'),
                .array => try out.append('['),
                .end_object => try out.append('}'),
                .end_array => try out.append(']'),
                .atom => try out.appendSlice(s.text(j)),
                else => {
                    try quote(out, s.text(j));
                    if (k == .key or k == .esc_key) try out.append(':');
                },
            }
        }
    }
    fn query(s: *const Parser, mode: []const u8, out: *Bytes) !void {
        const tape = s.tape.items;
        if (std.mem.eql(u8, mode, "compact")) {
            try s.emit(out, 0);
        } else if (std.mem.eql(u8, mode, "name")) {
            const i = s.field(s.field(0, "user"), "name");
            if (i < tape.len and (tape[i].kind == .str or tape[i].kind == .esc)) {
                try out.appendSlice(s.text(i));
            } else try s.emit(out, i);
        } else if (std.mem.eql(u8, mode, "select")) {
            const i = s.field(0, "status");
            if (i >= tape.len) return;
            const v = s.text(i);
            if (v.len < 3 or (v.len == 3 and v[0] < '4')) return;
            try out.appendSlice("{\"id\":");
            try s.emit(out, s.field(s.field(0, "user"), "id"));
            try out.appendSlice(",\"path\":");
            try s.emit(out, s.field(0, "path"));
            try out.appendSlice(",\"ms\":");
            try s.emit(out, s.field(0, "ms"));
            try out.append('}');
        } else if (std.mem.eql(u8, mode, "entries") and tape[0].kind == .array) {
            try out.append('{');
            var i: usize = 1;
            while (i + 1 < tape.len) : (i = tape[i].next) {
                if (i != 1) try out.append(',');
                const k = s.field(i, "key");
                if (k >= tape.len or (tape[k].kind != .str and tape[k].kind != .esc)) return Invalid;
                try s.emit(out, k);
                try out.append(':');
                try s.emit(out, s.field(i, "value"));
            }
            try out.append('}');
        } else return Invalid;
        try out.append('\n');
    }
};

pub fn run(a: std.mem.Allocator, mode: []const u8, input: []const u8) !std.ArrayList(u8) {
    if (input.len > 0x7fffffff) return Invalid;
    var s = Parser{ .src = input, .tape = std.ArrayList(Token).init(a), .arena = Bytes.init(a) };
    defer s.tape.deinit();
    defer s.arena.deinit();
    try s.tape.ensureTotalCapacityPrecise(4096);
    try s.arena.ensureTotalCapacityPrecise(4096);
    const projection = std.mem.eql(u8, mode, "name") or std.mem.eql(u8, mode, "select");
    var out = try Bytes.initCapacity(a, if (projection) input.len / 8 else input.len);
    errdefer out.deinit();
    s.ws();
    while (s.p < input.len) {
        try s.parseValue();
        try s.query(mode, &out);
        const end = s.p;
        s.ws();
        if (end == s.p and s.p < input.len) return Invalid;
    }
    return out;
}
