import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.Map;

final class MiniWasm {
  static final int I32 = 127, I64 = 126, F32 = 125, F64 = 124;
  static final int PAGE = 65536, MAX_ARENA = 256 << 20, MAX_STACK = 262144, MAX_DEPTH = 1024;

  // Keep script errors separate from module failures, which spec mode records.
  static final class Failure extends RuntimeException {
    final int code;

    Failure(int code) {
      super(null, null, false, false);
      this.code = code;
    }
  }

  static final Failure INVALID = new Failure(1),
      LINK = new Failure(2),
      TRAP = new Failure(3),
      EXHAUSTED = new Failure(4);

  static void check(boolean valid) {
    if (!valid) throw INVALID;
  }

  static boolean scalar(int t) {
    return t >= F64 && t <= I32;
  }

  static long u32(int x) {
    return Integer.toUnsignedLong(x);
  }

  static final class Reader {
    final byte[] data;
    final int end;
    int pos;

    Reader(byte[] data, int start, int end) {
      this.data = data;
      this.pos = start;
      this.end = end;
    }

    int remaining() {
      return end - pos;
    }

    int next() {
      check(pos < end);
      return data[pos++] & 255;
    }

    int take(int n) {
      check(n >= 0 && n <= remaining());
      int start = pos;
      pos += n;
      return start;
    }

    Reader section(int n) {
      int first = take(n);
      return new Reader(data, first, pos);
    }

    long fixed(int width) {
      int first = take(width);
      long x = 0;
      for (int i = 0; i < width; i++) x |= (long) (data[first + i] & 255) << (i * 8);
      return x;
    }

    long leb(int width, boolean signed) {
      long v = 0;
      for (int shift = 0; shift < width; shift += 7) {
        int octet = next(), part = octet & 127;
        int left = width - shift;
        if (left < 7) {
          int top = 1 << (left - 1);
          check(signed ? part < top || part >= 128 - top : part < 2 * top);
        }
        v |= (long) part << shift;
        if (octet < 128) {
          if (signed && (part & 64) != 0 && shift + 7 < width) v |= -1L << (shift + 7);
          return width == 32 ? u32((int) v) : v;
        }
      }
      throw INVALID;
    }

    long unsigned() {
      return leb(32, false);
    }

    int index() {
      long i = unsigned();
      check(i <= Integer.MAX_VALUE);
      return (int) i;
    }

    int ref(int bound) {
      int i = index();
      check(i < bound);
      return i;
    }

    int word() {
      long i = fixed(4);
      check(i <= Integer.MAX_VALUE);
      return (int) i;
    }

    String name(int n) {
      int start = take(n);
      try {
        return StandardCharsets.UTF_8
            .newDecoder()
            .decode(ByteBuffer.wrap(data, start, n))
            .toString();
      } catch (CharacterCodingException e) {
        throw INVALID;
      }
    }

    long literal(int op) {
      return switch (op) {
        case 65 -> leb(32, true);
        case 66 -> leb(64, true);
        case 67 -> fixed(4);
        default -> fixed(8);
      };
    }

    Signature signature() {
      check(next() == 96);
      int n = index();
      check(n <= 65536 && n <= remaining());
      byte[] p = new byte[n];
      for (int i = 0; i < n; i++) {
        int t = next();
        check(scalar(t));
        p[i] = (byte) t;
      }
      int arity = index();
      check(arity <= 1);
      int result = 0;
      if (arity == 1) {
        result = next();
        check(scalar(result));
      }
      return new Signature(p, result);
    }
  }

  record Signature(byte[] params, int result) {
    boolean matches(Signature other) {
      return result == other.result && Arrays.equals(params, other.params);
    }
  }

  record Value(int type, long bits) {}

  static final Value NONE = new Value(0, 0);

  interface External {}

  static final class Global implements External {
    final int type;
    final boolean mutable;
    long bits;

    Global(int type, int mut, long bits) {
      this.type = type;
      mutable = mut == 1;
      this.bits = bits;
    }
  }

  static final class Region implements External {
    final int kind;
    final long maximum;
    long size;
    int offset;
    Function[] elements;

    Region(int kind, long size, long maximum) {
      this.kind = kind;
      this.size = size;
      this.maximum = maximum;
    }
  }

  static final class Instruction {
    final int op;
    long arg;
    int aux;

    Instruction(int op) {
      this.op = op;
    }
  }

  static final class Label {
    int pc;
    final int height, result;

    Label(int pc, int height, int result) {
      this.pc = pc;
      this.height = height;
      this.result = result;
    }
  }

