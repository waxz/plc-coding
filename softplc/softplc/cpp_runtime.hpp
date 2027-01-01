// What the generated program needs: S7's types and arithmetic as softplc's interpreter does them (interpreter.py,
// values.py), its IEC timers, counters and edges (instructions/standard.py), and %I, %Q, %M.
#include <ctime>
#include <charconv>
#include <algorithm>
#include <bit>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <deque>
#include <limits>
#include <map>
#include <string>
#include <thread>
#include <vector>
#include <type_traits>
#include <utility>

struct Fault { std::string why; };
static double now_ms = 0;
static std::string stopped;  // why the CPU is in STOP; empty while it runs
static int at = 0, stopped_at = 0;  // the statement running, and the one that stopped the CPU (SITES)
// a program that talks over TCP runs on the wall clock, so a partner sees real time (paced: by this program)
static bool realtime = false, paced = true, walled = false;
static std::chrono::steady_clock::time_point wall;
static void pace() {
    if (!realtime || !paced) return;
    const auto passed = std::chrono::duration_cast<std::chrono::steady_clock::duration>(std::chrono::duration<double, std::milli>(now_ms));
    if (!walled) { wall = std::chrono::steady_clock::now() - passed; walled = true; }
    std::this_thread::sleep_until(wall + passed);
}
static std::uint8_t I_area[65536], Q_area[65536], M_area[65536];
static bool starting = false;  // the startup OBs are running
static void start_values();  // every data block's, and M cleared

static void guard(long& n) {
    if (++n > 1000000) throw Fault{"a loop ran more than a million times (the cycle watchdog)"};
}

// what GET_ERR_ID and GET_ERROR tell, in a block that calls one: instructions/control.py
struct LocalErrors {
    std::int64_t id = 0, reaction = 0;
    void note(std::int64_t what, bool write) { if (!id) id = what, reaction = write ? 0 : 1; }
};
// there instead of a variable that can't be reached: 0, and what is written to it is lost
template <class T> T& nowhere() { static T blank; std::memset(static_cast<void*>(&blank), 0, sizeof blank); return blank; }

template <class T, long long LOW, int N> struct Arr {
    T v[N];
    T& at(std::int64_t i, LocalErrors& errors, bool write) {
        if (i >= LOW && i < LOW + N) return v[i - LOW];
        errors.note(write ? 0x2523 : 0x2522, write);
        return nowhere<T>();
    }
    T& at(std::int64_t i) {
        if (i < LOW || i >= LOW + N) throw Fault{"array index " + std::to_string(i) + " out of bounds"};
        return v[i - LOW];
    }
};

// %I, %Q and %M are big-endian, as on a CPU
template <class T> struct Tag {
    std::uint8_t* area; int byte, bit;
    T get() const {
        if constexpr (std::is_same_v<T, bool>) return area[byte] >> bit & 1;
        else {
            std::uint8_t raw[sizeof(T)];
            for (unsigned n = 0; n < sizeof(T); n++) raw[n] = area[byte + sizeof(T) - 1 - n];
            T value; std::memcpy(&value, raw, sizeof(T)); return value;
        }
    }
    void set(T value) {
        if constexpr (std::is_same_v<T, bool>) area[byte] = value ? area[byte] | (1 << bit) : area[byte] & ~(1 << bit);
        else {
            std::uint8_t raw[sizeof(T)];
            std::memcpy(raw, &value, sizeof(T));
            for (unsigned n = 0; n < sizeof(T); n++) area[byte + n] = raw[sizeof(T) - 1 - n];
        }
    }
};

// ---- values: integers are computed in 64 bits and cut when stored; Reals in double and rounded when stored ----
inline bool val(bool v) { return v; }
template <class T> std::enable_if_t<std::is_integral_v<T> && !std::is_same_v<T, bool>, std::int64_t> val(T v) { return static_cast<std::int64_t>(v); }
inline double val(float v) { return v; }
inline double val(double v) { return v; }
template <class T> auto val(const Tag<T>& tag) { return val(tag.get()); }
template <class T> std::enable_if_t<std::is_class_v<T>, const T&> val(const T& v) { return v; }

// REF_TO: where a variable is; zero is NULL
template <class T> struct Ref {
    T* p;
    friend bool operator==(const Ref& a, const Ref& b) { return a.p == b.p; }
    friend bool operator==(const Ref& a, std::nullptr_t) { return !a.p; }
};
template <class T> Ref<T> refer(T& variable) { return {&variable}; }
template <class T> T& deref(const Ref<T>& r) {
    if (!r.p) throw Fault{"a reference is NULL: it refers to nothing"};
    return *r.p;
}
template <class T> T& deref(const Ref<T>& r, LocalErrors& errors, bool write) {
    if (r.p) return *r.p;
    errors.note(0x2533, write);
    return nowhere<T>();
}
template <class T> void store(Ref<T>& r, std::nullptr_t) { r.p = nullptr; }

template <class T, class V> void store(T& target, const V& value) {
    if constexpr (std::is_same_v<T, bool>) target = value != 0;
    else if constexpr (std::is_integral_v<T> && std::is_floating_point_v<V>)
        target = static_cast<T>(static_cast<std::int64_t>(std::isfinite(value) ? value : 0));
    else target = static_cast<T>(value);
}
template <class T, class V> void store(Tag<T>& tag, const V& value) { T cut{}; store(cut, value); tag.set(cut); }
template <class T> void store(T& target, const T& value) { target = value; }

