#include <array>
#include <cerrno>
#include <charconv>
#include <cstdint>
#include <cstring>
#include <string_view>
#include <vector>

#include <arpa/inet.h>
#include <netinet/tcp.h>
#include <sys/epoll.h>
#include <sys/socket.h>
#include <unistd.h>

namespace {
using View = std::string_view;
enum Route { Bad, Missing, Plain, Json, Health, Stop };

struct Request {
    Route route = Bad;
    bool close = true;
};

constexpr uint8_t CHAR_TOKEN = 1;
constexpr uint8_t CHAR_TARGET = 2;
constexpr uint8_t CHAR_VALUE = 4;

constexpr std::array<uint8_t, 256> build_char_class() {
    std::array<uint8_t, 256> table{};
    table['\t'] = CHAR_VALUE;
    table[' '] = CHAR_VALUE;
    for (unsigned c = 33; c <= 126; ++c) {
        uint8_t mask = CHAR_VALUE;
        if (c != '#')
            mask |= CHAR_TARGET;
        if ((c >= '0' && c <= '9') || (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
            c == '!' || (c >= '#' && c <= '\'') || c == '*' || c == '+' || c == '-' || c == '.' ||
            c == '^' || c == '_' || c == '`' || c == '|' || c == '~') {
            mask |= CHAR_TOKEN;
        }
        table[c] = mask;
    }
    for (unsigned c = 128; c < 256; ++c)
        table[c] = CHAR_VALUE;
    return table;
}

constexpr auto CHAR_CLASS = build_char_class();

bool equal_ci(View a, View b) {
    if (a.size() != b.size())
        return false;
    for (size_t i = 0; i < a.size(); ++i) {
        unsigned char c = static_cast<unsigned char>(a[i]);
        if (c >= 'A' && c <= 'Z')
            c += 32;
        if (c != static_cast<unsigned char>(b[i]))
            return false;
    }
    return true;
}

View trim(View v) {
    while (!v.empty() && (v.front() == ' ' || v.front() == '\t'))
        v.remove_prefix(1);
    while (!v.empty() && (v.back() == ' ' || v.back() == '\t'))
        v.remove_suffix(1);
    return v;
}

// Return the end of the first header, zero for incomplete, or npos for bad framing.
size_t header_len(View input, size_t scan) {
    const char *data = input.data();
    const size_t n = input.size();
    for (size_t i = scan; i < n; ++i) {
        const unsigned char c = static_cast<unsigned char>(data[i]);
        if (c <= '\r') [[unlikely]] {
            if (c == '\r') {
                if (i + 1 < n && data[i + 1] != '\n')
                    return View::npos;
            } else if (c == '\n') {
                if (i == 0 || data[i - 1] != '\r')
                    return View::npos;
                if (i >= 3 && data[i - 2] == '\n' && data[i - 3] == '\r')
                    return i + 1;
            }
        }
    }
    return 0;
}

// header_len has already validated CRLF pairs and the final blank line.
// Scan each field up to its delimiter, validating its bytes as we go.
Request parse_request(View header) {
    if (!header.starts_with("GET /"))
        return {};
    const char *data = header.data();
    const size_t n = header.size();
    size_t pos = 5;
    while (pos < n && (CHAR_CLASS[static_cast<unsigned char>(data[pos])] & CHAR_TARGET))
        ++pos;
    auto path = header.substr(4, pos - 4);
    if (n - pos < 13 || !header.substr(pos).starts_with(" HTTP/1.1\r\n"))
        return {};
    pos += 11;
    bool host = false, length = false, close = false;
    while (pos < n - 2) {
        size_t start = pos;
        while (pos < n && (CHAR_CLASS[static_cast<unsigned char>(data[pos])] & CHAR_TOKEN))
            ++pos;
        if (pos == start || pos == n || data[pos] != ':')
            return {};
        auto name = header.substr(start, pos - start);
        start = ++pos;
        while (pos < n && (CHAR_CLASS[static_cast<unsigned char>(data[pos])] & CHAR_VALUE))
            ++pos;
        if (pos + 2 > n || data[pos] != '\r')
            return {};
        auto value = trim(header.substr(start, pos - start));
        pos += 2;
        switch (name.size()) {
        case 4:
            if (equal_ci(name, "host")) {
                if (host || value.empty())
                    return {};
                host = true;
            }
            break;
        case 10:
            if (equal_ci(name, "connection")) {
                while (!close && !value.empty()) {
                    auto comma = value.find(',');
                    if (equal_ci(trim(value.substr(0, comma)), "close"))
                        close = true;
                    if (comma == View::npos)
                        break;
                    value.remove_prefix(comma + 1);
                }
            }
            break;
        case 14:
            if (equal_ci(name, "content-length")) {
                if (length || value.empty() || value.find_first_not_of('0') != View::npos)
                    return {};
                length = true;
            }
            break;
        case 17:
            if (equal_ci(name, "transfer-encoding"))
                return {};
            break;
        default:
            break;
        }
    }
    if (!host || pos != n - 2)
        return {};
    Route route = Missing;
    switch (path.size()) {
    case 5:
        if (path == "/json")
            route = Json;
        break;
    case 7:
        if (path == "/health")
            route = Health;
        else if (path == "/__stop")
            route = Stop;
        break;
    case 10:
        if (path == "/plaintext")
            route = Plain;
        break;
    default:
        break;
    }
    return {route, close || route == Stop};
}

struct Client {
    int fd = -1;
    bool close = false, stop = false, writing = false;
    size_t used = 0, queued = 0, sent = 0, scan = 0;
    std::array<char, 8192> input;
    std::array<char, 4096> output;

    // User-provided default constructor avoids zero-initializing 12 KiB per slot.
    Client() {}

    static void put(char *&p, View s) {
        std::memcpy(p, s.data(), s.size());
        p += s.size();
    }

    template <size_t N>
    static void quote(char *&p, const char (&s)[N]) {
        *p++ = '"';
        for (size_t i = 0; i < N - 1; ++i) {
            char c = s[i];
            if (c == '"' || c == '\\')
                *p++ = '\\';
            *p++ = c;
        }
        *p++ = '"';
    }

    // 16 responses of less than 256 bytes fit in the slot without growing.
    void response(Request r) {
        close = r.close;
        stop = r.route == Stop;
        char *const start = output.data() + queued;
        char *p = start;
        if (r.route == Bad)
            put(p, "HTTP/1.1 400 Bad Request\r\n");
        else if (r.route == Missing)
            put(p, "HTTP/1.1 404 Not Found\r\n");
        else
            put(p, "HTTP/1.1 200 OK\r\n");
        put(p, r.route == Json ? "Content-Type: application/json\r\n"
                               : "Content-Type: text/plain\r\n");
        put(p, "Content-Length: ");
        put(p, r.route == Json      ? "27"
               : r.route == Plain   ? "13"
               : r.route == Bad     ? "11"
               : r.route == Missing ? "9"
                                    : "2");
        put(p, close ? "\r\nConnection: close\r\n\r\n" : "\r\nConnection: keep-alive\r\n\r\n");
        if (r.route == Json) {
            *p++ = '{';
            quote(p, "message");
            *p++ = ':';
            quote(p, "Hello, World!");
            *p++ = '}';
        } else {
            View body = r.route == Bad       ? "Bad Request"
                        : r.route == Missing ? "Not Found"
                        : r.route == Plain   ? "Hello, World!"
                                             : "OK";
            put(p, body);
        }
        queued += static_cast<size_t>(p - start);
    }

    void batch() {
        size_t consumed = 0;
        for (int i = 0; i < 16 && !close; ++i) {
            auto rest = View(input.data() + consumed, used - consumed);
            auto end = header_len(rest, scan);
            scan = 0;
            if (end == View::npos || (!end && rest.size() == input.size())) {
                response({});
                break;
            }
            if (!end) {
                scan = rest.empty() ? 0 : rest.size() - 1;
                break;
            }
            response(parse_request(rest.substr(0, end)));
            consumed += end;
        }
        used -= consumed;
        if (used && consumed)
            std::memmove(input.data(), input.data() + consumed, used);
    }

    bool service() {
        if (!writing) {
            auto n = ::recv(fd, input.data() + used, input.size() - used, 0);
            if (n < 0)
                return errno == EAGAIN || errno == EINTR;
            if (!n)
                return false;
            used += n;
        }
        while (true) {
            if (queued == 0)
                batch();
            if (queued == 0) {
                writing = false;
                return true;
            }
            while (sent < queued) {
                auto n = ::send(fd, output.data() + sent, queued - sent, MSG_NOSIGNAL);
                if (n < 0 && errno == EINTR)
                    continue;
                if (n < 0 && errno == EAGAIN) {
                    writing = true;
                    return true;
                }
                if (n <= 0)
                    return false;
                sent += n;
            }
            sent = queued = 0;
            if (close)
                return false;
        }
    }
};

struct File {
    int fd;
    ~File() {
        if (fd >= 0)
            ::close(fd);
    }
};
} // namespace

bool bench_http(std::string_view port) {
    unsigned short number = 0;
    auto result = std::from_chars(port.data(), port.data() + port.size(), number);
    if (result.ec != std::errc() || !number || result.ptr != port.data() + port.size())
        return false;
    File server{socket(AF_INET, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0)};
    File poll{epoll_create1(EPOLL_CLOEXEC)};
    int one = 1;
    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    address.sin_port = htons(number);
    if (setsockopt(server.fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one)) ||
        setsockopt(server.fd, SOL_SOCKET, SO_REUSEPORT, &one, sizeof(one)) ||
        bind(server.fd, reinterpret_cast<sockaddr *>(&address), sizeof(address)) ||
        listen(server.fd, 128))
        return false;
    auto reg = [&](int op, int fd, uint32_t index, bool writing) {
        epoll_event ev{};
        ev.events = writing ? EPOLLOUT : EPOLLIN;
        ev.data.u32 = index;
        return epoll_ctl(poll.fd, op, fd, &ev) == 0;
    };
    if (!reg(EPOLL_CTL_ADD, server.fd, 128, false))
        return false;
    std::vector<Client> clients(128);
    epoll_event events[129];
    while (true) {
        int n = epoll_wait(poll.fd, events, 129, -1);
        if (n < 0 && errno == EINTR)
            continue;
        if (n < 0)
            return false;
        for (int i = 0; i < n; ++i) {
            auto index = events[i].data.u32;
            if (index == 128) {
                while (true) {
                    int fd = accept4(server.fd, nullptr, nullptr, SOCK_NONBLOCK | SOCK_CLOEXEC);
                    if (fd < 0 && errno == EINTR)
                        continue;
                    if (fd < 0 && errno == EAGAIN)
                        break;
                    if (fd < 0)
                        return false;
                    unsigned j = 0;
                    while (j < 128 && clients[j].fd >= 0)
                        ++j;
                    if (j == 128) {
                        ::close(fd);
                        continue;
                    }
                    if (setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one)) ||
                        !reg(EPOLL_CTL_ADD, fd, j, false))
                        return false;
                    clients[j].fd = fd;
                }
                continue;
            }
            auto &client = clients[index];
            bool writing = client.writing;
            if (!client.service()) {
                ::close(client.fd);
                if (client.stop && client.queued == 0)
                    return true;
                client.fd = -1;
                client.used = client.queued = client.sent = client.scan = 0;
                client.close = client.stop = client.writing = false;
            } else if (writing != client.writing &&
                       !reg(EPOLL_CTL_MOD, client.fd, index, client.writing)) {
                return false;
            }
        }
    }
}
