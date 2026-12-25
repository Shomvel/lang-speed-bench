use super::*;

const _: () = assert!(std::mem::size_of::<Instruction>() == 16);
const _: () = assert!(std::mem::size_of::<Frame>() == 12);
const _: () = assert!(std::mem::size_of::<Label>() == 12);
const _: () = assert!(std::mem::size_of::<Function>() == 20);

#[cold]
#[inline(never)]
fn grow_memory(s: &mut Store, address: usize, delta: u64) -> u64 {
    let reg = s.memories[address];
    let delta = delta as usize;
    if delta == 0 {
        return reg.size as u64;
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
    reg.size as u64
}

#[inline(always)]
fn load_le<const N: usize>(mem: &[u8], ea: usize) -> Option<[u8; N]> {
    mem.get(ea..ea + N).map(|b| b.try_into().unwrap())
}

#[inline(always)]
fn store_le<const N: usize>(mem: &mut [u8], ea: usize, bytes: [u8; N]) -> bool {
    if let Some(dst) = mem.get_mut(ea..ea + N) {
        dst.copy_from_slice(&bytes);
        true
    } else {
        false
    }
}

#[cold]
#[inline(never)]
fn grow_stack(stack: &mut Vec<u64>) -> bool {
    if stack.len() >= 0x40000 {
        return false;
    }
    let target = (stack.capacity() * 2).max(256).min(0x40000);
    stack.reserve_exact(target - stack.len());
    true
}

#[inline(always)]
fn push_slot(stack: &mut Vec<u64>, val: u64) -> bool {
    if stack.len() == stack.capacity() && !grow_stack(stack) {
        return false;
    }
    stack.push(val);
    true
}

fn enter_function(s: &Store, vm: &mut Machine, fid: usize) -> bool {
    let f = s.funcs[fid];
    let base = vm.stack.len() - s.signatures[f.signature as usize].argc;
    let need = base + f.nlocals as usize;
    if vm.frames.len() >= 0x400 || need > 0x40000 {
        return false;
    }
    if need > vm.stack.capacity() {
        let target = need.max(vm.stack.capacity() * 2).max(256).min(0x40000);
        vm.stack.reserve_exact(target - vm.stack.len());
    }
    vm.frames.push(Frame {
        pc: f.entry,
        base: base as u32,
        fid: fid as u32,
    });
    // Parameters already occupy the first slots; zero only the new locals.
    vm.stack.resize(need, 0);
    true
}

#[inline(always)]
fn active_mem_bounds(s: &Store, mem_id: usize) -> (usize, usize) {
    if mem_id == 0 {
        (0, 0)
    } else {
        let reg = s.memories[mem_id - 1];
        (reg.offset, reg.size * 0x10000)
    }
}

pub(super) fn wasm_execute(s: &mut Store, vm: &mut Machine, entry: usize) -> usize {
    vm.frames.clear();
    vm.result = Value { ty: 0, bits: 0 };
    if !enter_function(s, vm, entry) {
        return 4;
    }
    let mut fid = entry;
    let f0 = s.funcs[fid];
    let mut pc = f0.entry as usize;
    let mut base = vm.frames.last().unwrap().base as usize;
    let mut nlocals = f0.nlocals as usize;
    let mut mem_id = f0.mem as usize;
    let (mut mem_offset, mut mem_len) = active_mem_bounds(s, mem_id);

    let mut fuel: usize = 500_000_000;
    loop {
        if fuel == 0 {
            return 4;
        }
        fuel -= 1;
        let ins = s.code[pc];
        pc += 1;
        let arg = ins.arg;
        let stack = &mut vm.stack;
        match ins.opcode {
            0 => return 3,
            4 => {
                if stack.pop().unwrap() == 0 {
                    pc = arg as usize;
                }
            }
            5 => pc = arg as usize,
            12..=14 => {
                if ins.opcode == 13 && stack.pop().unwrap() == 0 {
                    continue;
                }
                // The final br_table entry is the default target.
                let target = if ins.opcode == 14 {
                    s.jumps[arg as usize + (stack.pop().unwrap() as usize).min(ins.aux as usize)]
                } else {
                    arg as usize
                };
                let label = s.labels[target];
                let keep = (label.result != 0).then(|| stack.pop().unwrap());
                stack.truncate(base + nlocals + label.height as usize);
                if let Some(value) = keep {
                    stack.push(value);
                }
                pc = label.dest as usize;
            }
            15 => {
                let ty = s.signatures[s.funcs[fid].signature as usize].result;
                let bits = if ty != 0 { stack.pop().unwrap() } else { 0 };
                stack.truncate(base);
                vm.frames.pop();
                if vm.frames.is_empty() {
                    vm.result = Value { ty, bits };
                    return 0;
                }
                if ty != 0 {
                    stack.push(bits);
                }
                let caller = *vm.frames.last().unwrap();
                pc = caller.pc as usize;
                base = caller.base as usize;
                fid = caller.fid as usize;
                let cf = s.funcs[fid];
                nlocals = cf.nlocals as usize;
                mem_id = cf.mem as usize;
                (mem_offset, mem_len) = active_mem_bounds(s, mem_id);
            }
            16 | 17 => {
                let callee = if ins.opcode == 17 {
                    let table = s.tables[s.funcs[fid].table as usize - 1];
                    let index = stack.pop().unwrap() as usize;
                    if index >= table.size {
                        return 3;
                    }
                    let Some(target_fid) = s.elements[table.offset + index].checked_sub(1) else {
                        return 3;
                    };
                    if !same_type(s, s.funcs[target_fid].signature as usize, arg as usize) {
                        return 3;
                    }
                    target_fid
                } else {
                    arg as usize
                };
                vm.frames.last_mut().unwrap().pc = pc as u32;
                if !enter_function(s, vm, callee) {
                    return 4;
                }
                fid = callee;
                let cf = s.funcs[fid];
                pc = cf.entry as usize;
                base = vm.frames.last().unwrap().base as usize;
                nlocals = cf.nlocals as usize;
                mem_id = cf.mem as usize;
                (mem_offset, mem_len) = active_mem_bounds(s, mem_id);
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
            32 => {
                let val = stack[base + arg as usize];
                if !push_slot(stack, val) {
                    return 4;
                }
            }
            33 => stack[base + arg as usize] = stack.pop().unwrap(),
            34 => stack[base + arg as usize] = *stack.last().unwrap(),
            35 => {
                if !push_slot(stack, s.globals[arg as usize].bits) {
                    return 4;
                }
            }
            36 => s.globals[arg as usize].bits = stack.pop().unwrap(),
            40 | 42 | 53 => {
                let slot = stack.last_mut().unwrap();
                let ea = ((*slot & 0xffff_ffff) + arg) as usize;
                let mem = &s.bytes[mem_offset..mem_offset + mem_len];
                let Some(b) = load_le::<4>(mem, ea) else {
                    return 3;
                };
                *slot = u32::from_le_bytes(b) as u64;
            }
            41 | 43 => {
                let slot = stack.last_mut().unwrap();
                let ea = ((*slot & 0xffff_ffff) + arg) as usize;
                let mem = &s.bytes[mem_offset..mem_offset + mem_len];
                let Some(b) = load_le::<8>(mem, ea) else {
                    return 3;
                };
                *slot = u64::from_le_bytes(b);
            }
            44 => {
                let slot = stack.last_mut().unwrap();
                let ea = ((*slot & 0xffff_ffff) + arg) as usize;
                let mem = &s.bytes[mem_offset..mem_offset + mem_len];
                let Some(b) = load_le::<1>(mem, ea) else {
                    return 3;
                };
                *slot = b[0] as i8 as i32 as u32 as u64;
            }
            45 | 49 => {
                let slot = stack.last_mut().unwrap();
                let ea = ((*slot & 0xffff_ffff) + arg) as usize;
                let mem = &s.bytes[mem_offset..mem_offset + mem_len];
                let Some(b) = load_le::<1>(mem, ea) else {
                    return 3;
                };
                *slot = b[0] as u64;
            }
            46 => {
                let slot = stack.last_mut().unwrap();
                let ea = ((*slot & 0xffff_ffff) + arg) as usize;
                let mem = &s.bytes[mem_offset..mem_offset + mem_len];
                let Some(b) = load_le::<2>(mem, ea) else {
                    return 3;
                };
                *slot = i16::from_le_bytes(b) as i32 as u32 as u64;
            }
            47 | 51 => {
                let slot = stack.last_mut().unwrap();
                let ea = ((*slot & 0xffff_ffff) + arg) as usize;
                let mem = &s.bytes[mem_offset..mem_offset + mem_len];
                let Some(b) = load_le::<2>(mem, ea) else {
                    return 3;
                };
                *slot = u16::from_le_bytes(b) as u64;
            }
            48 => {
                let slot = stack.last_mut().unwrap();
                let ea = ((*slot & 0xffff_ffff) + arg) as usize;
                let mem = &s.bytes[mem_offset..mem_offset + mem_len];
                let Some(b) = load_le::<1>(mem, ea) else {
                    return 3;
                };
                *slot = b[0] as i8 as i64 as u64;
            }
            50 => {
                let slot = stack.last_mut().unwrap();
                let ea = ((*slot & 0xffff_ffff) + arg) as usize;
                let mem = &s.bytes[mem_offset..mem_offset + mem_len];
                let Some(b) = load_le::<2>(mem, ea) else {
                    return 3;
                };
                *slot = i16::from_le_bytes(b) as i64 as u64;
            }
            52 => {
                let slot = stack.last_mut().unwrap();
                let ea = ((*slot & 0xffff_ffff) + arg) as usize;
                let mem = &s.bytes[mem_offset..mem_offset + mem_len];
                let Some(b) = load_le::<4>(mem, ea) else {
                    return 3;
                };
                *slot = i32::from_le_bytes(b) as i64 as u64;
            }
            54 | 56 | 62 => {
                let val = stack.pop().unwrap() as u32;
                let ea = ((stack.pop().unwrap() & 0xffff_ffff) + arg) as usize;
                let mem = &mut s.bytes[mem_offset..mem_offset + mem_len];
                if !store_le::<4>(mem, ea, val.to_le_bytes()) {
                    return 3;
                }
            }
            55 | 57 => {
                let val = stack.pop().unwrap();
                let ea = ((stack.pop().unwrap() & 0xffff_ffff) + arg) as usize;
                let mem = &mut s.bytes[mem_offset..mem_offset + mem_len];
                if !store_le::<8>(mem, ea, val.to_le_bytes()) {
                    return 3;
                }
            }
            58 | 60 => {
                let val = stack.pop().unwrap() as u8;
                let ea = ((stack.pop().unwrap() & 0xffff_ffff) + arg) as usize;
                let mem = &mut s.bytes[mem_offset..mem_offset + mem_len];
                if !store_le::<1>(mem, ea, [val]) {
                    return 3;
                }
            }
            59 | 61 => {
                let val = stack.pop().unwrap() as u16;
                let ea = ((stack.pop().unwrap() & 0xffff_ffff) + arg) as usize;
                let mem = &mut s.bytes[mem_offset..mem_offset + mem_len];
                if !store_le::<2>(mem, ea, val.to_le_bytes()) {
                    return 3;
                }
            }
            63 => {
                if !push_slot(stack, (mem_len >> 16) as u64) {
                    return 4;
                }
            }
            64 => {
                let top = stack.last_mut().unwrap();
                *top = grow_memory(s, mem_id - 1, *top);
                (mem_offset, mem_len) = active_mem_bounds(s, mem_id);
            }
            65..=68 => {
                if !push_slot(stack, arg) {
                    return 4;
                }
            }
            0x45 => {
                let lhs = stack.last_mut().unwrap();
                *lhs = ((*lhs as u32) == 0) as u64;
            }
            0x46 => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = ((*lhs as u32) == (rhs as u32)) as u64;
            }
            0x47 => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = ((*lhs as u32) != (rhs as u32)) as u64;
            }
            0x48 => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = ((*lhs as i32) < (rhs as i32)) as u64;
            }
            0x49 => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = ((*lhs as u32) < (rhs as u32)) as u64;
            }
            0x4a => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = ((*lhs as i32) > (rhs as i32)) as u64;
            }
            0x4b => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = ((*lhs as u32) > (rhs as u32)) as u64;
            }
            0x4c => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = ((*lhs as i32) <= (rhs as i32)) as u64;
            }
            0x4d => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = ((*lhs as u32) <= (rhs as u32)) as u64;
            }
            0x4e => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = ((*lhs as i32) >= (rhs as i32)) as u64;
            }
            0x4f => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = ((*lhs as u32) >= (rhs as u32)) as u64;
            }
            0x50 => {
                let lhs = stack.last_mut().unwrap();
                *lhs = (*lhs == 0) as u64;
            }
            0x51 => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = (*lhs == rhs) as u64;
            }
            0x52 => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = (*lhs != rhs) as u64;
            }
            0x53 => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = ((*lhs as i64) < (rhs as i64)) as u64;
            }
            0x54 => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = (*lhs < rhs) as u64;
            }
            0x55 => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = ((*lhs as i64) > (rhs as i64)) as u64;
            }
            0x56 => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = (*lhs > rhs) as u64;
            }
            0x57 => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = ((*lhs as i64) <= (rhs as i64)) as u64;
            }
            0x58 => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = (*lhs <= rhs) as u64;
            }
            0x59 => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = ((*lhs as i64) >= (rhs as i64)) as u64;
            }
            0x5a => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = (*lhs >= rhs) as u64;
            }
            0x67 => {
                let lhs = stack.last_mut().unwrap();
                *lhs = (*lhs as u32).leading_zeros() as u64;
            }
            0x68 => {
                let lhs = stack.last_mut().unwrap();
                *lhs = (*lhs as u32).trailing_zeros() as u64;
            }
            0x69 => {
                let lhs = stack.last_mut().unwrap();
                *lhs = (*lhs as u32).count_ones() as u64;
            }
            0x6a => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = (*lhs as u32).wrapping_add(rhs as u32) as u64;
            }
            0x6b => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = (*lhs as u32).wrapping_sub(rhs as u32) as u64;
            }
            0x6c => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = (*lhs as u32).wrapping_mul(rhs as u32) as u64;
            }
            0x71 => {
                let rhs = stack.pop().unwrap();
                *stack.last_mut().unwrap() &= rhs;
            }
            0x72 => {
                let rhs = stack.pop().unwrap();
                *stack.last_mut().unwrap() |= rhs;
            }
            0x73 => {
                let rhs = stack.pop().unwrap();
                *stack.last_mut().unwrap() ^= rhs;
            }
            0x74 => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = (*lhs as u32).wrapping_shl(rhs as u32) as u64;
            }
            0x75 => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = (*lhs as i32).wrapping_shr(rhs as u32) as u32 as u64;
            }
            0x76 => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = (*lhs as u32).wrapping_shr(rhs as u32) as u64;
            }
            0x77 => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = (*lhs as u32).rotate_left(rhs as u32) as u64;
            }
            0x78 => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = (*lhs as u32).rotate_right(rhs as u32) as u64;
            }
            0x79 => {
                let lhs = stack.last_mut().unwrap();
                *lhs = lhs.leading_zeros() as u64;
            }
            0x7a => {
                let lhs = stack.last_mut().unwrap();
                *lhs = lhs.trailing_zeros() as u64;
            }
            0x7b => {
                let lhs = stack.last_mut().unwrap();
                *lhs = lhs.count_ones() as u64;
            }
            0x7c => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = lhs.wrapping_add(rhs);
            }
            0x7d => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = lhs.wrapping_sub(rhs);
            }
            0x7e => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = lhs.wrapping_mul(rhs);
            }
            0x83 => {
                let rhs = stack.pop().unwrap();
                *stack.last_mut().unwrap() &= rhs;
            }
            0x84 => {
                let rhs = stack.pop().unwrap();
                *stack.last_mut().unwrap() |= rhs;
            }
            0x85 => {
                let rhs = stack.pop().unwrap();
                *stack.last_mut().unwrap() ^= rhs;
            }
            0x86 => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = lhs.wrapping_shl(rhs as u32);
            }
            0x87 => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = (*lhs as i64).wrapping_shr(rhs as u32) as u64;
            }
            0x88 => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = lhs.wrapping_shr(rhs as u32);
            }
            0x89 => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = lhs.rotate_left(rhs as u32);
            }
            0x8a => {
                let rhs = stack.pop().unwrap();
                let lhs = stack.last_mut().unwrap();
                *lhs = lhs.rotate_right(rhs as u32);
            }
            0xa7 => {
                let lhs = stack.last_mut().unwrap();
                *lhs = *lhs as u32 as u64;
            }
            0xac => {
                let lhs = stack.last_mut().unwrap();
                *lhs = *lhs as i32 as i64 as u64;
            }
            0xad | 0xbc..=0xbf => {}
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
}
