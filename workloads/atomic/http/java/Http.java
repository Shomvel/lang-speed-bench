import java.io.IOException;
import java.net.*;
import java.nio.ByteBuffer;
import java.nio.channels.*;

final class Http {
  static final int BAD = 0, MISSING = 1, PLAIN = 2, JSON = 3, HEALTH = 4, STOP = 5, CLOSE = 8;
  static final String[] LENGTH = {"11", "9", "13", "27", "2", "2"};
  static final String[] BODY = {"Bad Request", "Not Found", "Hello, World!", "", "OK", "OK"};
  final ByteBuffer input = ByteBuffer.allocate(8192), output = ByteBuffer.allocate(4096);
  final byte[] data = input.array();
  int scan;
  boolean writing, close, stop;
  SocketChannel socket;

  boolean matches(int start, int end, String s, boolean fold) {
    if (end - start != s.length()) return false;
    for (int i = 0; i < s.length(); i++) {
      int c = data[start + i];
      if (fold && c >= 'A' && c <= 'Z') c += 32;
      if (c != s.charAt(i)) return false;
    }
    return true;
  }

  static boolean space(int c) {
    return c == 32 || c == 9;
  }

  static boolean token(int c) {
    return c >= 'a' && c <= 'z'
        || c >= 'A' && c <= 'Z'
        || c >= '0' && c <= '9'
        || "!#$%&'*+-.^_\u0060|~".indexOf(c) >= 0;
  }

  int headerLen(int start, int limit) {
    for (int i = start + scan; i < limit; i++) {
      if (data[i] == 13 && i + 1 < limit && data[i + 1] != 10) return -1;
      if (data[i] == 10) {
        if (i == start || data[i - 1] != 13) return -1;
        if (i >= start + 3 && data[i - 2] == 10 && data[i - 3] == 13) return i + 1;
      }
    }
    return 0;
  }

  int parseRequest(int start, int end) {
    if (end - start < 5 || !matches(start, start + 5, "GET /", false)) return BAD;
    int p = start + 5;
    while (p < end && data[p] != 32) {
      int c = data[p++];
      if (c < 33 || c > 126 || c == '#') return BAD;
    }
    int pathEnd = p;
    if (end - p < 13 || !matches(p, p + 11, " HTTP/1.1\r\n", false)) return BAD;
    p += 11;
    boolean host = false, length = false;
    int flags = 0;

    while (p < end - 2) {
      int name = p;
      while (p < end && token(data[p])) p++;
      if (p == name || p == end || data[p] != ':') return BAD;
      int colon = p++, left = p;
      while (p < end && data[p] != 13) {
        int c = data[p++] & 255;
        if (c < 32 && c != 9 || c == 127) return BAD;
      }
      int right = p;
      p += 2;
      while (left < right && space(data[left])) left++;
      while (right > left && space(data[right - 1])) right--;
      if (matches(name, colon, "host", true)) {
        if (host || left == right) return BAD;
        host = true;
      } else if (matches(name, colon, "transfer-encoding", true)) return BAD;
      else if (matches(name, colon, "content-length", true)) {
        if (length || left == right) return BAD;
        for (int i = left; i < right; i++) if (data[i] != '0') return BAD;
        length = true;
      } else if (matches(name, colon, "connection", true)) {
        while (flags == 0 && left < right) {
          int comma = left;
          while (comma < right && data[comma] != ',') comma++;
          int last = comma;
          while (left < last && space(data[left])) left++;
          while (last > left && space(data[last - 1])) last--;
          if (matches(left, last, "close", true)) flags = CLOSE;
          left = comma + 1;
        }
      }
    }

    if (!host || p != end - 2) return BAD;
    if (matches(start + 4, pathEnd, "/plaintext", false)) return PLAIN | flags;
    if (matches(start + 4, pathEnd, "/json", false)) return JSON | flags;
    if (matches(start + 4, pathEnd, "/health", false)) return HEALTH | flags;
    if (matches(start + 4, pathEnd, "/__stop", false)) return STOP | CLOSE;
    return MISSING | flags;
  }

