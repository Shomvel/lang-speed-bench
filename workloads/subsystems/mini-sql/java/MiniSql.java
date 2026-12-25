import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.Locale;

final class MiniSql {
  static final int WIDTH = 1024, FIELDS = 16, TABLES = 8;

  static void check(boolean valid) {
    Driver.require(valid);
  }

  static long unsigned(int x) {
    return Integer.toUnsignedLong(x);
  }

  static final class Reader {
    final ByteBuffer input;

    Reader(byte[] data) {
      input = ByteBuffer.wrap(data).order(ByteOrder.LITTLE_ENDIAN);
    }

    int number(int limit) {
      check(input.remaining() >= 4);
      int x = input.getInt();
      check(x >= 0 && x <= limit);
      return x;
    }

    String text() {
      int n = number(65536);
      check(n <= input.remaining());
      int start = input.position();
      for (int i = 0; i < n; i++) check(input.get() >= 0);
      return new String(input.array(), start, n, StandardCharsets.US_ASCII);
    }

    String name() {
      String s = text();
      check(!s.isEmpty());
      return s.toLowerCase(Locale.ROOT);
    }
  }

  record Fence(long high, int first) {}

  static final class Column {
    final int table, kind;
    final int[] cells;
    long high;
    int[] rows;
    ArrayList<Fence> nodes;
    int leaves;

    Column(Reader r, int table, int count, int dictSize) {
      this.table = table;
      kind = r.number(2);
      check(r.input.remaining() >= 4 * count);
      cells = new int[count];
      for (int i = 0; i < count; i++) {
        cells[i] = r.input.getInt();
        high = Math.max(high, unsigned(cells[i]));
      }
      if (kind == 1) check(high < dictSize);
      if (kind == 2) buildIndex();
    }

    // Stable counting sort packs the leaves; higher levels store high fences.
    void buildIndex() {
      long low = high;
      for (int v : cells) low = Math.min(low, unsigned(v));
      check(high - low <= 1000000);
      int[] offsets = new int[(int) (high - low) + 1];
      for (int v : cells) offsets[(int) (unsigned(v) - low)]++;
      int sum = 0;
      for (int i = 0; i < offsets.length; i++) {
        int n = offsets[i];
        offsets[i] = sum;
        sum += n;
      }
      rows = new int[cells.length];
      for (int i = 0; i < rows.length; i++) rows[offsets[(int) (unsigned(cells[i]) - low)]++] = i;
      nodes = new ArrayList<>();
      for (int i = 0; i < rows.length; i += 64) {
        int last = Math.min(rows.length, i + 64) - 1;
        nodes.add(new Fence(unsigned(cells[rows[last]]), i));
      }
      leaves = nodes.size();
      for (int first = 0; nodes.size() - first > 1; ) {
        int end = nodes.size();
        for (int i = first; i < end; i += 32) {
          int last = Math.min(end, i + 32) - 1;
          nodes.add(new Fence(nodes.get(last).high, i));
        }
        first = end;
      }
    }

    int seek(long lower) {
      int at = nodes.size() - 1;
      if (nodes.get(at).high < lower) return rows.length;
      while (at >= leaves) {
        at = nodes.get(at).first;
        while (nodes.get(at).high < lower) at++;
      }
      int i = nodes.get(at).first;
      while (unsigned(cells[rows[i]]) < lower) i++;
      return i;
    }
  }

  final String[] dict;
  final HashMap<String, Integer> tables = new HashMap<>();
  final HashMap<String, Column> columns = new HashMap<>();
  final int[] sizes = new int[TABLES];

  MiniSql(Reader r) {
    check(r.number(Integer.MAX_VALUE) == 0x314c5153);
    dict = new String[r.number(100000)];
    for (int i = 0; i < dict.length; i++) {
      dict[i] = r.text();
      check(i == 0 || dict[i - 1].compareTo(dict[i]) < 0);
    }
    int nt = r.number(TABLES);
    check(nt > 0);
    for (int t = 0; t < nt; t++) {
      check(tables.put(r.name(), t) == null);
      int rows = r.number(1000000), count = r.number(32);
      check(rows > 0 && count > 0 && columns.size() + count <= 64);
      sizes[t] = rows;
      for (int j = 0; j < count; j++) {
        String name = r.name();
        check(!columns.containsKey(name));
        columns.put(name, new Column(r, t, rows, dict.length));
      }
    }
  }

