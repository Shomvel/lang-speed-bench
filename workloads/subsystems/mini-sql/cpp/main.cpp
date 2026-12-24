#include "aggregate.hpp"

bool bench_mini_sql(std::string_view mode, std::span<const uint8_t> input,
                    std::vector<uint8_t> &out) {
    using namespace mini_sql;
    if (mode != "query") return false;
    Reader r{input};
    Catalog db;
    if (!db.load(r)) return false;
    Id queries = r.integer();
    if (!queries || queries > 64) return false;
    Batch batch;
    for (Id i = 0; i < queries; ++i) {
        Parser q{{r.text()}};
        if (!r.valid || !q.parse()) return false;
        Plan plan{db, q};
        if (!plan.bind() || !sql_execute(plan, batch, out)) return false;
    }
    return r.data.empty();
}
