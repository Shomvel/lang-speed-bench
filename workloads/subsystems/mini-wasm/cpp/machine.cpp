#include "model.hpp"
#include <algorithm>
#include <bit>
#include <cstring>

namespace mini_wasm {

static_assert(sizeof(Instruction) == 16);
static_assert(sizeof(Frame) == 12);
static_assert(sizeof(Label) == 12);
static_assert(sizeof(Function) == 20);
static_assert(std::endian::native == std::endian::little);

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
        std::copy_n(s.bytes.begin() + static_cast<ptrdiff_t>(reg.offset), size,
                    s.bytes.begin() + static_cast<ptrdiff_t>(base));
    s.memories[address] = Region{base, (reg.size + delta), reg.maximum};
    return reg.size;
}

template <typename T, typename Ext = T>
static inline bool load_mem(std::span<const uint8_t> mem, uint64_t &slot, uint64_t offset) {
    const uint64_t ea = (slot & 0xffffffffULL) + offset;
    if (ea + sizeof(T) > mem.size()) [[unlikely]] {
        return false;
    }
    T v;
    std::memcpy(&v, mem.subspan(ea, sizeof(T)).data(), sizeof(T));
    slot = static_cast<uint64_t>(static_cast<Ext>(v));
    return true;
}

template <typename T>
static inline bool store_mem(std::span<uint8_t> mem, uint64_t addr, uint64_t value,
                             uint64_t offset) {
    const uint64_t ea = (addr & 0xffffffffULL) + offset;
    if (ea + sizeof(T) > mem.size()) [[unlikely]] {
        return false;
    }
    const T v = static_cast<T>(value);
    std::memcpy(mem.subspan(ea, sizeof(T)).data(), &v, sizeof(T));
    return true;
}

static bool grow_stack(std::vector<uint64_t> &stack) {
    if (stack.size() >= 0x40000) {
        return false;
    }
    const size_t target =
        std::min<size_t>(std::max<size_t>(stack.capacity() * 2, 256), 0x40000);
    stack.reserve(target);
    return true;
}

static inline bool push_slot(std::vector<uint64_t> &stack, uint64_t v) {
    if (stack.size() == stack.capacity()) [[unlikely]] {
        if (!grow_stack(stack)) {
            return false;
        }
    }
    stack.push_back(v);
    return true;
}

bool enter_function(const Store &s, Machine &vm, uint64_t fid) {
    const Function f = s.funcs[fid];
    const uint64_t argc = s.signatures[f.signature].argc;
    const size_t base = vm.stack.size() - argc;
    const size_t need = base + f.nlocals;
    if (vm.frames.size() >= 0x400 || need > 0x40000) [[unlikely]] {
        return false;
    }
    if (need > vm.stack.capacity()) [[unlikely]] {
        const size_t target =
            std::min<size_t>(std::max<size_t>(need, std::max<size_t>(vm.stack.capacity() * 2, 256)),
                             0x40000);
        vm.stack.reserve(target);
    }
    vm.frames.push_back(
        Frame{f.entry, static_cast<uint32_t>(base), static_cast<uint32_t>(fid)});
    vm.stack.resize(need, 0);
    return true;
}