  static final class Function implements External {
    final Signature sig;
    final Module owner;
    int locals;
    Instruction[] code;
    Label[] labels;
    int[] jumps;

    Function(Module m, Signature sig) {
      owner = m;
      this.sig = sig;
    }
  }

  record Segment(int at, Function[] elements, byte[] src, int start, int length) {}

  byte[] arena = new byte[0];
  ByteBuffer bytes;
  int used, slots;
  final ArrayList<Map<String, External>> modules = new ArrayList<>();
  final HashMap<String, Map<String, External>> names = new HashMap<>();

  void reserve(int end) {
    if (end > arena.length) {
      arena = Arrays.copyOf(arena, Math.max(end, Math.min(MAX_ARENA, arena.length * 2)));
      bytes = ByteBuffer.wrap(arena).order(ByteOrder.LITTLE_ENDIAN);
    }
    Arrays.fill(arena, used, end, (byte) 0);
    used = end;
  }

  final class Module {
    final ArrayList<Signature> types = new ArrayList<>();
    final ArrayList<Function> functions = new ArrayList<>();
    final ArrayList<Global> globals = new ArrayList<>();
    final ArrayList<Segment> segments = new ArrayList<>();
    final HashMap<String, External> exports = new HashMap<>();
    int importedFunctions, importedGlobals, bodies;
    Region memory, table;
    Function start;
    boolean missing;

    long initializer(Reader r, int ty) {
      int op = r.next();
      long value;
      if (op == 35) {
        Global g = globals.get(r.ref(importedGlobals));
        check(g.type == ty && !g.mutable);
        value = g.bits;
      } else {
        check(op == 192 - ty);
        value = r.literal(op);
      }
      check(r.next() == 11);
      return value;
    }

    void region(Reader r, int kind, boolean importing, External source) {
      boolean mem = kind == 2;
      check(mem ? memory == null : table == null && r.next() == 112);
      int flag = r.next();
      check(flag <= 1);
      long low = r.unsigned(), high = flag == 1 ? r.unsigned() : 1L << 32;
      check(low <= high && (!mem || low <= 65536 && (flag == 0 || high <= 65536)));
      Region reg = new Region(kind, low, high);
      if (importing) {
        if (source instanceof Region actual
            && actual.kind == kind
            && actual.size >= low
            && actual.maximum <= high) reg = actual;
        else missing = true;
      } else if (mem) {
        if (used + low * PAGE > MAX_ARENA) throw EXHAUSTED;
        reg.offset = used;
        reserve(used + (int) low * PAGE);
      } else {
        if (slots + low > 1 << 20) throw EXHAUSTED;
        slots += (int) low;
        reg.elements = new Function[(int) low];
      }
      if (mem) memory = reg;
      else table = reg;
    }

    void readImport(Reader r) {
      String owner = r.name(r.index()), key = r.name(r.index());
      int kind = r.next();
      check(kind <= 3);
      Map<String, External> source = names.get(owner);
      External item = source == null ? null : source.get(key);
      // Retain placeholders for validation even when linking will fail.
      if (kind == 0) {
        Signature sig = types.get(r.ref(types.size()));
        if (item instanceof Function f && sig.matches(f.sig)) functions.add(f);
        else {
          missing = true;
          functions.add(new Function(this, sig));
        }
        importedFunctions++;
      } else if (kind == 3) {
        int t = r.next(), mut = r.next();
        check(scalar(t) && mut <= 1);
        if (item instanceof Global g && g.type == t && g.mutable == (mut == 1)) globals.add(g);
        else {
          missing = true;
          globals.add(new Global(t, mut, 0));
        }
        importedGlobals++;
      } else region(r, kind, true, item);
    }

    void readExport(Reader r) {
      String key = r.name(r.index());
      check(!exports.containsKey(key));
      External item =
          switch (r.next()) {
            case 0 -> functions.get(r.ref(functions.size()));
            case 1 -> {
              check(table != null && r.index() == 0);
              yield table;
            }
            case 2 -> {
              check(memory != null && r.index() == 0);
              yield memory;
            }
            case 3 -> globals.get(r.ref(globals.size()));
            default -> throw INVALID;
          };
      exports.put(key, item);
    }

