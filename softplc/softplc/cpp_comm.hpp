// TCON, TSEND, TRCV, TUSEND, TURCV, TDISCON, TSEND_C, TRCV_C, PUT and GET on this machine's sockets, as softplc's interpreter runs
// them (instructions/communication.py and remote.py). Included after cpp_runtime.hpp, only by a program that uses them.
#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#define WIN32_LEAN_AND_MEAN
#include <winsock2.h>
#include <ws2tcpip.h>
#ifdef _MSC_VER
#pragma comment(lib, "ws2_32.lib")
#endif
#else
#include <arpa/inet.h>
#include <cerrno>
#include <fcntl.h>
#include <netdb.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <unistd.h>
#endif
#include <atomic>
#include <functional>
#include <map>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#ifdef _WIN32
using sp_socket = SOCKET;
static const sp_socket NO_SOCKET = INVALID_SOCKET;
static void shut(sp_socket s) { closesocket(s); }
static void nonblocking(sp_socket s) { u_long on = 1; ioctlsocket(s, FIONBIO, &on); }
static bool would_block() { return WSAGetLastError() == WSAEWOULDBLOCK; }
static bool refused(int error) { return error == WSAECONNREFUSED; }
static int last_error() { return WSAGetLastError(); }
static void sockets_up() { static const bool up = [] { WSADATA data; return WSAStartup(MAKEWORD(2, 2), &data) == 0; }(); (void)up; }
static const int SEND_FLAGS = 0;
#else
using sp_socket = int;
static const sp_socket NO_SOCKET = -1;
static void shut(sp_socket s) { close(s); }
static void nonblocking(sp_socket s) { fcntl(s, F_SETFL, fcntl(s, F_GETFL, 0) | O_NONBLOCK); }
static bool would_block() { return errno == EWOULDBLOCK || errno == EAGAIN; }
static bool refused(int error) { return error == ECONNREFUSED; }
static int last_error() { return errno; }
static void sockets_up() {}
static const int SEND_FLAGS = MSG_NOSIGNAL;
#endif

// can it be written (or has a connect failed), within this many milliseconds?
static bool writable(sp_socket s, int ms, bool* failed = nullptr) {
    fd_set write, error;
    FD_ZERO(&write); FD_ZERO(&error); FD_SET(s, &write); FD_SET(s, &error);
    timeval wait{ms / 1000, (ms % 1000) * 1000};
    if (select(static_cast<int>(s) + 1, nullptr, &write, &error, &wait) <= 0) return false;
    if (failed) *failed = FD_ISSET(s, &error) != 0;
    return true;
}

static const std::uint16_t NOT_CONNECTED = 0x80A1, BY_PARTNER = 0x80C5, EXISTS = 0x80A3, BAD_PARAMETER = 0x80B6, WRONG_PROTOCOL = 0x80B3, DATAGRAM = 2048;

struct Connection {
    enum State { LISTENING, CONNECTING, UP, DOWN } state = CONNECTING;
    sp_socket sock = NO_SOCKET, listener = NO_SOCKET;
    sockaddr_in remote{};
    std::chrono::steady_clock::time_point next_try{};
    std::vector<std::uint8_t> rx;
    bool reported = false, udp;
    bool was_refused = false;  // already when it was asked for: said at the next call
    std::uint16_t status = NOT_CONNECTED;  // why it is down

    Connection(bool udp_, bool active, const std::uint8_t (&ip)[4], std::uint16_t remote_port, std::uint16_t local_port) : udp(udp_) {
        sockets_up();
        if (udp) {
            if (active || !local_port) throw active ? 0x80B5 : 0x80B7;
            sock = socket(AF_INET, SOCK_DGRAM, 0);
            sockaddr_in mine{};
            mine.sin_family = AF_INET;
            mine.sin_port = htons(local_port);
            if (bind(sock, reinterpret_cast<sockaddr*>(&mine), sizeof mine) != 0) { close_all(); throw 0x80A1; }  // the port is taken
            nonblocking(sock);
            state = UP;
            return;
        }
        remote.sin_family = AF_INET;
        remote.sin_port = htons(remote_port);
        std::memcpy(&remote.sin_addr, ip, 4);
        if (active) return;
        listener = socket(AF_INET, SOCK_STREAM, 0);
        const int on = 1;
        setsockopt(listener, SOL_SOCKET, SO_REUSEADDR, reinterpret_cast<const char*>(&on), sizeof on);
        sockaddr_in local{};
        local.sin_family = AF_INET;
        local.sin_port = htons(local_port);
        if (bind(listener, reinterpret_cast<sockaddr*>(&local), sizeof local) != 0 || listen(listener, 1) != 0) {
            close_all();
            throw static_cast<int>(BAD_PARAMETER);
        }
        nonblocking(listener);
        state = LISTENING;
    }
    Connection(const Connection&) = delete;
    ~Connection() { close_all(); }

    void close_all() {
        if (sock != NO_SOCKET) shut(sock);
        if (listener != NO_SOCKET) shut(listener);
        sock = listener = NO_SOCKET;
        state = DOWN;
    }

    bool returning = false;  // TSEND_C's, after the partner left: it goes on trying
    void lost() {  // the partner refused the connection or closed it
        if (returning && state == CONNECTING) {
            shut(sock);
            sock = NO_SOCKET;
            next_try = std::chrono::steady_clock::now() + std::chrono::seconds(1);
            return;
        }
        close_all();
        status = BY_PARTNER;
    }
    bool left() {  // has the partner closed it? Nothing that came in is taken
        char one;
        const auto got = recv(sock, &one, 1, MSG_PEEK);
        return got == 0 || (got < 0 && !would_block());
    }
    void again() {  // open it anew, for as long as it takes
        shut(sock);
        rx.clear();
        sock = NO_SOCKET;
        next_try = {};
        returning = true;
        state = listener == NO_SOCKET ? CONNECTING : LISTENING;
    }

