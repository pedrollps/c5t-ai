//! Match the ASCII representation of numpy.savetxt with %.17g for finite f64 rows.
use std::io::{self, Read, Write};

fn number(out: &mut impl Write, x: f64, buf: &mut String) -> io::Result<()> {
    use std::fmt::Write;
    if !x.is_finite() {
        return Err(io::ErrorKind::InvalidData.into());
    }
    if x.is_sign_negative() {
        out.write_all(b"-")?;
    }
    buf.clear();
    write!(buf, "{:.16e}", x.abs()).unwrap();
    let (digits, exp) = buf.split_once('e').unwrap();
    let exp: i32 = exp.parse().unwrap();
    let mut d = [b'0'; 17];
    d[0] = digits.as_bytes()[0];
    d[1..].copy_from_slice(&digits.as_bytes()[2..]);
    let len = d.iter().rposition(|c| *c != b'0').unwrap_or(0) + 1;
    if !(-4..17).contains(&exp) {
        out.write_all(&d[..1])?;
        if len > 1 {
            out.write_all(b".")?;
            out.write_all(&d[1..len])?;
        }
        return write!(out, "e{exp:+03}");
    }
    if exp < 0 {
        out.write_all(b"0.")?;
        out.write_all(&b"000"[..(-exp - 1) as usize])?;
        return out.write_all(&d[..len]);
    }
    let split = exp as usize + 1;
    out.write_all(&d[..split])?;
    if len > split {
        out.write_all(b".")?;
        out.write_all(&d[split..len])?;
    }
    Ok(())
}

pub fn write(mut input: impl Read, mut out: impl Write) -> io::Result<()> {
    let mut count = [0; 8];
    input.read_exact(&mut count)?;
    let n = u64::from_le_bytes(count);
    if !(1..=2_000_000).contains(&n) {
        return Err(io::ErrorKind::InvalidData.into());
    }
    writeln!(out, "#1\ndouble u({n},2)")?;
    let mut buf = String::with_capacity(32);
    for _ in 0..n {
        for sep in *b" \n" {
            let mut raw = [0; 8];
            input.read_exact(&mut raw)?;
            number(&mut out, f64::from_le_bytes(raw), &mut buf)?;
            out.write_all(&[sep])?;
        }
    }
    if input.read(&mut [0])? != 0 {
        return Err(io::ErrorKind::InvalidData.into());
    }
    Ok(())
}

#[test]
fn boundaries() {
    let mut buf = String::new();
    for (x, s) in [
        (-0.0, "-0"),
        (1e17, "1e+17"),
        (1e-4, "0.0001"),
        (123.0, "123"),
        (0.1, "0.10000000000000001"),
    ] {
        let mut out = Vec::new();
        number(&mut out, x, &mut buf).unwrap();
        assert_eq!(out, s.as_bytes());
    }
    assert!(write(&1u64.to_le_bytes()[..], Vec::new()).is_err());
}
