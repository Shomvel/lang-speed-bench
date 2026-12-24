#include "lock.hpp"
#include "solver.hpp"
#include <span>

bool bench_mini_uv(std::string_view mode, std::span<const uint8_t> input,
                   std::vector<uint8_t> &out) {
    if (mode != "resolve" || input.empty())
        return false;
    std::string_view text{reinterpret_cast<const char *>(input.data()), input.size()};
    mini_uv::Index db;
    if (!mini_uv::Reader(text).parse(db))
        return false;
    for (const auto &project : db.projects) {
        mini_uv::Solver state(db);
        bool possible;
        if (!state.solve(project, possible) ||
            !mini_uv::write_lock(db, text, project, state.trail, possible, out))
            return false;
    }
    return true;
}