    void progress() {
        if (state == LISTENING) {
            const sp_socket found = accept(listener, nullptr, nullptr);
            if (found != NO_SOCKET) { sock = found; nonblocking(sock); state = UP; }
        } else if (state == CONNECTING) {
            const auto now = std::chrono::steady_clock::now();
            if (was_refused) { was_refused = false; lost(); return; }
            const bool asks = sock == NO_SOCKET;
            if (asks) {
                if (now < next_try) return;
                sock = socket(AF_INET, SOCK_STREAM, 0);
                nonblocking(sock);
                if (connect(sock, reinterpret_cast<sockaddr*>(&remote), sizeof remote) != 0 && refused(last_error())) { was_refused = true; return; }
            }
            bool failed = false;
            if (!writable(sock, 0, &failed)) return;
            int error = 0;
            socklen_t size = sizeof error;
            getsockopt(sock, SOL_SOCKET, SO_ERROR, reinterpret_cast<char*>(&error), &size);
            if (error == 0 && !failed) {
                const int on = 1;
                setsockopt(sock, IPPROTO_TCP, TCP_NODELAY, reinterpret_cast<const char*>(&on), sizeof on);
                state = UP;
            } else if (refused(error) && asks) was_refused = true;
            else if (refused(error)) lost();
            else {
                shut(sock);
                sock = NO_SOCKET;
                next_try = now + std::chrono::seconds(1);
            }
        }
    }

    bool receive(std::size_t limit) {  // false: the partner closed
        std::vector<char> data(limit);
        const auto got = recv(sock, data.data(), static_cast<int>(limit), 0);
        if (got > 0) rx.insert(rx.end(), data.begin(), data.begin() + got);
        else if (got == 0 || !would_block()) { lost(); return false; }
        return true;
    }

    bool send_all(const std::vector<char>& data) {
        const auto end = std::chrono::steady_clock::now() + std::chrono::seconds(2);
        std::size_t done = 0;
        while (done < data.size()) {
            const auto sent = send(sock, data.data() + done, static_cast<int>(data.size() - done), SEND_FLAGS);
            if (sent > 0) done += sent;
            else if (!would_block() || std::chrono::steady_clock::now() > end) { lost(); return false; }
            else writable(sock, 50);
        }
        return true;
    }
};

static std::map<std::uint16_t, std::unique_ptr<Connection>> connections;

struct TCON_ { bool m_REQ{}, m_DONE{}, m_BUSY{}, m_ERROR{}, m__REQ{}; std::uint16_t m_ID{}, m_STATUS = 0x7000; };
struct TDISCON_ { bool m_REQ{}, m_DONE{}, m_BUSY{}, m_ERROR{}, m__REQ{}; std::uint16_t m_ID{}, m_STATUS = 0x7000; };
struct TSEND_ { bool m_REQ{}, m_DONE{}, m_BUSY{}, m_ERROR{}, m__REQ{}; std::uint16_t m_ID{}, m_STATUS = 0x7000; std::uint32_t m_LEN{}; };
struct TRCV_ {
    bool m_EN_R{}, m_ADHOC{}, m_NDR{}, m_BUSY{}, m_ERROR{};
    std::uint16_t m_ID{}, m_STATUS = 0x7000;
    std::uint32_t m_LEN{}, m_RCVD_LEN{};
};

template <class S> bool edge(S& s) { const bool now = s.m_REQ && !s.m__REQ; s.m__REQ = s.m_REQ; return now; }
template <class S> void result(S& s, bool error, std::uint16_t status) { s.m_ERROR = error; s.m_STATUS = status; }

// the connection a TCON_IP_v4 describes, new in the table: 0, or why its parameters do not make one
template <class P> std::uint16_t open_connection(std::uint16_t id, P& p) {
    const auto kind = p.m_CONNECTIONTYPE;
    if (kind != 0x0B && kind != 0x11 && kind != 0x13) return BAD_PARAMETER;
    std::uint8_t ip[4];
    for (int n = 0; n < 4; n++) ip[n] = p.m_REMOTEADDRESS.m_ADDR.v[n];
    try {
        connections[id] = std::make_unique<Connection>(kind == 0x13, p.m_ACTIVEESTABLISHED, ip, p.m_REMOTEPORT, p.m_LOCALPORT);
    } catch (int why) { return static_cast<std::uint16_t>(why); }
    return 0;
}

// P: a TCON_IP_v4
template <class P> void run(TCON_& s, P& p) {
    realtime = true;
    s.m_DONE = s.m_ERROR = false;
    auto found = connections.find(s.m_ID);
    if (edge(s)) {
        if (found != connections.end() && found->second->state != Connection::DOWN) { result(s, true, EXISTS); return; }
        if (const auto why = open_connection(s.m_ID, p)) { result(s, true, why); return; }
        found = connections.find(s.m_ID);
    }
    if (found == connections.end() || found->second->reported) { s.m_BUSY = false; s.m_STATUS = 0x7000; return; }
    Connection& c = *found->second;
    c.progress();
    if (c.state == Connection::UP) { c.reported = true; s.m_DONE = true; s.m_BUSY = false; s.m_STATUS = 0; }
    else if (c.state == Connection::DOWN) { const auto why = c.status; connections.erase(found); s.m_BUSY = false; result(s, true, why); }
    else { s.m_BUSY = true; s.m_STATUS = 0x7002; }
}

