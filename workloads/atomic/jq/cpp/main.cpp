#include <algorithm>
#include <array>
#include <cstdint>
#include <cstring>
#include <span>
#include <string_view>
#include <vector>

namespace json_tape {
using View = std::span<const uint8_t>;
using Bytes = std::vector<uint8_t>;
enum Kind : uint32_t { Atom, Str, Esc, Object, Array, EndObject, EndArray, Key, EscKey };
enum class Mode : uint8_t { Compact, Name, Select, Entries };

struct Token {
    Kind kind;
    uint32_t off, len, next;
};

constexpr std::array<uint8_t, 256> WS_LUT = [] {
    std::array<uint8_t, 256> t{};
    t[' '] = 1;
    t['\t'] = 1;
    t['\n'] = 1;
    t['\r'] = 1;
    return t;
}();

// 0 = safe ASCII, 1 = '"', 2 = '\\', 3 = control (< 32), 4 = non-ASCII (>= 128)
constexpr std::array<uint8_t, 256> STR_LUT = [] {
    std::array<uint8_t, 256> t{};
    for (unsigned i = 0; i < 32; ++i) t[i] = 3;
    t['"'] = 1;
    t['\\'] = 2;
    for (unsigned i = 128; i < 256; ++i) t[i] = 4;
    return t;
}();

// 0 = safe, 1 = \u00xx (remaining C0 + DEL), else short escape second byte
constexpr std::array<uint8_t, 256> ESC_LUT = [] {
    std::array<uint8_t, 256> t{};
    for (unsigned i = 0; i < 32; ++i) t[i] = 1;
    t[127] = 1;
    t['"'] = '"';
    t['\\'] = '\\';
    t[8] = 'b';
    t[9] = 't';
    t[10] = 'n';
    t[12] = 'f';
    t[13] = 'r';
    return t;
}();

bool digit(uint8_t c) { return '0' <= c && c <= '9'; }
bool same(View v, std::string_view s) {
    return v.size() == s.size() && (v.empty() || std::memcmp(v.data(), s.data(), v.size()) == 0);
}

void append(Bytes &out, View bytes) {
    out.insert(out.end(), bytes.begin(), bytes.end());
}

template<size_t N>
void append(Bytes &out, const char (&literal)[N]) {
    append(out, View(reinterpret_cast<const uint8_t *>(literal), N - 1));
}

struct Parser {
    View src;
    size_t p = 0;
    std::vector<Token> tape{};
    Bytes arena{};
    std::array<uint32_t, 512> stack{};

