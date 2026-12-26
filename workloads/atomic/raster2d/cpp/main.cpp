#include <algorithm>
#include <cstdint>
#include <span>
#include <string_view>
#include <vector>

namespace raster2d {

struct Point {
    int x;
    int y;
    bool operator==(const Point&) const = default;
};

struct Color {
    uint8_t r, g, b, opacity;
};

struct Reader {
    std::span<const uint8_t> input;
    size_t pos = 0;

    bool has(size_t count) const {
        return count <= input.size() - pos;
    }

    int u16() {
        int value = input[pos] | (input[pos + 1] << 8);
        pos += 2;
        return value;
    }

    uint32_t u32() {
        uint32_t lo = u16();
        return lo | (uint32_t(u16()) << 16);
    }

    bool point(Point& p, uint32_t width, uint32_t height) {
        if (!has(4)) return false;
        p = {u16(), u16()};
        return uint32_t(p.x) <= 16 * width && uint32_t(p.y) <= 16 * height;
    }
};

float lerp(float a, float b, float t) {
    return a + (b - a) * t;
}

// Each level adds three fractional bits. The Q4 inputs are at most 2^14.
int cubic(float a, float b, float c, float d, float t) {
    float ab = lerp(a, b, t);
    float bc = lerp(b, c, t);
    float cd = lerp(c, d, t);
    return int(lerp(lerp(ab, bc, t), lerp(bc, cd, t), t) + 0.5f);
}

struct Edge {
    int x0, y0;
    int dx, dy;
    uint32_t end;
    int winding;
    uint32_t next;
};

struct Crossing {
    uint32_t x;
    int winding;
};

struct Canvas {
    uint32_t width, height;
    std::vector<uint32_t> heads;
    std::vector<Edge> edges;
    std::vector<uint32_t> active;
    std::vector<Crossing> events;
    std::vector<uint8_t> coverage;
    uint32_t first, last; // subrows touched by this path
    uint32_t left, right; // tile range of the current band

    Canvas(uint32_t w, uint32_t h)
        : width(w), height(h), heads(h * 4), coverage(w * 16) {}

    void add(Point a, Point b) {
        int winding = a.y < b.y ? 1 : -1;
        if (winding < 0) std::swap(a, b);
        // Keep sample centers y = 4k + 2 in the half-open vertical extent.
        uint32_t begin = (a.y + 1) / 4;
        uint32_t end = (b.y + 1) / 4;
        if (begin == end) return;
        first = std::min(first, begin);
        last = std::max(last, end);
        edges.push_back({a.x, a.y, b.x - a.x, b.y - a.y, end, winding, heads[begin]});
        heads[begin] = uint32_t(edges.size());  // 1-based link, zero terminates a bucket
    }

    void subdivide(Point a, Point b, Point c, Point d) {
        const float ax = float(a.x), bx = float(b.x), cx = float(c.x), dx = float(d.x);
        const float ay = float(a.y), by = float(b.y), cy = float(c.y), dy = float(d.y);
        Point p = a;
        for (int step = 1; step <= 8; ++step) {
            float t = float(step) * 0.125f;
            Point q{cubic(ax, bx, cx, dx, t), cubic(ay, by, cy, dy, t)};
            add(p, q);
            p = q;
        }
    }

    bool path(Reader& r, uint32_t count) {
        edges.clear();
        first = 4 * height;
        last = 0;
        Point start;
        if (!r.point(start, width, height)) return false;
        Point p = start;
        for (uint32_t i = 0; i < count; ++i) {
            if (!r.has(1)) return false;
            int type = r.input[r.pos++];
            Point b, c, d;
            if (type == 1) {
                if (!r.point(d, width, height)) return false;
                add(p, d);
            } else if (type == 3) {
                if (!r.point(b, width, height)) return false;
                if (!r.point(c, width, height)) return false;
                if (!r.point(d, width, height)) return false;
                subdivide(p, b, c, d);
            } else {
                return false;
            }
            p = d;
        }
        return p == start;
    }

    // Buckets are consumed exactly once, so heads need no per-path clear.
    void crossings(uint32_t y) {
        uint32_t link = heads[y];
        heads[y] = 0;
        while (link) {
            active.push_back(link - 1);
            link = edges[link - 1].next;
        }
        events.clear();
        events.reserve(active.size());
        // Retire expired edges in place, keeping live IDs in insertion order.
        const int sy = int(y * 4 + 2);
        size_t keep = 0;
        for (uint32_t id : active) {
            const Edge& e = edges[id];
            if (y >= e.end) continue;
            active[keep++] = id;
            // Quantize X only after the exact, signed intersection calculation.
            int num = (e.x0 + 2) * e.dy + (sy - e.y0) * e.dx;
            Crossing hit{uint32_t(num) / (uint32_t(e.dy) * 4), e.winding};
            size_t j = events.size();
            events.push_back(hit);
            while (j > 0 && events[j - 1].x > hit.x) {
                events[j] = events[j - 1];
                --j;
            }
            events[j] = hit;
        }
        active.erase(active.begin() + keep, active.end());
    }

