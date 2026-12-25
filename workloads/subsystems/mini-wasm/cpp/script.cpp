#include "model.hpp"

namespace mini_wasm {
void emit_word(std::vector<uint8_t> &output, uint64_t bits, uint64_t size) {
    for (uint64_t i = 0; i < size; ++i) {
        output.push_back(static_cast<uint8_t>((bits >> (8 * i))));
    }
}

bool script_run(std::span<const uint8_t> src, Store &s, Checker &c, Machine &vm,
                std::vector<uint8_t> &output, bool strict) {
    Reader rd = Reader{0, src.size(), false};
    if (fixed(src, rd, 4) != 0x31574d) {
        return false;
    }
    uint64_t serial = 0;
    while (rd.p < rd.limit) {
        uint64_t tag = next_byte(src, rd);
        uint64_t status = 0;
        Value value = Value{0, 0};
        if (tag == 0) {
            reset_store(s);
            serial = 0;
            continue;
        }
        if (tag == 1) {
            uint64_t length = fixed(src, rd, 4);
            Reader record = section(rd, length);
            if (rd.bad) {
                return false;
            }
            uint64_t exports_start = s.exports.size();
            status = instantiate(src, record, s, c, vm, serial);
            if (status != 0) {
                s.exports.resize(exports_start);
            }
            serial += 1;
        } else {
            uint64_t mod_id = fixed(src, rd, 4);
            Name key_name = read_name(src, rd, true);
            if ((rd.bad || mod_id >= serial)) {
                return false;
            }
            if (tag == 2) {
                s.bindings.push_back(Binding{mod_id, key_name});
                continue;
            }
            uint64_t idx = find_export(src, s, mod_id, key_name);
            if (idx == s.exports.size()) {
                return false;
            }
            Export item = s.exports[idx];
            if (((tag == 3 || tag == 6) && item.kind == 0)) {
                uint64_t argc = fixed(src, rd, 4);
                Signature sig = s.signatures[s.funcs[item.address].signature];
                if (argc != sig.argc) {
                    return false;
                }
                vm.stack.clear();
                for (uint64_t i = 0; i < argc; ++i) {
                    uint64_t ty = next_byte(src, rd);
                    uint64_t bits = fixed(src, rd, 8);
                    if ((ty != s.params[(sig.params + i)] ||
                         ((ty == 125 || ty == 127) && bits > 0xffffffffULL))) {
                        return false;
                    }
                    vm.stack.push_back(bits);
                }
                if (rd.bad) {
                    return false;
                }
                status = wasm_execute(s, vm, item.address);
                if ((tag == 3 && status == 0)) {
                    value = vm.result;
                }
            } else if ((tag == 4 && item.kind == 3)) {
                GlobalSlot glob = s.globals[item.address];
                value = Value{glob.ty, glob.bits};
            } else if ((tag == 5 && item.kind == 2)) {
                Region mem = s.memories[(item.address - 1)];
                uint64_t n = mem.size * 0x10000;
                emit_word(output, n, 4);
                output.insert(output.end(), s.bytes.begin() + static_cast<ptrdiff_t>(mem.offset),
                              s.bytes.begin() + static_cast<ptrdiff_t>(mem.offset + n));
                continue;
            } else {
                return false;
            }
        }
        if ((strict && status != 0)) {
            return false;
        }
        output.push_back(static_cast<uint8_t>(status));
        output.push_back(static_cast<uint8_t>(value.ty));
        emit_word(output, value.bits, 8);
    }
    return complete(rd);
}
} // namespace mini_wasm