    void segment(Reader r, int kind) {
      check(r.index() == 0);
      long at = initializer(r, I32);
      int n = r.index();
      check(n <= r.remaining());
      if (kind == 9) {
        check(table != null);
        if (at + n > table.size) missing = true;
        Function[] items = new Function[n];
        for (int i = 0; i < n; i++) items[i] = functions.get(r.ref(functions.size()));
        segments.add(new Segment((int) at, items, null, 0, n));
      } else {
        check(memory != null);
        if (at + n > memory.size * PAGE) missing = true;
        segments.add(new Segment((int) at, null, r.data, r.take(n), n));
      }
    }

    void section(Reader r, int kind) {
      if (kind == 0) {
        r.name(r.index());
        r.pos = r.end;
        return;
      }
      if (kind == 8) {
        start = functions.get(r.ref(functions.size()));
        check(start.sig.params.length == 0 && start.sig.result == 0);
        return;
      }
      int n = r.index();
      check(n <= r.remaining() && (kind != 10 || n == functions.size() - importedFunctions));
      for (int i = 0; i < n; i++) {
        switch (kind) {
          case 1 -> types.add(r.signature());
          case 2 -> readImport(r);
          case 3 -> functions.add(new Function(this, types.get(r.ref(types.size()))));
          case 4, 5 -> region(r, kind - 3, false, null);
          case 6 -> {
            int t = r.next(), mut = r.next();
            check(scalar(t) && mut <= 1);
            globals.add(new Global(t, mut, initializer(r, t)));
          }
          case 7 -> readExport(r);
          case 9, 11 -> segment(r, kind);
          case 10 -> {
            Function fn = functions.get(importedFunctions + bodies++);
            new Validator(fn).lower(r.section(r.index()));
          }
        }
      }
    }

    void load(Reader r) {
      check(r.fixed(4) == 0x6d736100 && r.fixed(4) == 1);
      int last = 0;
      while (r.remaining() > 0) {
        int kind = r.next();
        if (kind != 0) {
          check(kind > last && kind <= 11);
          last = kind;
        }
        Reader part = r.section(r.index());
        section(part, kind);
        check(part.remaining() == 0);
      }
      check(bodies == functions.size() - importedFunctions);
      if (missing) throw LINK;
      for (Segment s : segments) {
        if (s.elements != null) System.arraycopy(s.elements, 0, table.elements, s.at, s.length);
        else System.arraycopy(s.src, s.start, arena, memory.offset + s.at, s.length);
      }
      if (start != null) execute(start);
    }
  }

  // Type in the high byte, log2(width) and sign extension in the low byte.
  static final int[] MEMORY_SHAPE = {
    0x7f02, 0x7e03, 0x7d02, 0x7c03, 0x7f04, 0x7f00, 0x7f05, 0x7f01, 0x7e04, 0x7e00, 0x7e05, 0x7e01,
    0x7e06, 0x7e02, 0x7f02, 0x7e03, 0x7d02, 0x7c03, 0x7f00, 0x7f01, 0x7e00, 0x7e01, 0x7e02
  };
  static final int[] CONVERT_FROM = {
    I64, F32, F32, F64, F64, I32, I32, F32, F32, F64, F64, I32, I32, I64, I64, F64, I32, I32, I64,
    I64, F32, F32, F64, I32, I64
  };
  static final int[] CONVERT_TO = {
    I32, I32, I32, I32, I32, I64, I64, I64, I64, I64, I64, F32, F32, F32, F32, F32, F64, F64, F64,
    F64, F64, I32, I64, F32, F64
  };

  static final class Control {
    final int result, label, height;
    int kind, branch;
    boolean dead;

    Control(int kind, int result, int label, int height, int branch) {
      this.kind = kind;
      this.result = result;
      this.label = label;
      this.height = height;
      this.branch = branch;
    }
  }

  static final class Validator {
    final Function f;
    final ArrayList<Integer> types = new ArrayList<>(),
        locals = new ArrayList<>(),
        jumps = new ArrayList<>();
    final ArrayList<Instruction> code = new ArrayList<>();
    final ArrayList<Label> labels = new ArrayList<>();
    final ArrayList<Control> controls = new ArrayList<>();

    Validator(Function f) {
      this.f = f;
    }

    int pop() {
      Control c = controls.getLast();
      if (types.size() == c.height) {
        check(c.dead);
        return 0;
      }
      return types.removeLast();
    }

    void expect(int t) {
      if (t != 0) {
        int actual = pop();
        check(actual == t || actual == 0);
      }
    }

    void push(int type) {
      if (type != 0) types.add(type);
    }

    void diverge() {
      Control c = controls.getLast();
      types.subList(c.height, types.size()).clear();
      c.dead = true;
    }