// the first LEN bytes (0: all) of an Arr of bytes
template <class A> bool send_array(Connection& c, A& data, std::uint32_t len) {
    const std::size_t size = std::size(data.v), length = len && len < size ? len : size;
    std::vector<char> bytes(length);
    for (std::size_t n = 0; n < length; n++) bytes[n] = static_cast<char>(data.v[n]);
    return c.send_all(bytes);
}

// what came in, into the array: the number of bytes, 0 while too few are there, -1 when the partner has closed
template <class A> long take_array(Connection& c, A& data, bool adhoc, std::uint32_t len) {
    const std::size_t size = std::size(data.v);
    const std::size_t wanted = adhoc || !len || len > size ? size : len;
    if (!c.receive(size > c.rx.size() ? size - c.rx.size() : 1)) return -1;
    const std::size_t ready = adhoc ? std::min(wanted, c.rx.size()) : c.rx.size() >= wanted ? wanted : 0;
    for (std::size_t n = 0; n < ready; n++) data.v[n] = static_cast<std::remove_reference_t<decltype(data.v[0])>>(c.rx[n]);
    c.rx.erase(c.rx.begin(), c.rx.begin() + ready);
    return static_cast<long>(ready);
}

// A: an Arr of bytes
template <class A> void run(TSEND_& s, A& data) {
    s.m_DONE = s.m_ERROR = s.m_BUSY = false;
    if (!edge(s)) return;
    const auto found = connections.find(s.m_ID);
    if (found == connections.end() || found->second->state != Connection::UP) {
        result(s, true, found == connections.end() ? NOT_CONNECTED : found->second->status);
        return;
    }
    if (found->second->udp) { result(s, true, WRONG_PROTOCOL); return; }
    if (!send_array(*found->second, data, s.m_LEN)) { result(s, true, BY_PARTNER); return; }
    s.m_DONE = true;
    s.m_STATUS = 0;
}

template <class A> void run(TRCV_& s, A& data) {
    s.m_NDR = s.m_ERROR = false;
    s.m_RCVD_LEN = 0;
    if (!s.m_EN_R) { s.m_BUSY = false; s.m_STATUS = 0x7000; return; }
    const auto found = connections.find(s.m_ID);
    if (found == connections.end() || found->second->state != Connection::UP) {
        s.m_BUSY = false;
        if (found != connections.end() && found->second->state == Connection::DOWN) result(s, true, found->second->status);
        return;
    }
    if (found->second->udp) { s.m_BUSY = false; result(s, true, WRONG_PROTOCOL); return; }
    const long ready = take_array(*found->second, data, s.m_ADHOC, s.m_LEN);
    if (ready < 0) { s.m_BUSY = false; result(s, true, BY_PARTNER); return; }
    if (!ready) { s.m_BUSY = true; s.m_STATUS = 0x7002; return; }
    s.m_NDR = true;
    s.m_RCVD_LEN = static_cast<std::uint32_t>(ready);
    s.m_BUSY = false;
    s.m_STATUS = 0;
}

// ---- UDP: one datagram for a job. P: a TADDR_Param ----
struct TUSEND_ { bool m_REQ{}, m_DONE{}, m_BUSY{}, m_ERROR{}, m__REQ{}; std::uint16_t m_ID{}, m_STATUS = 0x7000; std::uint32_t m_LEN{}; };
struct TURCV_ { bool m_EN_R{}, m_NDR{}, m_BUSY{}, m_ERROR{}; std::uint16_t m_ID{}, m_STATUS = 0x7000; std::uint32_t m_LEN{}, m_RCVD_LEN{}; };

template <class A, class P> std::uint16_t send_datagram(std::uint16_t id, std::uint32_t length, const A& data, const P& to) {
    if (!length || length > DATAGRAM) return 0x8085;
    if (length > std::size(data.v)) return 0x8088;
    const auto found = connections.find(id);
    if (found == connections.end() || found->second->state != Connection::UP) return NOT_CONNECTED;
    if (!found->second->udp || !to.m_REM_PORT_NR) return WRONG_PROTOCOL;
    sockaddr_in where{};
    where.sin_family = AF_INET;
    where.sin_port = htons(to.m_REM_PORT_NR);
    std::memcpy(&where.sin_addr, to.m_REM_IP_ADDR.v, 4);
    if (!where.sin_addr.s_addr) return 0x80A4;
    std::vector<char> bytes(length);
    for (std::size_t n = 0; n < length; n++) bytes[n] = static_cast<char>(data.v[n]);
    return sendto(found->second->sock, bytes.data(), static_cast<int>(length), SEND_FLAGS, reinterpret_cast<sockaddr*>(&where), sizeof where) < 0 ? 0x80C6 : 0;
}
template <class A, class P> void run(TUSEND_& s, A& data, P& to) {
    realtime = true;
    s.m_DONE = s.m_ERROR = false;
    if (!edge(s)) { s.m_STATUS = 0x7000; return; }
    const std::uint16_t status = send_datagram(s.m_ID, s.m_LEN, data, to);
    s.m_DONE = !status;
    result(s, status != 0, status);
}
template <class A, class P> std::uint16_t receive_datagram(TURCV_& s, A& data, P& from) {
    const std::size_t size = std::size(data.v);
    if (s.m_LEN > DATAGRAM) return 0x8085;
    if (s.m_LEN > size) return 0x8088;
    const auto found = connections.find(s.m_ID);
    if (found == connections.end() || found->second->state != Connection::UP) return NOT_CONNECTED;
    if (!found->second->udp) return WRONG_PROTOCOL;
    std::vector<char> bytes(65536);
    sockaddr_in sender{};
    socklen_t length = sizeof sender;
    const auto got = recvfrom(found->second->sock, bytes.data(), static_cast<int>(bytes.size()), 0, reinterpret_cast<sockaddr*>(&sender), &length);
    if (got < 0) return 0x7002;  // nothing there; or Windows says that nobody took the last one sent
    if (static_cast<std::size_t>(got) > (s.m_LEN ? s.m_LEN : size)) return 0x80C9;
    for (long n = 0; n < static_cast<long>(got); n++) data.v[n] = static_cast<std::remove_reference_t<decltype(data.v[0])>>(static_cast<unsigned char>(bytes[n]));
    std::memcpy(from.m_REM_IP_ADDR.v, &sender.sin_addr, 4);
    from.m_REM_PORT_NR = ntohs(sender.sin_port);
    s.m_RCVD_LEN = static_cast<std::uint32_t>(got);
    return 0;
}
template <class A, class P> void run(TURCV_& s, A& data, P& from) {
    realtime = true;
    s.m_RCVD_LEN = 0;
    const std::uint16_t status = s.m_EN_R ? receive_datagram(s, data, from) : 0x7000;
    s.m_NDR = !status;
    s.m_BUSY = status == 0x7002;
    result(s, status > 0x8000, status);
}