  static boolean alpha(char c) {
    return c == '_' || c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z';
  }

  static boolean digit(char c) {
    return c >= '0' && c <= '9';
  }

  enum Agg {
    KEY,
    SUM,
    AVG,
    COUNT
  }

  static final class Op {
    final String op, name;
    final long value;
    Column col;

    Op(String op, String name, long value) {
      this.op = op;
      this.name = name;
      this.value = value;
    }
  }

  static final class Field {
    String alias;
    Agg agg = Agg.KEY;
    final ArrayList<Op> code = new ArrayList<>();
    boolean text;

    void emit(Op op) {
      check(code.size() < 64);
      code.add(op);
    }
  }

  record Pair(String left, String right) {}

  record Link(String name, ArrayList<Pair> keys) {}

  record Predicate(String name, String op, String literal, long value) {}

  record Order(int field, boolean desc) {}

  static final class Query {
    final String sql;
    int pos;
    String tok;
    final ArrayList<Field> fields = new ArrayList<>();
    final ArrayList<Link> joins = new ArrayList<>();
    final ArrayList<Predicate> filters = new ArrayList<>();
    final ArrayList<Integer> groups = new ArrayList<>();
    final ArrayList<Order> order = new ArrayList<>();
    final HashMap<String, Integer> aliases = new HashMap<>();
    String base;
    int limit = 1000000;

    void step() {
      int n = sql.length();
      while (pos < n && " \t\r\n".indexOf(sql.charAt(pos)) >= 0) pos++;
      if (pos == n) {
        tok = "";
        return;
      }
      int start = pos;
      char c = sql.charAt(pos++);
      if (alpha(c)) {
        while (pos < n && (alpha(sql.charAt(pos)) || digit(sql.charAt(pos)))) pos++;
      } else if (digit(c)) {
        while (pos < n && digit(sql.charAt(pos))) pos++;
      } else if (c == '\'') {
        int end = sql.indexOf('\'', pos);
        check(end >= 0);
        pos = end + 1;
      } else if ((c == '<' || c == '>') && pos < n && sql.charAt(pos) == '=') pos++;
      tok = sql.substring(start, pos);
      if (alpha(c)) tok = tok.toLowerCase(Locale.ROOT);
    }

    boolean eat(String s) {
      if (!tok.equals(s)) return false;
      step();
      return true;
    }

    void expect(String s) {
      check(eat(s));
    }

    String name() {
      check(!tok.isEmpty() && alpha(tok.charAt(0)));
      String s = tok;
      step();
      return s;
    }

    long number() {
      check(!tok.isEmpty() && digit(tok.charAt(0)));
      long n = unsigned(Integer.parseUnsignedInt(tok));
      step();
      return n;
    }

    int alias() {
      Integer id = aliases.get(name());
      check(id != null);
      return id;
    }

    void expression(Field f, int min, int depth) {
      check(depth < 16);
      if (eat("(")) {
        expression(f, 0, depth + 1);
        expect(")");
      } else if (!tok.isEmpty() && digit(tok.charAt(0))) f.emit(new Op("literal", null, number()));
      else f.emit(new Op("column", name(), 0));
      for (; ; ) {
        String op = tok;
        int prec =
            switch (op) {
              case "+", "-" -> 1;
              case "*", "/" -> 2;
              default -> 0;
            };
        if (prec <= min) return;
        step();
        expression(f, prec, depth + 1);
        f.emit(new Op(op, null, 0));
      }
    }