template <class A, class B> auto and_(A a, B b) { if constexpr (std::is_same_v<A, bool>) return a && b != 0; else return a & b; }
template <class A, class B> auto or_(A a, B b) { if constexpr (std::is_same_v<A, bool> && std::is_same_v<B, bool>) return a || b; else return a | b; }
template <class A, class B> auto xor_(A a, B b) { if constexpr (std::is_same_v<A, bool> && std::is_same_v<B, bool>) return a != b; else return a ^ b; }
template <class A> auto not_(A a) { if constexpr (std::is_same_v<A, bool>) return !a; else return ~a; }
template <class A, class B> auto div_(A a, B b) {
    if constexpr (std::is_floating_point_v<A> || std::is_floating_point_v<B>) {
        const double x = a, y = b;
        if (y == 0) return x > 0 ? HUGE_VAL : x < 0 ? -HUGE_VAL : std::nan("");
        return x / y;
    } else {
        if (b == 0) throw Fault{"integer division by zero"};
        return static_cast<std::int64_t>(a) / static_cast<std::int64_t>(b);
    }
}
template <class A, class B> auto mod_(A a, B b) {
    if (b == 0) throw Fault{"MOD by zero"};
    if constexpr (std::is_floating_point_v<A> || std::is_floating_point_v<B>) return a - b * std::trunc(double(a) / double(b));
    else return static_cast<std::int64_t>(a) % static_cast<std::int64_t>(b);
}

// ---- String and Char: fixed size and zero when empty, as the data blocks are cleared ----
template <int N> struct Str { std::uint8_t len; char c[N]; };
enum class Chr : unsigned char {};
template <int N> std::string val(const Str<N>& s) { return std::string(s.c, s.len); }
inline std::string val(Chr c) { return std::string(1, static_cast<char>(c)); }
template <int N> void store(Str<N>& s, const std::string& text) {  // what does not fit is cut off
    s.len = static_cast<std::uint8_t>(std::min<std::size_t>(text.size(), N));
    std::memcpy(s.c, text.data(), s.len);
}
inline void store(Chr& c, const std::string& text) { c = static_cast<Chr>(text.empty() ? 0 : text[0]); }
inline std::int64_t ord_(const std::string& text) { return text.empty() ? 0 : static_cast<unsigned char>(text[0]); }
inline std::string chr_(std::int64_t code) { return std::string(1, static_cast<char>(code & 0xFF)); }

// positions count from 1; a position or a length outside the text takes what there is
inline std::size_t within(std::int64_t n, const std::string& s) { return static_cast<std::size_t>(std::clamp<std::int64_t>(n, 0, static_cast<std::int64_t>(s.size()))); }
inline std::int64_t len_(const std::string& s) { return static_cast<std::int64_t>(s.size()); }
inline std::string left_(const std::string& s, std::int64_t n) { return s.substr(0, within(n, s)); }
inline std::string right_(const std::string& s, std::int64_t n) { return s.substr(s.size() - within(n, s)); }
inline std::string mid_(const std::string& s, std::int64_t n, std::int64_t p) { const std::size_t at = within(p - 1, s); return s.substr(at, static_cast<std::size_t>(std::max<std::int64_t>(n, 0))); }
inline std::int64_t find_(const std::string& s, const std::string& what) { const auto at = s.find(what); return at == std::string::npos ? 0 : static_cast<std::int64_t>(at) + 1; }
inline std::string delete_(const std::string& s, std::int64_t n, std::int64_t p) {
    if (p < 1 || n <= 0) return s;
    const std::size_t at = within(p - 1, s);
    return s.substr(0, at) + s.substr(at + within(n, s.substr(at)));
}
inline std::string insert_(const std::string& s, const std::string& what, std::int64_t p) { const std::size_t at = within(p, s); return s.substr(0, at) + what + s.substr(at); }
inline std::string replace_(const std::string& s, const std::string& what, std::int64_t n, std::int64_t p) {
    if (p < 1) return s;
    const std::size_t at = within(p - 1, s);
    return s.substr(0, at) + what + s.substr(at + within(n, s.substr(at)));
}
template <class A, class S> void chars_to_strg(A& chars, std::int64_t first, std::int64_t count, S& out) {
    const std::int64_t size = static_cast<std::int64_t>(std::size(chars.v));
    if (!count) count = size;
    if (first < 0 || count < 0 || first + count > size) throw Fault{"Chars_TO_Strg: outside the array"};
    std::string text;
    for (std::int64_t n = 0; n < count; n++) text += static_cast<char>(chars.v[first + n]);
    store(out, text.substr(0, text.find('\0')));
}
template <class A> std::int64_t strg_to_chars(const std::string& text, A& chars, std::int64_t first) {
    const std::int64_t size = static_cast<std::int64_t>(std::size(chars.v)), count = static_cast<std::int64_t>(text.size());
    if (first < 0 || first + count > size) throw Fault{"Strg_TO_Chars: outside the array"};
    for (std::int64_t n = 0; n < count; n++)
        chars.v[first + n] = static_cast<std::remove_reference_t<decltype(chars.v[0])>>(static_cast<unsigned char>(text[n]));
    return count;
}