    // Each interval contributes 1..4 samples to each intersected pixel.
    void span(uint32_t y, uint32_t begin, uint32_t end) {
        left = std::min(left, begin / 64);
        right = std::max(right, (end + 63) / 64);
        const uint32_t ty_off = (y % 16) * 16;
        const uint32_t px0 = begin / 4, rem0 = begin % 4;
        const uint32_t px1 = end / 4, rem1 = end % 4;
        if (px0 == px1) {
            coverage[(px0 / 16) * 256 + ty_off + (px0 % 16)] += uint8_t(end - begin);
            return;
        }
        uint32_t px = px0;
        if (rem0 != 0) {
            coverage[(px0 / 16) * 256 + ty_off + (px0 % 16)] += uint8_t(4 - rem0);
            px = px0 + 1;
        }
        std::span<uint8_t> cov(coverage);
        while (px < px1) {
            const uint32_t tile = px / 16;
            const uint32_t tx = px % 16;
            const uint32_t run = std::min(px1 - px, 16 - tx);
            for (uint8_t& c : cov.subspan(tile * 256 + ty_off + tx, run)) c += 4;
            px += run;
        }
        if (rem1 != 0) {
            coverage[(px1 / 16) * 256 + ty_off + (px1 % 16)] += uint8_t(rem1);
        }
    }

    // Bit-exact floor((n + 127) / 255) for all n in 0..=65025.
    static uint8_t div255(uint32_t n) {
        const uint32_t t = n + 128;
        return uint8_t((t + (t >> 8)) >> 8);
    }

    static uint8_t over(uint32_t src, uint32_t dst, uint32_t a) {
        return div255(src * a + dst * (255 - a));
    }

    template <bool Opaque>
    void blend_tiles_impl(size_t band, Color color, std::span<uint8_t> frame) {
        // One band at a time: tile-major coverage, row-major destination.
        std::span<uint8_t> cov(coverage);
        const size_t stride = width, end = right;
        for (size_t tile = left; tile < end; ++tile) {
            for (size_t y = 0; y < 16; ++y) {
                const size_t base = tile * 256 + y * 16;
                std::span<uint8_t, 16> samples = cov.subspan(base).template first<16>();
                bool any = false;
                for (uint8_t h : samples) any |= (h != 0);
                if (!any) continue;
                const size_t row = ((band * 16 + y) * stride + tile * 16) * 4;
                std::span<uint8_t, 64> pixels = frame.subspan(row).template first<64>();
                for (size_t x = 0; x < 16; ++x) {
                    uint32_t hits = samples[x];
                    if (!hits) continue;
                    samples[x] = 0;
                    const size_t i = 4 * x;
                    if constexpr (Opaque) {
                        if (hits == 16) {
                            pixels[i] = color.r;
                            pixels[i + 1] = color.g;
                            pixels[i + 2] = color.b;
                            pixels[i + 3] = 255;
                            continue;
                        }
                    }
                    uint32_t a = (color.opacity * hits + 8) / 16;
                    pixels[i] = over(color.r, pixels[i], a);
                    pixels[i + 1] = over(color.g, pixels[i + 1], a);
                    pixels[i + 2] = over(color.b, pixels[i + 2], a);
                    pixels[i + 3] = over(255, pixels[i + 3], a);
                }
            }
        }
    }

    void blend_tiles(size_t band, Color color, std::span<uint8_t> frame) {
        if (left >= right) return;
        if (color.opacity == 255) blend_tiles_impl<true>(band, color, frame);
        else blend_tiles_impl<false>(band, color, frame);
    }

    void rasterize(Color color, std::span<uint8_t> frame) {
        if (first >= last) return;
        active.clear();
        left = width / 16;
        right = 0;
        for (uint32_t y = first; y < last; ++y) {
            crossings(y);
            uint32_t prev = 0;
            int winding = 0;
            for (const auto& hit : events) {
                if (winding != 0 && prev < hit.x) span(y / 4, prev, hit.x);
                winding += hit.winding;
                prev = hit.x;
            }
            // A partial final band must be composited before advancing paths.
            if (y % 64 == 63 || y + 1 == last) {
                blend_tiles(y / 64, color, frame);
                left = width / 16;
                right = 0;
            }
        }
    }
};

} // namespace raster2d

bool bench_raster2d(std::string_view mode, std::span<const uint8_t> input,
                    std::vector<uint8_t>& out) {
    if (mode != "fill" || input.size() < 12) return false;
    if (input[0] != 'R' || input[1] != '2' || input[2] != 'D' || input[3] != '1')
        return false;
    raster2d::Reader r{input, 4};
    uint32_t w = r.u16();
    uint32_t h = r.u16();
    uint32_t n = r.u32();
    if (!w || !h || w > 1024 || h > 1024 || w % 16 || h % 16 || n > 65535)
        return false;
    raster2d::Canvas canvas(w, h);
    out.assign(w * h * 4, 0);
    for (uint32_t i = 0; i < n; ++i) {
        if (!r.has(12)) return false;
        const auto p = r.pos;
        raster2d::Color color{input[p], input[p + 1], input[p + 2], input[p + 3]};
        r.pos += 4;
        uint32_t count = r.u32();
        if (count > 65535 || !canvas.path(r, count)) return false;
        canvas.rasterize(color, out);
    }
    return r.pos == input.size();
}
