import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.Arrays;

final class Zlib {
  static final int[] LENGTHS = {
    3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43, 51, 59, 67, 83, 99, 115, 131,
    163, 195, 227, 258
  };
  static final int[] DISTANCES = {
    1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513, 769, 1025, 1537, 2049,
    3073, 4097, 6145, 8193, 12289, 16385, 24577
  };
  static final int[] ORDER = {16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15};
  final byte[] data;
  final int end;
  int pos = 10, have;
  long word;

  Zlib(byte[] data) {
    this.data = data;
    end = data.length - 8;
  }

  int peek(int n) {
    while (have < n && pos < end) {
      word |= (data[pos++] & 255L) << have;
      have += 8;
    }
    return (int) word & ((1 << n) - 1);
  }

  int take(int n) {
    int v = peek(n);
    Driver.require(have >= n);
    have -= n;
    word >>>= n;
    return v;
  }

  // Low byte: bit count for a leaf, or 16 + suffix width for a subtable.
  static int[] build(int[] lengths, boolean codes) {
    int[] counts = new int[16], next = new int[16], reverse = new int[lengths.length];
    for (int n : lengths) if (n != 0) counts[n]++;
    int space = 1;
    for (int i = 1; i <= 15; ++i) {
      next[i] = (next[i - 1] + counts[i - 1]) * 2;
      space = space * 2 - counts[i];
      Driver.require(space >= 0);
    }
    Driver.require(space == 0 || !codes && (space == 32768 || space == 16384 && counts[1] == 1));
    int[] table = new int[512];
    for (int s = 0; s < lengths.length; s++) {
      int n = lengths[s];
      if (n == 0) continue;
      int r = Integer.reverse(next[n]++) >>> (32 - n);
      reverse[s] = r;
      if (n > 9) table[r & 511] = Math.max(table[r & 511], n - 9);
    }
    int size = 512;
    for (int i = 0; i < 512; i++) {
      int width = table[i];
      if (width == 0) continue;
      table[i] = size << 8 | 16 | width;
      size += 1 << width;
    }
    if (size > 512) table = Arrays.copyOf(table, size);
    for (int s = 0; s < lengths.length; s++) {
      int n = lengths[s];
      if (n == 0) continue;
      int i = reverse[s], base = 0, limit = 512;
      if (n > 9) {
        int branch = table[i & 511];
        base = branch >>> 8;
        limit = 1 << (branch & 15);
        n -= 9;
        i >>>= 9;
      }
      for (; i < limit; i += 1 << n) table[base + i] = s << 8 | n;
    }
    return table;
  }

  int decode(int[] table) {
    int v = table[peek(9)];
    if ((v & 16) != 0) {
      take(9);
      v = table[(v >>> 8) + peek(v & 15)];
    }
    Driver.require(v != 0);
    take(v & 15);
    return v >>> 8;
  }

  int inflateBlock(int kind, byte[] out, int cursor) {
    int nl = 288, nd = 32;
    int[] lens = new int[320];
    if (kind == 1) {
      for (int i = 0; i < 288; i++) lens[i] = i < 144 ? 8 : i < 256 ? 9 : i < 280 ? 7 : 8;
      Arrays.fill(lens, 288, 320, 5);
    } else {
      nl = take(5) + 257;
      nd = take(5) + 1;
      Driver.require(nl <= 286 && nd <= 30);
      int[] cl = new int[19];
      int nc = take(4) + 4;
      for (int i = 0; i < nc; i++) cl[ORDER[i]] = take(3);
      int[] code = build(cl, true);
      for (int i = 0; i < nl + nd; ) {
        int v = decode(code), count = 1;
        switch (v) {
          case 16 -> {
            Driver.require(i > 0);
            v = lens[i - 1];
            count = take(2) + 3;
          }
          case 17 -> {
            v = 0;
            count = take(3) + 3;
          }
          case 18 -> {
            v = 0;
            count = take(7) + 11;
          }
        }
        Driver.require(i + count <= nl + nd);
        Arrays.fill(lens, i, i + count, v);
        i += count;
      }
    }
    Driver.require(lens[256] != 0);
    int[] lit = build(Arrays.copyOf(lens, nl), false);
    int[] dist = build(Arrays.copyOfRange(lens, nl, nl + nd), false);
    for (; ; ) {
      int s = decode(lit);
      if (s < 256) {
        Driver.require(cursor < out.length);
        out[cursor++] = (byte) s;
        continue;
      }
      if (s == 256) return cursor;
      Driver.require(s <= 285);
      int k = s - 257;
      int n = LENGTHS[k] + take(k < 8 || k == 28 ? 0 : k / 4 - 1);
      int d = decode(dist);
      Driver.require(d < 30);
      int back = DISTANCES[d] + take(d < 4 ? 0 : d / 2 - 1);
      int stop = cursor + n;
      Driver.require(back <= cursor && stop <= out.length);
      for (; cursor < stop; cursor++) out[cursor] = out[cursor - back];
    }
  }

  static int crc32(byte[] bytes) {
    int[] table = new int[256];
    for (int i = 0; i < 256; i++) {
      int x = i;
      for (int j = 0; j < 8; j++) x = (x >>> 1) ^ ((x & 1) != 0 ? 0xedb88320 : 0);
      table[i] = x;
    }
    int crc = -1;
    for (byte b : bytes) crc = table[(crc ^ b) & 255] ^ (crc >>> 8);
    return ~crc;
  }

  static byte[] run(String mode, byte[] data) {
    ByteBuffer bytes = ByteBuffer.wrap(data).order(ByteOrder.LITTLE_ENDIAN);
    Driver.require(mode.equals("inflate") && data.length >= 18 && bytes.getInt(0) == 0x00088b1f);
    int size = bytes.getInt(data.length - 4);
    Driver.require(size >= 0 && size <= (64 << 20));
    byte[] out = new byte[size];
    Zlib b = new Zlib(data);
    int cursor = 0, last;
    do {
      last = b.take(1);
      int kind = b.take(2);
      Driver.require(kind != 3);
      if (kind == 0) {
        b.take(b.have % 8);
        int count = b.take(16);
        Driver.require(
            (count ^ b.take(16)) == 65535
                && b.have == 0
                && count <= size - cursor
                && count <= b.end - b.pos);
        System.arraycopy(data, b.pos, out, cursor, count);
        b.pos += count;
        cursor += count;
      } else cursor = b.inflateBlock(kind, out, cursor);
    } while (last == 0);
    Driver.require(
        b.pos == b.end && b.have < 8 && cursor == size && crc32(out) == bytes.getInt(b.end));
    return out;
  }
}