inline void run(TDISCON_& s) {
    s.m_DONE = s.m_ERROR = false;
    if (!edge(s)) return;
    connections.erase(s.m_ID);
    s.m_DONE = true;
    s.m_STATUS = 0;
}

// ---- TSEND_C, TRCV_C: the connection is open while CONT is TRUE ----
struct TSEND_C_ {
    bool m_REQ{}, m_CONT{}, m_COM_RST{}, m_DONE{}, m_BUSY{}, m_ERROR{}, m__REQ{}, m__PENDING{};
    std::uint16_t m_STATUS = 0x7000, m_S_CONID{};
    std::uint32_t m_LEN{};
    long m_opened = -1;
};
struct TRCV_C_ {
    bool m_EN_R{}, m_CONT{}, m_ADHOC{}, m_COM_RST{}, m_DONE{}, m_BUSY{}, m_ERROR{};
    std::uint16_t m_STATUS = 0x7000, m_S_CONID{};
    std::uint32_t m_LEN{}, m_RCVD_LEN{};
    long m_opened = -1;
};

template <class S> void broken(S& s) {  // by the partner
    connections.erase(static_cast<std::uint16_t>(s.m_opened));
    result(s, true, BY_PARTNER);
}

// the connection, up; nullptr while it is not (the outputs say why)
template <class S, class P> Connection* compact(S& s, P& p) {
    realtime = true;
    s.m_DONE = s.m_ERROR = s.m_BUSY = false;
    if (s.m_COM_RST || !s.m_CONT) {
        if (s.m_opened >= 0) connections.erase(static_cast<std::uint16_t>(s.m_opened));
        s.m_opened = -1;
        s.m_STATUS = 0x7000;
        return nullptr;
    }
    if (p.m_CONNECTIONTYPE == 0x13) throw Fault{"TSEND_C or TRCV_C over UDP: use TCON with TUSEND and TURCV"};
    const std::uint16_t id = p.m_ID;
    auto found = connections.find(id);
    if (found == connections.end() || found->second->state == Connection::DOWN) {
        if (const auto why = open_connection(id, p)) { result(s, true, why); return nullptr; }
        found = connections.find(id);
    }
    s.m_opened = id;
    s.m_S_CONID = id;
    Connection& c = *found->second;
    c.progress();
    if (c.state == Connection::DOWN) { broken(s); return nullptr; }
    if constexpr (std::is_same_v<S, TSEND_C_>) if (c.state == Connection::UP && c.left()) c.again();
    if (c.state != Connection::UP) { s.m_BUSY = !c.returning; s.m_STATUS = c.returning ? 0x7002 : 0x7001; return nullptr; }
    c.reported = true;
    return &c;
}
template <class P, class A> void run(TSEND_C_& s, P& p, A& data) {
    if (edge(s)) s.m__PENDING = true;  // sent once the connection stands
    if (!s.m_CONT || s.m_COM_RST) s.m__PENDING = false;
    Connection* c = compact(s, p);
    if (!c) return;
    if (!s.m__PENDING) { s.m_STATUS = 0x7004; return; }
    s.m__PENDING = false;
    if (!send_array(*c, data, s.m_LEN)) { broken(s); return; }
    s.m_DONE = true;
    s.m_STATUS = 0;
}

template <class P, class A> void run(TRCV_C_& s, P& p, A& data) {
    s.m_RCVD_LEN = 0;
    Connection* c = compact(s, p);
    if (!c) return;
    if (!s.m_EN_R) { s.m_STATUS = 0x7004; return; }
    const long ready = take_array(*c, data, s.m_ADHOC, s.m_LEN);
    if (ready < 0) { broken(s); return; }
    if (!ready) { s.m_BUSY = true; s.m_STATUS = 0x7002; return; }
    s.m_DONE = true;
    s.m_RCVD_LEN = static_cast<std::uint32_t>(ready);
    s.m_STATUS = 0;
}

// ---- PUT, GET: an S7 client (RFC 1006), one link per connection ID; a job runs in a thread beside the cycle ----
struct S7Partner { std::string host; int port, rack, slot; };
static std::map<std::uint16_t, S7Partner> s7_partners;  // from softplc.json's s7_connections

static const std::uint16_t S7_NO_CONNECTION = 1, S7_MISMATCH = 4, S7_REFUSED = 8, S7_RUNNING = 0x7002;

using S7Data = std::vector<std::uint8_t>;

struct S7Link {
    sp_socket sock = NO_SOCKET;
    std::size_t pdu = 240;
    std::uint16_t sequence = 0;
    std::mutex lock;
    S7Partner where;
    explicit S7Link(const S7Partner& partner) : where(partner) {}
    S7Link(const S7Link&) = delete;
    ~S7Link() { drop(); }
    void drop() { if (sock != NO_SOCKET) shut(sock); sock = NO_SOCKET; }