    void field() {
      check(fields.size() < FIELDS);
      Field f = new Field();
      if (eat("sum")) f.agg = Agg.SUM;
      else if (eat("avg")) f.agg = Agg.AVG;
      else if (eat("count")) f.agg = Agg.COUNT;
      if (f.agg != Agg.KEY) expect("(");
      if (f.agg == Agg.COUNT) expect("*");
      else expression(f, 0, 0);
      if (f.agg != Agg.KEY) expect(")");
      if (eat("as")) f.alias = name();
      else {
        check(f.agg == Agg.KEY && f.code.size() == 1);
        f.alias = f.code.getFirst().name;
      }
      check(f.alias != null && aliases.put(f.alias, fields.size()) == null);
      fields.add(f);
    }

    Query(String sql) {
      this.sql = sql;
      step();
      expect("select");
      do {
        field();
      } while (eat(","));
      expect("from");
      base = name();
      while (eat("join")) {
        String table = name();
        expect("on");
        ArrayList<Pair> keys = new ArrayList<>();
        do {
          check(keys.size() < 2);
          String a = name();
          expect("=");
          keys.add(new Pair(a, name()));
        } while (eat("and"));
        joins.add(new Link(table, keys));
      }
      if (eat("where")) {
        do {
          String name = name(), op = tok;
          switch (op) {
            case "=", "<", "<=", ">", ">=", "like" -> step();
            default -> throw new IllegalArgumentException();
          }
          if (tok.startsWith("'")) {
            filters.add(new Predicate(name, op, tok.substring(1, tok.length() - 1), 0));
            step();
          } else filters.add(new Predicate(name, op, null, number()));
        } while (eat("and"));
      }
      if (eat("group")) {
        expect("by");
        do {
          groups.add(alias());
        } while (eat(","));
      }
      if (eat("order")) {
        expect("by");
        do {
          int k = alias();
          check(fields.get(k).agg != Agg.AVG);
          boolean desc = eat("desc");
          if (!desc) eat("asc");
          order.add(new Order(k, desc));
        } while (eat(","));
      }
      if (eat("limit")) limit = (int) Math.min(number(), 1000000);
      eat(";");
      check(tok.isEmpty());
    }
  }

  record Filter(Column col, String op, long value, String part) {
    boolean matches(long x, String[] dict) {
      return switch (op) {
        case "=" -> x == value;
        case "<" -> x < value;
        case "<=" -> x <= value;
        case ">" -> x > value;
        case ">=" -> x >= value;
        case "like" -> dict[(int) x].contains(part);
        default -> throw new IllegalArgumentException();
      };
    }
  }

  static final class Scan {
    final int table;
    int first, after;
    Column index;
    final ArrayList<Filter> filters = new ArrayList<>();

    Scan(int table, int rows) {
      this.table = table;
      after = rows;
    }
  }

  static int bucket(int hash, int mask) {
    int z = hash * 0x9e3779b1;
    return (z ^ (z >>> 16)) & mask;
  }

  static final class Batch {
    int n;
    final int[] active = new int[WIDTH];
    final int[][] rows = new int[TABLES][WIDTH];
    final long[][] stack = new long[FIELDS][WIDTH], results = new long[FIELDS][WIDTH];

    void scan(String[] dict, Scan s, int start) {
      n = Math.min(WIDTH, s.after - start);
      int[] ids = rows[s.table];
      for (int i = 0; i < n; i++) {
        active[i] = i;
        ids[i] = s.index == null ? start + i : s.index.rows[start + i];
      }
      for (Filter f : s.filters) {
        int keep = 0;
        for (int i = 0; i < n; i++) {
          int lane = active[i];
          if (f.matches(unsigned(f.col.cells[ids[lane]]), dict)) active[keep++] = lane;
        }
        n = keep;
      }
    }

