#pragma once
#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <string_view>

namespace mini_uv {
using std::size_t;
using std::string_view;

struct Version {
    uint32_t major = 0, minor = 0, patch = 0;
    auto operator<=>(const Version &) const = default;

    // Components are unsigned; this projection has at most eight digits each.
    bool parse(string_view text, size_t &n) {
        n = 0;
        uint32_t parts[3] = {0, 0, 0};
        for (;;) {
            size_t i = text.find('.');
            auto field = text.substr(0, i);
            if (n == 3 || field.empty() || field.size() > 8 ||
                (field.size() > 1 && field[0] == '0'))
                return false;
            for (char c : field) {
                if (c < '0' || c > '9')
                    return false;
                parts[n] = parts[n] * 10 + uint32_t(c - '0');
            }
            ++n;
            if (i == string_view::npos) {
                major = parts[0];
                minor = parts[1];
                patch = parts[2];
                return true;
            }
            text.remove_prefix(i + 1);
        }
    }
    bool release(string_view text) {
        size_t n;
        return parse(text, n) && n == 3;
    }
    Version after(size_t i) const {
        if (i == 0)
            return {major + 1, 0, 0};
        if (i == 1)
            return {major, minor + 1, 0};
        return {major, minor, patch + 1};
    }
};

struct Interval {
    Version lo{}, hi{100000000, 0, 0};
    bool contains(Version v) const { return v >= lo && v < hi; }

    // Intersect each comparator with the running half-open interval.
    bool parse(string_view req) {
        if (req == "*")
            return true;
        for (;;) {
            auto i = req.find(',');
            auto part = req.substr(0, i);
            size_t split = 0;
            while (split < part.size() && (part[split] < '0' || part[split] > '9'))
                ++split;
            if (split == part.size())
                return false;
            auto op = part.substr(0, split);
            Version v;
            size_t n;
            if (!v.parse(part.substr(split), n))
                return false;
            if (op.empty() || op == "^") {
                size_t stable = v.major || n == 1 ? 0 : v.minor || n == 2 ? 1 : 2;
                lo = std::max(lo, v);
                hi = std::min(hi, v.after(stable));
            } else if (op == "~") {
                lo = std::max(lo, v);
                hi = std::min(hi, v.after(n == 1 ? 0 : 1));
            } else if (op == "=") {
                lo = std::max(lo, v);
                hi = std::min(hi, v.after(n - 1));
            } else if (op == ">=")
                lo = std::max(lo, v);
            else if (op == ">")
                lo = std::max(lo, v.after(n - 1));
            else if (op == "<=")
                hi = std::min(hi, v.after(n - 1));
            else if (op == "<")
                hi = std::min(hi, v);
            else
                return false;
            if (i == string_view::npos)
                return true;
            req.remove_prefix(i + 1);
        }
    }
};
} // namespace mini_uv
