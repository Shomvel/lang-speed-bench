import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.Arrays;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicIntegerArray;

final class Bfs {
  final int[] offsets, neighbors;
  final int lanes;
  final int n;
  final ExecutorService pool;
  AtomicIntegerArray marks;
  int[] frontier;
  long[] bits;
  int depth, size;
  boolean bottom;

  Bfs(int[] offsets, int[] neighbors, boolean parallel) {
    this.offsets = offsets;
    this.neighbors = neighbors;
    n = offsets.length - 1;
    lanes = parallel ? 4 : 1;
    // The caller always executes lane zero.
    pool = parallel ? Executors.newFixedThreadPool(3) : null;
  }

  static final class Batch {
    int[] found = new int[256];
    int count, work;

    void add(int vertex) {
      if (count == found.length) found = Arrays.copyOf(found, 2 * count);
      found[count++] = vertex;
    }
  }

  int degree(int u) {
    return offsets[u + 1] - offsets[u];
  }

  boolean claim(int v) {
    if (marks.getOpaque(v) != 0) return false;
    if (lanes == 1) {
      marks.setOpaque(v, depth);
      return true;
    }
    return marks.compareAndSet(v, 0, depth);
  }

  Batch step(int lane) {
    int total = bottom ? n : size;
    int begin = total * lane / lanes, end = total * (lane + 1) / lanes;
    Batch b = new Batch();
    if (bottom) {
      for (int v = begin; v < end; v++) {
        if (marks.getOpaque(v) != 0) continue;
        int stop = offsets[v + 1];
        for (int j = offsets[v]; j < stop; j++) {
          int u = neighbors[j];
          if ((bits[u >>> 6] & (1L << u)) != 0) {
            if (claim(v)) b.add(v);
            break;
          }
        }
      }
    } else {
      for (int i = begin; i < end; i++) {
        int u = frontier[i], stop = offsets[u + 1];
        for (int j = offsets[u]; j < stop; j++) {
          int v = neighbors[j];
          if (claim(v)) {
            b.add(v);
            b.work += degree(v);
          }
        }
      }
    }
    return b;
  }

  static void emit(ByteArrayOutputStream out, int v) {
    out.write(v);
    out.write(v >>> 8);
    out.write(v >>> 16);
    out.write(v >>> 24);
  }

  void walk(int root, ByteArrayOutputStream out) throws InterruptedException, ExecutionException {
    marks = new AtomicIntegerArray(n);
    frontier = new int[n];
    bits = new long[(n + 63) / 64];
    frontier[0] = root;
    size = 1;
    bottom = false;
    marks.setOpaque(root, 1);
    int remaining = neighbors.length, scout = degree(root), visited = 0;
    int[] histogram = new int[16];
    int levels = 0;
    Batch[] batches = new Batch[lanes];
    while (size > 0) {
      int previous = size;
      if (levels == histogram.length) histogram = Arrays.copyOf(histogram, levels * 2);
      histogram[levels++] = previous;
      visited += previous;
      if (scout > remaining / 15) bottom = true;
      if (bottom) {
        Arrays.fill(bits, 0);
        for (int i = 0; i < size; i++) {
          int v = frontier[i];
          bits[v >>> 6] |= 1L << v;
        }
      } else remaining -= scout;
      depth = levels + 1;
      if (pool == null) batches[0] = step(0);
      else {
        Future<Batch> a = pool.submit(() -> step(1));
        Future<Batch> b = pool.submit(() -> step(2));
        Future<Batch> c = pool.submit(() -> step(3));
        batches[0] = step(0);
        batches[1] = a.get();
        batches[2] = b.get();
        batches[3] = c.get();
      }
      size = scout = 0;
      for (Batch b : batches) {
        System.arraycopy(b.found, 0, frontier, size, b.count);
        size += b.count;
        scout += b.work;
      }
      if (bottom && size < previous && size <= n / 18) {
        bottom = false;
        scout = 1;
      }
    }
    emit(out, root);
    emit(out, n - visited);
    emit(out, levels);
    for (int i = 0; i < levels; i++) emit(out, histogram[i]);
  }

  static byte[] run(String mode, byte[] data) {
    boolean parallel = mode.equals("4t") || mode.equals("4tx8");
    Driver.require(parallel || mode.equals("1t") || mode.equals("1tx8") || mode.equals("decode"));
    ByteBuffer b = ByteBuffer.wrap(data).order(ByteOrder.LITTLE_ENDIAN);
    Driver.require(data.length >= 16 && b.getInt() == 0x31534642);
    int n = b.getInt(), m = b.getInt(), k = b.getInt();
    Driver.require(
        n > 0
            && n <= 1 << 22
            && m >= 0
            && m <= 1 << 28
            && k > 0
            && k <= 64
            && data.length == 4 * (5 + n + m + k));
    int[] roots = new int[k], offsets = new int[n + 1], neighbors = new int[m];
    for (int i = 0; i < k; i++) {
      int v = b.getInt();
      Driver.require(v >= 0 && v < n);
      roots[i] = v;
    }
    for (int i = 0; i <= n; i++) {
      int p = b.getInt();
      Driver.require(p <= m && (i == 0 ? p == 0 : p >= offsets[i - 1]));
      offsets[i] = p;
    }
    Driver.require(offsets[n] == m);
    for (int i = 0; i < m; i++) {
      int v = b.getInt();
      Driver.require(v >= 0 && v < n);
      neighbors[i] = v;
    }
    if (mode.equals("decode")) return Arrays.copyOf(data, 16);
    ByteArrayOutputStream out = new ByteArrayOutputStream();
    Bfs g = new Bfs(offsets, neighbors, parallel);
    try (ExecutorService pool = g.pool) {
      int passes = mode.endsWith("x8") ? 8 : 1;
      for (int pass = 0; pass < passes; pass++) for (int root : roots) g.walk(root, out);
    } catch (ExecutionException | InterruptedException e) {
      throw new IllegalStateException(e);
    }
    return out.toByteArray();
  }
}