// ---- Serialize and Deserialize: S7's standard layout, as layout.py. Bools in a row share a byte; 16 bits and
// more, texts, structs and arrays start on an even byte; numbers are big-endian ----
struct Cursor {
    long long byte = 0;
    int bit = 0;
    void to_byte() { if (bit) { byte++; bit = 0; } }
    void to_word() { to_byte(); if (byte % 2) byte++; }
    void next_bit() { if (++bit == 8) { byte++; bit = 0; } }
};
struct Bytes { std::vector<std::uint8_t> v; };  // a variable's bytes in that layout
struct Writer : Cursor {
    std::map<long long, std::uint8_t> out;
    explicit Writer(long long start) { if (start < 0) throw Fault{"Serialize: POS is negative"}; byte = start; from = start; }
    long long from;
    void flag(bool v) { if (v) out[byte] |= std::uint8_t(1 << bit); else out[byte] &= std::uint8_t(~(1 << bit)); next_bit(); }
    void one(std::uint8_t v) { to_byte(); out[byte++] = v; }
    template <class T> void num(T v) {
        to_word();
        std::uint8_t raw[sizeof(T)];
        std::memcpy(raw, &v, sizeof(T));
        for (unsigned n = 0; n < sizeof(T); n++) out[byte++] = raw[sizeof(T) - 1 - n];
    }
    template <int N> void text(const Str<N>& s) {
        to_word();
        out[byte++] = N; out[byte++] = s.len;
        for (int n = 0; n < N; n++) out[byte++] = n < s.len ? std::uint8_t(s.c[n]) : 0;
    }
    // a WString holds here the characters that a byte holds; on a CPU each has two bytes, after two lengths of two
    template <int N> void wide(const Str<N>& s) {
        num(static_cast<std::uint16_t>(N)); num(static_cast<std::uint16_t>(s.len));
        for (int n = 0; n < N; n++) num(static_cast<std::uint16_t>(n < s.len ? static_cast<unsigned char>(s.c[n]) : 0));
    }
    void wide(Chr c) { num(static_cast<std::uint16_t>(static_cast<unsigned char>(c))); }
    template <class T> void nano(T v) { num(static_cast<T>(v * 1000000)); }  // milliseconds in here, nanoseconds on a CPU
    void load(const Bytes& held) { for (std::size_t n = 0; n < held.v.size(); n++) out[static_cast<long long>(n)] = held.v[n]; }
    void flat(Bytes& held) {  // all of it, from byte 0; what nothing wrote is 0
        to_byte();
        std::size_t size = static_cast<std::size_t>(byte);
        if (!out.empty()) size = std::max(size, static_cast<std::size_t>(out.rbegin()->first) + 1);
        held.v.assign(size, 0);
        for (const auto& [at, value] : out) held.v[static_cast<std::size_t>(at)] = value;
    }
    template <class A> bool into(A& target) {  // false: it does not fit, and nothing is written
        to_byte();
        if (byte > static_cast<long long>(std::size(target.v))) return false;
        for (long long n = from; n < byte; n++) target.v[n] = static_cast<std::remove_reference_t<decltype(target.v[0])>>(out.count(n) ? out[n] : 0);
        return true;
    }
};
struct Short {};
template <class A> struct Reader : Cursor {
    const A& data;
    Reader(const A& source, long long start) : data(source) { if (start < 0) throw Fault{"Deserialize: POS is negative"}; byte = start; }
    std::uint8_t peek(long long n) const { return static_cast<std::uint8_t>(data.v[n]); }
    void need(long long count) const { if (byte + count > static_cast<long long>(std::size(data.v))) throw Short{}; }
    bool flag() { need(1); const bool v = peek(byte) >> bit & 1; next_bit(); return v; }
    std::uint8_t one() { to_byte(); need(1); return peek(byte++); }
    template <class T> void num(T& v) {
        to_word();
        need(sizeof(T));
        std::uint8_t raw[sizeof(T)];
        for (unsigned n = 0; n < sizeof(T); n++) raw[sizeof(T) - 1 - n] = peek(byte++);
        std::memcpy(&v, raw, sizeof(T));
    }
    template <int N> void text(Str<N>& s) {
        to_word();
        need(2 + N);
        s.len = static_cast<std::uint8_t>(std::min<int>(peek(byte + 1), N));
        for (int n = 0; n < s.len; n++) s.c[n] = static_cast<char>(peek(byte + 2 + n));
        byte += 2 + N;
    }
    Chr narrow(std::uint16_t code) { if (code > 255) throw Fault{"a character of a WString that the C++ program can't hold"}; return static_cast<Chr>(code); }
    template <int N> void wide(Str<N>& s) {
        std::uint16_t most, count, code;
        to_word(); need(4 + 2 * N);
        num(most); num(count);
        s.len = static_cast<std::uint8_t>(std::min<int>(count, N));
        for (int n = 0; n < N; n++) { num(code); if (n < s.len) s.c[n] = static_cast<char>(narrow(code)); }
    }
    void wide(Chr& c) { std::uint16_t code; num(code); c = narrow(code); }
    template <class T> void nano(T& v) { num(v); v /= 1000000; }
};

// ---- "DB".DBW0, PEEK and POKE: I, Q, M and the data blocks with standard access, by the byte, big-endian ----
struct DbArea { void (*load)(Bytes&); void (*save)(Bytes&); };
static std::map<long long, DbArea> db_areas;  // by number (below 0: a block without one)

struct Memory {  // one area, for one access
    Bytes held;
    std::uint8_t* data = nullptr;
    long long size = 0;
    const DbArea* db = nullptr;
    Memory(long long area, long long number) {
        if (area == 0x81) data = I_area, size = 65536;
        else if (area == 0x82) data = Q_area, size = 65536;
        else if (area == 0x83) data = M_area, size = 65536;
        else if (area == 0x84) {
            const auto found = db_areas.find(number);
            if (found == db_areas.end()) throw Fault{"PEEK/POKE: there is no data block " + std::to_string(number) + " with standard access"};
            db = &found->second;
            db->load(held);
            data = held.v.data(), size = static_cast<long long>(held.v.size());
        } else throw Fault{"PEEK/POKE: there is no area " + std::to_string(area)};
    }
    std::uint8_t* at(long long byte, long long count) {
        if (byte < 0 || count < 0 || byte + count > size) throw Fault{"access to byte " + std::to_string(byte) + " outside the area"};
        return data + byte;
    }
    void done() { if (db) db->save(held); }
};
inline std::int64_t peek(long long area, long long number, long long byte, int count) {
    Memory m(area, number);
    const std::uint8_t* from = m.at(byte, count);
    std::uint64_t out = 0;
    for (int n = 0; n < count; n++) out = out << 8 | from[n];
    return static_cast<std::int64_t>(out);
}
inline void poke(long long area, long long number, long long byte, int count, std::int64_t value) {
    Memory m(area, number);
    std::uint8_t* to = m.at(byte, count);
    for (int n = 0; n < count; n++) to[n] = static_cast<std::uint8_t>(static_cast<std::uint64_t>(value) >> 8 * (count - 1 - n));
    m.done();
}
inline bool peek_bit(long long area, long long number, long long byte, long long bit) {
    if (bit < 0 || bit > 7) throw Fault{"PEEK_BOOL: a bit is 0..7"};
    return peek(area, number, byte, 1) >> bit & 1;
}
inline void poke_bit(long long area, long long number, long long byte, long long bit, bool value) {
    if (bit < 0 || bit > 7) throw Fault{"POKE_BOOL: a bit is 0..7"};
    const std::int64_t held = peek(area, number, byte, 1);
    poke(area, number, byte, 1, value ? held | (1 << bit) : held & ~(1 << bit));
}
inline void poke_blk(long long area, long long number, long long byte, long long to_area, long long to_number, long long to, long long count) {
    std::vector<std::uint8_t> moved;
    { Memory from(area, number); const std::uint8_t* p = from.at(byte, count); moved.assign(p, p + count); }
    Memory target(to_area, to_number);
    std::copy(moved.begin(), moved.end(), target.at(to, count));
    target.done();
}
// "DB".DBW2 and "DB".DBX2.3
template <int W> struct Abs { long long number, byte; int bit; };
template <int W> Abs<W> absolute(long long number, long long byte, int bit = 0) { return {number, byte, bit}; }
template <int W> auto val(Abs<W> a) {
    if constexpr (W == 1) return peek_bit(0x84, a.number, a.byte, a.bit);
    else return peek(0x84, a.number, a.byte, W / 8);
}
template <int W, class V> void store(Abs<W> a, const V& value) {
    if constexpr (W == 1) poke_bit(0x84, a.number, a.byte, a.bit, value != 0);
    else poke(0x84, a.number, a.byte, W / 8, static_cast<std::int64_t>(value));
}

