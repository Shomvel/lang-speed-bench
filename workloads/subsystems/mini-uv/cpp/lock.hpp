#pragma once
#include "plan.hpp"

namespace mini_uv {
inline bool write_lock(const Index &db, string_view input, const Project &project,
                       const Trail &trail, bool solved, vector<uint8_t> &out) {
    auto text = [&](string_view bytes) { out.insert(out.end(), bytes.begin(), bytes.end()); };
    auto label = [&](Span name, Span version) {
        text(name.get(input));
        out.push_back('@');
        text(version.get(input));
    };
    text("# ");
    label(project.name, project.version);
    text("\n");
    if (!solved) {
        text("!\n");
        return true;
    }
    Plan plan;
    if (!plan.build(db, trail, project.edges))
        return false;
    for (auto p : plan.order) {
        const auto &r = db.releases[plan.selected[p]];
        label(db.packages[p].name, r.text);
        for (uint32_t i = r.edges.start; i < r.edges.end; ++i) {
            out.push_back(' ');
            auto q = db.edges[i].pkg;
            label(db.packages[q].name, db.releases[plan.selected[q]].text);
        }
        out.push_back('\n');
    }
    text(".\n");
    return true;
}
} // namespace mini_uv