  void append(String s) {
    for (int i = 0; i < s.length(); i++) output.put((byte) s.charAt(i));
  }

  void quote(String s) {
    output.put((byte) '"');
    for (int i = 0; i < s.length(); i++) {
      char c = s.charAt(i);
      if (c == '"' || c == '\\') output.put((byte) '\\');
      output.put((byte) c);
    }
    output.put((byte) '"');
  }

  void response(int request) {
    int route = request & 7;
    close = (request & CLOSE) != 0 || route == BAD;
    stop = route == STOP;
    append(
        route == BAD
            ? "HTTP/1.1 400 Bad Request\r\n"
            : route == MISSING ? "HTTP/1.1 404 Not Found\r\n" : "HTTP/1.1 200 OK\r\n");
    append(route == JSON ? "Content-Type: application/json\r\n" : "Content-Type: text/plain\r\n");
    append("Content-Length: ");
    append(LENGTH[route]);
    append(close ? "\r\nConnection: close\r\n\r\n" : "\r\nConnection: keep-alive\r\n\r\n");
    if (route == JSON) {
      append("{");
      quote("message");
      append(":");
      quote("Hello, World!");
      append("}");
    } else append(BODY[route]);
  }

  void batch() {
    output.clear();
    int used = input.position(), start = 0;
    for (int n = 0; n < 16 && !close; n++) {
      int end = headerLen(start, used);
      scan = 0;
      if (end < 0 || end == 0 && used - start == data.length) {
        response(BAD);
        break;
      }
      if (end == 0) {
        scan = Math.max(0, used - start - 1);
        break;
      }
      response(parseRequest(start, end));
      start = end;
    }
    if (start > 0) input.flip().position(start).compact();
    output.flip();
  }

  boolean service(SelectionKey key) throws IOException {
    if (!writing && socket.read(input) < 0) return false;
    while (true) {
      if (!writing) batch();
      if (!output.hasRemaining()) {
        key.interestOps(SelectionKey.OP_READ);
        return true;
      }
      while (output.hasRemaining()) {
        if (socket.write(output) == 0) {
          writing = true;
          key.interestOps(SelectionKey.OP_WRITE);
          return true;
        }
      }
      writing = false;
      if (close) return false;
    }
  }

  static void serve(String port) throws IOException {
    int number = Integer.parseInt(port);
    Driver.require(number > 0 && number <= 65535 && port.charAt(0) != '+');
    Http[] slots = new Http[128];
    for (int i = 0; i < slots.length; i++) slots[i] = new Http();
    try (Selector poll = Selector.open();
        ServerSocketChannel server = ServerSocketChannel.open(StandardProtocolFamily.INET)) {
      server.configureBlocking(false);
      server.setOption(StandardSocketOptions.SO_REUSEPORT, true);
      server.setOption(StandardSocketOptions.SO_REUSEADDR, true);
      server.bind(new InetSocketAddress("127.0.0.1", number), 128);
      server.register(poll, SelectionKey.OP_ACCEPT);
      while (true) {
        poll.select();
        var it = poll.selectedKeys().iterator();
        while (it.hasNext()) {
          SelectionKey key = it.next();
          it.remove();
          if (key.isAcceptable()) {
            SocketChannel socket;
            while ((socket = server.accept()) != null) {
              int i = 0;
              while (i < slots.length && slots[i].socket != null) i++;
              if (i == slots.length) {
                socket.close();
                continue;
              }
              Http slot = slots[i];
              slot.socket = socket;
              socket.configureBlocking(false);
              socket.setOption(StandardSocketOptions.TCP_NODELAY, true);
              socket.register(poll, SelectionKey.OP_READ, slot);
            }
            continue;
          }
          Http slot = (Http) key.attachment();
          try {
            if (slot.service(key)) continue;
            if (slot.stop) {
              slot.socket.close();
              return;
            }
          } catch (IOException disconnected) {
            // A peer reset only releases its own slot.
          }
          slot.socket.close();
          slot.socket = null;
          slot.scan = 0;
          slot.input.clear();
          slot.output.clear();
          slot.close = slot.stop = slot.writing = false;
        }
      }
    }
  }
}
