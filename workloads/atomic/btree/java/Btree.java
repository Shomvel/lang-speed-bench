import java.nio.ByteBuffer;
import java.nio.ByteOrder;

final class Btree {
  static final int WIDTH = 32;
  static final long INITIAL = 0xcbf29ce484222325L;

  static long fold(long h, long v) {
    return (h ^ v) * 0x100000001b3L;
  }

  // Page references are base offsets into a flat arena. Zero is the null link.
  final long[] high, low, values;
  final int[] count, next;
  final int[] path = new int[8], slots = new int[8];
  int root, cursor, free, height;

  Btree(int limit, boolean wide) {
    int pages = limit / 15 + 18;
    count = new int[pages];
    next = new int[pages];
    high = wide ? new long[pages * WIDTH] : null;
    low = new long[pages * WIDTH];
    values = new long[pages * WIDTH];
  }

  int alloc() {
    int p = free;
    if (p != 0) free = next[p / WIDTH];
    else {
      p = cursor;
      cursor += WIDTH;
    }
    count[p / WIDTH] = next[p / WIDTH] = 0;
    return p;
  }

  void recycle(int p) {
    next[p / WIDTH] = free;
    free = p;
  }

  void copy(int dest, int from, int n) {
    if (high != null) System.arraycopy(high, from, high, dest, n);
    System.arraycopy(low, from, low, dest, n);
    System.arraycopy(values, from, values, dest, n);
  }

  void copyKey(int dest, int from) {
    if (high != null) high[dest] = high[from];
    low[dest] = low[from];
  }

  void setKey(int i, long hi, long lo) {
    if (high != null) high[i] = hi;
    low[i] = lo;
  }

  int compare(int i, long hi, long lo) {
    if (high != null && high[i] != hi) return Long.compareUnsigned(high[i], hi);
    return Long.compareUnsigned(low[i], lo);
  }

  int find(int p, long hi, long lo, boolean branch) {
    int left = p, right = p + count[p / WIDTH];
    while (left < right) {
      int m = (left + right) >>> 1;
      if (compare(m, hi, lo) < (branch ? 1 : 0)) left = m + 1;
      else right = m;
    }
    return branch && left > p ? left - 1 : left;
  }

  void insert(int p, int i, long hi, long lo, long value) {
    copy(i + 1, i, p + count[p / WIDTH] - i);
    setKey(i, hi, lo);
    values[i] = value;
    count[p / WIDTH]++;
  }

  void remove(int p, int i) {
    copy(i, i + 1, p + count[p / WIDTH] - i - 1);
    count[p / WIDTH]--;
  }

  int split(int p) {
    int r = alloc();
    copy(r, p + WIDTH / 2, WIDTH / 2);
    count[p / WIDTH] = count[r / WIDTH] = WIDTH / 2;
    next[r / WIDTH] = next[p / WIDTH];
    next[p / WIDTH] = r;
    return r;
  }

  int leaf(long hi, long lo) {
    int p = root;
    for (int d = 0; d < height; d++) p = (int) values[find(p, hi, lo, true)];
    return p;
  }

  long get(long hi, long lo) {
    int p = leaf(hi, lo), i = find(p, hi, lo, false);
    return i < p + count[p / WIDTH] && compare(i, hi, lo) == 0 ? values[i] : 0;
  }

  long put(long hi, long lo, long value) {
    if (count[root / WIDTH] == WIDTH) {
      int old = root;
      root = alloc();
      height++;
      copyKey(root, old);
      values[root] = old;
      count[root / WIDTH] = 1;
    }
    int p = root;
    for (int d = 0; d < height; d++) {
      int i = find(p, hi, lo, true), child = (int) values[i];
      if (count[child / WIDTH] == WIDTH) {
        int right = split(child);
        insert(p, i + 1, high == null ? 0 : high[right], low[right], right);
        if (compare(right, hi, lo) <= 0) child = right;
      }
      if (i == p && compare(p, hi, lo) > 0) setKey(p, hi, lo);
      p = child;
    }
    int i = find(p, hi, lo, false);
    if (i < p + count[p / WIDTH] && compare(i, hi, lo) == 0) {
      long old = values[i];
      values[i] = value;
      return old;
    }
    insert(p, i, hi, lo, value);
    return 0;
  }