uint64_t wasm_execute(Store &s, Machine &vm, uint64_t entry) {
    // Each call frame names its locals in the same flat array as its operand stack.
    vm.frames.clear();
    vm.result = Value{0, 0};
    if (!enter_function(s, vm, entry)) [[unlikely]] {
        return 4;
    }
    auto active_mem = [&](uint32_t mem_id) -> std::span<uint8_t> {
        if (mem_id == 0) {
            return {};
        }
        const Region reg = s.memories[mem_id - 1];
        return std::span<uint8_t>(s.bytes).subspan(reg.offset, reg.size * 0x10000);
    };

    uint32_t fid = static_cast<uint32_t>(entry);
    Function fn = s.funcs[fid];
    uint32_t pc = fn.entry;
    uint32_t base = vm.frames.back().base;
    uint32_t nlocals = fn.nlocals;
    uint32_t mem_id = fn.mem;
    std::span<uint8_t> mem = active_mem(mem_id);

    uint64_t fuel = 0x1dcd6500;
    for (;;) {
        if (fuel == 0) [[unlikely]] {
            return 4;
        }
        fuel -= 1;
        const Instruction ins = s.code[pc++];
        const uint8_t opcode = ins.opcode;
        const uint64_t arg = ins.arg;
        switch (opcode) {
        case 0:
            return 3;
        case 4:
            if (take_top(vm.stack) == 0) pc = static_cast<uint32_t>(arg);
            break;
        case 5:
            pc = static_cast<uint32_t>(arg);
            break;
        case 12:
        case 13:
        case 14: {
            if (opcode == 13 && take_top(vm.stack) == 0) break;
            const uint64_t target =
                opcode == 14 ? s.jumps[arg + std::min<uint64_t>(take_top(vm.stack), ins.aux)] : arg;
            const Label label = s.labels[target];
            const uint64_t keep = label.result ? take_top(vm.stack) : 0;
            const size_t height = static_cast<size_t>(base) + nlocals + label.height;
            vm.stack.erase(vm.stack.begin() + static_cast<ptrdiff_t>(height), vm.stack.end());
            if (label.result) vm.stack.push_back(keep);
            pc = label.dest;
            break;
        }
        case 15: {
            const uint64_t ty = s.signatures[s.funcs[fid].signature].result;
            const uint64_t result = ty ? take_top(vm.stack) : 0;
            vm.stack.erase(vm.stack.begin() + static_cast<ptrdiff_t>(base), vm.stack.end());
            vm.frames.pop_back();
            if (vm.frames.empty()) [[unlikely]] {
                vm.result = Value{ty, result};
                return 0;
            }
            if (ty) vm.stack.push_back(result);
            const Frame caller = vm.frames.back();
            pc = caller.pc;
            base = caller.base;
            fid = caller.fid;
            const Function cf = s.funcs[fid];
            nlocals = cf.nlocals;
            mem_id = cf.mem;
            mem = active_mem(mem_id);
            break;
        }
        case 16:
        case 17: {
            uint64_t callee = arg;
            if (opcode == 17) {
                const Region tab = s.tables[s.funcs[fid].table - 1];
                const uint64_t idx = take_top(vm.stack);
                if (idx >= tab.size || !s.elements[tab.offset + idx]) [[unlikely]] return 3;
                callee = s.elements[tab.offset + idx] - 1;
                if (!same_type(s, s.funcs[callee].signature, arg)) [[unlikely]] return 3;
            }
            vm.frames.back().pc = pc;
            if (!enter_function(s, vm, callee)) [[unlikely]] return 4;
            fid = static_cast<uint32_t>(callee);
            const Function cf = s.funcs[fid];
            pc = cf.entry;
            base = vm.frames.back().base;
            nlocals = cf.nlocals;
            mem_id = cf.mem;
            mem = active_mem(mem_id);
            break;
        }
        case 26:
            vm.stack.pop_back();
            break;
        case 27: {
            const uint64_t test = take_top(vm.stack);
            const uint64_t rhs = take_top(vm.stack);
            if (!test) vm.stack.back() = rhs;
            break;
        }
        case 32: {
            const uint64_t val = vm.stack[base + arg];
            if (!push_slot(vm.stack, val)) [[unlikely]] return 4;
            break;
        }
        case 33:
            vm.stack[base + arg] = take_top(vm.stack);
            break;
        case 34:
            vm.stack[base + arg] = vm.stack.back();
            break;
        case 35:
            if (!push_slot(vm.stack, s.globals[arg].bits)) [[unlikely]] return 4;
            break;
        case 36:
            s.globals[arg].bits = take_top(vm.stack);
            break;
        case 40:
        case 42:
        case 53:
            if (!load_mem<uint32_t>(mem, vm.stack.back(), arg)) [[unlikely]] return 3;
            break;
        case 41:
        case 43:
            if (!load_mem<uint64_t>(mem, vm.stack.back(), arg)) [[unlikely]] return 3;
            break;
        case 44:
            if (!load_mem<int8_t, uint32_t>(mem, vm.stack.back(), arg)) [[unlikely]] return 3;
            break;
        case 45:
        case 49:
            if (!load_mem<uint8_t>(mem, vm.stack.back(), arg)) [[unlikely]] return 3;
            break;
        case 46:
            if (!load_mem<int16_t, uint32_t>(mem, vm.stack.back(), arg)) [[unlikely]] return 3;
            break;
        case 47:
        case 51:
            if (!load_mem<uint16_t>(mem, vm.stack.back(), arg)) [[unlikely]] return 3;
            break;
        case 48:
            if (!load_mem<int8_t, uint64_t>(mem, vm.stack.back(), arg)) [[unlikely]] return 3;
            break;
        case 50:
            if (!load_mem<int16_t, uint64_t>(mem, vm.stack.back(), arg)) [[unlikely]] return 3;
            break;
        case 52:
            if (!load_mem<int32_t, uint64_t>(mem, vm.stack.back(), arg)) [[unlikely]] return 3;
            break;
        case 54:
        case 56:
        case 62: {
            const uint64_t val = take_top(vm.stack);
            const uint64_t addr = take_top(vm.stack);
            if (!store_mem<uint32_t>(mem, addr, val, arg)) [[unlikely]] return 3;
            break;
        }
        case 55:
        case 57: {
            const uint64_t val = take_top(vm.stack);
            const uint64_t addr = take_top(vm.stack);
            if (!store_mem<uint64_t>(mem, addr, val, arg)) [[unlikely]] return 3;
            break;
        }
        case 58:
        case 60: {
            const uint64_t val = take_top(vm.stack);
            const uint64_t addr = take_top(vm.stack);
            if (!store_mem<uint8_t>(mem, addr, val, arg)) [[unlikely]] return 3;
            break;
        }
        case 59:
        case 61: {
            const uint64_t val = take_top(vm.stack);
            const uint64_t addr = take_top(vm.stack);
            if (!store_mem<uint16_t>(mem, addr, val, arg)) [[unlikely]] return 3;
            break;
        }
        case 63:
            if (!push_slot(vm.stack, mem.size() >> 16)) [[unlikely]] return 4;
            break;
        case 64:
            vm.stack.back() = grow_memory(s, mem_id - 1, vm.stack.back());
            mem = active_mem(mem_id);
            break;
        case 65:
        case 66:
        case 67:
        case 68:
            if (!push_slot(vm.stack, arg)) [[unlikely]] return 4;
            break;
        case 0x45:
            vm.stack.back() = static_cast<uint64_t>(static_cast<uint32_t>(vm.stack.back()) == 0);
            break;
        case 0x46: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() = static_cast<uint64_t>(static_cast<uint32_t>(vm.stack.back()) ==
                                                    static_cast<uint32_t>(rhs));
            break;
        }
        case 0x47: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() = static_cast<uint64_t>(static_cast<uint32_t>(vm.stack.back()) !=
                                                    static_cast<uint32_t>(rhs));
            break;
        }
        case 0x48: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() = static_cast<uint64_t>(static_cast<int32_t>(vm.stack.back()) <
                                                    static_cast<int32_t>(rhs));
            break;
        }
        case 0x49: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() = static_cast<uint64_t>(static_cast<uint32_t>(vm.stack.back()) <
                                                    static_cast<uint32_t>(rhs));
            break;
        }
        case 0x4a: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() = static_cast<uint64_t>(static_cast<int32_t>(vm.stack.back()) >
                                                    static_cast<int32_t>(rhs));
            break;
        }
        case 0x4b: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() = static_cast<uint64_t>(static_cast<uint32_t>(vm.stack.back()) >
                                                    static_cast<uint32_t>(rhs));
            break;
        }
        case 0x4c: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() = static_cast<uint64_t>(static_cast<int32_t>(vm.stack.back()) <=
                                                    static_cast<int32_t>(rhs));
            break;
        }
        case 0x4d: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() = static_cast<uint64_t>(static_cast<uint32_t>(vm.stack.back()) <=
                                                    static_cast<uint32_t>(rhs));
            break;
        }
        case 0x4e: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() = static_cast<uint64_t>(static_cast<int32_t>(vm.stack.back()) >=
                                                    static_cast<int32_t>(rhs));
            break;
        }
        case 0x4f: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() = static_cast<uint64_t>(static_cast<uint32_t>(vm.stack.back()) >=
                                                    static_cast<uint32_t>(rhs));
            break;
        }
        case 0x50:
            vm.stack.back() = static_cast<uint64_t>(vm.stack.back() == 0);
            break;
        case 0x51: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() = static_cast<uint64_t>(vm.stack.back() == rhs);
            break;
        }
        case 0x52: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() = static_cast<uint64_t>(vm.stack.back() != rhs);
            break;
        }
        case 0x53: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() = static_cast<uint64_t>(static_cast<int64_t>(vm.stack.back()) <
                                                    static_cast<int64_t>(rhs));
            break;
        }
        case 0x54: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() = static_cast<uint64_t>(vm.stack.back() < rhs);
            break;
        }
        case 0x55: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() = static_cast<uint64_t>(static_cast<int64_t>(vm.stack.back()) >
                                                    static_cast<int64_t>(rhs));
            break;
        }
        case 0x56: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() = static_cast<uint64_t>(vm.stack.back() > rhs);
            break;
        }
        case 0x57: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() = static_cast<uint64_t>(static_cast<int64_t>(vm.stack.back()) <=
                                                    static_cast<int64_t>(rhs));
            break;
        }
        case 0x58: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() = static_cast<uint64_t>(vm.stack.back() <= rhs);
            break;
        }
        case 0x59: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() = static_cast<uint64_t>(static_cast<int64_t>(vm.stack.back()) >=
                                                    static_cast<int64_t>(rhs));
            break;
        }
        case 0x5a: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() = static_cast<uint64_t>(vm.stack.back() >= rhs);
            break;
        }
        case 0x67:
            vm.stack.back() =
                static_cast<uint64_t>(std::countl_zero(static_cast<uint32_t>(vm.stack.back())));
            break;
        case 0x68:
            vm.stack.back() =
                static_cast<uint64_t>(std::countr_zero(static_cast<uint32_t>(vm.stack.back())));
            break;
        case 0x69:
            vm.stack.back() =
                static_cast<uint64_t>(std::popcount(static_cast<uint32_t>(vm.stack.back())));
            break;
        case 0x6a: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() =
                static_cast<uint32_t>(vm.stack.back()) + static_cast<uint32_t>(rhs);
            break;
        }
        case 0x6b: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() =
                static_cast<uint32_t>(vm.stack.back()) - static_cast<uint32_t>(rhs);
            break;
        }
        case 0x6c: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() =
                static_cast<uint32_t>(vm.stack.back()) * static_cast<uint32_t>(rhs);
            break;
        }
        case 0x71: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() &= rhs;
            break;
        }
        case 0x72: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() |= rhs;
            break;
        }
        case 0x73: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() ^= rhs;
            break;
        }
        case 0x74: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() = static_cast<uint32_t>(vm.stack.back()) << (rhs & 31);
            break;
        }
        case 0x75: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() =
                static_cast<uint32_t>(static_cast<int32_t>(vm.stack.back()) >> (rhs & 31));
            break;
        }
        case 0x76: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() = static_cast<uint32_t>(vm.stack.back()) >> (rhs & 31);
            break;
        }
        case 0x77: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() =
                std::rotl(static_cast<uint32_t>(vm.stack.back()), static_cast<int>(rhs & 31));
            break;
        }
        case 0x78: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() =
                std::rotr(static_cast<uint32_t>(vm.stack.back()), static_cast<int>(rhs & 31));
            break;
        }
        case 0x79:
            vm.stack.back() = static_cast<uint64_t>(std::countl_zero(vm.stack.back()));
            break;
        case 0x7a:
            vm.stack.back() = static_cast<uint64_t>(std::countr_zero(vm.stack.back()));
            break;
        case 0x7b:
            vm.stack.back() = static_cast<uint64_t>(std::popcount(vm.stack.back()));
            break;
        case 0x7c: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() += rhs;
            break;
        }
        case 0x7d: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() -= rhs;
            break;
        }
        case 0x7e: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() *= rhs;
            break;
        }
        case 0x83: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() &= rhs;
            break;
        }
        case 0x84: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() |= rhs;
            break;
        }
        case 0x85: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() ^= rhs;
            break;
        }
        case 0x86: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() <<= (rhs & 63);
            break;
        }
        case 0x87: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() =
                static_cast<uint64_t>(static_cast<int64_t>(vm.stack.back()) >> (rhs & 63));
            break;
        }
        case 0x88: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() >>= (rhs & 63);
            break;
        }
        case 0x89: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() = std::rotl(vm.stack.back(), static_cast<int>(rhs & 63));
            break;
        }
        case 0x8a: {
            const uint64_t rhs = take_top(vm.stack);
            vm.stack.back() = std::rotr(vm.stack.back(), static_cast<int>(rhs & 63));
            break;
        }
        case 0xa7:
            vm.stack.back() = static_cast<uint32_t>(vm.stack.back());
            break;
        case 0xac:
            vm.stack.back() =
                static_cast<uint64_t>(static_cast<int64_t>(static_cast<int32_t>(vm.stack.back())));
            break;
        case 0xad:
        case 0xbc:
        case 0xbd:
        case 0xbe:
        case 0xbf:
            break;
        default: {
            const uint64_t rhs = ins.aux == 2 ? take_top(vm.stack) : 0;
            const Value num = wasm_numeric(opcode, vm.stack.back(), rhs);
            if (!num.ty) [[unlikely]] return 3;
            vm.stack.back() = num.bits;
            break;
        }
        }
    }
}
} // namespace mini_wasm
