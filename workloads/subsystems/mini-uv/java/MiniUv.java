import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.PriorityQueue;

final class MiniUv {
  record Version(int major, int minor, int patch) implements Comparable<Version> {
    public int compareTo(Version o) {
      if (major != o.major) return Integer.compare(major, o.major);
      if (minor != o.minor) return Integer.compare(minor, o.minor);
      return Integer.compare(patch, o.patch);
    }

    Version after(int part) {
      return switch (part) {
        case 0 -> new Version(major + 1, 0, 0);
        case 1 -> new Version(major, minor + 1, 0);
        default -> new Version(major, minor, patch + 1);
      };
    }
  }

  record Parsed(Version version, int count) {
    static Parsed parse(String s) {
      int[] fields = new int[3];
      int n = 0;
      for (int start = 0; ; ) {
        int end = s.indexOf('.', start);
        if (end < 0) end = s.length();
        Driver.require(
            n < 3
                && end > start
                && end - start <= 8
                && (end - start == 1 || s.charAt(start) != '0'));
        for (int i = start; i < end; i++) {
          int d = s.charAt(i) - '0';
          Driver.require(d >= 0 && d <= 9);
          fields[n] = fields[n] * 10 + d;
        }
        n++;
        if (end == s.length()) break;
        start = end + 1;
      }
      return new Parsed(new Version(fields[0], fields[1], fields[2]), n);
    }

    static Version release(String s) {
      Parsed v = parse(s);
      Driver.require(v.count == 3);
      return v.version;
    }
  }

  static final class Interval {
    Version lo = new Version(0, 0, 0), hi = new Version(100000000, 0, 0);

    void lower(Version v) {
      if (v.compareTo(lo) > 0) lo = v;
    }

    void upper(Version v) {
      if (v.compareTo(hi) < 0) hi = v;
    }

    boolean contains(Version v) {
      return lo.compareTo(v) <= 0 && v.compareTo(hi) < 0;
    }

    Interval(String req) {
      if (req.equals("*")) return;
      for (int start = 0; ; ) {
        int end = req.indexOf(',', start);
        if (end < 0) end = req.length();
        int i = start;
        while (i < end && (req.charAt(i) < '0' || req.charAt(i) > '9')) i++;
        Parsed parsed = Parsed.parse(req.substring(i, end));
        int n = parsed.count;
        Version v = parsed.version;
        switch (req.substring(start, i)) {
          case "", "^" -> {
            lower(v);
            upper(v.after(v.major != 0 || n == 1 ? 0 : v.minor != 0 || n == 2 ? 1 : 2));
          }
          case "~" -> {
            lower(v);
            upper(v.after(n == 1 ? 0 : 1));
          }
          case "=" -> {
            lower(v);
            upper(v.after(n - 1));
          }
          case ">" -> lower(v.after(n - 1));
          case ">=" -> lower(v);
          case "<=" -> upper(v.after(n - 1));
          case "<" -> upper(v);
          default -> throw new IllegalArgumentException();
        }
        if (end == req.length()) break;
        start = end + 1;
      }
    }
  }

  record Span(int start, int end) {}

  record Package(String name, int start, int end) {
    long universe() {
      return (2L << (end - start)) - 1;
    }
  }

  record Release(String text, Version version, Span deps) {}

  record Project(String name, String version, Span deps) {}

  static final class Edge {
    final String name, req;
    int pkg;
    long allowed;

    Edge(String name, String req) {
      this.name = name;
      this.req = req;
    }
  }

  final String src;
  int pos;
  final ArrayList<Package> packages;
  final ArrayList<Release> releases;
  final ArrayList<Edge> edges;
  final ArrayList<Project> projects = new ArrayList<>();

  boolean eat(char c) {
    if (pos >= src.length() || src.charAt(pos) != c) return false;
    pos++;
    return true;
  }

  void expect(char c) {
    Driver.require(eat(c));
  }

  String token(boolean name) {
    expect('"');
    int start = pos;
    while (pos < src.length() && src.charAt(pos) != '"') {
      char c = src.charAt(pos++);
      if (name)
        Driver.require(
            c >= 'a' && c <= 'z'
                || c >= 'A' && c <= 'Z'
                || c >= '0' && c <= '9'
                || c == '-'
                || c == '_');
      else Driver.require(c >= 33 && c <= 126 && c != '\\');
    }
    Driver.require(pos > start);
    String s = src.substring(start, pos);
    expect('"');
    return s;
  }

  Span deps(String owner) {
    int start = edges.size();
    expect('[');
    String before = "";
    while (!eat(']')) {
      if (edges.size() != start) expect(',');
      expect('[');
      String name = token(true);
      Driver.require(!name.equals(owner) && name.compareTo(before) > 0);
      expect(',');
      String req = token(false);
      expect(']');
      edges.add(new Edge(name, req));
      before = name;
    }
    return new Span(start, edges.size());
  }

