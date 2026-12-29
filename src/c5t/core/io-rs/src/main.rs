//! Isolate two bounded binary filters from the scientific Python process.
#![forbid(unsafe_code)]
mod can;
mod table;
use std::io::{self, Write};

fn main() -> io::Result<()> {
    let mut out = io::BufWriter::with_capacity(65536, io::stdout().lock());
    let input = io::stdin().lock();
    match std::env::args().nth(1).as_deref() {
        Some("table1") => table::write(input, &mut out)?,
        Some("can1") => can::read(input, &mut out)?,
        _ => return Err(io::ErrorKind::InvalidInput.into()),
    }
    out.flush()
}
