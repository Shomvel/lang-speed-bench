#include <algorithm>
#include <cstdint>
#include <span>
#include <string_view>
#include <vector>

namespace cdcl_sat {
using Word = uint32_t;
using Words = std::vector<Word>;
constexpr Word none = ~Word{0};

struct Reader {
    std::span<const uint8_t> data;
    size_t pos = 0;

    bool next(char c) {
        if (pos == data.size() || data[pos] != c) return false;
        ++pos;
        return true;
    }
    void skip() {
        while (pos < data.size()) {
            uint8_t c = data[pos];
            if (c == 'c') {
                ++pos;
                while (pos < data.size() && data[pos++] != '\n') {}
            } else if (c == ' ' || c == '\n' || c == '\r' || c == '\t') {
                ++pos;
            } else {
                break;
            }
        }
    }
    bool number(Word& x) {
        size_t start = pos;
        x = 0;
        while (pos < data.size() && data[pos] >= '0' && data[pos] <= '9') {
            x = 10 * x + data[pos++] - '0';
            if (x > 1000000) return false;
        }
        return pos != start && (pos == data.size() || data[pos] <= ' ');
    }
};

// Literals are 2*variable + sign. Offsets remain stable as the arena grows.
struct Solver {
    Word cursor = 0, conflicts = 0, originals = 0, recent = 0;
    bool contradiction = false;
    Words arena{0}, head, level, reason, stamp;
    std::vector<int8_t> vals;
    std::vector<uint8_t> phase;
    Words heap, position, score, trail, limits, learned;

    Solver(Word n, Word clauses) :
        head(2 * n), level(n), reason(n), stamp(n),
        vals(2 * n, 0), phase(n, 0),
        heap(n), position(n), score(n) {
        arena.reserve(size_t(clauses) * 6 + 64);
        trail.reserve(n);
        limits.reserve(n);
        learned.reserve(n);
        for (Word v = 0; v < n; ++v) position[v] = heap[v] = v;
    }

    uint64_t key(Word v) const {
        return (uint64_t(score[v]) << 32) | uint64_t(Word(~v));
    }
    void put(Word i, Word v) {
        heap[i] = v;
        position[v] = i;
    }
    void up(Word i, Word v) {
        const uint64_t vk = key(v);
        while (i) {
            Word p = (i - 1) / 2;
            Word pv = heap[p];
            if (!(vk > key(pv))) break;
            put(i, pv);
            i = p;
        }
        put(i, v);
    }
    void down(Word i, Word v) {
        const uint64_t vk = key(v);
        const Word n = Word(heap.size());
        for (Word j = i * 2 + 1; j < n; j = i * 2 + 1) {
            Word child = heap[j];
            uint64_t ck = key(child);
            if (j + 1 < n) {
                Word right = heap[j + 1];
                uint64_t rk = key(right);
                if (rk > ck) {
                    ++j;
                    child = right;
                    ck = rk;
                }
            }
            if (!(ck > vk)) break;
            put(i, child);
            i = j;
        }
        put(i, v);
    }
    Word decide() {
        while (!heap.empty()) {
            Word v = heap[0], last = heap.back();
            heap.pop_back();
            position[v] = none;
            if (!heap.empty()) down(0, last);
            if (vals[2 * v] == 0) return 2 * v + phase[v];
        }
        return none;
    }

    void assign(Word lit, Word cause) {
        vals[lit] = 1;
        vals[lit ^ 1] = -1;
        Word v = lit / 2;
        phase[v] = uint8_t(lit & 1);
        level[v] = Word(limits.size());
        reason[v] = cause;
        trail.push_back(lit);
    }
    void rewind_to(Word depth) {
        if (limits.size() <= depth) return;
        const size_t target = limits[depth];
        while (trail.size() > target) {
            Word lit = trail.back();
            trail.pop_back();
            vals[lit] = 0;
            vals[lit ^ 1] = 0;
            Word v = lit / 2;
            if (position[v] == none) {
                heap.push_back(v);
                up(Word(heap.size() - 1), v);
            }
        }
        cursor = Word(trail.size());
        limits.erase(limits.begin() + depth, limits.end());
    }

    // Clause layout: length, next[0], next[1], literals...
    void attach(Word off) {
        for (Word slot = 0; slot < 2; ++slot) {
            Word lit = arena[off + 3 + slot];
            arena[off + 1 + slot] = head[lit];
            head[lit] = 2 * off + slot;
        }
    }
    Word append(const Words& clause) {
        Word off = Word(arena.size());
        arena.push_back(Word(clause.size()));
        arena.push_back(0);
        arena.push_back(0);
        arena.insert(arena.end(), clause.begin(), clause.end());
        if (clause.size() >= 2) attach(off);
        return off;
    }

