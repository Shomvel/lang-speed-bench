use super::*;

fn grow_memory(s: &mut Store, address: usize, delta: usize) -> usize {
    let reg = s.memories[address];
    if delta == 0 {
        return reg.size;
    }
    let pages = reg.size + delta;
    if pages > reg.maximum || pages > 0x10000 {
        return 0xffff_ffff;
    }
    let size = reg.size * 0x10000;
    let base = if reg.offset + size == s.bytes.len() {
        reg.offset
    } else {
        s.bytes.len()
    };
    let end = base + pages * 0x10000;
    if end > 0x1000_0000 {
        return 0xffff_ffff;
    }
    s.bytes.resize(end, 0);
    if base != reg.offset {
        s.bytes.copy_within(reg.offset..reg.offset + size, base);
    }
    s.memories[address] = Region {
        offset: base,
        size: pages,
        maximum: reg.maximum,
    };
    reg.size
}

fn access_memory(s: &mut Store, stack: &mut Vec<usize>, address: usize, ins: Instruction) -> bool {
    let mem = s.memories[address];
    let writing = ins.opcode >= 54;
    let width = 1 << (ins.aux & 3);
    let value = if writing { stack.pop().unwrap() } else { 0 };
    let offset = (stack.pop().unwrap() & 0xffff_ffff) + ins.arg;
    if offset + width > mem.size * 0x10000 {
        return false;
    }
    let start = mem.offset + offset;
    let bytes = &mut s.bytes[start..start + width];
    if writing {
        match width {
            1 => bytes[0] = value as u8,
            2 => bytes.copy_from_slice(&(value as u16).to_le_bytes()),
            4 => bytes.copy_from_slice(&(value as u32).to_le_bytes()),
            8 => bytes.copy_from_slice(&value.to_le_bytes()),
            _ => unreachable!(),
        }
        return true;
    }
    let mut value = match width {
        1 => bytes[0] as usize,
        2 => u16::from_le_bytes(bytes.try_into().unwrap()) as usize,
        4 => u32::from_le_bytes(bytes.try_into().unwrap()) as usize,
        8 => u64::from_le_bytes(bytes.try_into().unwrap()) as usize,
        _ => unreachable!(),
    };
    if ins.aux & 4 != 0 && value & (1 << (width * 8 - 1)) != 0 {
        value |= usize::MAX << (width * 8);
        if ins.aux >> 8 == 127 {
            value &= 0xffff_ffff;
        }
    }
    stack.push(value);
    true
}

fn enter_function(s: &Store, vm: &mut Machine, fid: usize) -> bool {
    let f = &s.funcs[fid];
    let base = vm.stack.len() - s.signatures[f.signature].argc;
    if vm.frames.len() >= 0x400 || base + f.nlocals > 0x40000 {
        return false;
    }
    vm.frames.push(Frame {
        pc: f.entry,
        base,
        fid,
    });
    // Parameters already occupy the first slots; zero only the new locals.
    vm.stack.resize(base + f.nlocals, 0);
    true
}

pub(super) fn wasm_execute(s: &mut Store, vm: &mut Machine, entry: usize) -> usize {
    vm.frames.clear();
    vm.result = Value { ty: 0, bits: 0 };
    if !enter_function(s, vm, entry) {
        return 4;
    }
    let mut fuel: usize = 500_000_000;
    while let Some(frame) = vm.frames.last_mut() {
        if fuel == 0 || vm.stack.len() > 0x40000 {
            return 4;
        }
        fuel -= 1;
        let ins = s.code[frame.pc];
        frame.pc += 1;
        let arg = ins.arg;
        let stack = &mut vm.stack;
        match ins.opcode {
            0 => return 3,
            4 => {
                if stack.pop().unwrap() == 0 {
                    frame.pc = arg;
                }
            }
            5 => frame.pc = arg,
            12..=14 => {
                if ins.opcode == 13 && stack.pop().unwrap() == 0 {
                    continue;
                }
                // The final br_table entry is the default target.
                let target = if ins.opcode == 14 {
                    s.jumps[arg + stack.pop().unwrap().min(ins.aux)]
                } else {
                    arg
                };
                let label = s.labels[target];
                let keep = (label.result != 0).then(|| stack.pop().unwrap());
                stack.truncate(frame.base + s.funcs[frame.fid].nlocals + label.height);
                if let Some(value) = keep {
                    stack.push(value);
                }
                frame.pc = label.dest;
            }
            15 => {
                let ty = s.signatures[s.funcs[frame.fid].signature].result;
                let bits = if ty != 0 { stack.pop().unwrap() } else { 0 };
                stack.truncate(frame.base);
                vm.frames.pop();
                if vm.frames.is_empty() {
                    vm.result = Value { ty, bits };
                    return 0;
                }
                if ty != 0 {
                    stack.push(bits);
                }
            }
            16 | 17 => {
                let fid = if ins.opcode == 17 {
                    let table = s.tables[s.funcs[frame.fid].table - 1];
                    let index = stack.pop().unwrap();
                    if index >= table.size {
                        return 3;
                    }
                    let Some(fid) = s.elements[table.offset + index].checked_sub(1) else {
                        return 3;
                    };
                    if !same_type(s, s.funcs[fid].signature, arg) {
                        return 3;
                    }
                    fid
                } else {
                    arg
                };
                if !enter_function(s, vm, fid) {
                    return 4;
                }
            }
            26 => {
                stack.pop().unwrap();
            }
            27 => {
                let cond = stack.pop().unwrap();
                let rhs = stack.pop().unwrap();
                if cond == 0 {
                    *stack.last_mut().unwrap() = rhs;
                }
            }
            32 => stack.push(stack[frame.base + arg]),
            33 => stack[frame.base + arg] = stack.pop().unwrap(),
            34 => stack[frame.base + arg] = *stack.last().unwrap(),
            35 => stack.push(s.globals[arg].bits),
            36 => s.globals[arg].bits = stack.pop().unwrap(),
            40..=62 => {
                let address = s.funcs[frame.fid].mem - 1;
                if !access_memory(s, stack, address, ins) {
                    return 3;
                }
            }
            63 => stack.push(s.memories[s.funcs[frame.fid].mem - 1].size),
            64 => {
                let address = s.funcs[frame.fid].mem - 1;
                let top = stack.last_mut().unwrap();
                *top = grow_memory(s, address, *top);
            }
            65..=68 => stack.push(arg),
            opcode => {
                let rhs = if ins.aux == 2 {
                    stack.pop().unwrap()
                } else {
                    0
                };
                let lhs = stack.last_mut().unwrap();
                let num = wasm_numeric(opcode, *lhs, rhs);
                if num.ty == 0 {
                    return 3;
                }
                *lhs = num.bits;
            }
        }
    }
    3
}
