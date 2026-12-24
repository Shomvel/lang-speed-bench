const std = @import("std");

pub const Reader = struct {
    p: usize,
    limit: usize,
    bad: bool,
};

pub const Name = struct {
    offset: usize,
    size: usize,
};

pub const Signature = struct {
    params: usize,
    argc: usize,
    result: usize,
};

pub const Function = struct {
    signature: usize,
    entry: usize,
    nlocals: usize,
    mem: usize,
    table: usize,
};

pub const GlobalSlot = struct {
    ty: usize,
    writable: usize,
    bits: usize,
};

pub const Region = struct {
    offset: usize,
    size: usize,
    maximum: usize,
};

pub const Export = struct {
    record: usize,
    key_name: Name,
    kind: usize,
    address: usize,
};

pub const Binding = struct {
    record: usize,
    reg_name: Name,
};

pub const Chunk = struct {
    kind: usize,
    offset: usize,
    source: usize,
    size: usize,
};

pub const Instruction = struct {
    opcode: usize,
    arg: usize,
    aux: usize,
};

pub const Label = struct {
    dest: usize,
    height: usize,
    result: usize,
};

pub const Control = struct {
    kind: usize,
    label_id: usize,
    branch: usize,
    result: usize,
    height: usize,
    dead: bool,
};

pub const Frame = struct {
    pc: usize,
    base: usize,
    fid: usize,
};

pub const Value = struct {
    ty: usize,
    bits: usize,
};

pub const Module = struct {
    id: usize,
    first_sig: usize,
    first_func: usize,
    first_global: usize,
    first_export: usize,
    imported_funcs: usize,
    imported_globals: usize,
    mem: usize,
    table: usize,
    start: usize,
    defined: usize,
    bodies: usize,
    unlinked: bool,
};

pub const Store = struct {
    signatures: std.ArrayList(Signature),
    params: std.ArrayList(usize),
    funcs: std.ArrayList(Function),
    fnmap: std.ArrayList(usize),
    globals: std.ArrayList(GlobalSlot),
    glmap: std.ArrayList(usize),
    tables: std.ArrayList(Region),
    elements: std.ArrayList(usize),
    memories: std.ArrayList(Region),
    bytes: std.ArrayList(u8),
    exports: std.ArrayList(Export),
    bindings: std.ArrayList(Binding),
    chunks: std.ArrayList(Chunk),
    init_elems: std.ArrayList(usize),
    code: std.ArrayList(Instruction),
    labels: std.ArrayList(Label),
    jumps: std.ArrayList(usize),
};

pub const Checker = struct {
    types: std.ArrayList(usize),
    control: std.ArrayList(Control),
    locals: std.ArrayList(usize),
};

pub const Machine = struct {
    stack: std.ArrayList(usize),
    frames: std.ArrayList(Frame),
    result: Value,
};

pub fn reset_store(s: *Store) void {
    s.signatures.clearRetainingCapacity();
    s.params.clearRetainingCapacity();
    s.funcs.clearRetainingCapacity();
    s.fnmap.clearRetainingCapacity();
    s.globals.clearRetainingCapacity();
    s.glmap.clearRetainingCapacity();
    s.tables.clearRetainingCapacity();
    s.elements.clearRetainingCapacity();
    s.memories.clearRetainingCapacity();
    s.bytes.clearRetainingCapacity();
    s.exports.clearRetainingCapacity();
    s.bindings.clearRetainingCapacity();
    s.chunks.clearRetainingCapacity();
    s.init_elems.clearRetainingCapacity();
    s.code.clearRetainingCapacity();
    s.labels.clearRetainingCapacity();
    s.jumps.clearRetainingCapacity();
}

pub fn grow_bytes(bytes: *std.ArrayList(u8), size: usize) void {
    const from = bytes.items.len;
    bytes.resize(size) catch @panic("allocation failed");
    @memset(bytes.items[from..], 0);
}
