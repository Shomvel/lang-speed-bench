#include <array>
#include <cerrno>
#include <charconv>
#include <cstring>
#include <memory>
#include <span>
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

bool equal_ci(View a, View b) {
    if (a.size() != b.size())
        return false;
    for (size_t i = 0; i < a.size(); ++i) {
        char c = a[i];
        if (c >= 'A' && c <= 'Z')
            c += 32;
        if (c != b[i])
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

bool token(unsigned char c) {
    return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
           View("!#$%&'*+-.^_\x60|~").find(c) != View::npos;
}

// Return the end of the first header, zero for incomplete, or npos for bad framing.
size_t header_len(View input, size_t scan) {
    for (size_t i = scan; i < input.size(); ++i) {
        if (input[i] == '\r' && i + 1 < input.size() && input[i + 1] != '\n')
            return View::npos;
        if (input[i] == '\n') {
            if (i == 0 || input[i - 1] != '\r')
                return View::npos;
            if (i >= 3 && input[i - 2] == '\n' && input[i - 3] == '\r')
                return i + 1;
        }
    }
    return 0;
}

Request parse_request(View header) {
    auto end = header.find("\r\n");
    if (end == View::npos)
        return {};
    auto line = header.substr(0, end);
    if (line.size() < 14 || !line.starts_with("GET /") || !line.ends_with(" HTTP/1.1"))
        return {};
    auto path = line.substr(4, line.size() - 13);
    for (unsigned char c : path)
        if (c <= 32 || c >= 127 || c == '#')
            return {};
    auto route = path == "/plaintext" ? Plain
                 : path == "/json"    ? Json
                 : path == "/health"  ? Health
                 : path == "/__stop"  ? Stop
                                      : Missing;
    bool close = route == Stop, host = false, length = false;
    header.remove_prefix(end + 2);
    while (true) {
        end = header.find("\r\n");
        if (end == View::npos)
            return {};
        if (!end)
            break;
        line = header.substr(0, end);
        header.remove_prefix(end + 2);
        auto colon = line.find(':');
        if (!colon || colon == View::npos)
            return {};
        auto name = line.substr(0, colon);
        for (auto c : name)
            if (!token(c))
                return {};
        auto value = trim(line.substr(colon + 1));
        for (unsigned char c : value)
            if ((c < 32 && c != 9) || c == 127)
                return {};
        if (equal_ci(name, "host")) {
            if (host || value.empty())
                return {};
            host = true;
        } else if (equal_ci(name, "transfer-encoding"))
            return {};
        else if (equal_ci(name, "content-length")) {
            if (length || value.empty() || value.find_first_not_of('0') != View::npos)
                return {};
            length = true;
        } else if (equal_ci(name, "connection")) {
            while (!value.empty()) {
                auto comma = value.find(',');
                if (equal_ci(trim(value.substr(0, comma)), "close"))
                    close = true;
                if (comma == View::npos)
                    break;
                value.remove_prefix(comma + 1);
            }
        }
    }
    if (!host)
        return {};
    return {route, close};
}

struct Client {
    int fd = -1;
    std::array<char, 8192> input{};
    std::vector<char> output;
    size_t used = 0, sent = 0, scan = 0;
    bool close = false, stop = false, writing = false;
    Client() { output.reserve(4096); }
    void append(View s) { output.insert(output.end(), s.begin(), s.end()); }
    void quote(View s) {
        output.push_back('"');
        for (char c : s) {
            if (c == '"' || c == '\\')
                output.push_back('\\');
            output.push_back(c);
        }
        output.push_back('"');
    }
    void response(Request r) {
        close = r.close;
        stop = r.route == Stop;
        if (r.route == Bad)
            append("HTTP/1.1 400 Bad Request\r\n");
        else if (r.route == Missing)
            append("HTTP/1.1 404 Not Found\r\n");
        else
            append("HTTP/1.1 200 OK\r\n");
        append(r.route == Json ? "Content-Type: application/json\r\n"
                               : "Content-Type: text/plain\r\n");
        View body = r.route == Bad       ? "Bad Request"
                    : r.route == Missing ? "Not Found"
                    : r.route == Plain   ? "Hello, World!"
                                         : "OK";
        append("Content-Length: ");
        append(r.route == Json      ? "27"
               : r.route == Plain   ? "13"
               : r.route == Bad     ? "11"
               : r.route == Missing ? "9"
                                    : "2");
        append(close ? "\r\nConnection: close\r\n\r\n" : "\r\nConnection: keep-alive\r\n\r\n");
        if (r.route == Json) {
            output.push_back('{');
            quote("message");
            output.push_back(':');
            quote("Hello, World!");
            output.push_back('}');
        } else
            append(body);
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
            if (output.empty())
                batch();
            if (output.empty()) {
                writing = false;
                return true;
            }
            while (sent < output.size()) {
                auto n = ::send(fd, output.data() + sent, output.size() - sent, MSG_NOSIGNAL);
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
            sent = 0;
            output.clear();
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
                if (client.stop)
                    return true;
                client.fd = -1;
                client.used = client.sent = client.scan = 0;
                client.close = client.writing = false;
                client.output.clear();
            } else if (writing != client.writing &&
                       !reg(EPOLL_CTL_MOD, client.fd, index, client.writing)) {
                return false;
            }
        }
    }
}
