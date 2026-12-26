const std = @import("std");

pub const List = std.ArrayListUnmanaged;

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
    signature: u32,
    entry: u32,
    nlocals: u32,
    mem: u32,
    table: u32,
};

pub const GlobalSlot = struct {
    ty: usize,
    writable: usize,
    bits: u64,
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
    arg: u64,
    aux: u32,
    opcode: u8,
};

pub const Label = struct {
    dest: u32,
    height: u32,
    result: u8,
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
    pc: u32,
    base: u32,
    fid: u32,
};

pub const Value = struct {
    ty: usize,
    bits: u64,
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
    signatures: List(Signature) = .{},
    params: List(usize) = .{},
    funcs: List(Function) = .{},
    fnmap: List(usize) = .{},
    globals: List(GlobalSlot) = .{},
    glmap: List(usize) = .{},
    tables: List(Region) = .{},
    elements: List(usize) = .{},
    memories: List(Region) = .{},
    bytes: List(u8) = .{},
    exports: List(Export) = .{},
    bindings: List(Binding) = .{},
    chunks: List(Chunk) = .{},
    init_elems: List(usize) = .{},
    code: List(Instruction) = .{},
    labels: List(Label) = .{},
    jumps: List(usize) = .{},

    pub fn deinit(self: *Store, a: std.mem.Allocator) void {
        self.signatures.deinit(a);
        self.params.deinit(a);
        self.funcs.deinit(a);
        self.fnmap.deinit(a);
        self.globals.deinit(a);
        self.glmap.deinit(a);
        self.tables.deinit(a);
        self.elements.deinit(a);
        self.memories.deinit(a);
        self.bytes.deinit(a);
        self.exports.deinit(a);
        self.bindings.deinit(a);
        self.chunks.deinit(a);
        self.init_elems.deinit(a);
        self.code.deinit(a);
        self.labels.deinit(a);
        self.jumps.deinit(a);
    }
};

pub const Checker = struct {
    types: List(usize) = .{},
    control: List(Control) = .{},
    locals: List(usize) = .{},

    pub fn deinit(self: *Checker, a: std.mem.Allocator) void {
        self.types.deinit(a);
        self.control.deinit(a);
        self.locals.deinit(a);
    }
};

pub const Machine = struct {
    stack: List(u64) = .{},
    frames: List(Frame) = .{},
    result: Value = .{ .ty = 0, .bits = 0 },

    pub fn deinit(self: *Machine, a: std.mem.Allocator) void {
        self.stack.deinit(a);
        self.frames.deinit(a);
    }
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

pub fn grow_bytes(a: std.mem.Allocator, bytes: *List(u8), size: usize) void {
    const from = bytes.items.len;
    bytes.resize(a, size) catch @panic("allocation failed");
    @memset(bytes.items[from..], 0);
}
