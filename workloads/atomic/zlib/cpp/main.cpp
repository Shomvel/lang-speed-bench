#include <string_view>
#include <algorithm>
#include <array>
#include <cstdint>
#include <span>
#include <vector>

namespace {
using Bytes = std::span<const uint8_t>;

uint32_t le32(Bytes s, size_t i) {
    return s[i] | uint32_t(s[i + 1]) << 8 | uint32_t(s[i + 2]) << 16 | uint32_t(s[i + 3]) << 24;
}

struct Bits {
    Bytes src;
    size_t pos = 0;
    uint64_t word = 0;
    size_t have = 0;
    bool ok = true;

    size_t peek(size_t n) {
        while (have < n && pos < src.size()) {
            word |= uint64_t(src[pos++]) << have;
            have += 8;
        }
        // Only peek may see virtual zeroes after the last byte.
        return word & ((size_t(1) << n) - 1);
    }
    size_t take(size_t n) {
        size_t v = peek(n);
        if (n > have) { ok = false; return 0; }
        word >>= n;
        have -= n;
        return v;
    }
};

struct Huff {
    // Leaf: (symbol << 8) | length. Branch: (base << 8) | (16 + suffix width).
    std::vector<uint32_t> table;

    bool build(std::span<const uint8_t> lengths, bool codes = false) {
        std::array<unsigned, 16> count{}, next{};
        std::array<unsigned, 288> reverse{};
        for (auto len : lengths) if (len) ++count[len];
        unsigned space = 1;
        for (unsigned i = 1; i <= 15; ++i) {
            next[i] = (next[i - 1] + count[i - 1]) * 2;
            if (count[i] > space * 2) return false;
            space = space * 2 - count[i];
        }
        if (space && (codes || (space != 32768 && !(space == 16384 && count[1] == 1))))
            return false;
        table.assign(512, 0);
        for (size_t s = 0; s < lengths.size(); ++s) {
            unsigned n = lengths[s];
            if (!n) continue;
            unsigned c = next[n]++, r = 0;
            for (unsigned i = 0; i < n; ++i) { r = r * 2 + (c & 1); c >>= 1; }
            reverse[s] = r;
            if (n > 9) table[r & 511] = std::max(table[r & 511], n - 9);
        }
        unsigned end = 512;
        for (auto &v : table) {
            if (!v) continue;
            unsigned width = v;
            v = (end << 8) | (16 + width);
            end += 1u << width;
        }
        table.resize(end);
        for (unsigned s = 0; s < lengths.size(); ++s) {
            unsigned n = lengths[s];
            if (!n) continue;
            unsigned idx = reverse[s], base = 0, size = 512;
            if (n > 9) {
                unsigned v = table[idx & 511];
                base = v >> 8;
                size = 1u << (v & 15);
                n -= 9;
                idx >>= 9;
            }
            for (; idx < size; idx += 1u << n) table[base + idx] = (s << 8) | n;
        }
        return true;
    }

