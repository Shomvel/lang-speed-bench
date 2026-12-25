use super::*;

pub(super) fn numeric_signature(opcode: usize) -> usize {
    // High byte = input type, middle byte = operand count, low byte = output type.
    if opcode < 69 || opcode > 191 {
        return 0;
    }
    if opcode <= 102 {
        let ty: usize = if opcode <= 79 {
            127
        } else {
            if opcode <= 90 {
                126
            } else {
                if opcode <= 96 {
                    125
                } else {
                    124
                }
            }
        };
        let arity: usize = if opcode == 69 || opcode == 80 { 1 } else { 2 };
        return ((ty << 16) | (arity << 8)) | 127;
    }
    if opcode <= 166 {
        let ty: usize = if opcode <= 120 {
            127
        } else {
            if opcode <= 138 {
                126
            } else {
                if opcode <= 152 {
                    125
                } else {
                    124
                }
            }
        };
        let unary: bool = opcode <= 105
            || (opcode >= 121 && opcode <= 123)
            || (opcode >= 139 && opcode <= 145)
            || (opcode >= 153 && opcode <= 159);
        return ((ty << 16) | ((if unary { 1 } else { 2 }) << 8)) | ty;
    }
    let code: usize = opcode - 167;
    match code {
        0 => return (126usize << 16) | 0x17f,
        1 | 2 | 21 => return (125usize << 16) | 0x17f,
        3 | 4 => return (124usize << 16) | 0x17f,
        5 | 6 => return (127usize << 16) | 0x17e,
        7 | 8 => return (125usize << 16) | 0x17e,
        9 | 10 | 22 => return (124usize << 16) | 0x17e,
        11 | 12 | 23 => return (127usize << 16) | 0x17d,
        13 | 14 => return (126usize << 16) | 0x17d,
        15 => return (124usize << 16) | 0x17d,
        16 | 17 => return (127usize << 16) | 0x17c,
        18 | 19 | 24 => return (126usize << 16) | 0x17c,
        _ => return (125usize << 16) | 0x17c,
    }
}

pub(super) fn memory_shape(opcode: usize) -> usize {
    // Low two bits: log2(width). Bit 2: sign extension. High byte: Wasm value type.
    match opcode {
        40 | 54 => return 0x7f02,
        41 | 55 => return 0x7e03,
        42 | 56 => return 0x7d02,
        43 | 57 => return 0x7c03,
        44 => return 0x7f04,
        45 | 58 => return 0x7f00,
        46 => return 0x7f05,
        47 | 59 => return 0x7f01,
        48 => return 0x7e04,
        49 | 60 => return 0x7e00,
        50 => return 0x7e05,
        51 | 61 => return 0x7e01,
        52 => return 0x7e06,
        _ => return 0x7e02,
    }
}

pub(super) fn pop_type(c: &mut Checker) -> usize {
    // Zero is the unknown operand of an unreachable instruction sequence; 255 signals underflow.
    let frame: Control = c.control[c.control.len() - 1];
    if c.types.len() == frame.height {
        return if frame.dead { 0 } else { 255 };
    }
    return c.types.pop().unwrap();
}

pub(super) fn expect(c: &mut Checker, wanted: usize) -> bool {
    let actual: usize = pop_type(c);
    return actual == wanted || actual == 0;
}

pub(super) fn diverge(c: &mut Checker) {
    let i: usize = c.control.len() - 1;
    let height: usize = c.control[i].height;
    c.types.truncate(height);
    c.control[i].dead = true;
}

pub(super) fn open_block(c: &mut Checker, s: &mut Store, kind: usize, result: usize) {
    let label_id: usize = s.labels.len();
    let target: usize = s.code.len();
    let height: usize = c.types.len();
    s.labels.push(Label {
        dest: target as u32,
        height: height as u32,
        result: (if kind == 3 { 0 } else { result }) as u8,
    });
    c.control.push(Control {
        kind,
        label_id,
        branch: target,
        result,
        height,
        dead: false,
    });
    if kind == 4 {
        s.code.push(Instruction {
            arg: 0,
            aux: 0,
            opcode: 4,
        });
    }
}

