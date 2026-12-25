#include "model.hpp"

namespace mini_wasm {
bool read_type(std::span<const uint8_t> src, Reader &rd, Store &s) {
    if (next_byte(src, rd) != 96) {
        return false;
    }
    uint64_t start = s.params.size();
    uint64_t n = index32(src, rd);
    if ((n > 0x10000 || n > (rd.limit - rd.p))) {
        return false;
    }
    for (uint64_t iter_8 = 0; iter_8 < n; ++iter_8) {
        uint64_t ty = next_byte(src, rd);
        if (!scalar(ty)) {
            return false;
        }
        s.params.push_back(ty);
    }
    uint64_t arity = index32(src, rd);
    uint64_t out_ty = 0;
    if (arity == 1) {
        out_ty = next_byte(src, rd);
        if (!scalar(out_ty)) {
            return false;
        }
    } else if (arity != 0) {
        return false;
    }
    s.signatures.push_back(Signature{start, n, out_ty});
    return !rd.bad;
}

uint64_t initializer(std::span<const uint8_t> src, Reader &rd, const Store &s, const Module &m,
                     uint64_t ty) {
    uint64_t opcode = next_byte(src, rd);
    uint64_t bits = 0;
    if (opcode == 35) {
        uint64_t idx = index32(src, rd);
        if (idx >= m.imported_globals) {
            rd.bad = true;
            return 0;
        }
        GlobalSlot glob = s.globals[s.glmap[(m.first_global + idx)]];
        if ((glob.ty != ty || glob.writable != 0)) {
            rd.bad = true;
        }
        bits = glob.bits;
    } else if (opcode == (192 - ty)) {
        bits = literal(src, rd, opcode);
    } else {
        rd.bad = true;
    }
    if (next_byte(src, rd) != 11) {
        rd.bad = true;
    }
    return bits;
}

uint64_t read_region(std::span<const uint8_t> src, Reader &rd, Store &s, Module &m, uint64_t kind,
                     bool importing, uint64_t address) {
    // Memory and table handles are one-based, leaving zero for absence.
    bool is_mem = kind == 2;
    if (((is_mem && m.mem != 0) || (!is_mem && m.table != 0))) {
        return 1;
    }
    if ((!is_mem && next_byte(src, rd) != 112)) {
        return 1;
    }
    uint64_t flag = next_byte(src, rd);
    uint64_t low = index32(src, rd);
    uint64_t high = (flag == 1 ? index32(src, rd) : 0x100000000ULL);
    if ((rd.bad || flag > 1 || low > high ||
         (is_mem && (low > 0x10000 || (flag == 1 && high > 0x10000))))) {
        return 1;
    }
    if ((importing && address == 0)) {
        m.unlinked = true;
        if (is_mem) {
            s.memories.push_back(Region{0, low, high});
            m.mem = s.memories.size();
        } else {
            s.tables.push_back(Region{0, low, high});
            m.table = s.tables.size();
        }
    } else if (importing) {
        Region reg = (is_mem ? s.memories[(address - 1)] : s.tables[(address - 1)]);
        if ((reg.size < low || reg.maximum > high)) {
            m.unlinked = true;
        }
        if (is_mem) {
            m.mem = address;
        } else {
            m.table = address;
        }
    } else if (is_mem) {
        if ((s.bytes.size() + (low * 0x10000)) > 0x10000000) {
            return 4;
        }
        uint64_t first = s.bytes.size();
        s.memories.push_back(Region{first, low, high});
        s.bytes.resize((first + (low * 0x10000)), 0);
        m.mem = s.memories.size();
    } else {
        if ((s.elements.size() + low) > 0x100000) {
            return 4;
        }
        uint64_t first = s.elements.size();
        s.tables.push_back(Region{first, low, high});
        for (uint64_t iter_84 = 0; iter_84 < low; ++iter_84) {
            s.elements.push_back(0);
        }
        m.table = s.tables.size();
    }
    return 0;
}

uint64_t read_import(std::span<const uint8_t> src, Reader &rd, Store &s, Module &m) {
    Name owner = read_name(src, rd, false);
    Name key_name = read_name(src, rd, false);
    uint64_t kind = next_byte(src, rd);
    if ((rd.bad || kind > 3)) {
        return 1;
    }
    uint64_t idx = resolve(src, s, owner, key_name);
    // An unresolved import still has a declared type. Validate the whole module before reporting link
    // errors.
    bool found = (idx < s.exports.size() && s.exports[idx].kind == kind);
    uint64_t address = (found ? s.exports[idx].address : 0);
    if (kind == 0) {
        uint64_t signature = (m.first_sig + index32(src, rd));
        if (signature >= s.signatures.size()) {
            return 1;
        }
        if ((!found || !same_type(s, signature, s.funcs[address].signature))) {
            m.unlinked = true;
            address = s.funcs.size();
            s.funcs.push_back(Function{static_cast<uint32_t>(signature), 0, 0, 0, 0});
        }
        s.fnmap.push_back(address);
        m.imported_funcs += 1;
    } else if (kind == 3) {
        uint64_t ty = next_byte(src, rd);
        uint64_t writable = next_byte(src, rd);
        if ((!scalar(ty) || writable > 1)) {
            return 1;
        }
        if ((!found || ty != s.globals[address].ty || writable != s.globals[address].writable)) {
            m.unlinked = true;
            address = s.globals.size();
            s.globals.push_back(GlobalSlot{ty, writable, 0});
        }
        s.glmap.push_back(address);
        m.imported_globals += 1;
    } else {
        return read_region(src, rd, s, m, kind, true, address);
    }
    return 0;
}

bool read_export(std::span<const uint8_t> src, Reader &rd, Store &s, const Module &m) {
    Name key = read_name(src, rd, false);
    uint64_t kind = next_byte(src, rd);
    uint64_t idx = index32(src, rd);
    for (uint64_t i = m.first_export; i < s.exports.size(); ++i) {
        if (equal_name(src, key, s.exports[i].key_name)) {
            return false;
        }
    }
    uint64_t address = 0;
    if ((kind == 0 && (m.first_func + idx) < s.fnmap.size())) {
        address = s.fnmap[(m.first_func + idx)];
    } else if ((kind == 3 && (m.first_global + idx) < s.glmap.size())) {
        address = s.glmap[(m.first_global + idx)];
    } else if ((kind == 1 && idx == 0 && m.table != 0)) {
        address = m.table;
    } else if ((kind == 2 && idx == 0 && m.mem != 0)) {
        address = m.mem;
    } else {
        return false;
    }
    s.exports.push_back(Export{m.id, key, kind, address});
    return !rd.bad;
}

uint64_t read_segment(std::span<const uint8_t> src, Reader &rd, Store &s, Module &m, uint64_t kind) {
    if ((index32(src, rd) != 0 || (kind == 9 && m.table == 0) || (kind == 11 && m.mem == 0))) {
        return 1;
    }
    uint64_t offset = initializer(src, rd, s, m, 127);
    uint64_t n = index32(src, rd);
    if ((rd.bad || n > (rd.limit - rd.p))) {
        return 1;
    }
    if (kind == 9) {
        uint64_t first = s.init_elems.size();
        for (uint64_t iter_154 = 0; iter_154 < n; ++iter_154) {
            uint64_t j = (m.first_func + index32(src, rd));
            if (j >= s.fnmap.size()) {
                return 1;
            }
            s.init_elems.push_back((s.fnmap[j] + 1));
        }
        Region tab = s.tables[(m.table - 1)];
        if ((offset + n) > tab.size) {
            m.unlinked = true;
        }
        s.chunks.push_back(Chunk{9, (tab.offset + offset), first, n});
    } else {
        Region mem = s.memories[(m.mem - 1)];
        if ((offset + n) > (mem.size * 0x10000)) {
            m.unlinked = true;
        }
        s.chunks.push_back(Chunk{11, (mem.offset + offset), rd.p, n});
        rd.p += n;
    }
    return 0;
}

uint64_t read_section(std::span<const uint8_t> src, Reader &rd, Store &s, Checker &c, Module &m,
                      uint64_t kind) {
    if (kind == 0) {
        (void)read_name(src, rd, false);
        rd.p = rd.limit;
        return 0;
    }
    if (kind == 8) {
        uint64_t idx = (m.first_func + index32(src, rd));
        if (idx >= s.fnmap.size()) {
            return 1;
        }
        uint64_t fid = s.fnmap[idx];
        Signature sig = s.signatures[s.funcs[fid].signature];
        if ((sig.argc != 0 || sig.result != 0)) {
            return 1;
        }
        m.start = (fid + 1);
        return 0;
    }
    uint64_t entries = index32(src, rd);
    if ((entries > (rd.limit - rd.p) || (kind == 10 && entries != m.defined))) {
        return 1;
    }
    for (uint64_t iter_189 = 0; iter_189 < entries; ++iter_189) {
        if (kind == 1) {
            if (!read_type(src, rd, s)) {
                return 1;
            }
        } else if (kind == 2) {
            uint64_t status = read_import(src, rd, s, m);
            if (status != 0) {
                return status;
            }
        } else if (kind == 3) {
            uint64_t signature = (m.first_sig + index32(src, rd));
            if (signature >= s.signatures.size()) {
                return 1;
            }
            s.fnmap.push_back(s.funcs.size());
            s.funcs.push_back(Function{static_cast<uint32_t>(signature), 0, 0, 0, 0});
            m.defined += 1;
        } else if ((kind == 4 || kind == 5)) {
            uint64_t status = read_region(src, rd, s, m, (kind - 3), false, 0);
            if (status != 0) {
                return status;
            }
        } else if (kind == 6) {
            uint64_t ty = next_byte(src, rd);
            uint64_t writable = next_byte(src, rd);
            if ((writable > 1 || !scalar(ty))) {
                return 1;
            }
            uint64_t bits = initializer(src, rd, s, m, ty);
            s.glmap.push_back(s.globals.size());
            s.globals.push_back(GlobalSlot{ty, writable, bits});
        } else if (kind == 7) {
            if (!read_export(src, rd, s, m)) {
                return 1;
            }
        } else if ((kind == 9 || kind == 11)) {
            uint64_t status = read_segment(src, rd, s, m, kind);
            if (status != 0) {
                return status;
            }
        } else if (kind == 10) {
            uint64_t size = index32(src, rd);
            Reader body = section(rd, size);
            uint64_t fid = s.fnmap[((m.first_func + m.imported_funcs) + m.bodies)];
            s.funcs[fid].mem = static_cast<uint32_t>(m.mem);
            s.funcs[fid].table = static_cast<uint32_t>(m.table);
            if (!lower_body(src, body, s, c, m, fid)) {
                return 1;
            }
            m.bodies += 1;
        }
        if (rd.bad) {
            return 1;
        }
    }
    return 0;
}

uint64_t instantiate(std::span<const uint8_t> src, Reader &rd, Store &s, Checker &c, Machine &vm,
                     uint64_t mod_id) {
    if ((fixed(src, rd, 4) != 0x6d736100 || fixed(src, rd, 4) != 1)) {
        return 1;
    }
    Module m = Module{mod_id,
                      s.signatures.size(),
                      s.fnmap.size(),
                      s.glmap.size(),
                      s.exports.size(),
                      0,
                      0,
                      0,
                      0,
                      0,
                      0,
                      0,
                      false};
    s.init_elems.clear();
    s.chunks.clear();
    uint64_t last = 0;
    while (rd.p < rd.limit) {
        uint64_t kind = next_byte(src, rd);
        uint64_t size = index32(src, rd);
        Reader part = section(rd, size);
        if ((rd.bad || kind > 11 || (kind != 0 && kind <= last))) {
            return 1;
        }
        if (kind != 0) {
            last = kind;
        }
        uint64_t status = read_section(src, part, s, c, m, kind);
        if (status != 0) {
            return status;
        }
        if (!complete(part)) {
            return 1;
        }
    }
    if ((!complete(rd) || m.defined != m.bodies)) {
        return 1;
    }
    if (m.unlinked) {
        return 2;
    }
    // Check all active segments before touching a shared imported table or memory.
    for (uint64_t i = 0; i < s.chunks.size(); ++i) {
        Chunk chunk = s.chunks[i];
        for (uint64_t k = 0; k < chunk.size; ++k) {
            if (chunk.kind == 9) {
                s.elements[(chunk.offset + k)] = s.init_elems[(chunk.source + k)];
            } else {
                s.bytes[(chunk.offset + k)] = src[(chunk.source + k)];
            }
        }
    }
    if (m.start != 0) {
        vm.stack.clear();
        return wasm_execute(s, vm, (m.start - 1));
    }
    return 0;
}
} // namespace mini_wasm