// ---- functions ----
template <class A, class B> auto min_(A a, B b) { using C = std::common_type_t<A, B>; return std::min<C>(a, b); }
template <class A, class B> auto max_(A a, B b) { using C = std::common_type_t<A, B>; return std::max<C>(a, b); }
template <class T, class V> T conv(V value) {  // X_TO_Y: a Real to an integer rounds, a half to the even number
    T cut{};
    if constexpr (std::is_integral_v<T> && std::is_floating_point_v<V>) store(cut, std::nearbyint(value));
    else store(cut, value);
    return cut;
}

// a slice of a number, x.%X3 or w.%B1: W bits from bit SHIFT
template <class T, int W> struct Part { T& target; int shift; };
template <int W, class T> Part<T, W> part(T& target, int shift) { return {target, shift}; }
template <class T, int W> auto val(Part<T, W> p) {
    const std::uint64_t bits = static_cast<std::uint64_t>(val(p.target)) >> p.shift & ((1ull << W) - 1);
    if constexpr (W == 1) return bits != 0;
    else return static_cast<std::int64_t>(bits);
}
template <class T, int W, class V> void store(Part<T, W> p, const V& value) {
    const std::uint64_t mask = (1ull << W) - 1;
    std::uint64_t given;
    if constexpr (W == 1) given = value != 0;
    else given = static_cast<std::uint64_t>(value) & mask;
    const std::uint64_t all = static_cast<std::uint64_t>(val(p.target));
    store(p.target, static_cast<std::int64_t>((all & ~(mask << p.shift)) | (given << p.shift)));
}

// SHL, SHR, ROL, ROR within the width of T, the data type of IN
enum Shift { SHL_, SHR_, ROL_, ROR_ };
template <class T, Shift OP> std::int64_t shift(std::int64_t value, std::int64_t n) {
    if (n < 0) throw Fault{"a shift by a negative number of bits"};
    using U = std::make_unsigned_t<T>;
    constexpr int bits = sizeof(T) * 8;
    const U v = static_cast<U>(value);
    U out = 0;
    if constexpr (OP == SHL_) { if (n < bits) out = static_cast<U>(v << n); }
    else if constexpr (OP == SHR_) { if (n < bits) out = static_cast<U>(v >> n); }
    else {
        n %= bits;
        if (!n) out = v;
        else if constexpr (OP == ROL_) out = static_cast<U>(v << n | v >> (bits - n));
        else out = static_cast<U>(v >> n | v << (bits - n));
    }
    return val(static_cast<T>(out));
}
template <class T> std::int64_t swap_(std::int64_t value) {  // SWAP: the bytes the other way round
    std::uint64_t v = static_cast<std::uint64_t>(value), out = 0;
    for (unsigned n = 0; n < sizeof(T); n++) { out = out << 8 | (v & 0xFF); v >>= 8; }
    return val(static_cast<T>(out));
}
inline std::int64_t deco_(std::int64_t n) { return static_cast<std::int64_t>(std::uint32_t(1) << (((n % 32) + 32) % 32)); }
inline std::int64_t enco_(std::int64_t v) { return v ? std::countr_zero(static_cast<std::uint64_t>(v)) : 0; }
inline double frac_(double v) { return v - std::trunc(v); }

// MOVE_BLK and FILL_BLK: count elements, from and to an index of an array (at() checks each one)
template <class A, class B> void move_blk(A& from, std::int64_t i, std::int64_t count, B& to, std::int64_t j) {
    std::deque<std::decay_t<decltype(from.at(i))>> held;  // read all first: the two may overlap
    for (std::int64_t k = 0; k < count; k++) held.push_back(from.at(i + k));
    for (std::int64_t k = 0; k < count; k++) store(to.at(j + k), val(held[static_cast<std::size_t>(k)]));
}
template <class V, class B> void fill_blk(const V& value, std::int64_t count, B& to, std::int64_t j) {
    for (std::int64_t k = 0; k < count; k++) store(to.at(j + k), value);
}

// ---- IEC timers, counters, edges (the instance updates when called) ----
struct TON_ { bool m_IN{}, m_Q{}; std::int32_t m_PT{}, m_ET{}; double start = -1; };
struct TOF_ { bool m_IN{}, m_Q{}; std::int32_t m_PT{}, m_ET{}; double start = -1; };
struct TP_ { bool m_IN{}, m_Q{}; std::int32_t m_PT{}, m_ET{}; double start = -1; bool was{}; };
struct TONR_ { bool m_IN{}, m_R{}, m_Q{}; std::int32_t m_PT{}, m_ET{}; double start = -1, sum = 0; };
struct CTUD_ { bool m_CU{}, m_CD{}, m_R{}, m_LD{}, m_QU{}, m_QD{}, was_up{}, was_down{}; std::int16_t m_PV{}, m_CV{}; };
struct CTU_ { bool m_CU{}, m_R{}, m_Q{}, was{}; std::int16_t m_PV{}, m_CV{}; };
struct CTD_ { bool m_CD{}, m_LD{}, m_Q{}, was{}; std::int16_t m_PV{}, m_CV{}; };
struct R_TRIG_ { bool m_CLK{}, m_Q{}, m{}; };
struct F_TRIG_ { bool m_CLK{}, m_Q{}, m = true; };

