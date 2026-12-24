#include "model.hpp"

namespace mini_wasm {
uint64_t next_byte(std::span<const uint8_t> src, Reader &rd) {
    if (rd.p >= rd.limit) {
        rd.bad = true;
        return 0;
    }
    uint64_t v = static_cast<uint64_t>(src[rd.p]);
    rd.p += 1;
    return v;
}

uint64_t fixed(std::span<const uint8_t> src, Reader &rd, uint64_t size) {
    uint64_t bits = 0;
    for (uint64_t i = 0; i < size; ++i) {
        bits |= (next_byte(src, rd) << (8 * i));
    }
    return bits;
}

Reader section(Reader &rd, uint64_t size) {
    if (size > (rd.limit - rd.p)) {
        rd.bad = true;
        return Reader{rd.p, rd.p, true};
    }
    Reader part = Reader{rd.p, (rd.p + size), rd.bad};
    rd.p += size;
    return part;
}

bool complete(const Reader &rd) { return (!rd.bad && rd.p == rd.limit); }

uint64_t leb(std::span<const uint8_t> src, Reader &rd, uint64_t width, bool signed_leb) {
    // Non-minimal LEB is legal. The unused high bits of the final byte must be sign or zero extension.
    uint64_t value = 0;
    uint64_t shift = 0;
    while (shift < width) {
        uint64_t octet = next_byte(src, rd);
        uint64_t part = (octet & 127);
        uint64_t remaining = (width - shift);
        if (remaining < 7) {
            uint64_t top = (1ULL << (remaining - 1));
            if (((signed_leb && part >= top && part < (128 - top)) ||
                 (!signed_leb && part >= (top * 2)))) {
                rd.bad = true;
                return 0;
            }
        }
        value |= (part << shift);
        shift += 7;
        if (octet < 128) {
            if ((signed_leb && (part & 64) != 0 && shift < width)) {
                value |= (0xffffffffffffffffULL << shift);
            }
            if (width == 32) {
                value &= 0xffffffffULL;
            }
            return value;
        }
    }
    rd.bad = true;
    return 0;
}

uint64_t index32(std::span<const uint8_t> src, Reader &rd) { return leb(src, rd, 32, false); }

bool valid_utf8(std::span<const uint8_t> src, Name key_name) {
    uint64_t i = key_name.offset;
    uint64_t end_pos = (i + key_name.size);
    while (i < end_pos) {
        uint64_t lead = static_cast<uint64_t>(src[i]);
        i += 1;
        if (lead < 128) {
            continue;
        }
        if ((lead < 194 || lead > 244)) {
            return false;
        }
        uint64_t rest = (lead < 224 ? 1 : (lead < 240 ? 2 : 3));
        if (rest > (end_pos - i)) {
            return false;
        }
        uint64_t head = static_cast<uint64_t>(src[i]);
        if (((lead == 224 && head < 160) || (lead == 237 && head >= 160))) {
            return false;
        }
        if (((lead == 240 && head < 144) || (lead == 244 && head >= 144))) {
            return false;
        }
        for (uint64_t iter_71 = 0; iter_71 < rest; ++iter_71) {
            if ((static_cast<uint64_t>(src[i]) & 192) != 128) {
                return false;
            }
            i += 1;
        }
    }
    return true;
}

Name read_name(std::span<const uint8_t> src, Reader &rd, bool script) {
    uint64_t n = (script ? fixed(src, rd, 4) : index32(src, rd));
    Reader part = section(rd, n);
    Name key = Name{part.p, (part.limit - part.p)};
    if (!valid_utf8(src, key)) {
        rd.bad = true;
    }
    return key;
}

bool equal_name(std::span<const uint8_t> src, Name a, Name b) {
    if (a.size != b.size) {
        return false;
    }
    for (uint64_t i = 0; i < a.size; ++i) {
        if (src[(a.offset + i)] != src[(b.offset + i)]) {
            return false;
        }
    }
    return true;
}

uint64_t literal(std::span<const uint8_t> src, Reader &rd, uint64_t opcode) {
    if (opcode == 65) {
        return leb(src, rd, 32, true);
    }
    if (opcode == 66) {
        return leb(src, rd, 64, true);
    }
    return fixed(src, rd, (opcode == 67 ? 4 : 8));
}

bool scalar(uint64_t ty) { return (ty >= 124 && ty <= 127); }

bool same_type(const Store &s, uint64_t left, uint64_t right) {
    Signature a = s.signatures[left];
    Signature b = s.signatures[right];
    if ((a.argc != b.argc || a.result != b.result)) {
        return false;
    }
    for (uint64_t i = 0; i < a.argc; ++i) {
        if (s.params[(a.params + i)] != s.params[(b.params + i)]) {
            return false;
        }
    }
    return true;
}

uint64_t find_export(std::span<const uint8_t> src, const Store &s, uint64_t mod_id, Name key_name) {
    for (uint64_t i = 0; i < s.exports.size(); ++i) {
        Export item = s.exports[i];
        if ((item.record == mod_id && equal_name(src, item.key_name, key_name))) {
            return i;
        }
    }
    return s.exports.size();
}

uint64_t resolve(std::span<const uint8_t> src, const Store &s, Name owner, Name key_name) {
    uint64_t n = s.bindings.size();
    while (n > 0) {
        n -= 1;
        Binding entry = s.bindings[n];
        if (equal_name(src, entry.reg_name, owner)) {
            return find_export(src, s, entry.record, key_name);
        }
    }
    return s.exports.size();
}
} // namespace mini_wasm