  void readPackage() {
    expect('[');
    String owner = token(true);
    Driver.require(packages.isEmpty() || packages.getLast().name.compareTo(owner) < 0);
    expect(',');
    expect('[');
    int start = releases.size();
    while (!eat(']')) {
      int count = releases.size() - start;
      Driver.require(count < 62);
      if (count > 0) expect(',');
      expect('[');
      String text = token(false);
      Version version = Parsed.release(text);
      Driver.require(count == 0 || releases.getLast().version.compareTo(version) < 0);
      expect(',');
      Span targets = deps(owner);
      expect(']');
      releases.add(new Release(text, version, targets));
    }
    expect(']');
    Driver.require(releases.size() > start);
    packages.add(new Package(owner, start, releases.size()));
  }

  MiniUv(byte[] data) {
    src = new String(data, StandardCharsets.ISO_8859_1);
    int budget = Math.min(data.length, 24 << 20);
    packages = new ArrayList<>(budget / 512);
    releases = new ArrayList<>(budget / 96);
    edges = new ArrayList<>(budget / 24);
    expect('[');
    expect('[');
    while (!eat(']')) {
      if (!packages.isEmpty()) expect(',');
      readPackage();
    }
    expect(',');
    expect('[');
    while (!eat(']')) {
      if (!projects.isEmpty()) expect(',');
      expect('[');
      String name = token(true);
      expect(',');
      String text = token(false);
      Parsed.release(text);
      expect(',');
      projects.add(new Project(name, text, deps("")));
      expect(']');
    }
    expect(']');
    Driver.require(pos == src.length() && !packages.isEmpty() && !projects.isEmpty());
    for (Edge e : edges) {
      int low = 0, high = packages.size();
      while (low < high) {
        int mid = (low + high) >>> 1;
        if (packages.get(mid).name.compareTo(e.name) < 0) low = mid + 1;
        else high = mid;
      }
      Driver.require(low < packages.size() && packages.get(low).name.equals(e.name));
      Package p = packages.get(low);
      e.pkg = low;
      Interval interval = new Interval(e.req);
      for (int j = p.start; j < p.end; j++) {
        if (interval.contains(releases.get(j).version)) e.allowed |= 2L << (j - p.start);
      }
    }
  }

  record Term(int pkg, long mask) {}

  record Change(int pkg, int previous, long before, int cause, int level) {}

  record Link(int clause, int previous) {}

  final class Solver {
    final int n = packages.size();
    final long[] domain = new long[n], expanded = new long[n];
    final int[] latest = new int[n], heads = new int[n];
    final boolean[] seen = new boolean[n];
    final ArrayList<Integer> touched = new ArrayList<>(), pending = new ArrayList<>();
    final ArrayList<Change> history = new ArrayList<>();
    final ArrayList<Span> clauses = new ArrayList<>();
    final ArrayList<Term> terms = new ArrayList<>();
    final ArrayList<Link> links = new ArrayList<>();
    int level;

    Solver() {
      Arrays.fill(latest, -1);
      Arrays.fill(heads, -1);
      for (int i = 0; i < n; i++) domain[i] = packages.get(i).universe();
    }

    void add(Term... inputs) {
      int id = clauses.size(), start = terms.size();
      for (Term t : inputs) {
        if (t.mask == packages.get(t.pkg).universe()) continue;
        links.add(new Link(id, heads[t.pkg]));
        heads[t.pkg] = terms.size();
        terms.add(t);
      }
      clauses.add(new Span(start, terms.size()));
      pending.add(id);
    }

    void assign(int p, long mask, int cause) {
      if (!seen[p]) {
        touched.add(p);
        seen[p] = true;
      }
      history.add(new Change(p, latest[p], domain[p], cause, level));
      latest[p] = history.size() - 1;
      domain[p] = mask;
      for (int i = heads[p]; i >= 0; i = links.get(i).previous) pending.add(links.get(i).clause);
    }

    boolean propagate(int id) {
      Span clause = clauses.get(id);
      Term unit = null;
      for (int i = clause.start; i < clause.end; i++) {
        Term t = terms.get(i);
        long m = domain[t.pkg];
        if ((m & t.mask) == 0) return true;
        if ((m & ~t.mask) != 0) {
          if (unit != null) return true;
          unit = t;
        }
      }
      if (unit == null) return false;
      assign(unit.pkg, domain[unit.pkg] & ~unit.mask, id);
      return true;
    }

    void backtrack(int target) {
      while (!history.isEmpty() && history.getLast().level > target) {
        Change c = history.removeLast();
        domain[c.pkg] = c.before;
        latest[c.pkg] = c.previous;
      }
      level = target;
      pending.clear();
      pending.ensureCapacity(clauses.size());
      for (int i = 0; i < clauses.size(); i++) pending.add(i);
    }

    void derive(ArrayList<Term> conflict, int pivot, int cause) {
      Span span = clauses.get(cause);
      boolean found = false;
      for (int i = span.start; i < span.end; i++) {
        Term t = terms.get(i);
        found |= t.pkg == pivot;
        int j = 0;
        while (j < conflict.size() && conflict.get(j).pkg != t.pkg) j++;
        if (j == conflict.size()) conflict.add(t);
        else {
          long old = conflict.get(j).mask;
          conflict.set(j, new Term(t.pkg, t.pkg == pivot ? old | t.mask : old & t.mask));
        }
      }
      Driver.require(found);
      conflict.removeIf(t -> t.mask == packages.get(t.pkg).universe());
    }

