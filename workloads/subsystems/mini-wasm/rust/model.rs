#[derive(Clone, Copy)]
pub(super) struct Reader {
    pub(super) p: usize,
    pub(super) limit: usize,
    pub(super) bad: bool,
}

#[derive(Clone, Copy)]
pub(super) struct Name {
    pub(super) offset: usize,
    pub(super) size: usize,
}

#[derive(Clone, Copy)]
pub(super) struct Signature {
    pub(super) params: usize,
    pub(super) argc: usize,
    pub(super) result: usize,
}

#[derive(Clone, Copy)]
pub(super) struct Function {
    pub(super) signature: usize,
    pub(super) entry: usize,
    pub(super) nlocals: usize,
    pub(super) mem: usize,
    pub(super) table: usize,
}

#[derive(Clone, Copy)]
pub(super) struct GlobalSlot {
    pub(super) ty: usize,
    pub(super) writable: usize,
    pub(super) bits: usize,
}

#[derive(Clone, Copy)]
pub(super) struct Region {
    pub(super) offset: usize,
    pub(super) size: usize,
    pub(super) maximum: usize,
}

#[derive(Clone, Copy)]
pub(super) struct Export {
    pub(super) record: usize,
    pub(super) key_name: Name,
    pub(super) kind: usize,
    pub(super) address: usize,
}

#[derive(Clone, Copy)]
pub(super) struct Binding {
    pub(super) record: usize,
    pub(super) reg_name: Name,
}

#[derive(Clone, Copy)]
pub(super) struct Chunk {
    pub(super) kind: usize,
    pub(super) offset: usize,
    pub(super) source: usize,
    pub(super) size: usize,
}

#[derive(Clone, Copy)]
pub(super) struct Instruction {
    pub(super) opcode: usize,
    pub(super) arg: usize,
    pub(super) aux: usize,
}

#[derive(Clone, Copy)]
pub(super) struct Label {
    pub(super) dest: usize,
    pub(super) height: usize,
    pub(super) result: usize,
}

#[derive(Clone, Copy)]
pub(super) struct Control {
    pub(super) kind: usize,
    pub(super) label_id: usize,
    pub(super) branch: usize,
    pub(super) result: usize,
    pub(super) height: usize,
    pub(super) dead: bool,
}

#[derive(Clone, Copy)]
pub(super) struct Frame {
    pub(super) pc: usize,
    pub(super) base: usize,
    pub(super) fid: usize,
}

#[derive(Clone, Copy)]
pub(super) struct Value {
    pub(super) ty: usize,
    pub(super) bits: usize,
}

#[derive(Clone, Copy)]
pub(super) struct Module {
    pub(super) id: usize,
    pub(super) first_sig: usize,
    pub(super) first_func: usize,
    pub(super) first_global: usize,
    pub(super) first_export: usize,
    pub(super) imported_funcs: usize,
    pub(super) imported_globals: usize,
    pub(super) mem: usize,
    pub(super) table: usize,
    pub(super) start: usize,
    pub(super) defined: usize,
    pub(super) bodies: usize,
    pub(super) unlinked: bool,
}

pub(super) struct Store {
    pub(super) signatures: Vec<Signature>,
    pub(super) params: Vec<usize>,
    pub(super) funcs: Vec<Function>,
    pub(super) fnmap: Vec<usize>,
    pub(super) globals: Vec<GlobalSlot>,
    pub(super) glmap: Vec<usize>,
    pub(super) tables: Vec<Region>,
    pub(super) elements: Vec<usize>,
    pub(super) memories: Vec<Region>,
    pub(super) bytes: Vec<u8>,
    pub(super) exports: Vec<Export>,
    pub(super) bindings: Vec<Binding>,
    pub(super) chunks: Vec<Chunk>,
    pub(super) init_elems: Vec<usize>,
    pub(super) code: Vec<Instruction>,
    pub(super) labels: Vec<Label>,
    pub(super) jumps: Vec<usize>,
}

pub(super) struct Checker {
    pub(super) types: Vec<usize>,
    pub(super) control: Vec<Control>,
    pub(super) locals: Vec<usize>,
}

pub(super) struct Machine {
    pub(super) stack: Vec<usize>,
    pub(super) frames: Vec<Frame>,
    pub(super) result: Value,
}

pub(super) fn reset_store(s: &mut Store) {
    s.signatures.clear();
    s.params.clear();
    s.funcs.clear();
    s.fnmap.clear();
    s.globals.clear();
    s.glmap.clear();
    s.tables.clear();
    s.elements.clear();
    s.memories.clear();
    s.bytes.clear();
    s.exports.clear();
    s.bindings.clear();
    s.chunks.clear();
    s.init_elems.clear();
    s.code.clear();
    s.labels.clear();
    s.jumps.clear();
}