    uint8_t at() const { return p < src.size() ? src[p] : 0; }
    void ws() {
        const uint8_t *data = src.data();
        const size_t n = src.size();
        size_t i = p;
        while (i < n && WS_LUT[data[i]])
            ++i;
        p = i;
    }
    void reserve_document() {
        // Only a large individual value warrants a file-sized estimate.
        tape.reserve(std::clamp<size_t>((src.size() + 3) / 4, 8192, 1 << 20));
    }
    void push(Kind kind, uint32_t off = 0, uint32_t len = 0) {
        if (tape.size() == 4096) [[unlikely]]
            reserve_document();
        tape.push_back({kind, off, len, uint32_t(tape.size() + 1)});
    }
    bool hex4(uint32_t &u) {
        u = 0;
        for (int i = 0; i < 4; ++i) {
            uint8_t c = at();
            if (digit(c))
                u = u * 16 + c - '0';
            else if ((c | 32) >= 'a' && (c | 32) <= 'f')
                u = u * 16 + (c | 32) - 'a' + 10;
            else
                return false;
            ++p;
        }
        return true;
    }
    bool escape() {
        auto c = at();
        ++p;
        switch (c) {
        case '"':
        case '\\':
        case '/':
            arena.push_back(c);
            return true;
        case 'b':
            arena.push_back(8);
            return true;
        case 'f':
            arena.push_back(12);
            return true;
        case 'n':
            arena.push_back(10);
            return true;
        case 'r':
            arena.push_back(13);
            return true;
        case 't':
            arena.push_back(9);
            return true;
        case 'u':
            break;
        default:
            return false;
        }
        uint32_t u;
        if (!hex4(u))
            return false;
        if (u >= 0xd800 && u <= 0xdbff) {
            uint32_t lo;
            if (at() != '\\')
                return false;
            ++p;
            if (at() != 'u')
                return false;
            ++p;
            if (!hex4(lo) || lo < 0xdc00 || lo > 0xdfff)
                return false;
            u = 65536 + (u - 0xd800) * 1024 + (lo - 0xdc00);
        } else if (u >= 0xdc00 && u <= 0xdfff)
            return false;
        if (u < 128) {
            arena.push_back(uint8_t(u));
            return true;
        }
        if (u < 2048)
            arena.push_back(uint8_t(192 | (u >> 6)));
        else {
            if (u < 65536)
                arena.push_back(uint8_t(224 | (u >> 12)));
            else {
                arena.push_back(uint8_t(240 | (u >> 18)));
                arena.push_back(uint8_t(128 | ((u >> 12) & 63)));
            }
            arena.push_back(uint8_t(128 | ((u >> 6) & 63)));
        }
        arena.push_back(uint8_t(128 | (u & 63)));
        return true;
    }
    bool string_token(bool key) {
        if (at() != '"')
            return false;
        ++p;
        const size_t from = p;
        size_t segment = from;
        const size_t base = arena.size();
        const uint8_t *data = src.data();
        const size_t n = src.size();
        size_t i = p;
        while (i < n) {
            while (i < n && STR_LUT[data[i]] == 0)
                ++i;
            if (i >= n) {
                p = i;
                return false;
            }
            uint8_t c = data[i++];
            switch (STR_LUT[c]) {
            case 1: // '"'
                p = i;
                if (segment == from) {
                    push(key ? Key : Str, uint32_t(from), uint32_t(i - 1 - from));
                } else {
                    append(arena, src.subspan(segment, i - 1 - segment));
                    push(key ? EscKey : Esc, uint32_t(base), uint32_t(arena.size() - base));
                }
                return true;
            case 2: // '\\'
                append(arena, src.subspan(segment, i - 1 - segment));
                p = i;
                if (!escape())
                    return false;
                i = p;
                segment = i;
                break;
            case 4: { // UTF-8 multi-byte
                if (c < 194 || c > 244) {
                    p = i;
                    return false;
                }
                uint8_t first = i < n ? data[i] : 0;
                if ((c == 224 && first < 160) || (c == 237 && first >= 160) ||
                    (c == 240 && first < 144) || (c == 244 && first >= 144)) {
                    p = i;
                    return false;
                }
                size_t extra = c < 224 ? 1 : c < 240 ? 2 : 3;
                if (n - i < extra) {
                    p = i;
                    return false;
                }
                while (extra--) {
                    if ((data[i] & 192) != 128) {
                        p = i;
                        return false;
                    }
                    ++i;
                }
                break;
            }
            default: // control char (< 32)
                p = i;
                return false;
            }
        }
        p = i;
        return false;
    }
    bool digits() {
        if (!digit(at()))
            return false;
        while (digit(at()))
            ++p;
        return true;
    }
    bool atom() {
        const size_t start = p;
        uint8_t c = at();
        switch (c) {
        case 't':
            if (src.size() - p < 4 || std::memcmp(src.data() + p, "true", 4) != 0)
                return false;
            p += 4;
            break;
        case 'f':
            if (src.size() - p < 5 || std::memcmp(src.data() + p, "false", 5) != 0)
                return false;
            p += 5;
            break;
        case 'n':
            if (src.size() - p < 4 || std::memcmp(src.data() + p, "null", 4) != 0)
                return false;
            p += 4;
            break;
        default:
            if (c == '-') {
                ++p;
                c = at();
            }
            if (c == '0')
                ++p;
            else if (!digits())
                return false;
            if (at() == '.') {
                ++p;
                if (!digits())
                    return false;
            }
            c = at();
            if (c == 'e' || c == 'E') {
                ++p;
                c = at();
                if (c == '+' || c == '-')
                    ++p;
                if (!digits())
                    return false;
            }
            break;
        }
        push(Atom, uint32_t(start), uint32_t(p - start));
        return true;
    }

    bool parse_value() {
        uint32_t depth = 0;
        tape.clear();
        arena.clear();
        while (true) {
            if (depth && tape[stack[depth - 1]].kind == Object) {
                if (!string_token(true))
                    return false;
                ws();
                if (at() != ':')
                    return false;
                ++p;
                ws();
            }
            uint8_t c = at();
            switch (c) {
            case '{':
            case '[': {
                bool object = c == '{';
                if (depth == stack.size())
                    return false;
                stack[depth++] = uint32_t(tape.size());
                push(object ? Object : Array);
                ++p;
                ws();
                if (at() != (object ? '}' : ']'))
                    continue;
                break;
            }
            case '"':
                if (!string_token(false))
                    return false;
                break;
            default:
                if (!atom())
                    return false;
                break;
            }
            while (true) {
                if (!depth)
                    return true;
                ws();
                if (at() == ',') {
                    ++p;
                    ws();
                    break;
                }
                auto open = stack[--depth];
                bool object = tape[open].kind == Object;
                if (at() != (object ? '}' : ']'))
                    return false;
                ++p;
                push(object ? EndObject : EndArray);
                tape[open].next = uint32_t(tape.size());
            }
        }
    }