inline std::int32_t since(double start, std::int32_t preset) { return static_cast<std::int32_t>(std::min<double>(now_ms - start, preset)); }
inline void run(TON_& s) {
    if (!s.m_IN) { s.start = -1; s.m_Q = false; s.m_ET = 0; return; }
    if (s.start < 0) s.start = now_ms;
    s.m_ET = since(s.start, s.m_PT); s.m_Q = now_ms - s.start >= s.m_PT;
}
inline void run(TOF_& s) {
    if (s.m_IN) { s.start = -1; s.m_Q = true; s.m_ET = 0; return; }
    if (!s.m_Q) return;
    if (s.start < 0) s.start = now_ms;
    s.m_ET = since(s.start, s.m_PT); if (now_ms - s.start >= s.m_PT) s.m_Q = false;
}
inline void run(TP_& s) {
    if (s.m_IN && !s.was && !s.m_Q) { s.start = now_ms; s.m_Q = true; }
    if (s.m_Q) { s.m_ET = since(s.start, s.m_PT); if (now_ms - s.start >= s.m_PT) s.m_Q = false; }
    else if (!s.m_IN) s.m_ET = 0;
    s.was = s.m_IN;
}
inline void run(TONR_& s) {  // adds up the time IN was TRUE; Q and the sum stay until R
    if (s.m_R) { s.start = -1; s.sum = 0; s.m_ET = 0; s.m_Q = false; return; }
    double total = s.sum;
    if (s.m_IN) {
        if (s.start < 0) s.start = now_ms;
        total += now_ms - s.start;
        s.m_Q = total >= s.m_PT;
    } else if (s.start >= 0) { s.sum += now_ms - s.start; s.start = -1; total = s.sum; }
    s.m_ET = static_cast<std::int32_t>(std::min<double>(total, s.m_PT));
}
inline void run(CTUD_& s) {
    const bool up = s.m_CU && !s.was_up, down = s.m_CD && !s.was_down;
    if (s.m_R) s.m_CV = 0;
    else if (s.m_LD) s.m_CV = s.m_PV;
    else if (up && !down && s.m_CV < 32767) s.m_CV++;
    else if (down && !up && s.m_CV > -32768) s.m_CV--;
    s.was_up = s.m_CU; s.was_down = s.m_CD;
    s.m_QU = s.m_CV >= s.m_PV; s.m_QD = s.m_CV <= 0;
}
inline void run(CTU_& s) {
    if (s.m_R) s.m_CV = 0; else if (s.m_CU && !s.was && s.m_CV < 32767) s.m_CV++;
    s.was = s.m_CU; s.m_Q = s.m_CV >= s.m_PV;
}
inline void run(CTD_& s) {
    if (s.m_LD) s.m_CV = s.m_PV; else if (s.m_CD && !s.was && s.m_CV > -32768) s.m_CV--;
    s.was = s.m_CD; s.m_Q = s.m_CV <= 0;
}
inline void run(R_TRIG_& s) { s.m_Q = s.m_CLK && !s.m; s.m = s.m_CLK; }
inline void run(F_TRIG_& s) { s.m_Q = !s.m_CLK && s.m; s.m = s.m_CLK; }

template <class T> void reset_timer(T& s) {  // RESET_TIMER: not started, nothing added up
    s.start = -1; s.m_ET = 0; s.m_Q = false;
    if constexpr (requires { s.sum; }) s.sum = 0;
}
inline std::string show(const std::string& v) { return "'" + v + "'"; }
inline std::string show(bool v) { return v ? "true" : "false"; }
inline std::string show(std::int64_t v) { return std::to_string(v); }
inline std::string show(double v) { char text[40]; std::snprintf(text, sizeof text, "%.9g", v); return text; }