pub(super) fn close_block(c: &mut Checker, s: &mut Store, opcode: usize) -> bool {
    let idx: usize = c.control.len() - 1;
    let frame: Control = c.control[idx];
    if frame.result != 0 && !expect(c, frame.result) {
        return false;
    }
    if c.types.len() != frame.height {
        return false;
    }
    let pos: usize = s.code.len();
    if opcode == 5 {
        if frame.kind != 4 {
            return false;
        }
        s.code[frame.branch].arg = (pos + 1) as u64;
        s.code.push(Instruction {
            arg: 0,
            aux: 0,
            opcode: 5,
        });
        c.control[idx] = Control {
            kind: 5,
            label_id: frame.label_id,
            branch: pos,
            result: frame.result,
            height: frame.height,
            dead: false,
        };
        return true;
    }
    if frame.kind == 4 && frame.result != 0 {
        return false;
    }
    if frame.kind == 4 || frame.kind == 5 {
        s.code[frame.branch].arg = pos as u64;
    }
    if frame.kind != 3 {
        s.labels[frame.label_id].dest = pos as u32;
    }
    if frame.kind == 0 {
        s.code.push(Instruction {
            arg: 0,
            aux: 0,
            opcode: 15,
        });
    }
    c.control.truncate(idx);
    if frame.result != 0 {
        c.types.push(frame.result);
    }
    return true;
}

pub(super) fn check_call(s: &Store, c: &mut Checker, signature: usize) -> bool {
    let sig: Signature = s.signatures[signature];
    for i in 0usize..sig.argc {
        if !expect(c, s.params[((sig.params + sig.argc) - 1) - i]) {
            return false;
        }
    }
    if sig.result != 0 {
        c.types.push(sig.result);
    }
    return true;
}

pub(super) fn branch(
    src: &[u8],
    rd: &mut Reader,
    s: &mut Store,
    c: &mut Checker,
    opcode: usize,
) -> bool {
    if opcode != 12 && !expect(c, 127) {
        return false;
    }
    let n: usize = if opcode == 14 { index32(src, rd) } else { 0 };
    if n > (rd.limit - rd.p) {
        return false;
    }
    let first: usize = s.jumps.len();
    let mut result: usize = 0;
    let mut label_id: usize = 0;
    for i in 0usize..(n + 1) {
        let depth: usize = index32(src, rd);
        if depth >= c.control.len() {
            return false;
        }
        label_id = c.control[(c.control.len() - 1) - depth].label_id;
        let label_res = s.labels[label_id].result as usize;
        if i != 0 && result != label_res {
            return false;
        }
        result = label_res;
        if opcode == 14 {
            s.jumps.push(label_id);
        }
    }
    if result != 0 && !expect(c, result) {
        return false;
    }
    if opcode == 13 {
        if result != 0 {
            c.types.push(result);
        }
    } else {
        diverge(c);
    }
    s.code.push(Instruction {
        arg: (if opcode == 14 { first } else { label_id }) as u64,
        aux: n as u32,
        opcode: opcode as u8,
    });
    return true;
}