    bool wait(bool to_write, std::chrono::steady_clock::time_point end) {
        const auto left = std::chrono::duration_cast<std::chrono::milliseconds>(end - std::chrono::steady_clock::now()).count();
        if (left <= 0) return false;
        if (to_write) return writable(sock, static_cast<int>(left));
        fd_set read;
        FD_ZERO(&read);
        FD_SET(sock, &read);
        timeval limit{static_cast<long>(left / 1000), static_cast<long>(left % 1000) * 1000};
        return select(static_cast<int>(sock) + 1, &read, nullptr, nullptr, &limit) > 0;
    }
    bool exchange(const S7Data& request, S7Data& answer) {  // one TPKT out, one back
        const auto end = std::chrono::steady_clock::now() + std::chrono::seconds(2);
        for (std::size_t done = 0; done < request.size();) {
            const auto sent = send(sock, reinterpret_cast<const char*>(request.data()) + done, static_cast<int>(request.size() - done), SEND_FLAGS);
            if (sent > 0) done += sent;
            else if (!would_block() || !wait(true, end)) return false;
        }
        std::size_t done = 0;
        answer.assign(4, 0);
        while (done < answer.size()) {
            if (!wait(false, end)) return false;
            const auto got = recv(sock, reinterpret_cast<char*>(answer.data()) + done, static_cast<int>(answer.size() - done), 0);
            if (got == 0 || (got < 0 && !would_block())) return false;
            if (got > 0) done += got;
            if (done == 4 && answer.size() == 4) {
                const std::size_t size = answer[2] << 8 | answer[3];
                if (size < 7) return false;
                answer.resize(size);
            }
        }
        return true;
    }
    bool connected() {
        if (sock != NO_SOCKET) return true;
        sockets_up();
        addrinfo hints{}, *found = nullptr;
        hints.ai_family = AF_INET;
        hints.ai_socktype = SOCK_STREAM;
        if (getaddrinfo(where.host.c_str(), std::to_string(where.port).c_str(), &hints, &found) != 0) return false;
        sock = socket(AF_INET, SOCK_STREAM, 0);
        nonblocking(sock);
        connect(sock, found->ai_addr, static_cast<int>(found->ai_addrlen));
        freeaddrinfo(found);
        bool failed = false;
        int error = 0;
        socklen_t size = sizeof error;
        S7Data answer;
        const S7Data request = {3, 0, 0, 22, 17, 0xE0, 0, 0, 0, 1, 0, 0xC0, 1, 0x0A, 0xC1, 2, 1, 0, 0xC2, 2, 3,
                                static_cast<std::uint8_t>(where.rack << 5 | where.slot)};
        const S7Data setup = {3, 0, 0, 25, 2, 0xF0, 0x80, 0x32, 1, 0, 0, 4, 0, 0, 8, 0, 0, 0xF0, 0, 0, 1, 0, 1, 1, 0xE0};
        if (writable(sock, 2000, &failed) && !failed
            && getsockopt(sock, SOL_SOCKET, SO_ERROR, reinterpret_cast<char*>(&error), &size) == 0 && !error
            && exchange(request, answer) && answer[5] == 0xD0 && exchange(setup, answer) && answer.size() >= 27) {
            pdu = answer[25] << 8 | answer[26];
            if (pdu > 40) return true;
        }
        drop();
        return false;
    }

    // one area: read `count` bytes from `byte`, or write `data` there; single: the one bit at byte.bit
    bool transfer(bool write, std::uint8_t area, std::uint16_t db, std::uint32_t byte, int bit, bool single, std::size_t count, S7Data& data) {
        const std::size_t most = pdu - (write ? 28 : 18);
        if (!write) data.clear();
        for (std::size_t at = 0; at < count;) {
            const std::size_t n = single ? 1 : std::min(most, count - at);
            const std::uint32_t address = static_cast<std::uint32_t>((byte + at) * 8 + (single ? bit : 0));
            const std::size_t tail = write ? 4 + n : 0, total = 31 + tail;
            sequence++;
            const auto hi = [](std::size_t v) { return static_cast<std::uint8_t>(v >> 8); };
            const auto lo = [](std::size_t v) { return static_cast<std::uint8_t>(v); };
            S7Data request = {3, 0, hi(total), lo(total), 2, 0xF0, 0x80, 0x32, 1, 0, 0, hi(sequence), lo(sequence), 0, 14, hi(tail), lo(tail),
                              static_cast<std::uint8_t>(write ? 5 : 4), 1, 0x12, 0x0A, 0x10, static_cast<std::uint8_t>(single ? 1 : 2),
                              hi(n), lo(n), hi(db), lo(db), area, static_cast<std::uint8_t>(address >> 16), hi(address), lo(address)};
            if (write) {
                const std::size_t bits = single ? 1 : n * 8;
                request.insert(request.end(), {0, static_cast<std::uint8_t>(single ? 3 : 4), hi(bits), lo(bits)});
                request.insert(request.end(), data.begin() + at, data.begin() + at + n);
            }
            S7Data answer;
            if (!exchange(request, answer) || answer.size() < 22 || answer[17] || answer[18] || answer[21] != 0xFF) return false;
            if (!write) {
                if (answer.size() < 25 + n) return false;
                data.insert(data.end(), answer.begin() + 25, answer.begin() + 25 + n);
            }
            at += n;
        }
        return true;
    }
};
static std::map<std::uint16_t, std::shared_ptr<S7Link>> s7_links;

