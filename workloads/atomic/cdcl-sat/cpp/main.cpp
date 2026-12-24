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
            if (next('c')) {
                while (pos < data.size() && !next('\n')) ++pos;
            } else if (!next(' ') && !next('\n') && !next('\r') && !next('\t')) {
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
    Words arena{0}, head, value, level, reason, stamp, phase;
    Words heap, position, score, trail, limits, learned;

    explicit Solver(Word n) :
        head(2*n), value(n), level(n), reason(n), stamp(n), phase(n),
        heap(n), position(n), score(n) {
        for (Word v = 0; v < n; ++v) position[v] = heap[v] = v;
    }

    bool higher(Word a, Word b) const {
        return score[a] > score[b] || (score[a] == score[b] && a < b);
    }
    void put(Word i, Word v) {
        heap[i] = v;
        position[v] = i;
    }
    void up(Word i, Word v) {
        while (i && higher(v, heap[(i - 1) / 2])) {
            put(i, heap[(i - 1) / 2]);
            i = (i - 1) / 2;
        }
        put(i, v);
    }
    void down(Word i, Word v) {
        for (Word j = i * 2 + 1; j < heap.size(); j = i * 2 + 1) {
            if (j + 1 < heap.size() && higher(heap[j + 1], heap[j])) ++j;
            if (!higher(heap[j], v)) break;
            put(i, heap[j]);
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
            if (!value[v]) return 2*v + phase[v];
        }
        return none;
    }

    // 0: unknown, 1: true, 2: false
    static Word state(const Word* values, Word lit) {
        Word x = values[lit / 2];
        return x == 0 ? 0 : x == 1 + (lit & 1) ? 1 : 2;
    }
    Word state(Word lit) const { return state(value.data(), lit); }
    void assign(Word lit, Word cause) {
        Word v = lit / 2;
        value[v] = 1 + (lit & 1);
        phase[v] = lit & 1;
        level[v] = limits.size();
        reason[v] = cause;
        trail.push_back(lit);
    }
    void rewind_to(Word depth) {
        if (limits.size() <= depth) return;
        while (trail.size() > limits[depth]) {
            Word v = trail.back() / 2;
            trail.pop_back();
            value[v] = 0;
            if (position[v] == none) {
                heap.push_back(v);
                up(heap.size() - 1, v);
            }
        }
        cursor = trail.size();
        limits.erase(limits.begin() + depth, limits.end());
    }

    // Clause layout: length, next[0], next[1], literals...
    void attach(Word off) {
        for (Word slot = 0; slot < 2; ++slot) {
            Word lit = arena[off + 3 + slot];
            arena[off + 1 + slot] = head[lit];
            head[lit] = 2*off + slot;
        }
    }
    Word append(const Words& clause) {
        Word off = arena.size();
        arena.push_back(clause.size());
        arena.push_back(0);
        arena.push_back(0);
        arena.insert(arena.end(), clause.begin(), clause.end());
        if (clause.size() >= 2) attach(off);
        return off;
    }

    Word propagate() {
        // assign() may grow the trail, but never these three arrays.
        auto* words = arena.data();
        auto* heads = head.data();
        const auto* values = value.data();
        while (cursor < trail.size()) {
            Word lit = trail[cursor++] ^ 1;
            Word watch = heads[lit], prev = 0;
            while (watch) {
                Word off = watch / 2, slot = watch & 1;
                Word link = off + 1 + slot, next = words[link], base = off + 3;
                Word other = words[base + (1 - slot)];
                const Word other_state = state(values, other);
                if (other_state != 1) {
                    const Word length = words[off];
                    Word k = 2;
                    while (k < length && state(values, words[base + k]) == 2) ++k;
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
                    if (other_state == 2) return off;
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
        ++conflicts;
        learned.clear();
        learned.push_back(0);
        Word count = 0, idx = trail.size(), back = 0, pivot;
        do {
            for (Word j = 0, length = arena[off]; j < length; ++j) {
                Word lit = arena[off + 3 + j], v = lit / 2;
                if (!level[v] || stamp[v] == conflicts) continue;
                stamp[v] = conflicts;
                score[v] += 65536;
                if (position[v] != none) up(position[v], v);
                if (level[v] == limits.size()) ++count;
                else {
                    learned.push_back(lit);
                    if (level[v] > back) {
                        back = level[v];
                        std::swap(learned[1], learned.back());
                    }
                }
            }
            do { pivot = trail[--idx]; } while (stamp[pivot / 2] != conflicts);
            off = reason[pivot / 2];
        } while (--count);
        learned[0] = pivot ^ 1;
        rewind_to(back);
        Word why = append(learned);
        assign(learned[0], why);
        if (conflicts % 32 == 0) {
            for (auto& x : score) x >>= 1;
            for (Word i = heap.size() / 2; i > 0; --i) down(i - 1, heap[i - 1]);
        }
    }

    void restart() {
        rewind_to(0);
        if (conflicts % 512 == 384) recent = arena.size();
        if (conflicts % 512) return;
        Word dst = originals;
        for (Word src = originals; src < arena.size();) {
            Word size = arena[src] + 3;
            if (size <= 6 || src >= recent) {
                for (Word j = 0; j < size; ++j) arena[dst++] = arena[src+j];
            }
            src += size;
        }
        arena.erase(arena.begin() + dst, arena.end());
        for (auto& h : head) h = 0;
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
                limits.push_back(trail.size());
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
    Solver solver(vars);
    Words clause;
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
            if (solver.state(lit) == 2) solver.contradiction = true;
            else if (!solver.state(lit)) solver.assign(lit, 0);
        } else solver.append(clause);
    }
    in.skip();
    if (in.pos != bytes.size()) return false;
    solver.originals = solver.arena.size();
    if (solver.solve()) {
        out.insert(out.end(), {'S','A','T','\n'});
        for (Word x : solver.value) out.push_back(x == 1 ? '1' : '0');
        out.push_back('\n');
    } else out.insert(out.end(), {'U','N','S','A','T','\n'});
    return true;
}
}  // namespace cdcl_sat

bool bench_cdcl_sat(std::string_view mode, std::span<const uint8_t> input,
                    std::vector<uint8_t>& out) {
    return mode == "solve" && cdcl_sat::run(input, out);
}