pub(super) fn lower_body(
    src: &[u8],
    rd: &mut Reader,
    s: &mut Store,
    c: &mut Checker,
    m: &Module,
    fid: usize,
) -> bool {
    // Validate with control and operand stacks while lowering structured targets to instruction indices.
    c.types.clear();
    c.control.clear();
    c.locals.clear();
    let sig: Signature = s.signatures[s.funcs[fid].signature as usize];
    for i in 0usize..sig.argc {
        c.locals.push(s.params[sig.params + i]);
    }
    let groups: usize = index32(src, rd);
    if groups > (rd.limit - rd.p) {
        return false;
    }
    for _ in 0usize..groups {
        let n: usize = index32(src, rd);
        let ty: usize = next_byte(src, rd);
        if !scalar(ty) || n > (0x10000 - c.locals.len()) {
            return false;
        }
        for _ in 0usize..n {
            c.locals.push(ty);
        }
    }
    s.funcs[fid].nlocals = c.locals.len() as u32;
    s.funcs[fid].entry = s.code.len() as u32;
    open_block(c, s, 0, sig.result);
    while c.control.len() > 0 {
        let opcode: usize = next_byte(src, rd);
        if rd.bad {
            return false;
        }
        let mut arg: usize = 0;
        let mut aux: usize = 0;
        if opcode == 0 {
            diverge(c);
        } else if opcode == 1 {
            continue;
        } else if opcode >= 2 && opcode <= 4 {
            if opcode == 4 && !expect(c, 127) {
                return false;
            }
            let block_ty: usize = next_byte(src, rd);
            if block_ty != 64 && !scalar(block_ty) {
                return false;
            }
            open_block(c, s, opcode, if block_ty == 64 { 0 } else { block_ty });
            continue;
        } else if opcode == 5 || opcode == 11 {
            if !close_block(c, s, opcode) {
                return false;
            }
            continue;
        } else if opcode >= 12 && opcode <= 14 {
            if !branch(src, rd, s, c, opcode) {
                return false;
            }
            continue;
        } else if opcode == 15 {
            if sig.result != 0 && !expect(c, sig.result) {
                return false;
            }
            diverge(c);
        } else if opcode == 16 {
            let ref_id: usize = m.first_func + index32(src, rd);
            if ref_id >= s.fnmap.len() {
                return false;
            }
            arg = s.fnmap[ref_id];
            if !check_call(s, c, s.funcs[arg].signature as usize) {
                return false;
            }
        } else if opcode == 17 {
            arg = m.first_sig + index32(src, rd);
            if arg >= s.signatures.len() || m.table == 0 || next_byte(src, rd) != 0 {
                return false;
            }
            if !expect(c, 127) || !check_call(s, c, arg) {
                return false;
            }
        } else if opcode == 26 {
            if pop_type(c) == 255 {
                return false;
            }
        } else if opcode == 27 {
            if !expect(c, 127) {
                return false;
            }
            let rhs: usize = pop_type(c);
            let lhs: usize = pop_type(c);
            if lhs == 255 || rhs == 255 || (lhs != rhs && lhs != 0 && rhs != 0) {
                return false;
            }
            c.types.push(if lhs != 0 { lhs } else { rhs });
        } else if opcode >= 32 && opcode <= 34 {
            arg = index32(src, rd);
            if arg >= c.locals.len() {
                return false;
            }
            let ty: usize = c.locals[arg];
            if opcode != 32 && !expect(c, ty) {
                return false;
            }
            if opcode != 33 {
                c.types.push(ty);
            }
        } else if opcode == 35 || opcode == 36 {
            let slot: usize = m.first_global + index32(src, rd);
            if slot >= s.glmap.len() {
                return false;
            }
            arg = s.glmap[slot];
            let glob: GlobalSlot = s.globals[arg];
            if opcode == 35 {
                c.types.push(glob.ty);
            } else if glob.writable == 0 || !expect(c, glob.ty) {
                return false;
            }
        } else if opcode >= 40 && opcode <= 62 {
            aux = memory_shape(opcode);
            if m.mem == 0 || index32(src, rd) > (aux & 3) {
                return false;
            }
            arg = index32(src, rd);
            if opcode >= 54 && !expect(c, aux >> 8) {
                return false;
            }
            if !expect(c, 127) {
                return false;
            }
            if opcode < 54 {
                c.types.push(aux >> 8);
            }
        } else if opcode == 63 || opcode == 64 {
            if m.mem == 0 || next_byte(src, rd) != 0 {
                return false;
            }
            if opcode == 64 && !expect(c, 127) {
                return false;
            }
            c.types.push(127);
        } else if opcode >= 65 && opcode <= 68 {
            arg = literal(src, rd, opcode);
            c.types.push(192 - opcode);
        } else {
            let shape: usize = numeric_signature(opcode);
            if shape == 0 {
                return false;
            }
            aux = (shape >> 8) & 255;
            if aux == 2 && !expect(c, shape >> 16) {
                return false;
            }
            if !expect(c, shape >> 16) {
                return false;
            }
            c.types.push(shape & 255);
        }
        s.code.push(Instruction {
            arg: arg as u64,
            aux: aux as u32,
            opcode: opcode as u8,
        });
    }
    return complete(rd);
}
