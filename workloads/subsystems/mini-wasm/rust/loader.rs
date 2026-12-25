use super::*;

pub(super) fn read_type(src: &[u8], rd: &mut Reader, s: &mut Store) -> bool {
    if next_byte(src, rd) != 96 {
        return false;
    }
    let start: usize = s.params.len();
    let n: usize = index32(src, rd);
    if n > 0x10000 || n > (rd.limit - rd.p) {
        return false;
    }
    for _ in 0usize..n {
        let ty: usize = next_byte(src, rd);
        if !scalar(ty) {
            return false;
        }
        s.params.push(ty);
    }
    let arity: usize = index32(src, rd);
    let mut out_ty: usize = 0;
    if arity == 1 {
        out_ty = next_byte(src, rd);
        if !scalar(out_ty) {
            return false;
        }
    } else if arity != 0 {
        return false;
    }
    s.signatures.push(Signature {
        params: start,
        argc: n,
        result: out_ty,
    });
    return !rd.bad;
}

pub(super) fn initializer(src: &[u8], rd: &mut Reader, s: &Store, m: &Module, ty: usize) -> usize {
    let opcode: usize = next_byte(src, rd);
    let mut bits: usize = 0;
    if opcode == 35 {
        let idx: usize = index32(src, rd);
        if idx >= m.imported_globals {
            rd.bad = true;
            return 0;
        }
        let glob: GlobalSlot = s.globals[s.glmap[m.first_global + idx]];
        if glob.ty != ty || glob.writable != 0 {
            rd.bad = true;
        }
        bits = glob.bits as usize;
    } else if opcode == (192 - ty) {
        bits = literal(src, rd, opcode);
    } else {
        rd.bad = true;
    }
    if next_byte(src, rd) != 11 {
        rd.bad = true;
    }
    return bits;
}

pub(super) fn read_region(
    src: &[u8],
    rd: &mut Reader,
    s: &mut Store,
    m: &mut Module,
    kind: usize,
    importing: bool,
    address: usize,
) -> usize {
    // Memory and table handles are one-based, leaving zero for absence.
    let is_mem: bool = kind == 2;
    if (is_mem && m.mem != 0) || (!is_mem && m.table != 0) {
        return 1;
    }
    if !is_mem && next_byte(src, rd) != 112 {
        return 1;
    }
    let flag: usize = next_byte(src, rd);
    let low: usize = index32(src, rd);
    let high: usize = if flag == 1 {
        index32(src, rd)
    } else {
        0x100000000usize
    };
    if rd.bad
        || flag > 1
        || low > high
        || (is_mem && (low > 0x10000 || (flag == 1 && high > 0x10000)))
    {
        return 1;
    }
    if importing && address == 0 {
        m.unlinked = true;
        if is_mem {
            s.memories.push(Region {
                offset: 0,
                size: low,
                maximum: high,
            });
            m.mem = s.memories.len();
        } else {
            s.tables.push(Region {
                offset: 0,
                size: low,
                maximum: high,
            });
            m.table = s.tables.len();
        }
    } else if importing {
        let reg: Region = if is_mem {
            s.memories[address - 1]
        } else {
            s.tables[address - 1]
        };
        if reg.size < low || reg.maximum > high {
            m.unlinked = true;
        }
        if is_mem {
            m.mem = address;
        } else {
            m.table = address;
        }
    } else if is_mem {
        if (s.bytes.len() + (low * 0x10000)) > 0x10000000 {
            return 4;
        }
        let first: usize = s.bytes.len();
        s.memories.push(Region {
            offset: first,
            size: low,
            maximum: high,
        });
        s.bytes.resize(first + (low * 0x10000), 0);
        m.mem = s.memories.len();
    } else {
        if (s.elements.len() + low) > 0x100000 {
            return 4;
        }
        let first: usize = s.elements.len();
        s.tables.push(Region {
            offset: first,
            size: low,
            maximum: high,
        });
        for _ in 0usize..low {
            s.elements.push(0);
        }
        m.table = s.tables.len();
    }
    return 0;
}