  void rebalance(int parent, int slot) {
    int j = Math.max(parent, slot - 1);
    int left = (int) values[j], right = (int) values[j + 1];
    int ln = count[left / WIDTH], rn = count[right / WIDTH];
    if (ln + rn >= WIDTH) {
      if (slot == parent) {
        copy(left + ln, right, 1);
        count[left / WIDTH]++;
        remove(right, right);
      } else {
        int last = left + ln - 1;
        insert(right, right, high == null ? 0 : high[last], low[last], values[last]);
        count[left / WIDTH]--;
      }
      copyKey(j + 1, right);
    } else {
      copy(left + ln, right, rn);
      count[left / WIDTH] += rn;
      next[left / WIDTH] = next[right / WIDTH];
      recycle(right);
      remove(parent, j + 1);
    }
    copyKey(j, left);
  }

  long erase(long hi, long lo) {
    int p = root;
    for (int d = 0; d < height; d++) {
      path[d] = p;
      slots[d] = find(p, hi, lo, true);
      p = (int) values[slots[d]];
    }
    int i = find(p, hi, lo, false);
    if (i == p + count[p / WIDTH] || compare(i, hi, lo) != 0) return 0;
    long old = values[i];
    remove(p, i);
    for (int d = height - 1; d >= 0; d--) {
      int parent = path[d], slot = slots[d];
      if (count[p / WIDTH] < WIDTH / 2) rebalance(parent, slot);
      else {
        if (compare(slot, high == null ? 0 : high[p], low[p]) == 0) break;
        copyKey(slot, p);
        if (slot != parent) break;
      }
      p = parent;
    }
    if (height > 0 && count[root / WIDTH] == 1) {
      int prev = root;
      root = (int) values[root];
      recycle(prev);
      height--;
    }
    return old;
  }

  long scan(long hi, long lo, int n) {
    int p = leaf(hi, lo), i = find(p, hi, lo, false);
    long h = INITIAL;
    while (p != 0 && n > 0) {
      int end = Math.min(p + count[p / WIDTH], i + n);
      n -= end - i;
      while (i < end) h = fold(h, values[i++]);
      p = next[p / WIDTH];
      i = p;
    }
    return h;
  }

  long suffix(long rank) {
    long s = rank * 0x9e3779b1L;
    return high == null ? rank << 32 | (s & 0xffffffffL) : rank << 56 | (s & 0x00ffffffffffffffL);
  }

  static byte[] run(String mode, byte[] data) {
    ByteBuffer in = ByteBuffer.wrap(data).order(ByteOrder.LITTLE_ENDIAN);
    Driver.require(mode.equals("u64") || mode.equals("key16"));
    Driver.require(data.length >= 24 && in.getInt() == 0x32335442);
    int n = in.getInt(), c = in.getInt(), a = in.getInt(), e = in.getInt(), mixed = in.getInt();
    Driver.require(
        n > 0
            && n <= 10000000
            && e >= 0
            && e <= 1000000
            && c >= 0
            && a >= 0
            && mixed >= 0
            && in.remaining() == 4L * ((long) n + c + a + e + mixed));
    int limit = n + e;
    Btree tree = new Btree(limit, mode.equals("key16"));
    ByteBuffer out = ByteBuffer.allocate(56).order(ByteOrder.LITTLE_ENDIAN);
    for (int pass = 0; pass < 2; pass++) {
      tree.cursor = WIDTH;
      tree.free = tree.height = 0;
      tree.root = tree.alloc();
      for (int i = 0; i < n; i++) {
        int r = pass == 0 ? i : in.getInt();
        Driver.require(r >= 0 && r < n && tree.put(r >>> 8, tree.suffix(r), r + 1) == 0);
      }
      out.putLong(tree.scan(0, 0, limit));
    }
    int index = n;
    for (int count : new int[] {c, a, e, mixed}) {
      long h = INITIAL;
      for (int j = 0; j < count; j++, index++) {
        int op = in.getInt(), r = op & 0x0fffffff;
        Driver.require(r < limit);
        long hi = r >>> 8, lo = tree.suffix(r);
        long prev =
            switch (op >>> 28) {
              case 0 -> tree.get(hi, lo);
              case 1 -> tree.put(hi, lo, ((long) (index + 1) << 32) | (r + 1));
              case 2 -> tree.scan(hi, lo, 100);
              case 3 -> tree.erase(hi, lo);
              default -> throw new IllegalArgumentException();
            };
        h = fold(h, prev);
      }
      out.putLong(h);
    }
    return out.putLong(tree.scan(0, 0, limit)).array();
  }
}