// ---- the clock: from this machine's time when the program started, on with the cycles. A DTL in microseconds since
// 1970, as instructions/clock.py ----
static std::int64_t clock_origin_us = 0;
inline void clock_start() {
    clock_origin_us = std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::system_clock::now().time_since_epoch()).count();
}
struct Moment { std::int64_t us; };
template <class D> concept Dtl = requires(D d) { d.m_NANOSECOND; d.m_WEEKDAY; };
template <Dtl D> std::int64_t micros(const D& d) {
    using namespace std::chrono;
    const year_month_day date{year{static_cast<int>(val(d.m_YEAR))}, month{static_cast<unsigned>(val(d.m_MONTH))}, day{static_cast<unsigned>(val(d.m_DAY))}};
    if (!date.ok() || val(d.m_HOUR) > 23 || val(d.m_MINUTE) > 59 || val(d.m_SECOND) > 59) throw Fault{"a DTL that is not a date and time"};
    return ((static_cast<std::int64_t>(sys_days{date}.time_since_epoch().count()) * 24 + val(d.m_HOUR)) * 60 + val(d.m_MINUTE)) * 60000000LL
           + val(d.m_SECOND) * 1000000LL + val(d.m_NANOSECOND) / 1000;
}
inline std::int64_t micros(Moment m) { return m.us; }
template <Dtl D> void store(D& d, Moment m) {
    using namespace std::chrono;
    const sys_time<microseconds> at{microseconds{m.us}};
    const auto days_ = floor<days>(at);
    const year_month_day date{days_};
    const std::int64_t left = (at - days_).count();
    store(d.m_YEAR, static_cast<int>(date.year()));
    store(d.m_MONTH, static_cast<unsigned>(date.month()));
    store(d.m_DAY, static_cast<unsigned>(date.day()));
    store(d.m_WEEKDAY, weekday{days_}.c_encoding() + 1);  // 1 is Sunday
    store(d.m_HOUR, left / 3600000000LL);
    store(d.m_MINUTE, left / 60000000LL % 60);
    store(d.m_SECOND, left / 1000000LL % 60);
    store(d.m_NANOSECOND, left % 1000000LL * 1000);
}
inline std::int64_t zone_us(std::int64_t utc_us) {  // local time less UTC
    const std::time_t at = static_cast<std::time_t>(utc_us / 1000000);
    std::tm local{};
#ifdef _WIN32
    localtime_s(&local, &at);
    return (static_cast<std::int64_t>(_mkgmtime(&local)) - at) * 1000000;
#else
    localtime_r(&at, &local);
    return (static_cast<std::int64_t>(timegm(&local)) - at) * 1000000;
#endif
}
// SET_TIMEZONE's rules, as instructions/clock.py's Zone; minutes
struct Zone {
    bool set = false;
    std::int64_t bias = 0, saving = 0, change[2][5] = {};  // month, week, weekday, hour, minute
    static std::int64_t at(int year_, const std::int64_t (&c)[5]) {
        using namespace std::chrono;
        const auto wanted = weekday{static_cast<unsigned>(c[2] - 1)};
        const year_month ym{year{year_}, month{static_cast<unsigned>(c[0])}};
        sys_days day = sys_days{ym / wanted[1]} + days{7 * (c[1] - 1)};
        if (year_month_day{day}.month() != ym.month()) day -= days{7};
        return (static_cast<std::int64_t>(day.time_since_epoch().count()) * 1440 + c[3] * 60 + c[4]) * 60000000LL;
    }
    std::int64_t local(std::int64_t utc) const {
        using namespace std::chrono;
        const std::int64_t standard = utc + bias * 60000000LL, later = standard + saving * 60000000LL;
        if (!saving) return standard;
        const int y = static_cast<int>(year_month_day{floor<days>(sys_time<microseconds>{microseconds{standard}})}.year());
        const std::int64_t begin = at(y, change[0]), end = at(y, change[1]);
        const bool began = standard >= begin, ended = later >= end;
        return (begin < end ? began && !ended : began || !ended) ? later : standard;
    }
    std::int64_t system(std::int64_t given) const {
        const std::int64_t early = given - (bias + saving) * 60000000LL;
        return local(early) == given ? early : given - bias * 60000000LL;
    }
};
static Zone zone;
struct SET_TIMEZONE_ { bool m_REQ{}, m_DONE{}, m_BUSY{}, m_ERROR{}, m__REQ{}; std::uint16_t m_STATUS = 0x7000; };
template <class R> void run(SET_TIMEZONE_& s, R& r) {
    const bool start = s.m_REQ && !s.m__REQ;
    s.m__REQ = s.m_REQ;
    std::uint16_t status = 0x7000;
    if (s.m_BUSY) {
        Zone z{true, r.m_BIAS, r.m_DAYLIGHTBIAS,
               {{r.m_DAYLIGHTSTARTMONTH, r.m_DAYLIGHTSTARTWEEK, r.m_DAYLIGHTSTARTWEEKDAY, r.m_DAYLIGHTSTARTHOUR, r.m_DAYLIGHTSTARTMINUTE},
                {r.m_STANDARDSTARTMONTH, r.m_STANDARDSTARTWEEK, r.m_STANDARDSTARTWEEKDAY, r.m_STANDARDSTARTHOUR, r.m_STANDARDSTARTMINUTE}}};
        bool good = z.bias >= -1439 && z.bias <= 1439 && z.saving >= 0 && z.saving <= 120;
        if (z.saving)
            for (const auto& c : z.change)
                good = good && c[0] >= 1 && c[0] <= 12 && c[1] >= 1 && c[1] <= 5 && c[2] >= 1 && c[2] <= 7 && c[3] <= 23 && c[4] <= 59;
        status = good ? 0 : 0x808F;
        if (good) zone = z;
    } else if (start) status = 0x7001;
    s.m_BUSY = status == 0x7001; s.m_DONE = !status; s.m_ERROR = status == 0x808F; s.m_STATUS = status;
}
inline std::int64_t now_us() { return clock_origin_us + static_cast<std::int64_t>(now_ms * 1000); }
template <Dtl D> std::int16_t read_clock(D& out, bool local) {
    store(out, Moment{!local ? now_us() : zone.set ? zone.local(now_us()) : now_us() + zone_us(now_us())});
    return 0;
}
template <class D> std::int16_t write_clock(const D& in, bool local) {
    const std::int64_t at = micros(in);
    clock_origin_us += (!local ? at : zone.set ? zone.system(at) : at - zone_us(at)) - now_us();
    return 0;
}
template <class A, class B> auto t_shift(const A& a, const B& span, int sign) {
    if constexpr (requires { micros(a); }) return Moment{micros(a) + sign * static_cast<std::int64_t>(span) * 1000};
    else return static_cast<std::int64_t>(a) + sign * static_cast<std::int64_t>(span);
}
template <class A, class B> std::int64_t t_diff(const A& a, const B& b) { return (micros(a) - micros(b)) / 1000; }
inline Moment t_combine(std::int64_t date, std::int64_t ms) { return {(date + 7305) * 86400000000LL + ms * 1000}; }  // 1990-01-01
template <class D> std::int64_t dtl_date(const D& d) { return micros(d) / 86400000000LL - 7305; }
template <class D> std::int64_t dtl_tod(const D& d) { return micros(d) % 86400000000LL / 1000; }
template <class T> double runtime_(T& memory) {
    const double now = now_ms / 1000, passed = now - val(memory);
    store(memory, now);
    return passed;
}

// ---- STRG_VAL, VAL_STRG, S_CONV, MOVE_BLK_VARIANT, as instructions/convert.py ----
inline std::string plain_(const std::string& s) { return s; }
template <int N> std::string plain_(const Str<N>& s) { return std::string(s.c, s.c + s.len); }
inline std::string plain_(Chr c) { return std::string(1, static_cast<char>(c)); }