    View text(uint32_t i) const {
        const auto &t = tape[i];
        return (t.kind == Esc || t.kind == EscKey ? View(arena) : src).subspan(t.off, t.len);
    }
    uint32_t field(uint32_t i, std::string_view name) const {
        if (i < tape.size() && tape[i].kind == Object)
            for (auto j = i + 1; j + 1 < tape[i].next; j = tape[j + 1].next)
                if (tape[j].len == name.size() && same(text(j), name))
                    return j + 1;
        return uint32_t(tape.size());
    }

    static void quote(Bytes &out, View v) {
        static constexpr char hex[] = "0123456789abcdef";
        out.push_back('"');
        size_t start = 0;
        const size_t n = v.size();
        for (size_t i = 0; i < n; ++i) {
            uint8_t c = v[i];
            uint8_t esc = ESC_LUT[c];
            if (esc == 0)
                continue;
            if (i > start)
                append(out, v.subspan(start, i - start));
            if (esc == 1) {
                uint8_t buf[6] = {'\\', 'u', '0', '0', uint8_t(hex[c >> 4]), uint8_t(hex[c & 15])};
                append(out, buf);
            } else {
                uint8_t buf[2] = {'\\', esc};
                append(out, buf);
            }
            start = i + 1;
        }
        if (start < n)
            append(out, v.subspan(start, n - start));
        out.push_back('"');
    }
    void emit(Bytes &out, uint32_t i) const {
        if (i >= tape.size()) {
            append(out, "null");
            return;
        }
        bool comma = false;
        const auto end = tape[i].next;
        for (auto j = i; j < end; ++j) {
            auto k = tape[j].kind;
            if (comma && k != EndObject && k != EndArray)
                out.push_back(',');
            comma = k != Object && k != Array && k != Key && k != EscKey;
            switch (k) {
            case Object:
                out.push_back('{');
                break;
            case EndObject:
                out.push_back('}');
                break;
            case Array:
                out.push_back('[');
                break;
            case EndArray:
                out.push_back(']');
                break;
            case Atom:
                append(out, text(j));
                break;
            default:
                quote(out, text(j));
                if (k == Key || k == EscKey)
                    out.push_back(':');
            }
        }
    }

    template<Mode M>
    bool query_mode(Bytes &out) const {
        if constexpr (M == Mode::Compact) {
            emit(out, 0);
        } else if constexpr (M == Mode::Name) {
            auto i = field(field(0, "user"), "name");
            if (i < tape.size() && (tape[i].kind == Str || tape[i].kind == Esc)) {
                append(out, text(i));
            } else {
                emit(out, i);
            }
        } else if constexpr (M == Mode::Select) {
            auto i = field(0, "status");
            if (i >= tape.size())
                return true;
            auto v = text(i);
            if (v.size() < 3 || (v.size() == 3 && v[0] < '4'))
                return true;
            append(out, "{\"id\":");
            emit(out, field(field(0, "user"), "id"));
            append(out, ",\"path\":");
            emit(out, field(0, "path"));
            append(out, ",\"ms\":");
            emit(out, field(0, "ms"));
            out.push_back('}');
        } else {
            if (tape[0].kind != Array)
                return false;
            out.push_back('{');
            for (uint32_t i = 1; i + 1 < tape.size(); i = tape[i].next) {
                if (i != 1)
                    out.push_back(',');
                auto k = field(i, "key");
                if (k == tape.size() || (tape[k].kind != Str && tape[k].kind != Esc))
                    return false;
                emit(out, k);
                out.push_back(':');
                emit(out, field(i, "value"));
            }
            out.push_back('}');
        }
        out.push_back('\n');
        return true;
    }

    template<Mode M>
    bool run_mode(Bytes &out) {
        ws();
        while (p < src.size()) {
            if (!parse_value() || !query_mode<M>(out))
                return false;
            auto end = p;
            ws();
            if (end == p && p < src.size())
                return false;
        }
        return true;
    }
};
} // namespace json_tape

bool bench_jq(std::string_view mode, std::span<const uint8_t> input, std::vector<uint8_t> &out) {
    using json_tape::Mode;
    Mode parsed;
    if (mode == "compact")
        parsed = Mode::Compact;
    else if (mode == "name")
        parsed = Mode::Name;
    else if (mode == "select")
        parsed = Mode::Select;
    else if (mode == "entries")
        parsed = Mode::Entries;
    else
        return false;

    if (input.size() > 0x7fffffff)
        return false;
    json_tape::Parser p{input};
    out.reserve(parsed == Mode::Name || parsed == Mode::Select ? input.size() / 8 : input.size());
    p.tape.reserve(4096);
    p.arena.reserve(4096);
    switch (parsed) {
    case Mode::Compact:
        return p.run_mode<Mode::Compact>(out);
    case Mode::Name:
        return p.run_mode<Mode::Name>(out);
    case Mode::Select:
        return p.run_mode<Mode::Select>(out);
    case Mode::Entries:
        return p.run_mode<Mode::Entries>(out);
    }
    return false;
}