    void open(int kind, int result) {
      int height = types.size(), pc = code.size();
      controls.add(new Control(kind, result, labels.size(), height, pc));
      labels.add(new Label(pc, height, kind == 3 ? 0 : result));
      if (kind == 4) code.add(new Instruction(kind));
    }

    void close(int op) {
      Control c = controls.getLast();
      expect(c.result);
      check(types.size() == c.height);
      int pc = code.size();
      if (op == 5) {
        check(c.kind == 4);
        code.get(c.branch).arg = pc + 1;
        code.add(new Instruction(5));
        c.kind = 5;
        c.dead = false;
        c.branch = pc;
        return;
      }
      check(c.kind != 4 || c.result == 0);
      if (c.kind == 4 || c.kind == 5) code.get(c.branch).arg = pc;
      if (c.kind != 3) labels.get(c.label).pc = pc;
      if (c.kind == 0) code.add(new Instruction(15));
      controls.removeLast();
      push(c.result);
    }

    void branch(Reader r, Instruction ins) {
      if (ins.op != 12) expect(I32);
      int start = jumps.size();
      int n = ins.op == 14 ? r.index() : 0;
      check(n < r.remaining());
      int result = 0, label = 0;
      for (int i = 0; i <= n; i++) {
        int depth = r.ref(controls.size());
        label = controls.get(controls.size() - 1 - depth).label;
        int t = labels.get(label).result;
        check(i == 0 || result == t);
        result = t;
        if (ins.op == 14) jumps.add(label);
      }
      expect(result);
      if (ins.op == 13) push(result);
      else diverge();
      ins.arg = ins.op == 14 ? start : label;
      ins.aux = n;
    }

    void call(Signature sig) {
      for (int i = sig.params.length - 1; i >= 0; i--) expect(sig.params[i]);
      push(sig.result);
    }

    void number(Instruction ins) {
      int op = ins.op;
      check(op >= 69 && op <= 191);
      int from, to;
      int n = 2;
      if (op <= 102) {
        from = op <= 79 ? I32 : op <= 90 ? I64 : op <= 96 ? F32 : F64;
        if (op == 69 || op == 80) n = 1;
        to = I32;
      } else if (op <= 166) {
        from = to = op <= 120 ? I32 : op <= 138 ? I64 : op <= 152 ? F32 : F64;
        if (op <= 105 || op >= 121 && op <= 123 || op >= 139 && op <= 145 || op >= 153 && op <= 159)
          n = 1;
      } else {
        from = CONVERT_FROM[op - 167];
        to = CONVERT_TO[op - 167];
        n = 1;
      }
      if (n == 2) expect(from);
      expect(from);
      push(to);
      ins.aux = n;
    }

    void lower(Reader r) {
      Module m = f.owner;
      for (int t : f.sig.params) locals.add(t);
      int groups = r.index();
      check(groups <= r.remaining());
      for (int i = 0; i < groups; i++) {
        int n = r.index(), ty = r.next();
        check(n <= 65536 - locals.size() && scalar(ty));
        for (int j = 0; j < n; j++) locals.add(ty);
      }
      f.locals = locals.size();
      open(0, f.sig.result);
      while (!controls.isEmpty()) {
        int op = r.next();
        Instruction ins = new Instruction(op);
        switch (op) {
          case 0 -> diverge();
          case 1 -> {
            continue;
          }
          case 2, 3, 4 -> {
            if (op == 4) expect(I32);
            int t = r.next();
            check(t == 64 || scalar(t));
            open(op, t == 64 ? 0 : t);
            continue;
          }
          case 5, 11 -> {
            close(op);
            continue;
          }
          case 12, 13, 14 -> branch(r, ins);
          case 15 -> {
            expect(f.sig.result);
            diverge();
          }
          case 16 -> {
            int idx = r.ref(m.functions.size());
            ins.arg = idx;
            call(m.functions.get(idx).sig);
          }
          case 17 -> {
            int idx = r.ref(m.types.size());
            ins.arg = idx;
            check(m.table != null && r.next() == 0);
            expect(I32);
            call(m.types.get(idx));
          }
          case 26 -> pop();
          case 27 -> {
            expect(I32);
            int y = pop(), x = pop();
            check(x == y || x == 0 || y == 0);
            types.add(x | y);
          }
          case 32, 33, 34 -> {
            int idx = r.ref(locals.size());
            ins.arg = idx;
            int ty = locals.get(idx);
            if (op != 32) expect(ty);
            if (op != 33) push(ty);
          }
          case 35, 36 -> {
            int idx = r.ref(m.globals.size());
            ins.arg = idx;
            Global g = m.globals.get(idx);
            if (op == 35) push(g.type);
            else {
              check(g.mutable);
              expect(g.type);
            }
          }
          case 40,
              41,
              42,
              43,
              44,
              45,
              46,
              47,
              48,
              49,
              50,
              51,
              52,
              53,
              54,
              55,
              56,
              57,
              58,
              59,
              60,
              61,
              62 -> {
            ins.aux = MEMORY_SHAPE[op - 40];
            check(m.memory != null && r.index() <= (ins.aux & 3));
            ins.arg = r.unsigned();
            if (op >= 54) expect(ins.aux >> 8);
            expect(I32);
            if (op < 54) push(ins.aux >> 8);
          }
          case 63, 64 -> {
            check(m.memory != null && r.next() == 0);
            if (op == 64) expect(I32);
            push(I32);
          }
          case 65, 66, 67, 68 -> {
            ins.arg = r.literal(op);
            push(192 - op);
          }
          default -> number(ins);
        }
        code.add(ins);
      }
      check(r.remaining() == 0);
      f.code = code.toArray(Instruction[]::new);
      f.labels = labels.toArray(Label[]::new);
      f.jumps = new int[jumps.size()];
      for (int i = 0; i < jumps.size(); i++) f.jumps[i] = jumps.get(i);
    }
  }