    Word propagate() {
        std::span<Word> words(arena);
        std::span<Word> heads(head);
        std::span<const int8_t> val(vals);
        while (cursor < trail.size()) {
            Word lit = trail[cursor++] ^ 1;
            Word watch = heads[lit], prev = 0;
            while (watch) {
                Word off = watch / 2, slot = watch & 1;
                Word link = off + 1 + slot, next = words[link], base = off + 3;
                Word other = words[base + (1 - slot)];
                const int8_t other_val = val[other];
                if (other_val != 1) {
                    const Word length = words[off];
                    if (length > 2) {
                        Word k = 2;
                        while (k < length && val[words[base + k]] == -1) ++k;
                        if (k < length) {
                            Word fresh = words[base + k];
                            words[base + slot] = fresh;
                            words[base + k] = lit;
                            if (prev) words[prev] = next;
                            else heads[lit] = next;
                            words[link] = heads[fresh];
                            heads[fresh] = watch;
                            watch = next;
                            continue;
                        }
                    }
                    if (other_val == -1) return off;
                    assign(other, off);
                }
                prev = link;
                watch = next;
            }
        }
        return 0;
    }

    // Resolve backwards until the learned clause has one current-level literal.
    void analyze(Word off) {
        const Word cur_conflict = ++conflicts;
        const Word cur_level = Word(limits.size());
        learned.clear();
        learned.push_back(0);
        Word count = 0, idx = Word(trail.size()), back = 0, pivot;
        do {
            for (Word j = 0, length = arena[off]; j < length; ++j) {
                Word lit = arena[off + 3 + j], v = lit / 2;
                Word lvl = level[v];
                if (!lvl || stamp[v] == cur_conflict) continue;
                stamp[v] = cur_conflict;
                score[v] += 65536;
                if (position[v] != none) up(position[v], v);
                if (lvl == cur_level) ++count;
                else {
                    learned.push_back(lit);
                    if (lvl > back) {
                        back = lvl;
                        std::swap(learned[1], learned.back());
                    }
                }
            }
            do { pivot = trail[--idx]; } while (stamp[pivot / 2] != cur_conflict);
            off = reason[pivot / 2];
        } while (--count);
        learned[0] = pivot ^ 1;
        rewind_to(back);
        Word why = append(learned);
        assign(learned[0], why);
        if (cur_conflict % 32 == 0) {
            for (auto& x : score) x >>= 1;
            for (Word i = Word(heap.size() / 2); i > 0; --i) down(i - 1, heap[i - 1]);
        }
    }

    void restart() {
        rewind_to(0);
        if (conflicts % 512 == 384) recent = Word(arena.size());
        if (conflicts % 512) return;
        Word dst = originals;
        for (Word src = originals; src < arena.size();) {
            Word size = arena[src] + 3;
            if (size <= 6 || src >= recent) {
                if (dst != src) {
                    std::copy(arena.begin() + src, arena.begin() + src + size, arena.begin() + dst);
                }
                dst += size;
            }
            src += size;
        }
        arena.erase(arena.begin() + dst, arena.end());
        std::fill(head.begin(), head.end(), Word{0});
        for (Word p = 1; p < dst; p += arena[p] + 3)
            if (arena[p] >= 2) attach(p);
        cursor = 0;
    }

    bool solve() {
        if (contradiction) return false;
        for (;;) {
            Word why = propagate();
            if (why) {
                if (limits.empty()) return false;
                analyze(why);
                if (conflicts % 128 == 0) restart();
            } else {
                Word lit = decide();
                if (lit == none) return true;
                limits.push_back(Word(trail.size()));
                assign(lit, 0);
            }
        }
    }
};

bool run(std::span<const uint8_t> bytes, std::vector<uint8_t>& out) {
    Reader in{bytes};
    in.skip();
    Word vars, clauses;
    if (!in.next('p') || !in.next(' ') || !in.next('c') || !in.next('n') ||
        !in.next('f') || !in.next(' ')) return false;
    if (!in.number(vars) || !vars) return false;
    in.skip();
    if (!in.number(clauses)) return false;
    Solver solver(vars, clauses);
    Words clause;
    clause.reserve(vars);
    Words seen(vars);
    for (Word i = 1; i <= clauses; ++i) {
        clause.clear();
        for (;;) {
            in.skip();
            Word x;
            bool neg = in.next('-');
            if (!in.number(x) || x > vars || (neg && !x)) return false;
            if (!x) break;
            if (seen[x - 1] == i) return false;
            seen[x - 1] = i;
            clause.push_back(2 * (x - 1) + neg);
        }
        if (clause.empty()) solver.contradiction = true;
        else if (clause.size() == 1) {
            Word lit = clause[0];
            int8_t v = solver.vals[lit];
            if (v == -1) solver.contradiction = true;
            else if (v == 0) solver.assign(lit, 0);
        } else solver.append(clause);
    }
    in.skip();
    if (in.pos != bytes.size()) return false;
    solver.originals = Word(solver.arena.size());
    if (solver.solve()) {
        out.insert(out.end(), {'S','A','T','\n'});
        for (Word v = 0; v < vars; ++v) out.push_back(solver.vals[2 * v] == 1 ? '1' : '0');
        out.push_back('\n');
    } else out.insert(out.end(), {'U','N','S','A','T','\n'});
    return true;
}
}  // namespace cdcl_sat

bool bench_cdcl_sat(std::string_view mode, std::span<const uint8_t> input,
                    std::vector<uint8_t>& out) {
    return mode == "solve" && cdcl_sat::run(input, out);
}
