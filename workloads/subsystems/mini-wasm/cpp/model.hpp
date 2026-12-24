#pragma once
#include <bit>
#include <cmath>
#include <cstdint>
#include <span>
#include <string_view>
#include <vector>

namespace mini_wasm {

struct Reader {
    uint64_t p;
    uint64_t limit;
    bool bad;
};

struct Name {
    uint64_t offset;
    uint64_t size;
};

struct Signature {
    uint64_t params;
    uint64_t argc;
    uint64_t result;
};

struct Function {
    uint64_t signature;
    uint64_t entry;
    uint64_t nlocals;
    uint64_t mem;
    uint64_t table;
};

struct GlobalSlot {
    uint64_t ty;
    uint64_t writable;
    uint64_t bits;
};

struct Region {
    uint64_t offset;
    uint64_t size;
    uint64_t maximum;
};

struct Export {
    uint64_t record;
    Name key_name;
    uint64_t kind;
    uint64_t address;
};

struct Binding {
    uint64_t record;
    Name reg_name;
};

struct Chunk {
    uint64_t kind;
    uint64_t offset;
    uint64_t source;
    uint64_t size;
};

struct Instruction {
    uint64_t opcode;
    uint64_t arg;
    uint64_t aux;
};

struct Label {
    uint64_t dest;
    uint64_t height;
    uint64_t result;
};

struct Control {
    uint64_t kind;
    uint64_t label_id;
    uint64_t branch;
    uint64_t result;
    uint64_t height;
    bool dead;
};

struct Frame {
    uint64_t pc;
    uint64_t base;
    uint64_t fid;
};

struct Value {
    uint64_t ty;
    uint64_t bits;
};

struct Module {
    uint64_t id;
    uint64_t first_sig;
    uint64_t first_func;
    uint64_t first_global;
    uint64_t first_export;
    uint64_t imported_funcs;
    uint64_t imported_globals;
    uint64_t mem;
    uint64_t table;
    uint64_t start;
    uint64_t defined;
    uint64_t bodies;
    bool unlinked;
};

struct Store {
    std::vector<Signature> signatures;
    std::vector<uint64_t> params;
    std::vector<Function> funcs;
    std::vector<uint64_t> fnmap;
    std::vector<GlobalSlot> globals;
    std::vector<uint64_t> glmap;
    std::vector<Region> tables;
    std::vector<uint64_t> elements;
    std::vector<Region> memories;
    std::vector<uint8_t> bytes;
    std::vector<Export> exports;
    std::vector<Binding> bindings;
    std::vector<Chunk> chunks;
    std::vector<uint64_t> init_elems;
    std::vector<Instruction> code;
    std::vector<Label> labels;
    std::vector<uint64_t> jumps;
};

struct Checker {
    std::vector<uint64_t> types;
    std::vector<Control> control;
    std::vector<uint64_t> locals;
};

struct Machine {
    std::vector<uint64_t> stack;
    std::vector<Frame> frames;
    Value result;
};

inline void reset_store(Store &s) {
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
inline uint64_t take_top(std::vector<uint64_t> &stack) {
    auto item = stack.back();
    stack.pop_back();
    return item;
}

uint64_t next_byte(std::span<const uint8_t> src, Reader &rd);
uint64_t fixed(std::span<const uint8_t> src, Reader &rd, uint64_t size);
Reader section(Reader &rd, uint64_t size);
bool complete(const Reader &rd);
uint64_t leb(std::span<const uint8_t> src, Reader &rd, uint64_t width, bool signed_leb);
uint64_t index32(std::span<const uint8_t> src, Reader &rd);
bool valid_utf8(std::span<const uint8_t> src, Name key_name);
Name read_name(std::span<const uint8_t> src, Reader &rd, bool script);
bool equal_name(std::span<const uint8_t> src, Name a, Name b);
uint64_t literal(std::span<const uint8_t> src, Reader &rd, uint64_t opcode);
bool scalar(uint64_t ty);
bool same_type(const Store &s, uint64_t left, uint64_t right);
uint64_t find_export(std::span<const uint8_t> src, const Store &s, uint64_t mod_id, Name key_name);
uint64_t resolve(std::span<const uint8_t> src, const Store &s, Name owner, Name key_name);
uint64_t numeric_signature(uint64_t opcode);
uint64_t memory_shape(uint64_t opcode);
uint64_t pop_type(Checker &c);
bool expect(Checker &c, uint64_t wanted);
void diverge(Checker &c);
void open_block(Checker &c, Store &s, uint64_t kind, uint64_t result);
bool close_block(Checker &c, Store &s, uint64_t opcode);
bool check_call(const Store &s, Checker &c, uint64_t signature);
bool branch(std::span<const uint8_t> src, Reader &rd, Store &s, Checker &c, uint64_t opcode);
bool lower_body(std::span<const uint8_t> src, Reader &rd, Store &s, Checker &c, const Module &m,
                uint64_t fid);
uint64_t grow_memory(Store &s, uint64_t address, uint64_t delta);
bool access_memory(Store &s, Machine &vm, uint64_t address, Instruction ins);
bool enter_function(const Store &s, Machine &vm, uint64_t fid);
uint64_t wasm_execute(Store &s, Machine &vm, uint64_t entry);
bool read_type(std::span<const uint8_t> src, Reader &rd, Store &s);
uint64_t initializer(std::span<const uint8_t> src, Reader &rd, const Store &s, const Module &m,
                     uint64_t ty);
uint64_t read_region(std::span<const uint8_t> src, Reader &rd, Store &s, Module &m, uint64_t kind,
                     bool importing, uint64_t address);
uint64_t read_import(std::span<const uint8_t> src, Reader &rd, Store &s, Module &m);
bool read_export(std::span<const uint8_t> src, Reader &rd, Store &s, const Module &m);
uint64_t read_segment(std::span<const uint8_t> src, Reader &rd, Store &s, Module &m, uint64_t kind);
uint64_t read_section(std::span<const uint8_t> src, Reader &rd, Store &s, Checker &c, Module &m,
                      uint64_t kind);
uint64_t instantiate(std::span<const uint8_t> src, Reader &rd, Store &s, Checker &c, Machine &vm,
                     uint64_t mod_id);
void emit_word(std::vector<uint8_t> &output, uint64_t bits, uint64_t size);
bool script_run(std::span<const uint8_t> src, Store &s, Checker &c, Machine &vm,
                std::vector<uint8_t> &output, bool strict);
Value wasm_numeric(uint64_t opcode, uint64_t lhs, uint64_t rhs);
} // namespace mini_wasm
