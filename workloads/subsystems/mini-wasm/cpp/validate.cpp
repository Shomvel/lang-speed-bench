#include "model.hpp"

namespace mini_wasm {
uint64_t numeric_signature(uint64_t opcode) {
    // High byte = input type, middle byte = operand count, low byte = output type.
    if ((opcode < 69 || opcode > 191)) {
        return 0;
    }
    if (opcode <= 102) {
        uint64_t ty = (opcode <= 79 ? 127 : (opcode <= 90 ? 126 : (opcode <= 96 ? 125 : 124)));
        uint64_t arity = ((opcode == 69 || opcode == 80) ? 1 : 2);
        return (((ty << 16) | (arity << 8)) | 127);
    }
    if (opcode <= 166) {
        uint64_t ty = (opcode <= 120 ? 127 : (opcode <= 138 ? 126 : (opcode <= 152 ? 125 : 124)));
        bool unary = (opcode <= 105 || (opcode >= 121 && opcode <= 123) ||
                      (opcode >= 139 && opcode <= 145) || (opcode >= 153 && opcode <= 159));
        return (((ty << 16) | ((unary ? 1 : 2) << 8)) | ty);
    }
    uint64_t code = (opcode - 167);
    switch (code) {
    case 0:
        return ((126ULL << 16) | 0x17f);
    case 1:
    case 2:
    case 21:
        return ((125ULL << 16) | 0x17f);
    case 3:
    case 4:
        return ((124ULL << 16) | 0x17f);
    case 5:
    case 6:
        return ((127ULL << 16) | 0x17e);
    case 7:
    case 8:
        return ((125ULL << 16) | 0x17e);
    case 9:
    case 10:
    case 22:
        return ((124ULL << 16) | 0x17e);
    case 11:
    case 12:
    case 23:
        return ((127ULL << 16) | 0x17d);
    case 13:
    case 14:
        return ((126ULL << 16) | 0x17d);
    case 15:
        return ((124ULL << 16) | 0x17d);
    case 16:
    case 17:
        return ((127ULL << 16) | 0x17c);
    case 18:
    case 19:
    case 24:
        return ((126ULL << 16) | 0x17c);
    default:
        return ((125ULL << 16) | 0x17c);
    }
}

uint64_t memory_shape(uint64_t opcode) {
    // Low two bits: log2(width). Bit 2: sign extension. High byte: Wasm value type.
    switch (opcode) {
    case 40:
    case 54:
        return 0x7f02;
    case 41:
    case 55:
        return 0x7e03;
    case 42:
    case 56:
        return 0x7d02;
    case 43:
    case 57:
        return 0x7c03;
    case 44:
        return 0x7f04;
    case 45:
    case 58:
        return 0x7f00;
    case 46:
        return 0x7f05;
    case 47:
    case 59:
        return 0x7f01;
    case 48:
        return 0x7e04;
    case 49:
    case 60:
        return 0x7e00;
    case 50:
        return 0x7e05;
    case 51:
    case 61:
        return 0x7e01;
    case 52:
        return 0x7e06;
    default:
        return 0x7e02;
    }
}

uint64_t pop_type(Checker &c) {
    // Zero is the unknown operand of an unreachable instruction sequence; 255 signals underflow.
    Control frame = c.control[(c.control.size() - 1)];
    if (c.types.size() == frame.height) {
        return (frame.dead ? 0 : 255);
    }
    return take_top(c.types);
}

bool expect(Checker &c, uint64_t wanted) {
    uint64_t actual = pop_type(c);
    return (actual == wanted || actual == 0);
}

void diverge(Checker &c) {
    uint64_t i = (c.control.size() - 1);
    uint64_t height = c.control[i].height;
    c.types.resize(height);
    c.control[i].dead = true;
}

void open_block(Checker &c, Store &s, uint64_t kind, uint64_t result) {
    uint64_t label_id = s.labels.size();
    uint64_t target = s.code.size();
    uint64_t height = c.types.size();
    s.labels.push_back(Label{static_cast<uint32_t>(target), static_cast<uint32_t>(height),
                             static_cast<uint8_t>(kind == 3 ? 0 : result)});
    c.control.push_back(Control{kind, label_id, target, result, height, false});
    if (kind == 4) {
        s.code.push_back(Instruction{0, 0, 4});
    }
}

bool close_block(Checker &c, Store &s, uint64_t opcode) {
    uint64_t idx = (c.control.size() - 1);
    Control frame = c.control[idx];
    if ((frame.result != 0 && !expect(c, frame.result))) {
        return false;
    }
    if (c.types.size() != frame.height) {
        return false;
    }
    uint64_t pos = s.code.size();
    if (opcode == 5) {
        if (frame.kind != 4) {
            return false;
        }
        s.code[frame.branch].arg = (pos + 1);
        s.code.push_back(Instruction{0, 0, 5});
        c.control[idx] = Control{5, frame.label_id, pos, frame.result, frame.height, false};
        return true;
    }
    if ((frame.kind == 4 && frame.result != 0)) {
        return false;
    }
    if ((frame.kind == 4 || frame.kind == 5)) {
        s.code[frame.branch].arg = pos;
    }
    if (frame.kind != 3) {
        s.labels[frame.label_id].dest = static_cast<uint32_t>(pos);
    }
    if (frame.kind == 0) {
        s.code.push_back(Instruction{0, 0, 15});
    }
    c.control.resize(idx);
    if (frame.result != 0) {
        c.types.push_back(frame.result);
    }
    return true;
}

bool check_call(const Store &s, Checker &c, uint64_t signature) {
    Signature sig = s.signatures[signature];
    for (uint64_t i = 0; i < sig.argc; ++i) {
        if (!expect(c, s.params[(((sig.params + sig.argc) - 1) - i)])) {
            return false;
        }
    }
    if (sig.result != 0) {
        c.types.push_back(sig.result);
    }
    return true;
}

bool branch(std::span<const uint8_t> src, Reader &rd, Store &s, Checker &c, uint64_t opcode) {
    if ((opcode != 12 && !expect(c, 127))) {
        return false;
    }
    uint64_t n = (opcode == 14 ? index32(src, rd) : 0);
    if (n > (rd.limit - rd.p)) {
        return false;
    }
    uint64_t first = s.jumps.size();
    uint64_t result = 0;
    uint64_t label_id = 0;
    for (uint64_t i = 0; i < (n + 1); ++i) {
        uint64_t depth = index32(src, rd);
        if (depth >= c.control.size()) {
            return false;
        }
        label_id = c.control[((c.control.size() - 1) - depth)].label_id;
        if ((i != 0 && result != s.labels[label_id].result)) {
            return false;
        }
        result = s.labels[label_id].result;
        if (opcode == 14) {
            s.jumps.push_back(label_id);
        }
    }
    if ((result != 0 && !expect(c, result))) {
        return false;
    }
    if (opcode == 13) {
        if (result != 0) {
            c.types.push_back(result);
        }
    } else {
        diverge(c);
    }
    s.code.push_back(Instruction{(opcode == 14 ? first : label_id), static_cast<uint32_t>(n),
                                 static_cast<uint8_t>(opcode)});
    return true;
}

bool lower_body(std::span<const uint8_t> src, Reader &rd, Store &s, Checker &c, const Module &m,
                uint64_t fid) {
    // Validate with control and operand stacks while lowering structured targets to instruction
    // indices.
    c.types.clear();
    c.control.clear();
    c.locals.clear();
    Signature sig = s.signatures[s.funcs[fid].signature];
    for (uint64_t i = 0; i < sig.argc; ++i) {
        c.locals.push_back(s.params[(sig.params + i)]);
    }
    uint64_t groups = index32(src, rd);
    if (groups > (rd.limit - rd.p)) {
        return false;
    }
    for (uint64_t iter_149 = 0; iter_149 < groups; ++iter_149) {
        uint64_t n = index32(src, rd);
        uint64_t ty = next_byte(src, rd);
        if ((!scalar(ty) || n > (0x10000 - c.locals.size()))) {
            return false;
        }
        for (uint64_t iter_154 = 0; iter_154 < n; ++iter_154) {
            c.locals.push_back(ty);
        }
    }
    s.funcs[fid].nlocals = static_cast<uint32_t>(c.locals.size());
    s.funcs[fid].entry = static_cast<uint32_t>(s.code.size());
    open_block(c, s, 0, sig.result);
    while (c.control.size() > 0) {
        uint64_t opcode = next_byte(src, rd);
        if (rd.bad) {
            return false;
        }
        uint64_t arg = 0;
        uint64_t aux = 0;
        if (opcode == 0) {
            diverge(c);
        } else if (opcode == 1) {
            continue;
        } else if ((opcode >= 2 && opcode <= 4)) {
            if ((opcode == 4 && !expect(c, 127))) {
                return false;
            }
            uint64_t block_ty = next_byte(src, rd);
            if ((block_ty != 64 && !scalar(block_ty))) {
                return false;
            }
            open_block(c, s, opcode, (block_ty == 64 ? 0 : block_ty));
            continue;
        } else if ((opcode == 5 || opcode == 11)) {
            if (!close_block(c, s, opcode)) {
                return false;
            }
            continue;
        } else if ((opcode >= 12 && opcode <= 14)) {
            if (!branch(src, rd, s, c, opcode)) {
                return false;
            }
            continue;
        } else if (opcode == 15) {
            if ((sig.result != 0 && !expect(c, sig.result))) {
                return false;
            }
            diverge(c);
        } else if (opcode == 16) {
            uint64_t ref_id = (m.first_func + index32(src, rd));
            if (ref_id >= s.fnmap.size()) {
                return false;
            }
            arg = s.fnmap[ref_id];
            if (!check_call(s, c, s.funcs[arg].signature)) {
                return false;
            }
        } else if (opcode == 17) {
            arg = (m.first_sig + index32(src, rd));
            if ((arg >= s.signatures.size() || m.table == 0 || next_byte(src, rd) != 0)) {
                return false;
            }
            if ((!expect(c, 127) || !check_call(s, c, arg))) {
                return false;
            }
        } else if (opcode == 26) {
            if (pop_type(c) == 255) {
                return false;
            }
        } else if (opcode == 27) {
            if (!expect(c, 127)) {
                return false;
            }
            uint64_t rhs = pop_type(c);
            uint64_t lhs = pop_type(c);
            if ((lhs == 255 || rhs == 255 || (lhs != rhs && lhs != 0 && rhs != 0))) {
                return false;
            }
            c.types.push_back((lhs != 0 ? lhs : rhs));
        } else if ((opcode >= 32 && opcode <= 34)) {
            arg = index32(src, rd);
            if (arg >= c.locals.size()) {
                return false;
            }
            uint64_t ty = c.locals[arg];
            if ((opcode != 32 && !expect(c, ty))) {
                return false;
            }
            if (opcode != 33) {
                c.types.push_back(ty);
            }
        } else if ((opcode == 35 || opcode == 36)) {
            uint64_t slot = (m.first_global + index32(src, rd));
            if (slot >= s.glmap.size()) {
                return false;
            }
            arg = s.glmap[slot];
            GlobalSlot glob = s.globals[arg];
            if (opcode == 35) {
                c.types.push_back(glob.ty);
            } else if ((glob.writable == 0 || !expect(c, glob.ty))) {
                return false;
            }
        } else if ((opcode >= 40 && opcode <= 62)) {
            aux = memory_shape(opcode);
            if ((m.mem == 0 || index32(src, rd) > (aux & 3))) {
                return false;
            }
            arg = index32(src, rd);
            if ((opcode >= 54 && !expect(c, (aux >> 8)))) {
                return false;
            }
            if (!expect(c, 127)) {
                return false;
            }
            if (opcode < 54) {
                c.types.push_back((aux >> 8));
            }
        } else if ((opcode == 63 || opcode == 64)) {
            if ((m.mem == 0 || next_byte(src, rd) != 0)) {
                return false;
            }
            if ((opcode == 64 && !expect(c, 127))) {
                return false;
            }
            c.types.push_back(127);
        } else if ((opcode >= 65 && opcode <= 68)) {
            arg = literal(src, rd, opcode);
            c.types.push_back((192 - opcode));
        } else {
            uint64_t shape = numeric_signature(opcode);
            if (shape == 0) {
                return false;
            }
            aux = ((shape >> 8) & 255);
            if ((aux == 2 && !expect(c, (shape >> 16)))) {
                return false;
            }
            if (!expect(c, (shape >> 16))) {
                return false;
            }
            c.types.push_back((shape & 255));
        }
        s.code.push_back(
            Instruction{arg, static_cast<uint32_t>(aux), static_cast<uint8_t>(opcode)});
    }
    return complete(rd);
}
} // namespace mini_wasm
