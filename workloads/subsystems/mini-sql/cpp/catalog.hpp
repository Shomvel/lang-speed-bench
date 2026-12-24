#pragma once
#include <algorithm>
#include <array>
#include <bit>
#include <cstdint>
#include <cstring>
#include <limits>
#include <memory>
#include <span>
#include <string_view>
#include <vector>

namespace mini_sql {
using Text = std::string_view;
using Bytes = std::span<const uint8_t>;
using Cell = int64_t;
using Id = uint32_t;
constexpr Id width = 1024, max_fields = 16, max_tables = 8;
constexpr Cell max_cell = std::numeric_limits<Cell>::max();

inline bool same(Text a, Text b) {
    if (a.size() != b.size()) return false;
    for (size_t i = 0; i < a.size(); ++i) {
        auto lower = [](char c) { return c >= 'A' && c <= 'Z' ? c + 32 : c; };
        if (lower(a[i]) != lower(b[i])) return false;
    }
    return true;
}

struct Reader {
    Bytes data;
    bool valid = true;

    Id integer() {
        if (data.size() < 4) {
            valid = false;
            return 0;
        }
        Id v = Id(data[0]) | Id(data[1]) << 8 | Id(data[2]) << 16 | Id(data[3]) << 24;
        data = data.subspan(4);
        return v;
    }

    Text text() {
        Id n = integer();
        if (n > data.size() || n > 65536) {
            valid = false;
            return {};
        }
        Text s(reinterpret_cast<const char *>(data.data()), n);
        data = data.subspan(n);
        return s;
    }
};

// Immutable B+ tree. Packed contiguous leaves are linked by position. Each
// internal node identifies a contiguous run of children and its high fence.
struct Fence {
    Id high, begin, count;
};

struct BPlus {
    std::unique_ptr<Id[]> rows;
    std::vector<Fence> nodes;
    Id leaves = 0;

    bool build(std::span<const Id> values, Id high) {
        Id low = *std::min_element(values.begin(), values.end());
        if (high - low > 1'000'000) return false;
        std::vector<Id> offsets(high - low + 1, 0);
        for (auto x : values) ++offsets[x - low];
        Id sum = 0;
        for (auto &n : offsets) {
            Id next = sum + n;
            n = sum;
            sum = next;
        }
        // The prefix sums assign every row slot exactly once.
        rows = std::make_unique_for_overwrite<Id[]>(values.size());
        for (Id i = 0; i < values.size(); ++i)
            rows[offsets[values[i] - low]++] = i;
        Id n = values.size();
        for (Id i = 0; i < n; i += 64) {
            Id end = std::min(n, i + 64);
            nodes.push_back({values[rows[end - 1]], i, end - i});
        }
        leaves = nodes.size();
        Id first = 0;
        while (nodes.size() - first > 1) {
            Id end = nodes.size();
            for (Id i = first; i < end; i += 32) {
                Id after = std::min(end, i + 32);
                nodes.push_back({nodes[after - 1].high, i, after - i});
            }
            first = end;
        }
        return true;
    }

    Id seek(std::span<const Id> values, Cell lower) const {
        Id at = nodes.size() - 1;
        if (nodes[at].high < lower) return values.size();
        while (at >= leaves) {
            at = nodes[at].begin;
            while (nodes[at].high < lower) ++at;
        }
        Id i = nodes[at].begin;
        while (values[rows[i]] < lower) ++i;
        return i;
    }
};

struct Column {
    Text name;
    Id table, kind, high = 0;
    std::unique_ptr<Id[]> cells;
    BPlus index;
};

struct Table {
    Text name;
    Id count;
};

struct Catalog {
    std::vector<Text> dict;
    std::vector<Table> tables;
    std::vector<Column> columns;

    bool load(Reader &r) {
        if (r.integer() != 0x314c5153) return false; // SQL1
        Id nd = r.integer();
        if (nd > 100000) return false;
        dict.reserve(nd);
        for (Id i = 0; i < nd; ++i) {
            auto name = r.text();
            if (!r.valid || (i && dict.back() >= name)) return false;
            dict.push_back(name);
        }
        Id nt = r.integer();
        if (!nt || nt > max_tables) return false;
        for (Id t = 0; t < nt; ++t) {
            Text name = r.text();
            Id rows = r.integer(), count = r.integer();
            if (name.empty() || !rows || rows > 1000000 ||
                !count || count > 32 || columns.size() + count > 64) return false;
            for (auto prev : tables) if (same(prev.name, name)) return false;
            tables.push_back({name, rows});
            for (Id j = 0; j < count; ++j) {
                Column c{};
                c.name = r.text();
                c.table = t;
                c.kind = r.integer();
                if (c.name.empty() || c.kind > 2 || r.data.size() < rows * 4) return false;
                for (auto &prev : columns) if (same(prev.name, c.name)) return false;
                // The whole column is in bounds. The input need not be aligned.
                static_assert(std::endian::native == std::endian::little);
                c.cells = std::make_unique_for_overwrite<Id[]>(rows);
                const auto *data = r.data.data();
                for (Id row = 0; row < rows; ++row) {
                    Id value;
                    std::memcpy(&value, data + row * sizeof(Id), sizeof(Id));
                    c.cells[row] = value;
                    c.high = std::max(c.high, value);
                }
                r.data = r.data.subspan(rows * sizeof(Id));
                if (c.kind == 1 && c.high >= nd) return false;
                if (c.kind == 2 && !c.index.build({c.cells.get(), rows}, c.high)) return false;
                columns.push_back(std::move(c));
            }
        }
        return r.valid;
    }
};
} // namespace mini_sql