    void evaluate(int k, Field f) {
      int top = 0;
      for (Op op : f.code) {
        if (op.col != null) {
          int[] ids = rows[op.col.table], values = op.col.cells;
          long[] dst = stack[top++];
          for (int i = 0; i < n; i++) dst[i] = unsigned(values[ids[active[i]]]);
        } else if (op.op.equals("literal")) Arrays.fill(stack[top++], 0, n, op.value);
        else {
          long[] y = stack[--top], x = stack[top - 1];
          switch (op.op) {
            case "+" -> {
              for (int i = 0; i < n; i++) x[i] += y[i];
            }
            case "-" -> {
              for (int i = 0; i < n; i++) x[i] -= y[i];
            }
            case "*" -> {
              for (int i = 0; i < n; i++) x[i] *= y[i];
            }
            case "/" -> {
              for (int i = 0; i < n; i++) {
                check(y[i] != 0);
                x[i] /= y[i];
              }
            }
          }
        }
      }
      if (f.agg != Agg.COUNT) System.arraycopy(stack[0], 0, results[k], 0, n);
    }
  }

  static final class Join {
    final int table;
    final Column[] build = new Column[2], probe = new Column[2];
    int[] slots;

    Join(int table) {
      this.table = table;
    }

    int locate(int a, int b) {
      int mask = slots.length - 1;
      int pos = bucket(build[1] == null ? a : a * 65599 ^ b, mask);
      while (slots[pos] != 0) {
        int row = slots[pos] - 1;
        if (a == build[0].cells[row] && (build[1] == null || b == build[1].cells[row])) break;
        pos = (pos + 1) & mask;
      }
      return pos;
    }

    void buildTable(MiniSql db, Scan s, Batch b) {
      int capacity = 2;
      while (capacity < 2 * db.sizes[table]) capacity *= 2;
      slots = new int[capacity];
      for (int start = s.first; start < s.after; start += WIDTH) {
        b.scan(db.dict, s, start);
        for (int i = 0; i < b.n; i++) {
          int row = b.rows[table][b.active[i]];
          int pos = locate(build[0].cells[row], build[1] == null ? 0 : build[1].cells[row]);
          check(slots[pos] == 0);
          slots[pos] = row + 1;
        }
      }
    }

    void apply(Batch b) {
      Column left = probe[0], right = probe[1];
      int keep = 0;
      for (int i = 0; i < b.n; i++) {
        int lane = b.active[i];
        int x = left.cells[b.rows[left.table][lane]];
        int y = right == null ? 0 : right.cells[b.rows[right.table][lane]];
        int id = slots[locate(x, y)];
        if (id != 0) {
          b.rows[table][lane] = id - 1;
          b.active[keep++] = lane;
        }
      }
      b.n = keep;
    }
  }

  final class Plan {
    final Query q;
    final int base;
    final Scan[] scans = new Scan[TABLES];
    final ArrayList<Join> joins = new ArrayList<>();
    final int[] keys;

    Plan(Query q) {
      this.q = q;
      base = addTable(q.base);
      for (Link link : q.joins) bindJoin(link);
      for (Predicate p : q.filters) bindFilter(p);
      for (Field f : q.fields) bindField(f);
      boolean[] grouped = new boolean[FIELDS];
      keys = new int[q.groups.size()];
      for (int i = 0; i < keys.length; i++) {
        int k = q.groups.get(i);
        check(!grouped[k]);
        grouped[k] = true;
        keys[i] = k;
      }
      for (int i = 0; i < q.fields.size(); i++)
        check(grouped[i] == (q.fields.get(i).agg == Agg.KEY));
    }

    int addTable(String name) {
      Integer t = tables.get(name);
      check(t != null && scans[t] == null);
      scans[t] = new Scan(t, sizes[t]);
      return t;
    }

    void bindJoin(Link link) {
      Join j = new Join(addTable(link.name));
      int k = 0;
      for (Pair pair : link.keys) {
        Column a = columns.get(pair.left), b = columns.get(pair.right);
        check(a != null && b != null);
        if (b.table == j.table) {
          Column tmp = b;
          b = a;
          a = tmp;
        }
        check(
            a.table == j.table
                && b.table != j.table
                && scans[b.table] != null
                && (a.kind == 1) == (b.kind == 1));
        j.build[k] = a;
        j.probe[k] = b;
        k++;
      }
      joins.add(j);
    }

