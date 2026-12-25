import java.nio.charset.StandardCharsets;
import java.util.Arrays;

final class CdclSat {
  static final class Reader {
    final byte[] data;
    int pos;

    Reader(byte[] bytes) {
      data = bytes;
    }

    boolean eat(int ch) {
      if (pos == data.length || data[pos] != ch) return false;
      pos++;
      return true;
    }

    void skip() {
      while (pos < data.length) {
        if (eat('c')) {
          while (pos < data.length && !eat('\n')) pos++;
        } else if (!eat(' ') && !eat('\n') && !eat('\r') && !eat('\t')) break;
      }
    }

    int number() {
      int start = pos, x = 0;
      while (pos < data.length && data[pos] >= '0' && data[pos] <= '9') {
        x = x * 10 + data[pos++] - '0';
        Driver.require(x <= 1000000);
      }
      Driver.require(pos > start && (pos == data.length || (data[pos] & 255) <= 32));
      return x;
    }
  }

  int[] arena = new int[1024];
  int end = 1, cursor, conflicts, originals, recent;
  final int[] head,
      value,
      level,
      reason,
      stamp,
      phase,
      heap,
      position,
      score,
      trail,
      limits,
      learned;
  int heapSize, assigned, depth;
  boolean contradiction;

  CdclSat(int n) {
    head = new int[2 * n];
    value = new int[n];
    level = new int[n];
    reason = new int[n];
    stamp = new int[n];
    phase = new int[n];
    heap = new int[n];
    position = new int[n];
    score = new int[n];
    trail = new int[n];
    limits = new int[n];
    learned = new int[n];
    heapSize = n;
    for (int v = 0; v < n; v++) heap[v] = position[v] = v;
  }

  boolean higher(int a, int b) {
    return score[a] > score[b] || score[a] == score[b] && a < b;
  }

  void put(int i, int v) {
    heap[i] = v;
    position[v] = i;
  }

  void up(int i, int v) {
    while (i > 0 && higher(v, heap[(i - 1) / 2])) {
      put(i, heap[(i - 1) / 2]);
      i = (i - 1) / 2;
    }
    put(i, v);
  }

  void down(int i, int v) {
    for (int j = i * 2 + 1; j < heapSize; j = i * 2 + 1) {
      if (j + 1 < heapSize && higher(heap[j + 1], heap[j])) j++;
      if (!higher(heap[j], v)) break;
      put(i, heap[j]);
      i = j;
    }
    put(i, v);
  }

  int decide() {
    while (heapSize > 0) {
      int v = heap[0], last = heap[--heapSize];
      position[v] = -1;
      if (heapSize > 0) down(0, last);
      if (value[v] == 0) return 2 * v + phase[v];
    }
    return -1;
  }

  int state(int lit) {
    int x = value[lit >>> 1];
    return x == 0 ? 0 : x == 1 + (lit & 1) ? 1 : 2;
  }

  void assign(int lit, int cause) {
    int v = lit >>> 1;
    phase[v] = lit & 1;
    value[v] = 1 + phase[v];
    level[v] = depth;
    reason[v] = cause;
    trail[assigned++] = lit;
  }

  void rewind(int target) {
    if (depth <= target) return;
    while (assigned > limits[target]) {
      int v = trail[--assigned] >>> 1;
      value[v] = 0;
      if (position[v] == -1) up(heapSize++, v);
    }
    cursor = assigned;
    depth = target;
  }

  // A watch is a clause offset and one slot bit. Each record contains
  // length, next[0], next[1], followed by its literals.
  void attach(int off) {
    for (int slot = 0; slot < 2; slot++) {
      int lit = arena[off + 3 + slot];
      arena[off + 1 + slot] = head[lit];
      head[lit] = off * 2 + slot;
    }
  }

  int add(int[] clause, int n) {
    int off = end;
    end += 3 + n;
    if (end > arena.length) arena = Arrays.copyOf(arena, Math.max(end, arena.length * 2));
    arena[off] = n;
    arena[off + 1] = arena[off + 2] = 0;
    System.arraycopy(clause, 0, arena, off + 3, n);
    if (n >= 2) attach(off);
    return off;
  }