pub(super) fn read_import(src: &[u8], rd: &mut Reader, s: &mut Store, m: &mut Module) -> usize {
    let owner: Name = read_name(src, rd, false);
    let key_name: Name = read_name(src, rd, false);
    let kind: usize = next_byte(src, rd);
    if rd.bad || kind > 3 {
        return 1;
    }
    let idx: usize = resolve(src, s, owner, key_name);
    // An unresolved import still has a declared type. Validate the whole module before reporting link errors.
    let found: bool = idx < s.exports.len() && s.exports[idx].kind == kind;
    let mut address: usize = if found { s.exports[idx].address } else { 0 };
    if kind == 0 {
        let signature: usize = m.first_sig + index32(src, rd);
        if signature >= s.signatures.len() {
            return 1;
        }
        if !found || !same_type(s, signature, s.funcs[address].signature as usize) {
            m.unlinked = true;
            address = s.funcs.len();
            s.funcs.push(Function {
                signature: signature as u32,
                entry: 0,
                nlocals: 0,
                mem: 0,
                table: 0,
            });
        }
        s.fnmap.push(address);
        m.imported_funcs += 1;
    } else if kind == 3 {
        let ty: usize = next_byte(src, rd);
        let writable: usize = next_byte(src, rd);
        if !scalar(ty) || writable > 1 {
            return 1;
        }
        if !found || ty != s.globals[address].ty || writable != s.globals[address].writable {
            m.unlinked = true;
            address = s.globals.len();
            s.globals.push(GlobalSlot {
                ty,
                writable,
                bits: 0,
            });
        }
        s.glmap.push(address);
        m.imported_globals += 1;
    } else {
        return read_region(src, rd, s, m, kind, true, address);
    }
    return 0;
}

pub(super) fn read_export(src: &[u8], rd: &mut Reader, s: &mut Store, m: &Module) -> bool {
    let key: Name = read_name(src, rd, false);
    let kind: usize = next_byte(src, rd);
    let idx: usize = index32(src, rd);
    for i in m.first_export..s.exports.len() {
        if equal_name(src, key, s.exports[i].key_name) {
            return false;
        }
    }
    let address: usize;
    if kind == 0 && (m.first_func + idx) < s.fnmap.len() {
        address = s.fnmap[m.first_func + idx];
    } else if kind == 3 && (m.first_global + idx) < s.glmap.len() {
        address = s.glmap[m.first_global + idx];
    } else if kind == 1 && idx == 0 && m.table != 0 {
        address = m.table;
    } else if kind == 2 && idx == 0 && m.mem != 0 {
        address = m.mem;
    } else {
        return false;
    }
    s.exports.push(Export {
        record: m.id,
        key_name: key,
        kind,
        address,
    });
    return !rd.bad;
}

pub(super) fn read_segment(
    src: &[u8],
    rd: &mut Reader,
    s: &mut Store,
    m: &mut Module,
    kind: usize,
) -> usize {
    if index32(src, rd) != 0 || (kind == 9 && m.table == 0) || (kind == 11 && m.mem == 0) {
        return 1;
    }
    let offset: usize = initializer(src, rd, s, m, 127);
    let n: usize = index32(src, rd);
    if rd.bad || n > (rd.limit - rd.p) {
        return 1;
    }
    if kind == 9 {
        let first: usize = s.init_elems.len();
        for _ in 0usize..n {
            let j: usize = m.first_func + index32(src, rd);
            if j >= s.fnmap.len() {
                return 1;
            }
            s.init_elems.push(s.fnmap[j] + 1);
        }
        let tab: Region = s.tables[m.table - 1];
        if (offset + n) > tab.size {
            m.unlinked = true;
        }
        s.chunks.push(Chunk {
            kind: 9,
            offset: (tab.offset + offset),
            source: first,
            size: n,
        });
    } else {
        let mem: Region = s.memories[m.mem - 1];
        if (offset + n) > (mem.size * 0x10000) {
            m.unlinked = true;
        }
        s.chunks.push(Chunk {
            kind: 11,
            offset: (mem.offset + offset),
            source: rd.p,
            size: n,
        });
        rd.p += n;
    }
    return 0;
}

