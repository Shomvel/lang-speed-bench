#include <algorithm>
#include <array>
#include <cstdint>
#include <span>
#include <string_view>
#include <vector>

namespace {
using Bytes = std::span<const uint8_t>;

uint16_t le16(Bytes s, size_t i) {
    return uint16_t(s[i]) | uint16_t(s[i + 1]) << 8;
}

uint32_t le32(Bytes s, size_t i) {
    return uint32_t(s[i]) | uint32_t(s[i + 1]) << 8 |
           uint32_t(s[i + 2]) << 16 | uint32_t(s[i + 3]) << 24;
}

uint64_t le64(Bytes s, size_t i) {
    return uint64_t(le32(s, i)) | uint64_t(le32(s, i + 4)) << 32;
}

struct Bits {
    Bytes src;
    size_t pos = 0;
    uint64_t word = 0;
    size_t have = 0;
    bool ok = true;

    void refill() {
        if (pos + 8 <= src.size()) {
            word |= le64(src, pos) << have;
            pos += (63 - have) >> 3;
            have |= 56;
        } else {
            while (have < 56 && pos < src.size()) {
                word |= uint64_t(src[pos++]) << have;
                have += 8;
            }
        }
    }
    size_t peek_raw(size_t n) const {
        return size_t(word) & ((size_t(1) << n) - 1);
    }
    void drop_raw(size_t n) {
        if (n > have) {
            ok = false;
            have = 0;
            word = 0;
            return;
        }
        word >>= n;
        have -= n;
    }
    size_t take_raw(size_t n) {
        size_t v = peek_raw(n);
        drop_raw(n);
        return v;
    }
    size_t take(size_t n) {
        if (have < n) refill();
        return take_raw(n);
    }
    void align_and_rewind() {
        size_t skip = have & 7;
        word >>= skip;
        have -= skip;
        pos -= have >> 3;
        have = 0;
        word = 0;
    }
    void rewind() {
        pos -= have >> 3;
        have &= 7;
    }
};

struct Huff {
    // Leaf: (symbol << 8) | length. Branch: (secondary_base << 8) | (16 + suffix_width).
    std::array<uint32_t, 512> primary{};
    std::vector<uint32_t> secondary;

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
        primary.fill(0);
        for (size_t s = 0; s < lengths.size(); ++s) {
            unsigned n = lengths[s];
            if (!n) continue;
            unsigned c = next[n]++, r = 0;
            for (unsigned i = 0; i < n; ++i) { r = r * 2 + (c & 1); c >>= 1; }
            reverse[s] = r;
            if (n > 9) primary[r & 511] = std::max(primary[r & 511], n - 9);
        }
        uint32_t end = 0;
        for (auto &v : primary) {
            if (!v) continue;
            uint32_t width = v;
            v = (end << 8) | (16u + width);
            end += 1u << width;
        }
        secondary.assign(end, 0);
        for (unsigned s = 0; s < lengths.size(); ++s) {
            unsigned n = lengths[s];
            if (!n) continue;
            unsigned idx = reverse[s];
            if (n <= 9) {
                for (; idx < 512; idx += 1u << n) primary[idx] = (s << 8) | n;
            } else {
                unsigned v = primary[idx & 511];
                unsigned base = v >> 8;
                unsigned size = 1u << (v & 15);
                n -= 9;
                idx >>= 9;
                for (; idx < size; idx += 1u << n) secondary[base + idx] = (s << 8) | n;
            }
        }
        return true;
    }

    unsigned decode(Bits &b) const {
        uint32_t v = primary[b.word & 511];
        if (v & 16) {
            b.drop_raw(9);
            v = secondary[(v >> 8) + b.peek_raw(v & 15)];
        }
        if (!v) b.ok = false;
        b.drop_raw(v & 15);
        return v >> 8;
    }
};

struct Spec {
    uint16_t base;
    uint8_t extra;
};

constexpr std::array<Spec, 29> LENGTHS = {{
    {3, 0},   {4, 0},   {5, 0},   {6, 0},   {7, 0},   {8, 0},   {9, 0},   {10, 0},
    {11, 1},  {13, 1},  {15, 1},  {17, 1},  {19, 2},  {23, 2},  {27, 2},  {31, 2},
    {35, 3},  {43, 3},  {51, 3},  {59, 3},  {67, 4},  {83, 4},  {99, 4},  {115, 4},
    {131, 5}, {163, 5}, {195, 5}, {227, 5}, {258, 0},
}};

constexpr std::array<Spec, 30> DISTANCES = {{
    {1, 0},     {2, 0},     {3, 0},     {4, 0},     {5, 1},     {7, 1},
    {9, 2},     {13, 2},    {17, 3},    {25, 3},    {33, 4},    {49, 4},
    {65, 5},    {97, 5},    {129, 6},   {193, 6},   {257, 7},   {385, 7},
    {513, 8},   {769, 8},   {1025, 9},  {1537, 9},  {2049, 10}, {3073, 10},
    {4097, 11}, {6145, 11}, {8193, 12}, {12289, 12},{16385, 13},{24577, 13},
}};