    unsigned decode(Bits &b) const {
        unsigned v = table[b.peek(9)];
        if (v & 16) {
            b.take(9);
            v = table[(v >> 8) + b.peek(v & 15)];
        }
        if (!v) b.ok = false;
        b.take(v & 15);
        return v >> 8;
    }
};

bool trees(Bits &b, unsigned kind, Huff &lit, Huff &dist) {
    std::array<uint8_t, 320> lens{};
    unsigned nl = 288, nd = 32;
    if (kind == 1) {
        for (unsigned i = 0; i < 288; ++i)
            lens[i] = i < 144 ? 8 : i < 256 ? 9 : i < 280 ? 7 : 8;
        std::fill(lens.begin() + 288, lens.end(), 5);
    } else {
        static constexpr uint8_t order[] = {16,17,18,0,8,7,9,6,10,5,11,4,12,3,13,2,14,1,15};
        nl = b.take(5) + 257;
        nd = b.take(5) + 1;
        unsigned nc = b.take(4) + 4;
        if (!b.ok || nl > 286 || nd > 30) return false;
        std::array<uint8_t, 19> cl{};
        for (unsigned i = 0; i < nc; ++i) cl[order[i]] = b.take(3);
        Huff code;
        if (!b.ok || !code.build(cl, true)) return false;
        for (unsigned i = 0; i < nl + nd;) {
            unsigned v = code.decode(b), repeat = 1;
            if (!b.ok || (v == 16 && !i)) return false;
            if (v == 16) { repeat = b.take(2) + 3; v = lens[i - 1]; }
            else if (v == 17) { repeat = b.take(3) + 3; v = 0; }
            else if (v == 18) { repeat = b.take(7) + 11; v = 0; }
            if (!b.ok || i + repeat > nl + nd) return false;
            while (repeat--) lens[i++] = v;
        }
    }
    return lens[256] && lit.build({lens.data(), nl}) && dist.build({lens.data() + nl, nd});
}

bool inflate_block(Bits &b, const Huff &lit, const Huff &dist, std::span<uint8_t> out, size_t &cursor) {
    static constexpr unsigned lengths[] = {3,4,5,6,7,8,9,10,11,13,15,17,19,23,27,31,35,43,51,59,67,83,99,115,131,163,195,227,258};
    static constexpr unsigned distances[] = {1,2,3,4,5,7,9,13,17,25,33,49,65,97,129,193,257,385,513,769,1025,1537,2049,3073,4097,6145,8193,12289,16385,24577};
    size_t pos = cursor;
    for (;;) {
        unsigned s = lit.decode(b);
        if (!b.ok) return false;
        if (s < 256) {
            if (pos == out.size()) return false;
            out[pos++] = s;
            continue;
        }
        if (s == 256) { cursor = pos; return true; }
        if (s > 285) return false;
        unsigned k = s - 257;
        unsigned n = lengths[k] + b.take(k < 8 || k == 28 ? 0 : k / 4 - 1);
        unsigned d = dist.decode(b);
        if (d > 29) return false;
        unsigned back = distances[d] + b.take(d < 4 ? 0 : d / 2 - 1);
        size_t stop = pos + n;
        if (!b.ok || back > pos || stop > out.size()) return false;
        // Forward copy is intentional: the source can overlap the destination.
        for (size_t i = pos; i < stop; ++i) out[i] = out[i - back];
        pos = stop;
    }
}

uint32_t crc32(Bytes bytes) {
    uint32_t table[256];
    for (unsigned i = 0; i < 256; ++i) {
        uint32_t x = i;
        for (int j = 0; j < 8; ++j) x = (x >> 1) ^ ((x & 1) ? 0xedb88320u : 0);
        table[i] = x;
    }
    uint32_t crc = 0xffffffffu;
    for (auto c : bytes) crc = table[(crc ^ c) & 255] ^ (crc >> 8);
    return ~crc;
}
} // namespace

bool inflate_gzip(std::span<const uint8_t> input, std::vector<uint8_t> &out) {
    if (input.size() < 18 || le32(input, 0) != 0x00088b1f) return false;
    size_t n = le32(input, input.size() - 4);
    if (n > (64u << 20)) return false;
    out.resize(n);
    Bits b{input.subspan(10, input.size() - 18)};
    Huff lit, dist;
    size_t pos = 0;
    bool last;
    do {
        last = b.take(1);
        unsigned kind = b.take(2);
        if (!b.ok) return false;
        if (kind == 0) {
            b.take(b.have % 8);
            unsigned count = b.take(16);
            if ((count ^ b.take(16)) != 65535 || !b.ok || b.have != 0 ||
                count > n - pos || count > b.src.size() - b.pos) return false;
            std::copy_n(b.src.begin() + b.pos, count, out.begin() + pos);
            b.pos += count;
            pos += count;
        } else if (kind == 3 || !trees(b, kind, lit, dist) || !inflate_block(b, lit, dist, out, pos)) {
            return false;
        }
    } while (!last);
    return b.pos == b.src.size() && b.have < 8 && pos == n &&
           crc32(out) == le32(input, input.size() - 8);
}


bool bench_zlib(std::string_view mode, std::span<const uint8_t> input, std::vector<uint8_t> &out) {
    return mode == "inflate" && inflate_gzip(input, out);
}