pub(super) fn read_section(
    src: &[u8],
    rd: &mut Reader,
    s: &mut Store,
    c: &mut Checker,
    m: &mut Module,
    kind: usize,
) -> usize {
    if kind == 0 {
        let _ = read_name(src, rd, false);
        rd.p = rd.limit;
        return 0;
    }
    if kind == 8 {
        let idx: usize = m.first_func + index32(src, rd);
        if idx >= s.fnmap.len() {
            return 1;
        }
        let fid: usize = s.fnmap[idx];
        let sig: Signature = s.signatures[s.funcs[fid].signature as usize];
        if sig.argc != 0 || sig.result != 0 {
            return 1;
        }
        m.start = fid + 1;
        return 0;
    }
    let entries: usize = index32(src, rd);
    if entries > (rd.limit - rd.p) || (kind == 10 && entries != m.defined) {
        return 1;
    }
    for _ in 0usize..entries {
        if kind == 1 {
            if !read_type(src, rd, s) {
                return 1;
            }
        } else if kind == 2 {
            let status: usize = read_import(src, rd, s, m);
            if status != 0 {
                return status;
            }
        } else if kind == 3 {
            let signature: usize = m.first_sig + index32(src, rd);
            if signature >= s.signatures.len() {
                return 1;
            }
            s.fnmap.push(s.funcs.len());
            s.funcs.push(Function {
                signature: signature as u32,
                entry: 0,
                nlocals: 0,
                mem: 0,
                table: 0,
            });
            m.defined += 1;
        } else if kind == 4 || kind == 5 {
            let status: usize = read_region(src, rd, s, m, kind - 3, false, 0);
            if status != 0 {
                return status;
            }
        } else if kind == 6 {
            let ty: usize = next_byte(src, rd);
            let writable: usize = next_byte(src, rd);
            if writable > 1 || !scalar(ty) {
                return 1;
            }
            let bits: usize = initializer(src, rd, s, m, ty);
            s.glmap.push(s.globals.len());
            s.globals.push(GlobalSlot {
                ty,
                writable,
                bits: bits as u64,
            });
        } else if kind == 7 {
            if !read_export(src, rd, s, m) {
                return 1;
            }
        } else if kind == 9 || kind == 11 {
            let status: usize = read_segment(src, rd, s, m, kind);
            if status != 0 {
                return status;
            }
        } else if kind == 10 {
            let size: usize = index32(src, rd);
            let mut body: Reader = section(rd, size);
            let fid: usize = s.fnmap[(m.first_func + m.imported_funcs) + m.bodies];
            s.funcs[fid].mem = m.mem as u32;
            s.funcs[fid].table = m.table as u32;
            if !lower_body(src, &mut body, s, c, m, fid) {
                return 1;
            }
            m.bodies += 1;
        }
        if rd.bad {
            return 1;
        }
    }
    return 0;
}

pub(super) fn instantiate(
    src: &[u8],
    rd: &mut Reader,
    s: &mut Store,
    c: &mut Checker,
    vm: &mut Machine,
    mod_id: usize,
) -> usize {
    if fixed(src, rd, 4) != 0x6d736100 || fixed(src, rd, 4) != 1 {
        return 1;
    }
    let mut m: Module = Module {
        id: mod_id,
        first_sig: s.signatures.len(),
        first_func: s.fnmap.len(),
        first_global: s.glmap.len(),
        first_export: s.exports.len(),
        imported_funcs: 0,
        imported_globals: 0,
        mem: 0,
        table: 0,
        start: 0,
        defined: 0,
        bodies: 0,
        unlinked: false,
    };
    s.init_elems.clear();
    s.chunks.clear();
    let mut last: usize = 0;
    while rd.p < rd.limit {
        let kind: usize = next_byte(src, rd);
        let size: usize = index32(src, rd);
        let mut part: Reader = section(rd, size);
        if rd.bad || kind > 11 || (kind != 0 && kind <= last) {
            return 1;
        }
        if kind != 0 {
            last = kind;
        }
        let status: usize = read_section(src, &mut part, s, c, &mut m, kind);
        if status != 0 {
            return status;
        }
        if !complete(&part) {
            return 1;
        }
    }
    if !complete(rd) || m.defined != m.bodies {
        return 1;
    }
    if m.unlinked {
        return 2;
    }
    // Check all active segments before touching a shared imported table or memory.
    for i in 0usize..s.chunks.len() {
        let chunk: Chunk = s.chunks[i];
        for k in 0usize..chunk.size {
            if chunk.kind == 9 {
                s.elements[chunk.offset + k] = s.init_elems[chunk.source + k];
            } else {
                s.bytes[chunk.offset + k] = src[chunk.source + k];
            }
        }
    }
    if m.start != 0 {
        vm.stack.clear();
        return wasm_execute(s, vm, m.start - 1);
    }
    return 0;
}