struct S7Remote { std::uint8_t area; std::uint16_t db; std::uint32_t byte; int bit; bool single; std::size_t size; };
struct S7Item {
    S7Remote remote;
    bool fits;  // the local variable has as many bytes as the pointer says
    std::function<S7Data()> get;              // PUT: the local bytes
    std::function<void(const S7Data&)> put;   // GET: what came goes there
};
struct S7Job {
    std::thread thread;
    std::atomic<bool> done{false};
    std::uint16_t status = 0;
    std::vector<S7Data> data;
    void join() { if (thread.joinable()) thread.join(); }
    ~S7Job() { join(); }
};
static std::vector<std::weak_ptr<S7Job>> s7_jobs;

struct PUT_ { bool m_REQ{}, m_DONE{}, m_ERROR{}, m__REQ{}; std::uint16_t m_ID{}, m_STATUS = 0x7000; std::shared_ptr<S7Job> job; };
struct GET_ { bool m_REQ{}, m_NDR{}, m_ERROR{}, m__REQ{}; std::uint16_t m_ID{}, m_STATUS = 0x7000; std::shared_ptr<S7Job> job; };

template <class S> void s7_run(S& s, bool write, bool& done, const std::vector<S7Item>& items) {
    realtime = true;
    done = s.m_ERROR = false;
    const bool start = edge(s);
    if (!s.job && start) {
        std::vector<S7Remote> remotes;
        std::vector<S7Data> data;
        for (const auto& item : items) {
            if (!item.fits) { result(s, true, S7_MISMATCH); return; }
            remotes.push_back(item.remote);
            data.push_back(write ? item.get() : S7Data());
        }
        auto link = s7_links.find(s.m_ID);
        if (link == s7_links.end()) {
            const auto partner = s7_partners.find(s.m_ID);
            if (partner == s7_partners.end()) { result(s, true, S7_NO_CONNECTION); return; }
            link = s7_links.emplace(s.m_ID, std::make_shared<S7Link>(partner->second)).first;
        }
        s.job = std::make_shared<S7Job>();
        s.job->data = std::move(data);
        s7_jobs.push_back(s.job);
        s.job->thread = std::thread([job = s.job.get(), link = link->second, remotes, write] {
            const std::lock_guard<std::mutex> held(link->lock);
            if (!link->connected()) job->status = S7_NO_CONNECTION;
            else {
                for (std::size_t n = 0; n < remotes.size(); n++) {
                    const S7Remote& r = remotes[n];
                    if (!link->transfer(write, r.area, r.db, r.byte, r.bit, r.single, r.size, job->data[n])) {
                        link->drop();
                        job->status = S7_REFUSED;
                        break;
                    }
                }
            }
            job->done = true;
        });
        s.m_STATUS = S7_RUNNING;
    } else if (!s.job) {
        s.m_STATUS = 0x7000;
    } else if (!s.job->done) {
        s.m_STATUS = S7_RUNNING;
    } else {
        const auto job = std::move(s.job);
        job->join();
        if (job->status) { result(s, true, job->status); return; }
        if (!write)
            for (std::size_t n = 0; n < items.size() && n < job->data.size(); n++) items[n].put(job->data[n]);
        done = true;
        s.m_STATUS = 0;
    }
}
inline void run(PUT_& s, const std::vector<S7Item>& items) { s7_run(s, true, s.m_DONE, items); }
inline void run(GET_& s, const std::vector<S7Item>& items) { s7_run(s, false, s.m_NDR, items); }

// ---- MB_SERVER, MB_CLIENT: Modbus TCP, as instructions/modbus.py ----
static const std::uint16_t MB_NO_ANSWER = 0x80C8, MB_BAD_MODE = 0x8188, MB_BAD_ADDRESS = 0x8189, MB_BAD_LENGTH = 0x818A;
static std::vector<std::shared_ptr<std::unique_ptr<Connection>>> mb_links;  // the instances' connections

struct MB_Held {  // MB_HOLD_REG or MB_DATA_PTR: its bytes, all of them
    std::size_t size;
    std::function<S7Data()> get;
    std::function<void(const S7Data&)> put;
};
struct MB_Link {
    std::shared_ptr<std::unique_ptr<Connection>> held;
    template <class P> Connection* open(P& p) {  // made when there is none, after one step
        if (!held) held = std::make_shared<std::unique_ptr<Connection>>(), mb_links.push_back(held);
        auto& c = *held;
        if (!c || c->state == Connection::DOWN) {
            const auto kind = p.m_CONNECTIONTYPE;
            if (kind != 0x0B && kind != 0x11) return nullptr;
            std::uint8_t ip[4];
            for (int n = 0; n < 4; n++) ip[n] = p.m_REMOTEADDRESS.m_ADDR.v[n];
            try {
                c = std::make_unique<Connection>(false, p.m_ACTIVEESTABLISHED, ip, p.m_REMOTEPORT, p.m_LOCALPORT);
            } catch (int) { return nullptr; }
        }
        c->progress();
        return c.get();
    }
    void drop() { if (held) held->reset(); }
};

struct MB_SERVER_ { bool m_DISCONNECT{}, m_NDR{}, m_DR{}, m_ERROR{}; std::uint16_t m_STATUS = 0x7000; MB_Link link; };
struct MB_CLIENT_ {
    bool m_REQ{}, m_DISCONNECT{}, m_DONE{}, m_BUSY{}, m_ERROR{};
    std::uint8_t m_MB_MODE{};
    std::uint32_t m_MB_DATA_ADDR{};
    std::uint16_t m_MB_DATA_LEN{}, m_STATUS = 0x7000;
    MB_Link link;
    bool running = false, sent = false;
    int function = 0;
    std::uint16_t count = 0, transaction = 0;
    S7Data request;
    std::chrono::steady_clock::time_point until{};
};

