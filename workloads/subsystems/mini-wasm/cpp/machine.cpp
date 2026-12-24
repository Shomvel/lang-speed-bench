#include "model.hpp"
#include <algorithm>
#include <bit>
#include <cstring>

namespace mini_wasm {
uint64_t grow_memory(Store &s, uint64_t address, uint64_t delta) {
    Region reg = s.memories[address];
    if (delta == 0) {
        return reg.size;
    }
    if (((reg.size + delta) > reg.maximum || (reg.size + delta) > 0x10000)) {
        return 0xffffffffULL;
    }
    uint64_t size = (reg.size * 0x10000);
    uint64_t base = ((reg.offset + size) == s.bytes.size() ? reg.offset : s.bytes.size());
    uint64_t end_pos = ((base + size) + (delta * 0x10000));
    if (end_pos > 0x10000000) {
        return 0xffffffffULL;
    }
    s.bytes.resize(end_pos, 0);
    if (base != reg.offset && size)
        std::copy_n(s.bytes.data() + reg.offset, size, s.bytes.data() + base);
    s.memories[address] = Region{base, (reg.size + delta), reg.maximum};
    return reg.size;
}

bool access_memory(Store &s, Machine &vm, uint64_t address, Instruction ins) {
    Region mem = s.memories[address];
    bool writing = ins.opcode >= 54;
    uint64_t width = (1ULL << (ins.aux & 3));
    uint64_t value = (writing ? take_top(vm.stack) : 0);
    uint64_t offset = ((take_top(vm.stack) & 0xffffffffULL) + ins.arg);
    if ((offset + width) > (mem.size * 0x10000)) {
        return false;
    }
    // Wasm permits unaligned accesses. A fixed-size memcpy is a scalar
    // transfer without unaligned typed loads or strict-aliasing violations.
    static_assert(std::endian::native == std::endian::little);
    auto *bytes = s.bytes.data() + mem.offset + offset;
    auto transfer = [&](size_t n) {
        if (writing) std::memcpy(bytes, &value, n);
        else std::memcpy(&value, bytes, n);
    };
    switch (width) {
        case 1: transfer(1); break;
        case 2: transfer(2); break;
        case 4: transfer(4); break;
        case 8: transfer(8); break;
    }
    if (!writing) {
        if ((ins.aux & 4) && width < 8 && (value & (1ULL << (width * 8 - 1)))) {
            value |= (0xffffffffffffffffULL << (width * 8));
            if ((ins.aux >> 8) == 127) {
                value &= 0xffffffffULL;
            }
        }
        vm.stack.push_back(value);
    }
    return true;
}

bool enter_function(const Store &s, Machine &vm, uint64_t fid) {
    Function f = s.funcs[fid];
    uint64_t argc = s.signatures[f.signature].argc;
    uint64_t base = (vm.stack.size() - argc);
    if ((vm.frames.size() >= 0x400 || (base + f.nlocals) > 0x40000)) {
        return false;
    }
    vm.frames.push_back(Frame{f.entry, base, fid});
    vm.stack.insert(vm.stack.end(), f.nlocals - argc, 0);
    return true;
}

uint64_t wasm_execute(Store &s, Machine &vm, uint64_t entry) {
    // Each call frame names its locals in the same flat array as its operand stack.
    vm.frames.clear();
    vm.result = Value{0, 0};
    if (!enter_function(s, vm, entry)) {
        return 4;
    }
    uint64_t fuel = 0x1dcd6500;
    while (!vm.frames.empty()) {
        if ((fuel == 0 || vm.stack.size() > 0x40000)) {
            return 4;
        }
        fuel -= 1;
        auto &frame = vm.frames.back();
        const Instruction ins = s.code[frame.pc++];
        const auto opcode = ins.opcode;
        const auto arg = ins.arg;
        switch (opcode) {
        case 0:
            return 3;
        case 4:
            if (take_top(vm.stack) == 0) frame.pc = arg;
            break;
        case 5:
            frame.pc = arg;
            break;
        case 12: case 13: case 14: {
            if (opcode == 13 && take_top(vm.stack) == 0) break;
            const auto target = opcode == 14
                ? s.jumps[arg + std::min(take_top(vm.stack), ins.aux)] : arg;
            const Label label = s.labels[target];
            const auto keep = label.result ? take_top(vm.stack) : 0;
            const auto height = frame.base + s.funcs[frame.fid].nlocals + label.height;
            vm.stack.erase(vm.stack.begin() + height, vm.stack.end());
            if (label.result) vm.stack.push_back(keep);
            frame.pc = label.dest;
            break;
        }
        case 15: {
            const auto ty = s.signatures[s.funcs[frame.fid].signature].result;
            const auto result = ty ? take_top(vm.stack) : 0;
            vm.stack.erase(vm.stack.begin() + frame.base, vm.stack.end());
            vm.frames.pop_back();
            if (vm.frames.empty()) {
                vm.result = Value{ty, result};
                return 0;
            }
            if (ty) vm.stack.push_back(result);
            break;
        }
        case 16: case 17: {
            auto fid = arg;
            if (opcode == 17) {
                const Region tab = s.tables[s.funcs[frame.fid].table - 1];
                const auto idx = take_top(vm.stack);
                if (idx >= tab.size || !s.elements[tab.offset + idx]) return 3;
                fid = s.elements[tab.offset + idx] - 1;
                if (!same_type(s, s.funcs[fid].signature, arg)) return 3;
            }
            if (!enter_function(s, vm, fid)) return 4;
            break;
        }
        case 26:
            vm.stack.pop_back();
            break;
        case 27: {
            const auto test = take_top(vm.stack);
            const auto rhs = take_top(vm.stack);
            if (!test) vm.stack.back() = rhs;
            break;
        }
        case 32:
            vm.stack.push_back(uint64_t(vm.stack[frame.base + arg]));
            break;
        case 33:
            vm.stack[frame.base + arg] = take_top(vm.stack);
            break;
        case 34:
            vm.stack[frame.base + arg] = vm.stack.back();
            break;
        case 35:
            vm.stack.push_back(s.globals[arg].bits);
            break;
        case 36:
            s.globals[arg].bits = take_top(vm.stack);
            break;
        case 40: case 41: case 42: case 43: case 44: case 45: case 46: case 47:
        case 48: case 49: case 50: case 51: case 52: case 53: case 54: case 55:
        case 56: case 57: case 58: case 59: case 60: case 61: case 62: {
            const auto address = s.funcs[frame.fid].mem - 1;
            if (!access_memory(s, vm, address, ins)) return 3;
            break;
        }
        case 63:
            vm.stack.push_back(s.memories[s.funcs[frame.fid].mem - 1].size);
            break;
        case 64: {
            const auto address = s.funcs[frame.fid].mem - 1;
            vm.stack.back() = grow_memory(s, address, vm.stack.back());
            break;
        }
        case 65: case 66: case 67: case 68:
            vm.stack.push_back(uint64_t(arg));
            break;
        default:
            const auto rhs = ins.aux == 2 ? take_top(vm.stack) : 0;
            const Value num = wasm_numeric(opcode, vm.stack.back(), rhs);
            if (!num.ty) return 3;
            vm.stack.back() = num.bits;
        }
    }
    return 3;
}
} // namespace mini_wasm
