import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.Arrays;

final class Raster2D {
  final int width, height;
  final int[] heads;
  final byte[] frame, coverage;
  int[] edges = new int[7 * 64], active = new int[64], events = new int[2 * 64];
  int count, live, first, last, left, right;

  Raster2D(int w, int h) {
    width = w;
    height = h;
    heads = new int[4 * h];
    coverage = new byte[16 * w];
    frame = new byte[4 * w * h];
  }

  // Q4 coordinates fit into a pair of unsigned shorts.
  int point(ByteBuffer b) {
    Driver.require(b.remaining() >= 4);
    int p = b.getInt();
    Driver.require((p & 65535) <= 16 * width && (p >>> 16) <= 16 * height);
    return p;
  }

  static float lerp(float a, float b, float t) {
    return a + (b - a) * t;
  }

  static int cubic(float a, float b, float c, float d, float t) {
    float ab = lerp(a, b, t), bc = lerp(b, c, t), cd = lerp(c, d, t);
    return (int) (lerp(lerp(ab, bc, t), lerp(bc, cd, t), t) + 0.5f);
  }

  void add(int a, int b) {
    int winding = 1;
    if ((a >>> 16) > (b >>> 16)) {
      int tmp = a;
      a = b;
      b = tmp;
      winding = -1;
    }
    int x = a & 65535, y = a >>> 16;
    int begin = (y + 1) / 4, end = ((b >>> 16) + 1) / 4;
    if (begin == end) return;
    first = Math.min(first, begin);
    last = Math.max(last, end);
    int i = count * 7;
    if (i == edges.length) edges = Arrays.copyOf(edges, i * 2);
    edges[i] = x;
    edges[i + 1] = y;
    edges[i + 2] = (b & 65535) - x;
    edges[i + 3] = (b >>> 16) - y;
    edges[i + 4] = end;
    edges[i + 5] = winding;
    edges[i + 6] = heads[begin];
    heads[begin] = ++count;
  }

  void path(ByteBuffer b, int segments) {
    count = last = 0;
    first = 4 * height;
    int start = point(b), p = start;
    for (int i = 0; i < segments; i++) {
      Driver.require(b.hasRemaining());
      int tag = b.get();
      if (tag == 1) {
        int q = point(b);
        add(p, q);
        p = q;
      } else {
        Driver.require(tag == 3);
        int a = p, u = point(b), c = point(b), d = point(b);
        for (int j = 1; j <= 8; j++) {
          float t = j * 0.125f;
          int x = cubic(a & 65535, u & 65535, c & 65535, d & 65535, t);
          int y = cubic(a >>> 16, u >>> 16, c >>> 16, d >>> 16, t);
          int q = x | (y << 16);
          add(p, q);
          p = q;
        }
      }
    }
    Driver.require(p == start);
  }

  void crossings(int y) {
    for (int id = heads[y]; id != 0; id = edges[(id - 1) * 7 + 6]) {
      if (live == active.length) {
        active = Arrays.copyOf(active, live * 2);
        events = Arrays.copyOf(events, live * 4);
      }
      active[live++] = id - 1;
    }
    heads[y] = 0;
    int keep = 0;
    for (int i = 0; i < live; i++) {
      int e = active[i] * 7;
      if (y >= edges[e + 4]) continue;
      int dy = edges[e + 3];
      int x = ((edges[e] + 2) * dy + (4 * y + 2 - edges[e + 1]) * edges[e + 2]) / (4 * dy);
      int j = 2 * keep;
      active[keep++] = active[i];
      while (j > 0 && events[j - 2] > x) {
        events[j] = events[j - 2];
        events[j + 1] = events[j - 1];
        j -= 2;
      }
      events[j] = x;
      events[j + 1] = edges[e + 5];
    }
    live = keep;
  }

  void span(int y, int begin, int end) {
    left = Math.min(left, begin / 64);
    right = Math.max(right, (end + 63) / 64);
    while (begin < end) {
      int x = begin / 4, stop = Math.min(end, 4 * x + 4);
      coverage[x / 16 * 256 + y % 16 * 16 + x % 16] += (byte) (stop - begin);
      begin = stop;
    }
  }

  static byte over(int src, byte dst, int a) {
    return (byte) ((src * a + (dst & 255) * (255 - a) + 127) / 255);
  }

  void blend(int band, int color) {
    int r = color & 255, g = (color >>> 8) & 255, b = (color >>> 16) & 255, opacity = color >>> 24;
    for (int tile = left; tile < right; tile++) {
      for (int y = 0; y < 16; y++) {
        int base = tile * 256 + y * 16;
        int row = ((band * 16 + y) * width + tile * 16) * 4;
        for (int x = 0; x < 16; x++) {
          int hits = coverage[base + x];
          if (hits == 0) continue;
          coverage[base + x] = 0;
          int a = (opacity * hits + 8) / 16, i = row + 4 * x;
          frame[i] = over(r, frame[i], a);
          frame[i + 1] = over(g, frame[i + 1], a);
          frame[i + 2] = over(b, frame[i + 2], a);
          frame[i + 3] = over(255, frame[i + 3], a);
        }
      }
    }
  }

  void rasterize(int color) {
    live = right = 0;
    left = width / 16;
    for (int y = first; y < last; y++) {
      crossings(y);
      int winding = 0, prev = 0;
      for (int i = 0; i < 2 * live; i += 2) {
        int x = events[i];
        if (winding != 0 && prev < x) span(y / 4, prev, x);
        winding += events[i + 1];
        prev = x;
      }
      if (y % 64 == 63 || y + 1 == last) {
        blend(y / 64, color);
        left = width / 16;
        right = 0;
      }
    }
  }

  static byte[] run(String mode, byte[] data) {
    ByteBuffer b = ByteBuffer.wrap(data).order(ByteOrder.LITTLE_ENDIAN);
    Driver.require(mode.equals("fill") && data.length >= 12 && b.getInt() == 0x31443252);
    int w = b.getShort(), h = b.getShort(), paths = b.getInt();
    Driver.require(
        w > 0
            && h > 0
            && w <= 1024
            && h <= 1024
            && w % 16 == 0
            && h % 16 == 0
            && paths >= 0
            && paths <= 65535);
    Raster2D c = new Raster2D(w, h);
    for (int i = 0; i < paths; i++) {
      Driver.require(b.remaining() >= 12);
      int color = b.getInt(), segments = b.getInt();
      Driver.require(segments >= 0 && segments <= 65535);
      c.path(b, segments);
      c.rasterize(color);
    }
    Driver.require(!b.hasRemaining());
    return c.frame;
  }
}
