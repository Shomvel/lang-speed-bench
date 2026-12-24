#pragma once
#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <string_view>

namespace mini_uv {
using std::size_t;
using std::string_view;

struct Version {
    std::array<uint32_t, 3> parts{};
    auto operator<=>(const Version &) const = default;

    // Components are unsigned; this projection has at most eight digits each.
    bool parse(string_view text, size_t &n) {
        n = 0;
        parts = {};
        size_t pos = 0;
        while (n < parts.size()) {
            const size_t start = pos;
            uint32_t value = 0;
            while (pos < text.size() && text[pos] != '.') {
                const char c = text[pos];
                if (pos - start == 8 || c < '0' || c > '9')
                    return false;
                value = value * 10 + uint32_t(c - '0');
                ++pos;
            }
            if (pos == start || (pos - start > 1 && text[start] == '0'))
                return false;
            parts[n++] = value;
            if (pos == text.size())
                return true;
            ++pos;
        }
        return false;
    }
    bool release(string_view text) {
        size_t n;
        return parse(text, n) && n == 3;
    }
    Version after(size_t i) const {
        Version v = *this;
        ++v.parts[i];
        if (i == 0) v.parts[1] = 0;
        if (i < 2) v.parts[2] = 0;
        return v;
    }
};

struct Interval {
    Version lo{}, hi{{100000000, 0, 0}};
    bool contains(Version v) const { return v >= lo && v < hi; }

    // Intersect each comparator with the running half-open interval.
    bool parse(string_view req) {
        if (req.size() == 1 && req.front() == '*')
            return true;
        for (;;) {
            if (req.empty())
                return false;
            char op = req.front();
            if (op >= '0' && op <= '9')
                op = '^';
            else
                req.remove_prefix(1);
            const bool inclusive = (op == '<' || op == '>') && !req.empty() && req.front() == '=';
            if (inclusive)
                req.remove_prefix(1);
            size_t i = 0;
            while (i < req.size() && req[i] != ',')
                ++i;
            Version v;
            size_t n;
            if (!v.parse(req.substr(0, i), n))
                return false;
            if (op == '^') {
                size_t stable = v.parts[0] || n == 1 ? 0 : v.parts[1] || n == 2 ? 1 : 2;
                lo = std::max(lo, v);
                hi = std::min(hi, v.after(stable));
            } else if (op == '~') {
                lo = std::max(lo, v);
                hi = std::min(hi, v.after(n == 1 ? 0 : 1));
            } else if (op == '=') {
                lo = std::max(lo, v);
                hi = std::min(hi, v.after(n - 1));
            } else if (op == '>')
                lo = std::max(lo, inclusive ? v : v.after(n - 1));
            else if (op == '<')
                hi = std::min(hi, inclusive ? v.after(n - 1) : v);
            else
                return false;
            if (i == req.size())
                return true;
            req.remove_prefix(i + 1);
        }
    }
};
} // namespace mini_uv