  long grow(Region m, long delta) {
    long old = m.size;
    if (delta == 0) return old;
    long size = old + delta;
    if (size > m.maximum || size > 65536) return 0xffffffffL;
    int base = m.offset + old * PAGE == used ? m.offset : used;
    long end = base + size * PAGE;
    if (end > MAX_ARENA) return 0xffffffffL;
    reserve((int) end);
    if (base != m.offset) System.arraycopy(arena, m.offset, arena, base, (int) old * PAGE);
    m.size = size;
    m.offset = base;
    return old;
  }

  int access(Region m, Instruction ins, int sp) {
    boolean writing = ins.op >= 54;
    if (writing) sp--;
    long offset = stack[sp - 1] + ins.arg;
    int width = 1 << (ins.aux & 3);
    if (offset + width > m.size * PAGE) throw TRAP;
    int at = m.offset + (int) offset;
    if (writing) {
      long x = stack[sp];
      switch (width) {
        case 1 -> arena[at] = (byte) x;
        case 2 -> bytes.putShort(at, (short) x);
        case 4 -> bytes.putInt(at, (int) x);
        case 8 -> bytes.putLong(at, x);
      }
      return sp - 1;
    }
    long v =
        switch (width) {
          case 1 -> arena[at] & 255;
          case 2 -> bytes.getShort(at) & 65535;
          case 4 -> u32(bytes.getInt(at));
          default -> bytes.getLong(at);
        };
    if ((ins.aux & 4) != 0) {
      int shift = 64 - 8 * width;
      v = v << shift >> shift;
      if ((ins.aux >> 8) == I32) v = u32((int) v);
    }
    stack[sp - 1] = v;
    return sp;
  }

  static final class Frame {
    Function fn;
    int base, pc;
  }

  final Frame[] frames = new Frame[MAX_DEPTH];
  final long[] stack = new long[MAX_STACK + 1];

  int enter(Function fn, int depth, int sp) {
    int base = sp - fn.sig.params.length;
    int end = base + fn.locals;
    if (depth >= MAX_DEPTH || end > MAX_STACK) throw EXHAUSTED;
    Frame frame = frames[depth];
    if (frame == null) frames[depth] = frame = new Frame();
    frame.fn = fn;
    frame.base = base;
    frame.pc = 0;
    Arrays.fill(stack, sp, end, 0);
    return end;
  }