    void bindFilter(Predicate p) {
      Column c = columns.get(p.name);
      check(c != null && scans[c.table] != null && (c.kind == 1) == (p.literal != null));
      Scan s = scans[c.table];
      long value = p.value;
      String part = null;
      if (c.kind == 1) {
        String text = p.literal;
        if (p.op.equals("like")) {
          check(text.length() >= 2 && text.startsWith("%") && text.endsWith("%"));
          part = text.substring(1, text.length() - 1);
          check(!part.contains("%") && !part.contains("_"));
        } else {
          check(p.op.equals("="));
          value = 0;
          while (value < dict.length && !dict[(int) value].equals(text)) value++;
        }
      } else check(!p.op.equals("like"));
      if (c.kind != 2 || s.index != null && s.index != c) {
        s.filters.add(new Filter(c, p.op, value, part));
        return;
      }
      s.index = c;
      switch (p.op) {
        case "=", ">", ">=" ->
            s.first = Math.max(s.first, c.seek(value + (p.op.equals(">") ? 1 : 0)));
      }
      switch (p.op) {
        case "=", "<", "<=" ->
            s.after = Math.min(s.after, c.seek(value + (p.op.equals("<") ? 0 : 1)));
      }
    }

    // Conservatively bound every intermediate result before running any rows.
    void bindField(Field f) {
      if (f.agg == Agg.COUNT) return;
      long[] bounds = new long[FIELDS];
      int top = 0;
      for (Op op : f.code) {
        if (op.name != null || op.op.equals("literal")) {
          check(top < FIELDS);
          if (op.name == null) bounds[top++] = op.value;
          else {
            Column c = columns.get(op.name);
            check(c != null && scans[c.table] != null);
            if (c.kind == 1) {
              check(f.agg == Agg.KEY && f.code.size() == 1);
              f.text = true;
            }
            bounds[top++] = c.high;
            op.col = c;
          }
        } else {
          check(top >= 2);
          long b = bounds[--top], a = bounds[top - 1];
          switch (op.op) {
            case "*" -> {
              check(b == 0 || a <= Long.MAX_VALUE / b);
              bounds[top - 1] = a * b;
            }
            case "+", "-" -> {
              check(a <= Long.MAX_VALUE - b);
              bounds[top - 1] = a + b;
            }
          }
        }
      }
      check(top == 1 && (f.agg == Agg.KEY || bounds[0] <= Long.MAX_VALUE / sizes[base]));
    }

    void execute(Batch b, StringBuilder out) {
      for (Join j : joins) j.buildTable(MiniSql.this, scans[j.table], b);
      Groups g = new Groups(this);
      Scan s = scans[base];
      for (int start = s.first; start < s.after; start += WIDTH) {
        b.scan(dict, s, start);
        for (Join j : joins) j.apply(b);
        if (b.n == 0) continue;
        for (int i = 0; i < q.fields.size(); i++) b.evaluate(i, q.fields.get(i));
        g.aggregate(b);
      }
      g.render(out);
    }
  }

  static final class Group {
    final int hash;
    int count;
    final long[] values = new long[FIELDS];

    Group(int hash) {
      this.hash = hash;
    }
  }

  final class Groups {
    final Plan plan;
    final Query q;
    final ArrayList<Group> rows = new ArrayList<>();
    int[] slots = new int[16];

    Groups(Plan plan) {
      this.plan = plan;
      q = plan.q;
      if (plan.keys.length == 0) {
        rows.add(new Group(0));
        slots[0] = 1;
      }
    }

    void grow() {
      slots = new int[slots.length * 2];
      int mask = slots.length - 1;
      for (int i = 0; i < rows.size(); i++) {
        int pos = bucket(rows.get(i).hash, mask);
        while (slots[pos] != 0) pos = (pos + 1) & mask;
        slots[pos] = i + 1;
      }
    }

