const std = @import("std");

pub const Version = struct {
    parts: [3]u32 = .{ 0, 0, 0 },

    pub fn less(a: Version, b: Version) bool {
        for (a.parts, b.parts) |left, right| {
            if (left != right) return left < right;
        }
        return false;
    }
    fn prefix(text: []const u8) !struct { Version, usize } {
        var v = Version{};
        var n: usize = 0;
        var it = std.mem.splitScalar(u8, text, '.');
        while (it.next()) |s| {
            if (n == 3 or s.len == 0 or s.len > 8 or (s.len > 1 and s[0] == '0')) return error.BadVersion;
            for (s) |c| {
                if (!std.ascii.isDigit(c)) return error.BadVersion;
                v.parts[n] = v.parts[n] * 10 + (c - '0');
            }
            n += 1;
        }
        return .{ v, n };
    }
    pub fn parse(text: []const u8) !Version {
        const p = try prefix(text);
        if (p[1] != 3) return error.BadVersion;
        return p[0];
    }
    fn after(self: Version, i: usize) Version {
        var v = self;
        v.parts[i] += 1;
        @memset(v.parts[i + 1 ..], 0);
        return v;
    }
};

/// Every stable comparator is a half-open interval. Meet the clauses before
/// projecting the range onto this package's finite index of releases.
pub const Interval = struct {
    lo: Version = .{},
    hi: Version = .{ .parts = .{ 100000000, 0, 0 } },

    pub fn contains(iv: Interval, v: Version) bool {
        return !v.less(iv.lo) and v.less(iv.hi);
    }

    fn lower(iv: *Interval, v: Version) void {
        if (iv.lo.less(v)) iv.lo = v;
    }
    fn upper(iv: *Interval, v: Version) void {
        if (v.less(iv.hi)) iv.hi = v;
    }

    pub fn parse(req: []const u8) !Interval {
        var result = Interval{};
        if (std.mem.eql(u8, req, "*")) return result;
        var it = std.mem.splitScalar(u8, req, ',');
        while (it.next()) |part| {
            var i: usize = 0;
            while (i < part.len and !std.ascii.isDigit(part[i])) i += 1;
            const op = part[0..i];
            const parsed = try Version.prefix(part[i..]);
            const v = parsed[0];
            const n = parsed[1];
            if (op.len == 0 or std.mem.eql(u8, op, "^")) {
                const stable: usize = if (v.parts[0] != 0 or n == 1) 0 else if (v.parts[1] != 0 or n == 2) 1 else 2;
                result.lower(v);
                result.upper(v.after(stable));
            } else if (std.mem.eql(u8, op, "~")) {
                result.lower(v);
                result.upper(v.after(if (n == 1) 0 else 1));
            } else if (std.mem.eql(u8, op, "=")) {
                result.lower(v);
                result.upper(v.after(n - 1));
            } else if (std.mem.eql(u8, op, ">=")) {
                result.lower(v);
            } else if (std.mem.eql(u8, op, ">")) {
                result.lower(v.after(n - 1));
            } else if (std.mem.eql(u8, op, "<=")) {
                result.upper(v.after(n - 1));
            } else if (std.mem.eql(u8, op, "<")) {
                result.upper(v);
            } else return error.BadVersion;
        }
        return result;
    }
};