// the number's end in `text`, from the start: sign, digits, a point, and with `exponent` an E
inline std::size_t number_end(const std::string& text, bool exponent) {
    std::size_t at = 0, digits = 0;
    const auto digit = [&](std::size_t n) { return n < text.size() && text[n] >= '0' && text[n] <= '9'; };
    if (at < text.size() && (text[at] == '+' || text[at] == '-')) at++;
    while (digit(at)) at++, digits++;
    if (at < text.size() && text[at] == '.') {
        std::size_t after = at + 1;
        while (digit(after)) after++, digits++;
        at = after;
    }
    if (!digits) return 0;
    if (exponent && at < text.size() && (text[at] == 'e' || text[at] == 'E')) {
        std::size_t after = at + 1;
        if (after < text.size() && (text[after] == '+' || text[after] == '-')) after++;
        if (digit(after)) {
            while (digit(after)) after++;
            at = after;
        }
    }
    return at;
}
template <class T> T parse_number(std::string text, unsigned format) {
    const char decimal = format & 1 ? ',' : '.', ignored = format & 1 ? '.' : ',';
    std::string kept;
    for (std::size_t n = text.find_first_not_of(' '); n < text.size(); n++)
        if (text[n] != ignored) kept += text[n] == decimal ? '.' : text[n];
    const std::string found = kept.substr(0, number_end(kept, format & 2));
    if (found.empty()) return T{};
    if constexpr (std::is_floating_point_v<T>) return static_cast<T>(std::strtod(found.c_str(), nullptr));
    else {
        if (found.find_first_of(".eE") == std::string::npos) {  // whole digits are kept exact
            const char* start = found.c_str() + (found[0] == '+');
            T value{};
            const auto done = std::from_chars(start, found.c_str() + found.size(), value);
            return done.ec == std::errc{} ? value : T{};
        }
        const double value = std::nearbyint(std::strtod(found.c_str(), nullptr));
        if (!(value >= static_cast<double>(std::numeric_limits<T>::min()) && value <= static_cast<double>(std::numeric_limits<T>::max()))) return T{};
        return static_cast<T>(value);
    }
}
template <class T> std::int16_t strg_val(const auto& in, unsigned format, long long position, T& out) {
    if (format > 3) throw Fault{"STRG_VAL: there is no such FORMAT"};
    const std::string text = plain_(in);
    const bool usable = position >= 1 && position <= static_cast<long long>(text.size());
    out = parse_number<T>(usable ? text.substr(position - 1) : std::string(), format);  // in the variable's own range
    return 0;
}

template <class V> std::string format_number(V value, int precision, unsigned format) {
    char buffer[512];
    if constexpr (std::is_floating_point_v<V>)
        if (!std::isfinite(value)) return std::isnan(value) ? "NaN" : value > 0 ? "+INF" : "-INF";
    const bool negative = value < V{};
    std::string body;
    if (format & 2) {
        std::snprintf(buffer, sizeof buffer, "%.*E", precision, std::fabs(static_cast<double>(value)));
        const std::string whole = buffer;
        const auto e = whole.find('E');
        const int exponent = std::atoi(whole.c_str() + e + 1);
        body = whole.substr(0, e) + "E" + (exponent < 0 ? "" : "+") + std::to_string(exponent);
    } else if constexpr (std::is_floating_point_v<V>) {
        std::snprintf(buffer, sizeof buffer, "%.*f", precision, std::fabs(static_cast<double>(value)));
        body = buffer;
    } else {
        std::uint64_t magnitude = static_cast<std::uint64_t>(value);
        if (negative) magnitude = 0 - magnitude;
        body = std::to_string(magnitude);
        if (static_cast<int>(body.size()) < precision + 1) body.insert(0, precision + 1 - body.size(), '0');
        if (precision) body.insert(body.size() - precision, ".");
    }
    if (format & 1)
        for (char& c : body) if (c == '.') c = ',';
    return (negative ? "-" : format & 4 ? "+" : "") + body;
}
template <class V, class P, int N> std::int16_t val_strg(V value, int size, int precision, unsigned format, P& position, Str<N>& out) {
    if (format > 7) throw Fault{"VAL_STRG: there is no such FORMAT"};
    std::string written = format_number(value, precision, format);
    const int width = size ? size : static_cast<int>(written.size()), start = static_cast<int>(val(position));
    if (start < 1 || start - 1 + width > N) return 0;  // it does not fit into the String: nothing is written
    written = static_cast<int>(written.size()) <= width ? std::string(width - written.size(), ' ') + written : std::string(width, ' ');
    std::string held = plain_(out);
    if (static_cast<int>(held.size()) < start - 1) held.append(start - 1 - held.size(), ' ');
    const std::string rest = static_cast<int>(held.size()) > start - 1 + width ? held.substr(start - 1 + width) : "";
    store(out, held.substr(0, start - 1) + written + rest);
    return 0;
}

template <class T> std::int16_t s_conv(const auto& in, T& out) {
    const std::string text = plain_(in);
    if constexpr (requires { out.c; out.len; } || std::is_same_v<T, Chr>) store(out, text);
    else {
        const std::size_t first = text.find_first_not_of(' ');
        const std::string number = first == std::string::npos ? "" : text.substr(first);
        out = !number.empty() && number_end(number, false) == number.size() ? parse_number<T>(number, 0) : T{};
    }
    return 0;
}