  Value execute(Function entry) {
    int sp = enter(entry, 0, entry.sig.params.length), depth = 1;
    for (int fuel = 500000000; fuel > 0 && sp <= MAX_STACK; fuel--) {
      Frame frame = frames[depth - 1];
      Function f = frame.fn;
      Module m = f.owner;
      Instruction ins = f.code[frame.pc++];
      int op = ins.op, arg = (int) ins.arg;
      switch (op) {
        case 0 -> throw TRAP;
        case 4 -> {
          if (stack[--sp] == 0) frame.pc = arg;
        }
        case 5 -> frame.pc = arg;
        case 12, 13, 14 -> {
          if (op == 13 && stack[--sp] == 0) continue;
          if (op == 14) arg = f.jumps[arg + (int) Math.min(stack[--sp], ins.aux)];
          Label target = f.labels[arg];
          int height = frame.base + f.locals + target.height;
          if (target.result != 0) stack[height++] = stack[sp - 1];
          sp = height;
          frame.pc = target.pc;
        }
        case 15 -> {
          int type = f.sig.result;
          long result = type == 0 ? 0 : stack[sp - 1];
          if (--depth == 0) return new Value(type, result);
          sp = frame.base;
          if (type != 0) stack[sp++] = result;
        }
        case 16, 17 -> {
          Function callee;
          if (op == 16) callee = m.functions.get(arg);
          else {
            long index = stack[--sp];
            if (index >= m.table.size) throw TRAP;
            callee = m.table.elements[(int) index];
            if (callee == null || !callee.sig.matches(m.types.get(arg))) throw TRAP;
          }
          sp = enter(callee, depth++, sp);
        }
        case 26 -> sp--;
        case 27 -> {
          sp -= 2;
          if (stack[sp + 1] == 0) stack[sp - 1] = stack[sp];
        }
        case 32 -> stack[sp++] = stack[frame.base + arg];
        case 33 -> stack[frame.base + arg] = stack[--sp];
        case 34 -> stack[frame.base + arg] = stack[sp - 1];
        case 35 -> stack[sp++] = m.globals.get(arg).bits;
        case 36 -> m.globals.get(arg).bits = stack[--sp];
        case 40,
            41,
            42,
            43,
            44,
            45,
            46,
            47,
            48,
            49,
            50,
            51,
            52,
            53,
            54,
            55,
            56,
            57,
            58,
            59,
            60,
            61,
            62 ->
            sp = access(m.memory, ins, sp);
        case 63 -> stack[sp++] = m.memory.size;
        case 64 -> stack[sp - 1] = grow(m.memory, stack[sp - 1]);
        case 65, 66, 67, 68 -> stack[sp++] = ins.arg;
        default -> {
          long rhs = ins.aux == 2 ? stack[--sp] : 0;
          stack[sp - 1] = numeric(op, stack[sp - 1], rhs);
        }
      }
    }
    throw EXHAUSTED;
  }

  static float as32(long x) {
    return Float.intBitsToFloat((int) x);
  }

  static double as64(long x) {
    return Double.longBitsToDouble(x);
  }

  static long bits32(float x) {
    return u32(Float.floatToIntBits(x));
  }

  static long bits64(double x) {
    return Double.doubleToLongBits(x);
  }

  static double towardZero(double x) {
    return x < 0 ? Math.ceil(x) : Math.floor(x);
  }

  static long truncate(double x, boolean signed, boolean wide) {
    x = towardZero(x);
    double bound = wide ? 0x1p63 : 0x1p31;
    if (!(x >= (signed ? -bound : 0) && x < (signed ? bound : 2 * bound))) throw TRAP;
    if (!wide) return u32((int) (long) x);
    if (x >= 0x1p63) return (long) (x - 0x1p63) | Long.MIN_VALUE;
    return (long) x;
  }

  // Preserve a sticky bit before scaling unsigned values above Long.MAX_VALUE.
  static float unsignedFloat(long x) {
    return x >= 0 ? (float) x : 2.0f * (float) ((x >>> 1) | (x & 1));
  }

  static double unsignedDouble(long x) {
    return x >= 0 ? (double) x : 2.0 * (double) ((x >>> 1) | (x & 1));
  }

