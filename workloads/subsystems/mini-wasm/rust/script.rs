use super::*;

pub(super) fn emit_word(output: &mut Vec<u8>, bits: usize, size: usize) {
    for i in 0usize..size {
        output.push((bits >> (8 * i)) as u8);
    }
}

pub(super) fn script_run(
    src: &[u8],
    s: &mut Store,
    c: &mut Checker,
    vm: &mut Machine,
    output: &mut Vec<u8>,
    strict: bool,
) -> bool {
    let mut rd: Reader = Reader {
        p: 0,
        limit: src.len(),
        bad: false,
    };
    if fixed(src, &mut rd, 4) != 0x31574d {
        return false;
    }
    let mut serial: usize = 0;
    while rd.p < rd.limit {
        let tag: usize = next_byte(src, &mut rd);
        let mut status: usize = 0;
        let mut value: Value = Value { ty: 0, bits: 0 };
        if tag == 0 {
            reset_store(s);
            serial = 0;
            continue;
        }
        if tag == 1 {
            let length: usize = fixed(src, &mut rd, 4);
            let mut record: Reader = section(&mut rd, length);
            if rd.bad {
                return false;
            }
            let exports_start: usize = s.exports.len();
            status = instantiate(src, &mut record, s, c, vm, serial);
            if status != 0 {
                s.exports.truncate(exports_start);
            }
            serial += 1;
        } else {
            let mod_id: usize = fixed(src, &mut rd, 4);
            let key_name: Name = read_name(src, &mut rd, true);
            if rd.bad || mod_id >= serial {
                return false;
            }
            if tag == 2 {
                s.bindings.push(Binding {
                    record: mod_id,
                    reg_name: key_name,
                });
                continue;
            }
            let idx: usize = find_export(src, s, mod_id, key_name);
            if idx == s.exports.len() {
                return false;
            }
            let item: Export = s.exports[idx];
            if (tag == 3 || tag == 6) && item.kind == 0 {
                let argc: usize = fixed(src, &mut rd, 4);
                let sig: Signature = s.signatures[s.funcs[item.address].signature];
                if argc != sig.argc {
                    return false;
                }
                vm.stack.clear();
                for i in 0usize..argc {
                    let ty: usize = next_byte(src, &mut rd);
                    let bits: usize = fixed(src, &mut rd, 8);
                    if ty != s.params[sig.params + i]
                        || ((ty == 125 || ty == 127) && bits > 0xffffffffusize)
                    {
                        return false;
                    }
                    vm.stack.push(bits);
                }
                if rd.bad {
                    return false;
                }
                status = wasm_execute(s, vm, item.address);
                if tag == 3 && status == 0 {
                    value = vm.result;
                }
            } else if tag == 4 && item.kind == 3 {
                let glob: GlobalSlot = s.globals[item.address];
                value = Value {
                    ty: glob.ty,
                    bits: glob.bits,
                };
            } else if tag == 5 && item.kind == 2 {
                let mem: Region = s.memories[item.address - 1];
                emit_word(output, mem.size * 0x10000, 4);
                for i in 0usize..(mem.size * 0x10000) {
                    output.push(s.bytes[mem.offset + i]);
                }
                continue;
            } else {
                return false;
            }
        }
        if strict && status != 0 {
            return false;
        }
        output.push(status as u8);
        output.push(value.ty as u8);
        emit_word(output, value.bits, 8);
    }
    return complete(&rd);
}
