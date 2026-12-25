use super::*;

pub(super) fn next_byte(src: &[u8], rd: &mut Reader) -> usize {
    if rd.p >= rd.limit {
        rd.bad = true;
        return 0;
    }
    let v: usize = src[rd.p] as usize;
    rd.p += 1;
    return v;
}

pub(super) fn fixed(src: &[u8], rd: &mut Reader, size: usize) -> usize {
    let mut bits: usize = 0;
    for i in 0usize..size {
        bits |= next_byte(src, rd) << (8 * i);
    }
    return bits;
}

pub(super) fn section(rd: &mut Reader, size: usize) -> Reader {
    if size > (rd.limit - rd.p) {
        rd.bad = true;
        return Reader {
            p: rd.p,
            limit: rd.p,
            bad: true,
        };
    }
    let part: Reader = Reader {
        p: rd.p,
        limit: (rd.p + size),
        bad: rd.bad,
    };
    rd.p += size;
    return part;
}

pub(super) fn complete(rd: &Reader) -> bool {
    return !rd.bad && rd.p == rd.limit;
}

pub(super) fn leb(src: &[u8], rd: &mut Reader, width: usize, signed_leb: bool) -> usize {
    // Non-minimal LEB is legal. The unused high bits of the final byte must be sign or zero extension.
    let mut value: usize = 0;
    let mut shift: usize = 0;
    while shift < width {
        let octet: usize = next_byte(src, rd);
        let part: usize = octet & 127;
        let remaining: usize = width - shift;
        if remaining < 7 {
            let top: usize = 1usize << (remaining - 1);
            if (signed_leb && part >= top && part < (128 - top))
                || (!signed_leb && part >= (top * 2))
            {
                rd.bad = true;
                return 0;
            }
        }
        value |= part << shift;
        shift += 7;
        if octet < 128 {
            if signed_leb && (part & 64) != 0 && shift < width {
                value |= 0xffffffffffffffffusize << shift;
            }
            if width == 32 {
                value &= 0xffffffffusize;
            }
            return value;
        }
    }
    rd.bad = true;
    return 0;
}

pub(super) fn index32(src: &[u8], rd: &mut Reader) -> usize {
    return leb(src, rd, 32, false);
}

pub(super) fn valid_utf8(src: &[u8], key_name: Name) -> bool {
    let mut i: usize = key_name.offset;
    let end_pos: usize = i + key_name.size;
    while i < end_pos {
        let lead: usize = src[i] as usize;
        i += 1;
        if lead < 128 {
            continue;
        }
        if lead < 194 || lead > 244 {
            return false;
        }
        let rest: usize = if lead < 224 {
            1
        } else {
            if lead < 240 {
                2
            } else {
                3
            }
        };
        if rest > (end_pos - i) {
            return false;
        }
        let head: usize = src[i] as usize;
        if (lead == 224 && head < 160) || (lead == 237 && head >= 160) {
            return false;
        }
        if (lead == 240 && head < 144) || (lead == 244 && head >= 144) {
            return false;
        }
        for _ in 0usize..rest {
            if ((src[i] as usize) & 192) != 128 {
                return false;
            }
            i += 1;
        }
    }
    return true;
}

pub(super) fn read_name(src: &[u8], rd: &mut Reader, script: bool) -> Name {
    let n: usize = if script {
        fixed(src, rd, 4)
    } else {
        index32(src, rd)
    };
    let part: Reader = section(rd, n);
    let key: Name = Name {
        offset: part.p,
        size: (part.limit - part.p),
    };
    if !valid_utf8(src, key) {
        rd.bad = true;
    }
    return key;
}

pub(super) fn equal_name(src: &[u8], a: Name, b: Name) -> bool {
    if a.size != b.size {
        return false;
    }
    for i in 0usize..a.size {
        if src[a.offset + i] != src[b.offset + i] {
            return false;
        }
    }
    return true;
}

pub(super) fn literal(src: &[u8], rd: &mut Reader, opcode: usize) -> usize {
    if opcode == 65 {
        return leb(src, rd, 32, true);
    }
    if opcode == 66 {
        return leb(src, rd, 64, true);
    }
    return fixed(src, rd, if opcode == 67 { 4 } else { 8 });
}

pub(super) fn scalar(ty: usize) -> bool {
    return ty >= 124 && ty <= 127;
}

pub(super) fn same_type_sigs(signatures: &[Signature], params: &[usize], left: usize, right: usize) -> bool {
    let a: Signature = signatures[left];
    let b: Signature = signatures[right];
    if a.argc != b.argc || a.result != b.result {
        return false;
    }
    for i in 0usize..a.argc {
        if params[a.params + i] != params[b.params + i] {
            return false;
        }
    }
    true
}

pub(super) fn same_type(s: &Store, left: usize, right: usize) -> bool {
    same_type_sigs(&s.signatures, &s.params, left, right)
}

pub(super) fn find_export(src: &[u8], s: &Store, mod_id: usize, key_name: Name) -> usize {
    for i in 0usize..s.exports.len() {
        let item: Export = s.exports[i];
        if item.record == mod_id && equal_name(src, item.key_name, key_name) {
            return i;
        }
    }
    return s.exports.len();
}

pub(super) fn resolve(src: &[u8], s: &Store, owner: Name, key_name: Name) -> usize {
    let mut n: usize = s.bindings.len();
    while n > 0 {
        n -= 1;
        let entry: Binding = s.bindings[n];
        if equal_name(src, entry.reg_name, owner) {
            return find_export(src, s, entry.record, key_name);
        }
    }
    return s.exports.len();
}
