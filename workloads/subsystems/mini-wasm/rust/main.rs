mod binary;
mod loader;
mod machine;
mod model;
mod numeric;
mod script;
mod validate;

use self::binary::*;
use self::loader::*;
use self::machine::*;
use self::model::*;
use self::numeric::*;
use self::script::*;
use self::validate::*;

pub fn run(mode: &str, input: &[u8]) -> Result<Vec<u8>, ()> {
    if mode != "run" && mode != "spec" {
        return Err(());
    }
    let mut output = Vec::new();
    let mut store: Store = Store {
        signatures: Vec::new(),
        params: Vec::new(),
        funcs: Vec::new(),
        fnmap: Vec::new(),
        globals: Vec::new(),
        glmap: Vec::new(),
        tables: Vec::new(),
        elements: Vec::new(),
        memories: Vec::new(),
        bytes: Vec::new(),
        exports: Vec::new(),
        bindings: Vec::new(),
        chunks: Vec::new(),
        init_elems: Vec::new(),
        code: Vec::new(),
        labels: Vec::new(),
        jumps: Vec::new(),
    };
    let mut checker: Checker = Checker {
        types: Vec::new(),
        control: Vec::new(),
        locals: Vec::new(),
    };
    let mut vm: Machine = Machine {
        stack: Vec::new(),
        frames: Vec::new(),
        result: Value { ty: 0, bits: 0 },
    };
    if !script_run(
        input,
        &mut store,
        &mut checker,
        &mut vm,
        &mut output,
        mode == "run",
    ) {
        return Err(());
    }
    Ok(output)
}