    boolean resolve(int id) {
      Span clause = clauses.get(id);
      ArrayList<Term> conflict = new ArrayList<>(terms.subList(clause.start, clause.end));
      boolean derived = false;
      while (!conflict.isEmpty()) {
        int pivot = -1, last = -1, previous = 0;
        for (Term t : conflict) {
          // Find the first assignment making this term true.
          int i = latest[t.pkg];
          while (i >= 0 && (history.get(i).before & ~t.mask) == 0) i = history.get(i).previous;
          Driver.require(i >= 0);
          if (i > last) {
            if (last >= 0) previous = Math.max(previous, history.get(last).level);
            last = i;
            pivot = t.pkg;
          } else previous = Math.max(previous, history.get(i).level);
        }
        Change c = history.get(last);
        if (previous < c.level) {
          backtrack(previous);
          if (derived) add(conflict.toArray(Term[]::new));
          return true;
        }
        Driver.require(c.cause >= 0);
        derive(conflict, pivot, c.cause);
        derived = true;
      }
      return false;
    }

    Term forbid(Edge e) {
      return new Term(e.pkg, packages.get(e.pkg).universe() ^ e.allowed);
    }

    int highest(int p) {
      return 62 - Long.numberOfLeadingZeros(domain[p]);
    }

    boolean solve(Span roots) {
      for (int i = roots.start; i < roots.end; i++) add(forbid(edges.get(i)));
      for (; ; ) {
        while (!pending.isEmpty()) {
          int id = pending.removeLast();
          if (!propagate(id) && !resolve(id)) return false;
        }
        int p = n;
        for (int q : touched) {
          long m = domain[q];
          if ((m & 1) == 0 && ((m & (m - 1)) != 0 || (expanded[q] & m) == 0)) p = Math.min(p, q);
        }
        if (p == n) return true;
        int version = highest(p);
        long bit = 2L << version;
        if (domain[p] != bit) {
          level++;
          assign(p, bit, -1);
        }
        if ((expanded[p] & bit) != 0) continue;
        expanded[p] |= bit;
        Span deps = releases.get(packages.get(p).start + version).deps;
        for (int i = deps.start; i < deps.end; i++) add(new Term(p, bit), forbid(edges.get(i)));
      }
    }

    record Dependent(int pkg, Dependent next) {}

    void label(StringBuilder out, int p, Release[] selected) {
      out.append(packages.get(p).name).append('@').append(selected[p].text);
    }

    void writePlan(Span roots, StringBuilder out) {
      Release[] selected = new Release[n];
      Dependent[] reverse = new Dependent[n];
      int[] waiting = new int[n];
      ArrayList<Integer> visit = new ArrayList<>();
      PriorityQueue<Integer> ready = new PriorityQueue<>();
      int count = 0;
      for (int i = roots.start; i < roots.end; i++) {
        Edge e = edges.get(i);
        Driver.require((e.allowed & domain[e.pkg]) != 0);
        visit.add(e.pkg);
      }
      while (!visit.isEmpty()) {
        int p = visit.removeLast();
        if (selected[p] != null) continue;
        long m = domain[p];
        Driver.require((m & 1) == 0 && m != 0 && (m & (m - 1)) == 0);
        selected[p] = releases.get(packages.get(p).start + highest(p));
        count++;
        Span deps = selected[p].deps;
        for (int i = deps.start; i < deps.end; i++) {
          Edge e = edges.get(i);
          int q = e.pkg;
          Driver.require((e.allowed & domain[q]) != 0);
          reverse[q] = new Dependent(p, reverse[q]);
          waiting[p]++;
          visit.add(q);
        }
        if (waiting[p] == 0) ready.add(p);
      }
      while (!ready.isEmpty()) {
        int p = ready.remove();
        count--;
        label(out, p, selected);
        Span deps = selected[p].deps;
        for (int i = deps.start; i < deps.end; i++) {
          out.append(' ');
          label(out, edges.get(i).pkg, selected);
        }
        out.append('\n');
        for (Dependent d = reverse[p]; d != null; d = d.next)
          if (--waiting[d.pkg] == 0) ready.add(d.pkg);
      }
      Driver.require(count == 0);
      out.append(".\n");
    }
  }

  static byte[] run(String mode, byte[] data) {
    Driver.require(mode.equals("resolve"));
    MiniUv db = new MiniUv(data);
    StringBuilder out = new StringBuilder();
    for (Project project : db.projects) {
      Solver solver = db.new Solver();
      out.append("# ").append(project.name).append('@').append(project.version).append('\n');
      if (solver.solve(project.deps)) solver.writePlan(project.deps, out);
      else out.append("!\n");
    }
    return out.toString().getBytes(StandardCharsets.US_ASCII);
  }
}
