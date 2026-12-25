import java.util.Arrays;

final class Jq {
  static final int ATOM = 0,
      STR = 1,
      ESC = 2,
      KEY = 3,
      ESC_KEY = 4,
      OBJECT = 5,
      ARRAY = 6,
      END_OBJECT = 7,
      END_ARRAY = 8;
  // Each record occupies four int slots: kind, offset, length, exclusive next.
  int[] tape = new int[4096 * 4];
  final int[] stack = new int[512];
  int size, pos;
  final byte[] src;
  final Bytes arena = new Bytes(4096), out;

  static final class Bytes {
    byte[] buf;
    int length;

    Bytes(int hint) {
      buf = new byte[hint];
    }

    int size() {
      return length;
    }

    void reset() {
      length = 0;
    }

    void grow(int n) {
      buf = Arrays.copyOf(buf, Math.max(n, buf.length * 2));
    }

    void write(int c) {
      if (length == buf.length) grow(length + 1);
      buf[length++] = (byte) c;
    }

    void write(byte[] src, int pos, int n) {
      if (length + n > buf.length) grow(length + n);
      System.arraycopy(src, pos, buf, length, n);
      length += n;
    }

    byte[] toByteArray() {
      return length == buf.length ? buf : Arrays.copyOf(buf, length);
    }

    byte[] data() {
      return buf;
    }

    void ascii(String s) {
      for (int i = 0; i < s.length(); i++) write(s.charAt(i));
    }
  }

  Jq(byte[] src, int hint) {
    this.src = src;
    out = new Bytes(hint);
  }

  int at() {
    return pos < src.length ? src[pos] & 255 : -1;
  }

  boolean eat(int b) {
    if (at() != b) return false;
    pos++;
    return true;
  }

  void ws() {
    while (at() == 32 || at() == 9 || at() == 10 || at() == 13) pos++;
  }

  void push(int kind, int off, int len) {
    if (size == tape.length) {
      int count =
          size == 4096 * 4 ? Math.clamp((src.length + 3L) / 4, 8192, 1 << 20) * 4 : size * 2;
      tape = Arrays.copyOf(tape, count);
    }
    tape[size] = kind;
    tape[size + 1] = off;
    tape[size + 2] = len;
    tape[size + 3] = size + 4;
    size += 4;
  }

  static boolean digit(int c) {
    return c >= 48 && c <= 57;
  }

  int hex4() {
    int v = 0;
    for (int i = 0; i < 4; i++) {
      int c = at();
      pos++;
      if (digit(c)) v = v * 16 + c - 48;
      else {
        c |= 32;
        Driver.require(c >= 'a' && c <= 'f');
        v = v * 16 + c - 'a' + 10;
      }
    }
    return v;
  }

  void escape() {
    int c = at();
    pos++;
    switch (c) {
      case '"', '/', '\\' -> arena.write(c);
      case 'b' -> arena.write(8);
      case 't' -> arena.write(9);
      case 'n' -> arena.write(10);
      case 'f' -> arena.write(12);
      case 'r' -> arena.write(13);

      case 'u' -> {
        int cp = hex4();
        if (cp >= 0xd800 && cp < 0xdc00) {
          Driver.require(eat('\\') && eat('u'));
          int low = hex4();
          Driver.require(low >= 0xdc00 && low < 0xe000);
          cp = 65536 + (cp - 0xd800) * 1024 + low - 0xdc00;
        } else Driver.require(cp < 0xdc00 || cp >= 0xe000);
        if (cp < 128) {
          arena.write(cp);
          return;
        }
        if (cp < 2048) arena.write(192 | cp >> 6);
        else {
          if (cp < 65536) arena.write(224 | cp >> 12);
          else {
            arena.write(240 | cp >> 18);
            arena.write(128 | ((cp >> 12) & 63));
          }
          arena.write(128 | ((cp >> 6) & 63));
        }
        arena.write(128 | (cp & 63));
      }
      default -> throw new IllegalArgumentException();
    }
  }

  void stringToken(int kind) {
    Driver.require(eat('"'));
    int start = pos, segment = pos, base = arena.size();
    while (pos < src.length) {
      int c = src[pos++] & 255;
      Driver.require(c >= 32);
      if (c == '"' || c == '\\') {
        if (c == '"' && segment == start) {
          push(kind, start, pos - 1 - start);
          return;
        }
        arena.write(src, segment, pos - 1 - segment);
        if (c == '"') {
          push(kind + 1, base, arena.size() - base);
          return;
        }
        escape();
        segment = pos;
      } else if (c >= 128) {
        int first = at();
        Driver.require(
            c >= 194
                && c <= 244
                && !(c == 224 && first < 160
                    || c == 237 && first >= 160
                    || c == 240 && first < 144
                    || c == 244 && first >= 144));
        for (int n = c < 224 ? 1 : c < 240 ? 2 : 3; n > 0; n--) {
          Driver.require((at() & 192) == 128);
          pos++;
        }
      }
    }
    throw new IllegalArgumentException();
  }

  void digits() {
    Driver.require(digit(at()));
    while (digit(at())) pos++;
  }

