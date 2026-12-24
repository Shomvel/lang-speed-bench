use super::*;

pub(super) fn grow_memory(s: &mut Store, address: usize, delta: usize) -> usize {
    let reg: Region = s.memories[address];
    if delta == 0 {
        return reg.size;
    }
    if (reg.size + delta) > reg.maximum || (reg.size + delta) > 0x10000 {
        return 0xffffffffusize;
    }
    let size: usize = reg.size * 0x10000;
    let base: usize = if (reg.offset + size) == s.bytes.len() {
        reg.offset
    } else {
        s.bytes.len()
    };
    let end_pos: usize = (base + size) + (delta * 0x10000);
    if end_pos > 0x10000000 {
        return 0xffffffffusize;
    }
    s.bytes.resize(end_pos, 0);
    if base != reg.offset {
        for i in 0usize..size {
            s.bytes[base + i] = s.bytes[reg.offset + i];
        }
    }
    s.memories[address] = Region {
        offset: base,
        size: (reg.size + delta),
        maximum: reg.maximum,
    };
    return reg.size;
}

pub(super) fn access_memory(
    s: &mut Store,
    vm: &mut Machine,
    address: usize,
    ins: Instruction,
) -> bool {
    let mem: Region = s.memories[address];
    let writing: bool = ins.opcode >= 54;
    let width: usize = 1usize << (ins.aux & 3);
    let mut value: usize = if writing { vm.stack.pop().unwrap() } else { 0 };
    let offset: usize = (vm.stack.pop().unwrap() & 0xffffffffusize) + ins.arg;
    if (offset + width) > (mem.size * 0x10000) {
        return false;
    }
    let p: usize = mem.offset + offset;
    if writing {
        for i in 0usize..width {
            s.bytes[p + i] = (value >> (i * 8)) as u8;
        }
    } else {
        for i in 0usize..width {
            value |= (s.bytes[p + i] as usize) << (i * 8);
        }
        if (ins.aux & 4) != 0 && (value & (1usize << ((width * 8) - 1))) != 0 {
            value |= 0xffffffffffffffffusize << (width * 8);
            if (ins.aux >> 8) == 127 {
                value &= 0xffffffffusize;
            }
        }
        vm.stack.push(value);
    }
    return true;
}

pub(super) fn enter_function(s: &Store, vm: &mut Machine, fid: usize) -> bool {
    let f: Function = s.funcs[fid];
    let argc: usize = s.signatures[f.signature].argc;
    let base: usize = vm.stack.len() - argc;
    if vm.frames.len() >= 0x400 || (base + f.nlocals) > 0x40000 {
        return false;
    }
    vm.frames.push(Frame {
        pc: f.entry,
        base,
        fid,
    });
    for _ in argc..f.nlocals {
        vm.stack.push(0);
    }
    return true;
}

pub(super) fn wasm_execute(s: &mut Store, vm: &mut Machine, entry: usize) -> usize {
    // Each call frame names its locals in the same flat array as its operand stack.
    vm.frames.clear();
    vm.result = Value { ty: 0, bits: 0 };
    if !enter_function(s, vm, entry) {
        return 4;
    }
    let mut fuel: usize = 0x1dcd6500;
    while vm.frames.len() > 0 {
        if fuel == 0 || vm.stack.len() > 0x40000 {
            return 4;
        }
        fuel -= 1;
        let depth: usize = vm.frames.len() - 1;
        let frame: Frame = vm.frames[depth];
        let ins: Instruction = s.code[frame.pc];
        vm.frames[depth].pc += 1;
        let opcode: usize = ins.opcode;
        let mut arg: usize = ins.arg;
        if opcode == 0 {
            return 3;
        } else if opcode == 4 || opcode == 5 {
            if opcode == 5 || vm.stack.pop().unwrap() == 0 {
                vm.frames[depth].pc = arg;
            }
        } else if opcode >= 12 && opcode <= 14 {
            if opcode == 13 && vm.stack.pop().unwrap() == 0 {
                continue;
            }
            if opcode == 14 {
                let selector: usize = vm.stack.pop().unwrap();
                arg = s.jumps[arg
                    + (if selector < ins.aux {
                        selector
                    } else {
                        ins.aux
                    })];
            }
            let label_id: Label = s.labels[arg];
            let keep: usize = if label_id.result != 0 {
                vm.stack.pop().unwrap()
            } else {
                0
            };
            vm.stack
                .truncate((frame.base + s.funcs[frame.fid].nlocals) + label_id.height);
            if label_id.result != 0 {
                vm.stack.push(keep);
            }
            vm.frames[depth].pc = label_id.dest;
        } else if opcode == 15 {
            let ty: usize = s.signatures[s.funcs[frame.fid].signature].result;
            let result: usize = if ty != 0 { vm.stack.pop().unwrap() } else { 0 };
            vm.stack.truncate(frame.base);
            vm.frames.truncate(depth);
            if depth == 0 {
                vm.result = Value { ty, bits: result };
                return 0;
            }
            if ty != 0 {
                vm.stack.push(result);
            }
        } else if opcode == 16 || opcode == 17 {
            let mut fid: usize = arg;
            if opcode == 17 {
                let tab: Region = s.tables[s.funcs[frame.fid].table - 1];
                let idx: usize = vm.stack.pop().unwrap();
                if idx >= tab.size || s.elements[tab.offset + idx] == 0 {
                    return 3;
                }
                fid = s.elements[tab.offset + idx] - 1;
                if !same_type(s, s.funcs[fid].signature, arg) {
                    return 3;
                }
            }
            if !enter_function(s, vm, fid) {
                return 4;
            }
        } else if opcode == 26 {
            let _ = vm.stack.pop().unwrap();
        } else if opcode == 27 {
            let test_v: usize = vm.stack.pop().unwrap();
            let rhs: usize = vm.stack.pop().unwrap();
            let lhs: usize = vm.stack.pop().unwrap();
            vm.stack.push(if test_v != 0 { lhs } else { rhs });
        } else if opcode == 32 {
            let local_v: usize = vm.stack[frame.base + arg];
            vm.stack.push(local_v);
        } else if opcode == 33 {
            let value: usize = vm.stack.pop().unwrap();
            vm.stack[frame.base + arg] = value;
        } else if opcode == 34 {
            let value: usize = vm.stack[vm.stack.len() - 1];
            vm.stack[frame.base + arg] = value;
        } else if opcode == 35 {
            vm.stack.push(s.globals[arg].bits);
        } else if opcode == 36 {
            s.globals[arg].bits = vm.stack.pop().unwrap();
        } else if opcode >= 40 && opcode <= 62 {
            let address: usize = s.funcs[frame.fid].mem - 1;
            if !access_memory(s, vm, address, ins) {
                return 3;
            }
        } else if opcode == 63 {
            vm.stack.push(s.memories[s.funcs[frame.fid].mem - 1].size);
        } else if opcode == 64 {
            let address: usize = s.funcs[frame.fid].mem - 1;
            let delta: usize = vm.stack.pop().unwrap();
            let pages: usize = grow_memory(s, address, delta);
            vm.stack.push(pages);
        } else if opcode >= 65 && opcode <= 68 {
            vm.stack.push(arg);
        } else {
            let rhs: usize = if ins.aux == 2 {
                vm.stack.pop().unwrap()
            } else {
                0
            };
            let lhs: usize = vm.stack.pop().unwrap();
            let num: Value = wasm_numeric(opcode, lhs, rhs);
            if num.ty == 0 {
                return 3;
            }
            vm.stack.push(num.bits);
        }
    }
    return 3;
}
