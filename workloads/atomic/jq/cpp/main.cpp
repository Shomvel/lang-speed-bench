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
struct Token {
    Kind kind;
    uint32_t off, len, next;
};

bool digit(uint8_t c) { return '0' <= c && c <= '9'; }
bool same(View v, std::string_view s) {
    return v.size() == s.size() && (v.empty() || std::memcmp(v.data(), s.data(), v.size()) == 0);
}

// The source is always the input, the decoded arena or a literal, never out.
void append(Bytes &out, View bytes) {
    if (bytes.empty())
        return;
    const auto start = out.size();
    out.resize(start + bytes.size());
    std::memcpy(out.data() + start, bytes.data(), bytes.size());
}

template<size_t N>
void append(Bytes &out, const char (&literal)[N]) {
    append(out, View(reinterpret_cast<const uint8_t*>(literal), N - 1));
}

struct Parser {
    View src;
    uint32_t p = 0;
    std::vector<Token> tape;
    Bytes arena;
    std::array<uint32_t, 512> stack{};

    uint8_t at() const { return p < src.size() ? src[p] : 0; }
    void ws() {
        auto i = p;
        while (i < src.size()) {
            const auto c = src[i];
            if (c != ' ' && c != '\r' && c != '\t' && c != '\n')
                break;
            ++i;
        }
        p = i;
    }
    [[gnu::cold, gnu::noinline]] void grow_and_push(Token token) {
        // Only a large individual value warrants a file-sized estimate.
        if (tape.size() == 4096)
            tape.reserve(std::clamp<size_t>((src.size() + 3) / 4, 8192, 1 << 20));
        tape.push_back(token);
    }
    [[gnu::always_inline]] void push(Kind kind, uint32_t off = 0, uint32_t len = 0) {
        const auto size = tape.size();
        const Token token{kind, off, len, uint32_t(size + 1)};
        if (size == 4096 || size == tape.capacity()) [[unlikely]]
            return grow_and_push(token);
        tape.push_back(token);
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
            arena.push_back(u);
            return true;
        }
        if (u < 2048)
            arena.push_back(192 | (u >> 6));
        else {
            if (u < 65536)
                arena.push_back(224 | (u >> 12));
            else {
                arena.push_back(240 | (u >> 18));
                arena.push_back(128 | ((u >> 12) & 63));
            }
            arena.push_back(128 | ((u >> 6) & 63));
        }
        arena.push_back(128 | (u & 63));
        return true;
    }
    bool string_token(bool key) {
        if (at() != '"')
            return false;
        const auto input = src;
        uint32_t from = p + 1, segment = from, base = arena.size();
        auto pos = from;
        while (pos < input.size()) {
            uint8_t c = input[pos++];
            if (c < 32)
                return false;
            if (c == '"' || c == '\\') {
                p = pos;
                if (c == '"' && segment == from) {
                    push(key ? Key : Str, from, p - 1 - from);
                    return true;
                }
                append(arena, input.subspan(segment, pos - 1 - segment));
                if (c == '"') {
                    push(key ? EscKey : Esc, base, arena.size() - base);
                    return true;
                }
                if (!escape())
                    return false;
                segment = pos = p;
            } else if (c >= 128) {
                if (c < 194 || c > 244)
                    return false;
                const unsigned extra = c < 224 ? 1 : c < 240 ? 2 : 3;
                if (input.size() - pos < extra)
                    return false;
                auto first = input[pos];
                if ((c == 224 && first < 160) || (c == 237 && first >= 160) ||
                    (c == 240 && first < 144) || (c == 244 && first >= 144))
                    return false;
                for (unsigned i = 0; i < extra; ++i) {
                    if ((input[pos++] & 192) != 128)
                        return false;
                }
            }
        }
        return false;
    }
    bool digits() {
        const auto first = p;
        auto i = first;
        while (i < src.size() && digit(src[i]))
            ++i;
        p = i;
        return i != first;
    }
    bool atom() {
        auto start = p;
        if (at() == 't' || at() == 'f' || at() == 'n') {
            using namespace std::string_view_literals;
            auto literal = at() == 't' ? "true"sv : at() == 'n' ? "null"sv : "false"sv;
            if (src.size() - p < literal.size() || !same(src.subspan(p, literal.size()), literal))
                return false;
            p += literal.size();
        } else {
            if (at() == '-')
                ++p;
            if (at() == '0')
                ++p;
            else if (!digits())
                return false;
            if (at() == '.') {
                ++p;
                if (!digits())
                    return false;
            }
            if (at() == 'e' || at() == 'E') {
                ++p;
                if (at() == '+' || at() == '-')
                    ++p;
                if (!digits())
                    return false;
            }
        }
        push(Atom, start, p - start);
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
            if (at() == '{' || at() == '[') {
                bool object = at() == '{';
                if (depth == stack.size())
                    return false;
                stack[depth++] = uint32_t(tape.size());
                push(object ? Object : Array);
                ++p;
                ws();
                if (at() != (object ? '}' : ']'))
                    continue;
            } else if (at() == '"') {
                if (!string_token(false))
                    return false;
            } else if (!atom())
                return false;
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
                tape[open].next = tape.size();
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
        return tape.size();
    }

    static void quote(Bytes &out, View v) {
        static constexpr char hex[] = "0123456789abcdef";
        out.push_back('"');
        for (uint8_t c : v) {
            if (c == '"' || c == '\\') {
                out.push_back('\\');
                out.push_back(c);
            } else if (c == '\n')
                append(out, "\\n");
            else if (c == '\r')
                append(out, "\\r");
            else if (c == '\t')
                append(out, "\\t");
            else if (c == 8)
                append(out, "\\b");
            else if (c == 12)
                append(out, "\\f");
            else if (c < 32 || c == 127) {
                append(out, "\\u00");
                out.push_back(hex[c / 16]);
                out.push_back(hex[c % 16]);
            } else
                out.push_back(c);
        }
        out.push_back('"');
    }
    void emit(Bytes &out, uint32_t i) const {
        if (i >= tape.size()) {
            append(out, "null");
            return;
        }
        bool comma = false;
        const auto input = src;
        const auto decoded = View(arena);
        for (const auto &token : std::span(tape).subspan(i, tape[i].next - i)) {
            auto k = token.kind;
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
                append(out, input.subspan(token.off, token.len));
                break;
            default:
                quote(out, (k == Esc || k == EscKey ? decoded : input).subspan(token.off, token.len));
                if (k == Key || k == EscKey)
                    out.push_back(':');
            }
        }
    }
    bool query(std::string_view mode, Bytes &out) const {
        if (mode == "compact")
            emit(out, 0);
        else if (mode == "name") {
            auto i = field(field(0, "user"), "name");
            if (i < tape.size() && (tape[i].kind == Str || tape[i].kind == Esc)) {
                append(out, text(i));
            } else
                emit(out, i);
        } else if (mode == "select") {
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
        } else if (mode == "entries" && tape[0].kind == Array) {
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
        } else
            return false;
        out.push_back('\n');
        return true;
    }
};
} // namespace json_tape

bool bench_jq(std::string_view mode, std::span<const uint8_t> input, std::vector<uint8_t> &out) {
    if (input.size() > 0x7fffffff)
        return false;
    json_tape::Parser p{input};
    out.reserve(mode == "name" || mode == "select" ? input.size() / 8 : input.size());
    p.tape.reserve(4096);
    p.arena.reserve(4096);
    p.ws();
    while (p.p < input.size()) {
        if (!p.parse_value() || !p.query(mode, out))
            return false;
        auto end = p.p;
        p.ws();
        if (end == p.p && p.p < input.size())
            return false;
    }
    return true;
}