  static long numeric(int op, long a, long b) {
    return switch (op) {
      case 0x45, 0x50 -> a == 0 ? 1 : 0;
      case 0x46, 0x51 -> a == b ? 1 : 0;
      case 0x47, 0x52 -> a != b ? 1 : 0;
      case 0x48 -> (int) a < (int) b ? 1 : 0;
      case 0x49 -> a < b ? 1 : 0;
      case 0x4a -> (int) a > (int) b ? 1 : 0;
      case 0x4b -> a > b ? 1 : 0;
      case 0x4c -> (int) a <= (int) b ? 1 : 0;
      case 0x4d -> a <= b ? 1 : 0;
      case 0x4e -> (int) a >= (int) b ? 1 : 0;
      case 0x4f -> a >= b ? 1 : 0;
      case 0x53 -> a < b ? 1 : 0;
      case 0x54 -> Long.compareUnsigned(a, b) < 0 ? 1 : 0;
      case 0x55 -> a > b ? 1 : 0;
      case 0x56 -> Long.compareUnsigned(a, b) > 0 ? 1 : 0;
      case 0x57 -> a <= b ? 1 : 0;
      case 0x58 -> Long.compareUnsigned(a, b) <= 0 ? 1 : 0;
      case 0x59 -> a >= b ? 1 : 0;
      case 0x5a -> Long.compareUnsigned(a, b) >= 0 ? 1 : 0;
      case 0x5b -> as32(a) == as32(b) ? 1 : 0;
      case 0x5c -> as32(a) != as32(b) ? 1 : 0;
      case 0x5d -> as32(a) < as32(b) ? 1 : 0;
      case 0x5e -> as32(a) > as32(b) ? 1 : 0;
      case 0x5f -> as32(a) <= as32(b) ? 1 : 0;
      case 0x60 -> as32(a) >= as32(b) ? 1 : 0;
      case 0x61 -> as64(a) == as64(b) ? 1 : 0;
      case 0x62 -> as64(a) != as64(b) ? 1 : 0;
      case 0x63 -> as64(a) < as64(b) ? 1 : 0;
      case 0x64 -> as64(a) > as64(b) ? 1 : 0;
      case 0x65 -> as64(a) <= as64(b) ? 1 : 0;
      case 0x66 -> as64(a) >= as64(b) ? 1 : 0;
      case 0x67 -> Integer.numberOfLeadingZeros((int) a);
      case 0x68 -> Integer.numberOfTrailingZeros((int) a);
      case 0x69 -> Integer.bitCount((int) a);
      case 0x6a -> u32((int) (a + b));
      case 0x6b -> u32((int) (a - b));
      case 0x6c -> u32((int) (a * b));
      case 0x6d -> {
        if (b == 0 || a == 0x80000000L && b == 0xffffffffL) throw TRAP;
        yield u32((int) a / (int) b);
      }
      case 0x6e -> {
        if (b == 0) throw TRAP;
        yield a / b;
      }
      case 0x6f -> {
        if (b == 0) throw TRAP;
        yield u32((int) a % (int) b);
      }
      case 0x70 -> {
        if (b == 0) throw TRAP;
        yield a % b;
      }
      case 0x71, 0x83 -> a & b;
      case 0x72, 0x84 -> a | b;
      case 0x73, 0x85 -> a ^ b;
      case 0x74 -> u32((int) a << b);
      case 0x75 -> u32((int) a >> b);
      case 0x76 -> u32((int) a >>> b);
      case 0x77 -> u32(Integer.rotateLeft((int) a, (int) b));
      case 0x78 -> u32(Integer.rotateRight((int) a, (int) b));
      case 0x79 -> Long.numberOfLeadingZeros(a);
      case 0x7a -> Long.numberOfTrailingZeros(a);
      case 0x7b -> Long.bitCount(a);
      case 0x7c -> a + b;
      case 0x7d -> a - b;
      case 0x7e -> a * b;
      case 0x7f -> {
        if (b == 0 || a == Long.MIN_VALUE && b == -1) throw TRAP;
        yield a / b;
      }
      case 0x80 -> {
        if (b == 0) throw TRAP;
        yield Long.divideUnsigned(a, b);
      }
      case 0x81 -> {
        if (b == 0) throw TRAP;
        yield a % b;
      }
      case 0x82 -> {
        if (b == 0) throw TRAP;
        yield Long.remainderUnsigned(a, b);
      }
      case 0x86 -> a << b;
      case 0x87 -> a >> b;
      case 0x88 -> a >>> b;
      case 0x89 -> Long.rotateLeft(a, (int) b);
      case 0x8a -> Long.rotateRight(a, (int) b);
      case 0x8b -> a & 0x7fffffffL;
      case 0x8c -> a ^ 0x80000000L;
      case 0x8d -> bits32((float) Math.ceil(as32(a)));
      case 0x8e -> bits32((float) Math.floor(as32(a)));
      case 0x8f -> bits32((float) towardZero(as32(a)));
      case 0x90 -> bits32((float) Math.rint(as32(a)));
      case 0x91 -> bits32((float) Math.sqrt(as32(a)));
      case 0x92 -> bits32(as32(a) + as32(b));
      case 0x93 -> bits32(as32(a) - as32(b));
      case 0x94 -> bits32(as32(a) * as32(b));
      case 0x95 -> bits32(as32(a) / as32(b));
      case 0x96 -> bits32(Math.min(as32(a), as32(b)));
      case 0x97 -> bits32(Math.max(as32(a), as32(b)));
      case 0x98 -> (a & 0x7fffffffL) | (b & 0x80000000L);
      case 0x99 -> a & Long.MAX_VALUE;
      case 0x9a -> a ^ Long.MIN_VALUE;
      case 0x9b -> bits64(Math.ceil(as64(a)));
      case 0x9c -> bits64(Math.floor(as64(a)));
      case 0x9d -> bits64(towardZero(as64(a)));
      case 0x9e -> bits64(Math.rint(as64(a)));
      case 0x9f -> bits64(Math.sqrt(as64(a)));
      case 0xa0 -> bits64(as64(a) + as64(b));
      case 0xa1 -> bits64(as64(a) - as64(b));
      case 0xa2 -> bits64(as64(a) * as64(b));
      case 0xa3 -> bits64(as64(a) / as64(b));
      case 0xa4 -> bits64(Math.min(as64(a), as64(b)));
      case 0xa5 -> bits64(Math.max(as64(a), as64(b)));
      case 0xa6 -> (a & Long.MAX_VALUE) | (b & Long.MIN_VALUE);
      case 0xa7 -> u32((int) a);
      case 0xa8, 0xa9 -> truncate(as32(a), op == 0xa8, false);
      case 0xaa, 0xab -> truncate(as64(a), op == 0xaa, false);
      case 0xac -> (int) a;
      case 0xad -> a;
      case 0xae, 0xaf -> truncate(as32(a), op == 0xae, true);
      case 0xb0, 0xb1 -> truncate(as64(a), op == 0xb0, true);
      case 0xb2 -> bits32((int) a);
      case 0xb3 -> bits32(a);
      case 0xb4 -> bits32((float) a);
      case 0xb5 -> bits32(unsignedFloat(a));
      case 0xb6 -> bits32((float) as64(a));
      case 0xb7 -> bits64((int) a);
      case 0xb8 -> bits64(a);
      case 0xb9 -> bits64((double) a);
      case 0xba -> bits64(unsignedDouble(a));
      case 0xbb -> bits64(as32(a));
      case 0xbc, 0xbd, 0xbe, 0xbf -> a;
      default -> throw INVALID;
    };
  }