inline S7Data bits_of(const std::uint8_t* data, std::size_t first, std::size_t count) {
    S7Data out((count + 7) / 8, 0);
    for (std::size_t n = 0; n < count; n++)
        if (data[(first + n) / 8] >> (first + n) % 8 & 1) out[n / 8] |= std::uint8_t(1 << n % 8);
    return out;
}
inline void put_bits(std::uint8_t* target, std::size_t first, std::size_t count, const std::uint8_t* data) {
    for (std::size_t n = 0; n < count; n++) {
        const std::size_t at = (first + n) / 8;
        const std::uint8_t mask = std::uint8_t(1 << (first + n) % 8);
        if (data[n / 8] >> n % 8 & 1) target[at] |= mask;
        else target[at] &= std::uint8_t(~mask);
    }
}
inline int mb_most(int function) {
    switch (function) {
        case 1: case 2: return 2000;
        case 3: case 4: return 125;
        case 5: case 6: return 1;
        case 15: return 1968;
        case 16: return 123;
    }
    return 0;
}

// the answer's PDU; the exception code, 0 when there is none
inline int mb_answer(const S7Data& q, const MB_Held& held, S7Data& out) {
    const int function = q[0];
    if (!mb_most(function) || q.size() < 5) return 1;
    const std::size_t first = q[1] << 8 | q[2], count = q[3] << 8 | q[4];
    const S7Data echo(q.begin(), q.begin() + 5);
    if (function == 5) {
        if (count != 0 && count != 0xFF00) return 3;
        if (first >= 8192) return 2;
        const std::uint8_t bit = count ? 1 : 0;
        put_bits(Q_area, first, 1, &bit);
        out = echo;
        return 0;
    }
    if (function == 6) {
        if (2 * first + 2 > held.size) return 2;
        S7Data data = held.get();
        data[2 * first] = q[3], data[2 * first + 1] = q[4];
        held.put(data);
        out = echo;
        return 0;
    }
    if (count < 1 || count > static_cast<std::size_t>(mb_most(function))) return 3;
    if (function == 15 || function == 16) {
        const std::size_t wanted = function == 15 ? (count + 7) / 8 : 2 * count;
        if (q.size() < 6 + wanted || q[5] != wanted) return 3;
    }
    S7Data data;
    if (function == 1 || function == 2 || function == 15) {
        if (first + count > 8192) return 2;
        if (function == 15) { put_bits(Q_area, first, count, q.data() + 6); out = echo; return 0; }
        data = bits_of(function == 1 ? Q_area : I_area, first, count);
    } else if (function == 4) {
        if (first + count > 512) return 2;
        data.assign(I_area + 2 * first, I_area + 2 * (first + count));
    } else {
        if (2 * (first + count) > held.size) return 2;
        S7Data all = held.get();
        if (function == 16) {
            std::copy(q.begin() + 6, q.begin() + 6 + 2 * count, all.begin() + 2 * first);
            held.put(all);
            out = echo;
            return 0;
        }
        data.assign(all.begin() + 2 * first, all.begin() + 2 * (first + count));
    }
    out = {static_cast<std::uint8_t>(function), static_cast<std::uint8_t>(data.size())};
    out.insert(out.end(), data.begin(), data.end());
    return 0;
}

// the STATUS of a Modbus exception, as a CPU gave it
inline std::uint16_t mb_exception(int code) { return code == 1 ? 0x8381 : code == 2 ? 0x8383 : code == 3 ? 0x8382 : 0x8384; }
inline bool mb_send(Connection& c, const S7Data& data) { return c.send_all(std::vector<char>(data.begin(), data.end())); }

template <class P> void run(MB_SERVER_& s, P& p, const MB_Held& held) {
    realtime = true;
    s.m_NDR = s.m_DR = s.m_ERROR = false;
    if (s.m_DISCONNECT) { s.link.drop(); s.m_STATUS = 0x7000; return; }
    Connection* c = s.link.open(p);
    if (!c) { result(s, true, BAD_PARAMETER); return; }
    if (c->state != Connection::UP) { s.m_STATUS = 0x7001; return; }
    if (!c->receive(c->rx.size() < 1024 ? 1024 - c->rx.size() : 1)) { s.link.drop(); result(s, true, BY_PARTNER); return; }  // said once; then it listens again
    auto& rx = c->rx;
    if (rx.size() < 8) { s.m_STATUS = 0x7002; return; }
    const std::size_t protocol = rx[2] << 8 | rx[3], length = rx[4] << 8 | rx[5];
    if (protocol || length < 2 || length > 254) { s.link.drop(); result(s, true, 0x8380); return; }
    if (rx.size() < 6 + length) { s.m_STATUS = 0x7002; return; }
    const S7Data request(rx.begin() + 7, rx.begin() + 6 + length);
    S7Data frame = {rx[0], rx[1], 0, 0, 0, 0, rx[6]};
    rx.erase(rx.begin(), rx.begin() + 6 + length);
    S7Data answer;
    const int code = mb_answer(request, held, answer);
    if (code) answer = {static_cast<std::uint8_t>(request[0] | 0x80), static_cast<std::uint8_t>(code)};
    frame[5] = static_cast<std::uint8_t>(answer.size() + 1);
    frame.insert(frame.end(), answer.begin(), answer.end());
    if (!mb_send(*c, frame)) { s.link.drop(); result(s, true, BY_PARTNER); return; }
    if (code) { result(s, true, request[0] == 5 && code == 3 ? 0x8384 : mb_exception(code)); return; }  // a coil's value, not a length
    (request[0] == 5 || request[0] == 6 || request[0] == 15 || request[0] == 16 ? s.m_NDR : s.m_DR) = true;
    s.m_STATUS = 0;
}