constexpr std::array<uint32_t, 256> CRC_TABLE = [] {
    std::array<uint32_t, 256> table{};
    for (unsigned i = 0; i < 256; ++i) {
        uint32_t x = i;
        for (int j = 0; j < 8; ++j) x = (x >> 1) ^ ((x & 1) ? 0xedb88320u : 0);
        table[i] = x;
    }
    return table;
}();

bool trees(Bits &b, unsigned kind, Huff &lit, Huff &dist, Huff &code) {
    std::array<uint8_t, 320> lens{};
    unsigned nl = 288, nd = 32;
    if (kind == 1) {
        for (unsigned i = 0; i < 288; ++i)
            lens[i] = i < 144 ? 8 : i < 256 ? 9 : i < 280 ? 7 : 8;
        std::fill(lens.begin() + 288, lens.end(), uint8_t(5));
    } else {
        static constexpr uint8_t order[] = {16,17,18,0,8,7,9,6,10,5,11,4,12,3,13,2,14,1,15};
        nl = unsigned(b.take(5)) + 257;
        nd = unsigned(b.take(5)) + 1;
        unsigned nc = unsigned(b.take(4)) + 4;
        if (!b.ok || nl > 286 || nd > 30) return false;
        std::array<uint8_t, 19> cl{};
        for (unsigned i = 0; i < nc; ++i) cl[order[i]] = uint8_t(b.take(3));
        if (!b.ok || !code.build(cl, true)) return false;
        for (unsigned i = 0; i < nl + nd;) {
            b.refill();
            unsigned v = code.decode(b), repeat = 1;
            if (!b.ok || (v == 16 && !i)) return false;
            if (v == 16) { repeat = unsigned(b.take_raw(2)) + 3; v = lens[i - 1]; }
            else if (v == 17) { repeat = unsigned(b.take_raw(3)) + 3; v = 0; }
            else if (v == 18) { repeat = unsigned(b.take_raw(7)) + 11; v = 0; }
            if (!b.ok || i + repeat > nl + nd) return false;
            while (repeat--) lens[i++] = uint8_t(v);
        }
    }
    return lens[256] && lit.build({lens.data(), nl}) && dist.build({lens.data() + nl, nd});
}

bool inflate_block(Bits &b, const Huff &lit, const Huff &dist, std::span<uint8_t> out, size_t &cursor) {
    size_t pos = cursor;
    for (;;) {
        b.refill();
        unsigned s = lit.decode(b);
        if (!b.ok) return false;
        if (s < 256) {
            if (pos >= out.size()) return false;
            out[pos++] = uint8_t(s);
            continue;
        }
        if (s == 256) { cursor = pos; return true; }
        if (s > 285) return false;
        const auto len_spec = LENGTHS[s - 257];
        size_t n = len_spec.base + b.take_raw(len_spec.extra);
        unsigned d = dist.decode(b);
        if (d > 29) return false;
        const auto dist_spec = DISTANCES[d];
        size_t back = dist_spec.base + b.take_raw(dist_spec.extra);
        if (!b.ok || back > pos || n > out.size() - pos) return false;
        if (back >= n) {
            std::copy_n(out.data() + (pos - back), n, out.data() + pos);
        } else if (back == 1) {
            std::fill_n(out.data() + pos, n, out[pos - 1]);
        } else {
            size_t chunk = back;
            size_t written = 0;
            while (written < n) {
                size_t step = std::min(chunk, n - written);
                std::copy_n(out.data() + (pos - back), step, out.data() + pos + written);
                written += step;
                chunk *= 2;
            }
        }
        pos += n;
    }
}

uint32_t crc32(Bytes bytes) {
    uint32_t crc = 0xffffffffu;
    for (auto c : bytes) crc = CRC_TABLE[(crc ^ c) & 255] ^ (crc >> 8);
    return ~crc;
}
} // namespace

bool inflate_gzip(std::span<const uint8_t> input, std::vector<uint8_t> &out) {
    if (input.size() < 18 || le32(input, 0) != 0x00088b1f) return false;
    size_t n = le32(input, input.size() - 4);
    if (n > (64u << 20)) return false;
    out.resize(n);
    Bits b{input.subspan(10, input.size() - 18)};
    Huff lit, dist, code;
    size_t pos = 0;
    bool last;
    do {
        last = b.take(1) != 0;
        unsigned kind = unsigned(b.take(2));
        if (!b.ok) return false;
        if (kind == 0) {
            b.align_and_rewind();
            if (b.src.size() - b.pos < 4) return false;
            size_t count = le16(b.src, b.pos);
            size_t ncount = le16(b.src, b.pos + 2);
            b.pos += 4;
            if ((count ^ ncount) != 65535 || count > n - pos || count > b.src.size() - b.pos)
                return false;
            std::copy_n(b.src.begin() + b.pos, count, out.begin() + pos);
            b.pos += count;
            pos += count;
        } else if (kind == 3 || !trees(b, kind, lit, dist, code) || !inflate_block(b, lit, dist, out, pos)) {
            return false;
        }
    } while (!last);
    b.rewind();
    return b.pos == b.src.size() && pos == n &&
           crc32(out) == le32(input, input.size() - 8);
}

bool bench_zlib(std::string_view mode, std::span<const uint8_t> input, std::vector<uint8_t> &out) {
    return mode == "inflate" && inflate_gzip(input, out);
}
