//! Parse only strict Classical CAN candump lines. Any unsupported row rejects the entire stream.
use std::io::{self, BufRead, Read, Write};

fn parse(line: &str) -> Option<[u8; 19]> {
    let line = line.trim_end_matches(['\n', '\r']);
    if !line.is_ascii() || line.contains('\r') || !(line.ends_with(" R") || line.ends_with(" T")) {
        return None;
    }
    let mut fields = line.split_ascii_whitespace();
    let ts = fields.next()?.strip_prefix('(')?.strip_suffix(')')?;
    let stamp = ts.parse::<f64>().ok()?;
    if !stamp.is_finite() || !fields.next()?.starts_with("can") {
        return None;
    }
    let (id, data) = fields.next()?.split_once('#')?;
    if !matches!(fields.next(), Some("R" | "T")) || fields.next().is_some() {
        return None;
    }
    if id.len() != 3 || data.len() > 16 || !data.len().is_multiple_of(2) {
        return None;
    }
    if !id
        .bytes()
        .chain(data.bytes())
        .all(|b| b.is_ascii_hexdigit())
    {
        return None;
    }
    let id = u16::from_str_radix(id, 16).ok()?;
    if id > 0x7ff {
        return None;
    }
    let mut row = [0; 19];
    row[..8].copy_from_slice(&stamp.to_le_bytes());
    row[8..10].copy_from_slice(&id.to_le_bytes());
    row[10] = (data.len() / 2) as u8;
    for i in (0..data.len()).step_by(2) {
        row[11 + i / 2] = u8::from_str_radix(&data[i..i + 2], 16).ok()?;
    }
    Some(row)
}
pub fn read(mut input: impl BufRead, mut out: impl Write) -> io::Result<()> {
    let mut line = String::with_capacity(128);
    loop {
        line.clear();
        let n = (&mut input).take(256).read_line(&mut line)?;
        if n == 0 {
            break;
        }
        if n == 256 {
            return Err(io::ErrorKind::InvalidData.into());
        }
        out.write_all(&parse(&line).ok_or(io::ErrorKind::InvalidData)?)?;
    }
    Ok(())
}
#[test]
fn strict() {
    let row = parse("(0.5) can0 7ff#ABcd R").unwrap();
    assert_eq!(&row[8..13], &[255, 7, 2, 171, 205]);
    for data in [
        "123#R",
        "123##0100",
        "001#0",
        "800#00",
        "123#xx",
        "12345678#01",
    ] {
        assert!(parse(&format!("(0) can0 {data} R")).is_none());
    }
    assert!(read(&[b'x'; 300][..], Vec::new()).is_err());
}