// 0, or the STATUS that says why no job starts
inline std::uint16_t mb_start(MB_CLIENT_& s, const MB_Held& held) {
    const int mode = s.m_MB_MODE, count = s.m_MB_DATA_LEN;
    const std::uint32_t address = s.m_MB_DATA_ADDR;
    int table = -1;  // 0 coil, 1 input, 2 register, 3 holding
    std::uint32_t first = 0;
    if (address >= 1 && address <= 9999) table = 0, first = address - 1;
    else if (address >= 10001 && address <= 19999) table = 1, first = address - 10001;
    else if (address >= 30001 && address <= 39999) table = 2, first = address - 30001;
    else if (address >= 40001 && address <= 49999) table = 3, first = address - 40001;
    else if (address >= 400001 && address <= 465536) table = 3, first = address - 400001;
    if (mode > 2) return MB_BAD_MODE;
    if (table < 0 || (mode && table != 0 && table != 3)) return MB_BAD_ADDRESS;
    const bool bits = table < 2;
    const int reads[] = {1, 2, 4, 3};
    const int function = !mode ? reads[table] : mode == 1 && count == 1 ? (bits ? 5 : 6) : bits ? 15 : 16;
    if (count < 1 || count > mb_most(function)) return MB_BAD_LENGTH;
    const std::size_t wanted = bits ? (count + 7) / 8 : 2 * count;
    if (wanted > held.size) return MB_BAD_LENGTH;
    const auto hi = [](std::size_t v) { return static_cast<std::uint8_t>(v >> 8); };
    const auto lo = [](std::size_t v) { return static_cast<std::uint8_t>(v); };
    S7Data pdu = {static_cast<std::uint8_t>(function), hi(first), lo(first)};
    if (!mode) pdu.insert(pdu.end(), {hi(count), lo(count)});
    else {
        const S7Data data = held.get();
        if (function == 5) pdu.insert(pdu.end(), {static_cast<std::uint8_t>(data[0] & 1 ? 0xFF : 0), 0});
        else if (function == 6) pdu.insert(pdu.end(), {data[0], data[1]});
        else {
            const S7Data body = bits ? bits_of(data.data(), 0, count) : S7Data(data.begin(), data.begin() + wanted);
            pdu.insert(pdu.end(), {hi(count), lo(count), lo(body.size())});
            pdu.insert(pdu.end(), body.begin(), body.end());
        }
    }
    s.transaction++;
    s.request = {hi(s.transaction), lo(s.transaction), 0, 0, 0, lo(pdu.size() + 1), 1};
    s.request.insert(s.request.end(), pdu.begin(), pdu.end());
    s.function = function;
    s.count = static_cast<std::uint16_t>(count);
    s.running = true;
    s.sent = false;
    s.until = std::chrono::steady_clock::now() + std::chrono::seconds(10);  // for the connection
    return 0;
}

template <class P> void run(MB_CLIENT_& s, P& p, const MB_Held& held) {
    realtime = true;
    s.m_DONE = s.m_BUSY = s.m_ERROR = false;
    const auto fail = [&s](std::uint16_t status) { s.running = false; s.link.drop(); result(s, true, status); };
    if (s.m_DISCONNECT) { s.running = false; s.link.drop(); s.m_STATUS = 0x7000; return; }
    if (!s.running) {
        if (!s.m_REQ) { s.m_STATUS = 0x7000; return; }
        const std::uint16_t problem = mb_start(s, held);
        if (problem) { result(s, true, problem); return; }
    }
    Connection* c = s.link.open(p);
    if (!c) { fail(BAD_PARAMETER); return; }
    if (c->state == Connection::DOWN) { const auto why = c->status; fail(why); return; }
    if (std::chrono::steady_clock::now() > s.until) { fail(MB_NO_ANSWER); return; }
    if (c->state != Connection::UP) { s.m_BUSY = true; s.m_STATUS = 0x7001; return; }
    auto& rx = c->rx;
    if (!s.sent) {
        rx.clear();
        if (!mb_send(*c, s.request)) { fail(BY_PARTNER); return; }
        s.sent = true;
        s.until = std::chrono::steady_clock::now() + std::chrono::seconds(2);  // for the answer
    }
    if (!c->receive(rx.size() < 1024 ? 1024 - rx.size() : 1)) { fail(BY_PARTNER); return; }
    if (rx.size() < 9 || rx.size() < 6u + (rx[4] << 8 | rx[5])) { s.m_BUSY = true; s.m_STATUS = 0x7002; return; }
    const std::size_t length = rx[4] << 8 | rx[5];
    const bool same = length >= 2 && rx[0] == s.request[0] && rx[1] == s.request[1] && (rx[7] & 0x7F) == s.function;
    const S7Data answer(rx.begin() + 7, rx.begin() + std::max<std::size_t>(7, 6 + length));
    rx.erase(rx.begin(), rx.begin() + std::min(rx.size(), 6 + length));
    if (!same) { fail(0x8380); return; }
    if (answer[0] & 0x80) { s.running = false; result(s, true, mb_exception(answer[1])); return; }
    if (s.function <= 4) {
        const std::size_t wanted = s.function <= 2 ? (s.count + 7) / 8 : 2 * s.count;
        if (answer.size() < 2 + wanted) { fail(0x8380); return; }
        S7Data all = held.get();
        if (s.function <= 2) put_bits(all.data(), 0, s.count, answer.data() + 2);
        else std::copy(answer.begin() + 2, answer.begin() + 2 + wanted, all.begin());
        held.put(all);
    }
    s.running = false;
    s.m_DONE = true;
    s.m_STATUS = 0;
}

static void comm_close() {
    for (auto& link : mb_links) link->reset();
    mb_links.clear();
    for (auto& held : s7_jobs)
        if (auto job = held.lock()) job->join();
    s7_jobs.clear();
    s7_links.clear();
    connections.clear();
}
