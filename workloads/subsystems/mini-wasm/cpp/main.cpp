#include "model.hpp"

bool bench_mini_wasm(std::string_view mode, std::span<const uint8_t> input, std::vector<uint8_t> &out) {
    if (mode != "run" && mode != "spec")
        return false;
    mini_wasm::Store store;
    mini_wasm::Checker checker;
    mini_wasm::Machine vm{};
    return mini_wasm::script_run(input, store, checker, vm, out, mode == "run");
}