    Group lookup(Batch b, int i) {
      if (rows.size() * 2 >= slots.length) grow();
      int h = 0;
      for (int k : plan.keys) h = h * 65599 ^ (int) b.results[k][i];
      int mask = slots.length - 1, pos = bucket(h, mask);
      while (slots[pos] != 0) {
        Group g = rows.get(slots[pos] - 1);
        boolean equal = true;
        for (int k : plan.keys)
          if (g.values[k] != b.results[k][i]) {
            equal = false;
            break;
          }
        if (equal) return g;
        pos = (pos + 1) & mask;
      }
      Group g = new Group(h);
      rows.add(g);
      for (int k : plan.keys) g.values[k] = b.results[k][i];
      slots[pos] = rows.size();
      return g;
    }

    void aggregate(Batch b) {
      for (int i = 0; i < b.n; i++) {
        Group g = lookup(b, i);
        g.count++;
        for (int k = 0; k < q.fields.size(); k++) {
          switch (q.fields.get(k).agg) {
            case COUNT -> g.values[k] = g.count;
            case SUM, AVG -> g.values[k] += b.results[k][i];
          }
        }
      }
    }

    boolean before(int a, int b) {
      for (Order o : q.order) {
        long x = rows.get(a).values[o.field], y = rows.get(b).values[o.field];
        if (x != y) return o.desc ? x > y : x < y;
      }
      return a < b;
    }

    void sift(int[] heap, int n) {
      int i = 0;
      while (i * 2 + 1 < n) {
        int k = i * 2 + 1;
        if (k + 1 < n && before(heap[k], heap[k + 1])) k++;
        if (!before(heap[i], heap[k])) break;
        int tmp = heap[i];
        heap[i] = heap[k];
        heap[k] = tmp;
        i = k;
      }
    }

    // Worst retained row at the root; drain in place.
    int[] top() {
      int[] heap = new int[Math.min(rows.size(), q.limit)];
      if (heap.length == 0) return heap;
      for (int i = 0; i < rows.size(); i++) {
        if (i < heap.length) {
          int j = i;
          while (j > 0 && before(heap[(j - 1) / 2], i)) {
            heap[j] = heap[(j - 1) / 2];
            j = (j - 1) / 2;
          }
          heap[j] = i;
        } else if (before(i, heap[0])) {
          heap[0] = i;
          sift(heap, heap.length);
        }
      }
      for (int n = heap.length - 1; n > 0; n--) {
        int tmp = heap[n];
        heap[n] = heap[0];
        heap[0] = tmp;
        sift(heap, n);
      }
      return heap;
    }

    void render(StringBuilder out) {
      for (int id : top()) {
        Group g = rows.get(id);
        for (int k = 0; k < q.fields.size(); k++) {
          if (k != 0) out.append('|');
          Field f = q.fields.get(k);
          long x = g.values[k];
          if (g.count == 0 && f.agg != Agg.COUNT) out.append("NULL");
          else if (f.text) out.append(dict[(int) x]);
          else if (f.agg == Agg.AVG) {
            double scaled = (double) x / g.count * 10000.0 + 0.5;
            check(x >= 0 && scaled < Long.MAX_VALUE);
            long v = (long) scaled;
            out.append(v / 10000).append('.');
            for (int d = 1000; d > 0; d /= 10) out.append((char) ('0' + v / d % 10));
          } else out.append(x);
        }
        out.append('\n');
      }
      out.append('\n');
    }
  }

  static byte[] run(String mode, byte[] data) {
    check(mode.equals("query"));
    Reader r = new Reader(data);
    MiniSql db = new MiniSql(r);
    int queries = r.number(64);
    check(queries > 0);
    Batch batch = new Batch();
    StringBuilder out = new StringBuilder();
    for (int i = 0; i < queries; i++) {
      Query q = new Query(r.text());
      Plan plan = db.new Plan(q);
      plan.execute(batch, out);
    }
    check(!r.input.hasRemaining());
    return out.toString().getBytes(StandardCharsets.US_ASCII);
  }
}