  void atom() {
    int start = pos;
    if (at() == 't' || at() == 'f' || at() == 'n') {
      String value = at() == 't' ? "true" : at() == 'n' ? "null" : "false";
      for (int i = 0; i < value.length(); i++) Driver.require(eat(value.charAt(i)));
    } else {
      eat('-');
      if (!eat('0')) digits();
      if (eat('.')) digits();
      if (eat('E') || eat('e')) {
        if (!eat('+')) eat('-');
        digits();
      }
    }
    push(ATOM, start, pos - start);
  }

  void parseValue() {
    size = 0;
    arena.reset();
    int depth = 0;
    while (true) {
      if (depth > 0 && tape[stack[depth - 1]] == OBJECT) {
        stringToken(KEY);
        ws();
        Driver.require(eat(':'));
        ws();
      }
      if (at() == '{' || at() == '[') {
        boolean obj = at() == '{';
        Driver.require(depth < stack.length);
        stack[depth++] = size;
        push(obj ? OBJECT : ARRAY, 0, 0);
        pos++;
        ws();
        if (at() != (obj ? '}' : ']')) continue;
      } else if (at() == '"') stringToken(STR);
      else atom();
      while (true) {
        if (depth == 0) return;
        ws();
        if (eat(',')) {
          ws();
          break;
        }
        int open = stack[--depth];
        boolean obj = tape[open] == OBJECT;
        Driver.require(eat(obj ? '}' : ']'));
        push(obj ? END_OBJECT : END_ARRAY, 0, 0);
        tape[open + 3] = size;
      }
    }
  }

  byte[] data(int i) {
    return tape[i] == ESC || tape[i] == ESC_KEY ? arena.data() : src;
  }

  int field(int i, String name) {
    if (i < 0 || tape[i] != OBJECT) return -1;
    keys:
    for (int j = i + 4; j + 4 < tape[i + 3]; j = tape[j + 7]) {
      if (tape[j + 2] != name.length()) continue;
      byte[] b = data(j);
      for (int k = 0; k < name.length(); k++)
        if (b[tape[j + 1] + k] != name.charAt(k)) continue keys;
      return j + 4;
    }
    return -1;
  }

  void bytes(int i) {
    out.write(data(i), tape[i + 1], tape[i + 2]);
  }

  void quote(int i) {
    byte[] b = data(i);
    out.write('"');
    int end = tape[i + 1] + tape[i + 2];
    for (int p = tape[i + 1]; p < end; p++) {
      int c = b[p] & 255;
      switch (c) {
        case '"', '\\' -> {
          out.write('\\');
          out.write(c);
        }
        case 8 -> out.ascii("\\b");
        case 9 -> out.ascii("\\t");
        case 10 -> out.ascii("\\n");
        case 12 -> out.ascii("\\f");
        case 13 -> out.ascii("\\r");
        default -> {
          if (c < 32 || c == 127) {
            out.ascii("\\u00");
            out.write("0123456789abcdef".charAt(c >> 4));
            out.write("0123456789abcdef".charAt(c & 15));
          } else out.write(c);
        }
      }
    }
    out.write('"');
  }

  void emit(int i) {
    if (i < 0) {
      out.ascii("null");
      return;
    }
    boolean comma = false;
    for (int end = tape[i + 3]; i < end; i += 4) {
      int k = tape[i];
      if (comma && k != END_OBJECT && k != END_ARRAY) out.write(',');
      comma = k != KEY && k != ESC_KEY && k != OBJECT && k != ARRAY;
      switch (k) {
        case OBJECT -> out.write('{');
        case END_OBJECT -> out.write('}');
        case ARRAY -> out.write('[');
        case END_ARRAY -> out.write(']');
        case ATOM -> bytes(i);
        default -> {
          quote(i);
          if (k == KEY || k == ESC_KEY) out.write(':');
        }
      }
    }
  }

  boolean isString(int i) {
    return i >= 0 && (tape[i] == STR || tape[i] == ESC);
  }

  void query(String mode) {
    switch (mode) {
      case "compact" -> emit(0);
      case "name" -> {
        int i = field(field(0, "user"), "name");
        if (isString(i)) bytes(i);
        else emit(i);
      }
      case "select" -> {
        int i = field(0, "status");
        if (i < 0 || tape[i + 2] < 3 || tape[i + 2] == 3 && data(i)[tape[i + 1]] < '4') return;
        out.ascii("{\"id\":");
        emit(field(field(0, "user"), "id"));
        out.ascii(",\"path\":");
        emit(field(0, "path"));
        out.ascii(",\"ms\":");
        emit(field(0, "ms"));
        out.write('}');
      }
      case "entries" -> {
        Driver.require(tape[0] == ARRAY);
        out.write('{');
        for (int i = 4; i + 4 < size; i = tape[i + 3]) {
          if (i != 4) out.write(',');
          int k = field(i, "key");
          Driver.require(isString(k));
          emit(k);
          out.write(':');
          emit(field(i, "value"));
        }
        out.write('}');
      }
      default -> throw new IllegalArgumentException();
    }
    out.write('\n');
  }

  static byte[] run(String mode, byte[] src) {
    Jq p = new Jq(src, mode.equals("name") || mode.equals("select") ? src.length / 8 : src.length);
    p.ws();
    while (p.pos < src.length) {
      p.parseValue();
      p.query(mode);
      int end = p.pos;
      p.ws();
      Driver.require(end != p.pos || p.pos == src.length);
    }
    return p.out.toByteArray();
  }
}