// ---- ATH, HTA ----
template <class T> concept TextLike = requires(const T& t) { t.c; t.len; };
template <class T> concept ArrayLike = requires(const T& t) { t.v; };
inline std::vector<std::uint32_t> codes(const std::string& s) { return std::vector<std::uint32_t>(reinterpret_cast<const unsigned char*>(s.data()), reinterpret_cast<const unsigned char*>(s.data()) + s.size()); }
template <class T> std::vector<std::uint32_t> codes(const T& x) {  // the character each element is
    if constexpr (TextLike<T>) return codes(plain_(x));
    else if constexpr (ArrayLike<T>) {
        std::vector<std::uint32_t> out;
        for (const auto& e : x.v) out.push_back(static_cast<std::uint32_t>(e));
        return out;
    } else return {static_cast<std::uint32_t>(x)};
}
inline void bytes_into(std::vector<std::uint8_t>& out, const std::string& s) { out.insert(out.end(), s.begin(), s.end()); }
template <class T> void bytes_into(std::vector<std::uint8_t>& out, const T& x) {
    if constexpr (TextLike<T>) bytes_into(out, plain_(x));
    else if constexpr (ArrayLike<T>) for (const auto& e : x.v) bytes_into(out, e);
    else for (int n = sizeof(T) - 1; n >= 0; n--) out.push_back(static_cast<std::uint8_t>(static_cast<std::uint64_t>(x) >> 8 * n));
}
template <int N> constexpr int room_(const Str<N>*) { return N; }
template <class T> void put_bytes(T& x, const std::vector<std::uint8_t>& from, std::size_t& next) {  // the highest first
    for (int n = sizeof(T) - 1; n >= 0 && next < from.size(); n--) {
        const std::uint64_t mask = 0xFFull << 8 * n;
        x = static_cast<T>((static_cast<std::uint64_t>(x) & ~mask) | static_cast<std::uint64_t>(from[next++]) << 8 * n);
    }
}
template <class I, class O> std::int64_t ath(const I& in, std::int64_t count, O& out) {
    const auto given = codes(in);
    if (count < 0 || count > static_cast<std::int64_t>(given.size())) return 0x8182;
    std::string digits;
    std::int64_t status = 0;
    for (std::int64_t n = 0; n < count; n++) {
        const std::uint32_t c = given[n], big = c >= 'a' && c <= 'f' ? c - 32 : c;
        const bool good = (big >= '0' && big <= '9') || (big >= 'A' && big <= 'F');
        if (!good) status = 7;
        digits += good ? static_cast<char>(big) : '0';
    }
    if constexpr (TextLike<O>) {
        if (count > room_(&out)) return 0x8482;
        store(out, digits);
    } else if constexpr (std::is_same_v<O, Chr>) {
        if (count > 1) return 0x8482;
        if (count) store(out, digits);
    } else {
        const auto value = [](char c) { return c <= '9' ? c - '0' : c - 'A' + 10; };
        std::vector<std::uint8_t> bytes;
        for (std::size_t n = 0; n < digits.size(); n += 2)
            bytes.push_back(static_cast<std::uint8_t>(value(digits[n]) << 4 | (n + 1 < digits.size() ? value(digits[n + 1]) : 0)));
        std::size_t next = 0;
        if constexpr (ArrayLike<O>) {
            if constexpr (std::is_same_v<std::remove_reference_t<decltype(out.v[0])>, Chr>) {
                if (digits.size() > std::size(out.v)) return 0x8482;
                for (std::size_t n = 0; n < digits.size(); n++) out.v[n] = static_cast<Chr>(digits[n]);
            } else {
                if (bytes.size() > sizeof out.v) return 0x8482;
                for (auto& e : out.v) put_bytes(e, bytes, next);
            }
        } else {
            if (bytes.size() > sizeof out) return 0x8482;
            put_bytes(out, bytes, next);
        }
    }
    return status;
}
template <class I, class O> std::int64_t hta(const I& in, std::int64_t count, O& out) {
    std::vector<std::uint8_t> bytes;
    bytes_into(bytes, in);
    if (count < 0 || count > static_cast<std::int64_t>(bytes.size())) return 0x8182;
    std::string digits;
    for (std::int64_t n = 0; n < count; n++) { digits += "0123456789ABCDEF"[bytes[n] >> 4]; digits += "0123456789ABCDEF"[bytes[n] & 15]; }
    std::size_t room = 0;
    if constexpr (ArrayLike<O>) {
        room = std::size(out.v);
        for (std::size_t n = 0; n < std::min(room, digits.size()); n++) out.v[n] = static_cast<std::remove_reference_t<decltype(out.v[0])>>(digits[n]);
    } else {
        room = room_(&out);
        store(out, digits);
    }
    return digits.size() > room ? 0x8482 : 0;
}

// ---- ReadFromArrayDB and the like, as instructions/arraydb.py; variable: of the elements' data type ----
template <bool WRITE, class T, long long LOW, int N, class V> std::int64_t array_db(Arr<T, LOW, N>& array, std::int64_t index, V&& variable) {
    if (index < LOW || index >= LOW + N) return 0x8282 - 65536;
    if constexpr (WRITE) store(array.v[index - LOW], val(variable));
    else store(variable, val(array.v[index - LOW]));
    return 0;
}
struct ArrayDbl { bool m_REQ{}, m_BUSY{}, m_DONE{}, m__REQ{}; std::int32_t m_INDEX{}; std::int16_t m_ERROR{}; };
using ReadFromArrayDBL_ = ArrayDbl;
using WriteToArrayDBL_ = ArrayDbl;
template <class JOB> void array_dbl(ArrayDbl& s, JOB job) {
    const bool start = s.m_REQ && !s.m__REQ;
    s.m__REQ = s.m_REQ;
    s.m_DONE = false;
    if (s.m_BUSY) {
        s.m_BUSY = false;
        const std::int64_t status = job();
        s.m_ERROR = static_cast<std::int16_t>(status == 0x8282 - 65536 ? 0x8382 : status);
        s.m_DONE = !status;
    } else if (start) { s.m_BUSY = true; s.m_ERROR = 0; }
}

inline std::int64_t init_rd(bool asked) {
    if (!asked) return 0;
    if (!starting) return 0x80B5 - 65536;
    start_values();
    return 0;
}
template <class E> void get_error(LocalErrors& errors, E& into, int kind, std::int64_t number) {
    if (!errors.id) return;
    store(into.m_ERROR_ID, errors.id);
    into.m_FLAGS = 0;
    store(into.m_REACTION, errors.reaction);
    store(into.m_CODE_ADDRESS.m_BLOCK_TYPE, kind);
    store(into.m_CODE_ADDRESS.m_CB_NUMBER, number);
    errors.id = 0;
}

template <class T> T string_to(const auto& in) {
    T out{};
    s_conv(in, out);
    return out;
}

template <class A, class B> std::int16_t move_variant(const A& source, long long count, long long first, long long at, B& target) {
    if (first < 0 || at < 0 || count < 0 || first + count > static_cast<long long>(std::size(source.v))
        || at + count > static_cast<long long>(std::size(target.v))) return -32588;
    std::vector<std::remove_cvref_t<decltype(source.v[0])>> moved(std::begin(source.v) + first, std::begin(source.v) + first + count);
    for (long long n = 0; n < count; n++) target.v[at + n] = moved[n];
    return 0;
}