  int propagate() {
    while (cursor < assigned) {
      int lit = trail[cursor++] ^ 1, watch = head[lit], prev = 0;
      while (watch != 0) {
        int off = watch >>> 1, slot = watch & 1;
        int link = off + 1 + slot, next = arena[link], base = off + 3;
        int other = arena[base + 1 - slot], status = state(other);
        if (status != 1) {
          int n = arena[off], k = 2;
          while (k < n && state(arena[base + k]) == 2) k++;
          if (k < n) {
            int fresh = arena[base + k];
            arena[base + slot] = fresh;
            arena[base + k] = lit;
            if (prev == 0) head[lit] = next;
            else arena[prev] = next;
            arena[link] = head[fresh];
            head[fresh] = watch;
            watch = next;
            continue;
          }
          if (status == 2) return off;
          assign(other, off);
        }
        prev = link;
        watch = next;
      }
    }
    return 0;
  }

  void analyze(int off) {
    conflicts++;
    int length = 1, count = 0, idx = assigned, back = 0, pivot;
    do {
      for (int i = 0, n = arena[off]; i < n; i++) {
        int lit = arena[off + 3 + i], v = lit >>> 1;
        if (level[v] == 0 || stamp[v] == conflicts) continue;
        stamp[v] = conflicts;
        score[v] += 65536;
        if (position[v] != -1) up(position[v], v);
        if (level[v] == depth) count++;
        else {
          learned[length++] = lit;
          if (level[v] > back) {
            back = level[v];
            learned[length - 1] = learned[1];
            learned[1] = lit;
          }
        }
      }
      do {
        pivot = trail[--idx];
      } while (stamp[pivot >>> 1] != conflicts);
      off = reason[pivot >>> 1];
    } while (--count != 0);
    learned[0] = pivot ^ 1;
    rewind(back);
    assign(learned[0], add(learned, length));
    if (conflicts % 32 == 0) {
      for (int v = 0; v < score.length; v++) score[v] >>>= 1;
      for (int i = heapSize / 2 - 1; i >= 0; i--) down(i, heap[i]);
    }
  }

  void restart() {
    rewind(0);
    if (conflicts % 512 == 384) recent = end;
    if (conflicts % 512 != 0) return;
    int dst = originals;
    for (int src = originals; src < end; ) {
      int size = arena[src] + 3;
      if (size <= 6 || src >= recent) {
        System.arraycopy(arena, src, arena, dst, size);
        dst += size;
      }
      src += size;
    }
    end = dst;
    Arrays.fill(head, 0);
    for (int p = 1; p < end; p += arena[p] + 3) if (arena[p] >= 2) attach(p);
    cursor = 0;
  }

  boolean solve() {
    if (contradiction) return false;
    for (; ; ) {
      int why = propagate();
      if (why != 0) {
        if (depth == 0) return false;
        analyze(why);
        if (conflicts % 128 == 0) restart();
      } else {
        int lit = decide();
        if (lit == -1) return true;
        limits[depth++] = assigned;
        assign(lit, 0);
      }
    }
  }

  static byte[] run(String mode, byte[] data) {
    Reader r = new Reader(data);
    r.skip();
    Driver.require(mode.equals("solve"));
    for (char c : "p cnf ".toCharArray()) Driver.require(r.eat(c));
    int n = r.number();
    Driver.require(n > 0);
    r.skip();
    int count = r.number();
    CdclSat s = new CdclSat(n);
    int[] seen = new int[n], clause = new int[n];
    for (int i = 1; i <= count; i++) {
      int length = 0;
      while (true) {
        r.skip();
        boolean negative = r.eat('-');
        int x = r.number();
        Driver.require(x <= n && (!negative || x != 0));
        if (x == 0) break;
        Driver.require(seen[x - 1] != i);
        seen[x - 1] = i;
        clause[length++] = 2 * (x - 1) + (negative ? 1 : 0);
      }
      if (length == 0) s.contradiction = true;
      else if (length == 1) {
        int v = s.state(clause[0]);
        if (v == 2) s.contradiction = true;
        else if (v == 0) s.assign(clause[0], 0);
      } else s.add(clause, length);
    }
    r.skip();
    Driver.require(r.pos == data.length);
    s.originals = s.end;
    if (!s.solve()) return "UNSAT\n".getBytes(StandardCharsets.US_ASCII);
    byte[] out = new byte[n + 5];
    out[0] = 'S';
    out[1] = 'A';
    out[2] = 'T';
    out[3] = out[n + 4] = '\n';
    for (int i = 0; i < n; i++) out[i + 4] = (byte) (s.value[i] == 1 ? '1' : '0');
    return out;
  }
}
