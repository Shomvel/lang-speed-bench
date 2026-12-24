#include "model.hpp"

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
    if (base != reg.offset) {
        for (uint64_t i = 0; i < size; ++i) {
            s.bytes[(base + i)] = s.bytes[(reg.offset + i)];
        }
    }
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
    uint64_t p = (mem.offset + offset);
    if (writing) {
        for (uint64_t i = 0; i < width; ++i) {
            s.bytes[(p + i)] = static_cast<uint8_t>((value >> (i * 8)));
        }
    } else {
        for (uint64_t i = 0; i < width; ++i) {
            value |= (static_cast<uint64_t>(s.bytes[(p + i)]) << (i * 8));
        }
        if (((ins.aux & 4) != 0 && (value & (1ULL << ((width * 8) - 1))) != 0)) {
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
    for (uint64_t iter_48 = argc; iter_48 < f.nlocals; ++iter_48) {
        vm.stack.push_back(0);
    }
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
    while (vm.frames.size() > 0) {
        if ((fuel == 0 || vm.stack.size() > 0x40000)) {
            return 4;
        }
        fuel -= 1;
        uint64_t depth = (vm.frames.size() - 1);
        Frame frame = vm.frames[depth];
        Instruction ins = s.code[frame.pc];
        vm.frames[depth].pc += 1;
        uint64_t opcode = ins.opcode;
        uint64_t arg = ins.arg;
        if (opcode == 0) {
            return 3;
        } else if ((opcode == 4 || opcode == 5)) {
            if ((opcode == 5 || take_top(vm.stack) == 0)) {
                vm.frames[depth].pc = arg;
            }
        } else if ((opcode >= 12 && opcode <= 14)) {
            if ((opcode == 13 && take_top(vm.stack) == 0)) {
                continue;
            }
            if (opcode == 14) {
                uint64_t selector = take_top(vm.stack);
                arg = s.jumps[(arg + (selector < ins.aux ? selector : ins.aux))];
            }
            Label label_id = s.labels[arg];
            uint64_t keep = (label_id.result != 0 ? take_top(vm.stack) : 0);
            vm.stack.resize(((frame.base + s.funcs[frame.fid].nlocals) + label_id.height));
            if (label_id.result != 0) {
                vm.stack.push_back(keep);
            }
            vm.frames[depth].pc = label_id.dest;
        } else if (opcode == 15) {
            uint64_t ty = s.signatures[s.funcs[frame.fid].signature].result;
            uint64_t result = (ty != 0 ? take_top(vm.stack) : 0);
            vm.stack.resize(frame.base);
            vm.frames.resize(depth);
            if (depth == 0) {
                vm.result = Value{ty, result};
                return 0;
            }
            if (ty != 0) {
                vm.stack.push_back(result);
            }
        } else if ((opcode == 16 || opcode == 17)) {
            uint64_t fid = arg;
            if (opcode == 17) {
                Region tab = s.tables[(s.funcs[frame.fid].table - 1)];
                uint64_t idx = take_top(vm.stack);
                if ((idx >= tab.size || s.elements[(tab.offset + idx)] == 0)) {
                    return 3;
                }
                fid = (s.elements[(tab.offset + idx)] - 1);
                if (!same_type(s, s.funcs[fid].signature, arg)) {
                    return 3;
                }
            }
            if (!enter_function(s, vm, fid)) {
                return 4;
            }
        } else if (opcode == 26) {
            (void)take_top(vm.stack);
        } else if (opcode == 27) {
            uint64_t test_v = take_top(vm.stack);
            uint64_t rhs = take_top(vm.stack);
            uint64_t lhs = take_top(vm.stack);
            vm.stack.push_back((test_v != 0 ? lhs : rhs));
        } else if (opcode == 32) {
            uint64_t local_v = vm.stack[(frame.base + arg)];
            vm.stack.push_back(local_v);
        } else if (opcode == 33) {
            uint64_t value = take_top(vm.stack);
            vm.stack[(frame.base + arg)] = value;
        } else if (opcode == 34) {
            uint64_t value = vm.stack[(vm.stack.size() - 1)];
            vm.stack[(frame.base + arg)] = value;
        } else if (opcode == 35) {
            vm.stack.push_back(s.globals[arg].bits);
        } else if (opcode == 36) {
            s.globals[arg].bits = take_top(vm.stack);
        } else if ((opcode >= 40 && opcode <= 62)) {
            uint64_t address = (s.funcs[frame.fid].mem - 1);
            if (!access_memory(s, vm, address, ins)) {
                return 3;
            }
        } else if (opcode == 63) {
            vm.stack.push_back(s.memories[(s.funcs[frame.fid].mem - 1)].size);
        } else if (opcode == 64) {
            uint64_t address = (s.funcs[frame.fid].mem - 1);
            uint64_t delta = take_top(vm.stack);
            uint64_t pages = grow_memory(s, address, delta);
            vm.stack.push_back(pages);
        } else if ((opcode >= 65 && opcode <= 68)) {
            vm.stack.push_back(arg);
        } else {
            uint64_t rhs = (ins.aux == 2 ? take_top(vm.stack) : 0);
            uint64_t lhs = take_top(vm.stack);
            Value num = wasm_numeric(opcode, lhs, rhs);
            if (num.ty == 0) {
                return 3;
            }
            vm.stack.push_back(num.bits);
        }
    }
    return 3;
}
} // namespace mini_wasm