  static void emit(ByteArrayOutputStream out, long x, int n) {
    for (int i = 0; i < n; i++) out.write((int) (x >>> (8 * i)));
  }

  byte[] script(Reader r, boolean strict) {
    check(r.word() == 0x31574d);
    ByteArrayOutputStream out = new ByteArrayOutputStream();
    while (r.remaining() > 0) {
      int tag = r.next(), status = 0;
      Value result = NONE;
      if (tag == 0) {
        modules.clear();
        names.clear();
        slots = used = 0;
        Arrays.fill(frames, null);
        continue;
      }
      if (tag == 1) {
        Reader section = r.section(r.word());
        Module module = new Module();
        try {
          module.load(section);
          modules.add(module.exports);
        } catch (Failure failure) {
          modules.add(Map.of());
          status = failure.code;
        }
      } else {
        int id = r.word();
        check(id < modules.size());
        String key = r.name(r.word());
        Map<String, External> exports = modules.get(id);
        if (tag == 2) {
          names.put(key, exports);
          continue;
        }
        External item = exports.get(key);
        if ((tag == 3 || tag == 6) && item instanceof Function f) {
          byte[] params = f.sig.params;
          check(r.word() == params.length);
          for (int i = 0; i < params.length; i++) {
            int t = r.next();
            long bits = r.fixed(8);
            check(t == params[i] && ((t != I32 && t != F32) || (bits >>> 32) == 0));
            stack[i] = bits;
          }
          try {
            Value v = execute(f);
            if (tag == 3) result = v;
          } catch (Failure failure) {
            status = failure.code;
          }
        } else if (tag == 4 && item instanceof Global g) result = new Value(g.type, g.bits);
        else if (tag == 5 && item instanceof Region m && m.kind == 2) {
          int length = (int) m.size * PAGE;
          emit(out, length, 4);
          out.write(arena, m.offset, length);
          continue;
        } else throw INVALID;
      }
      check(!strict || status == 0);
      out.write(status);
      out.write(result.type);
      emit(out, result.bits, 8);
    }
    return out.toByteArray();
  }

  static byte[] run(String mode, byte[] data) {
    Driver.require(mode.equals("spec") || mode.equals("run"));
    try {
      return new MiniWasm().script(new Reader(data, 0, data.length), mode.equals("run"));
    } catch (Failure failure) {
      throw new IllegalArgumentException();
    }
  }
}
