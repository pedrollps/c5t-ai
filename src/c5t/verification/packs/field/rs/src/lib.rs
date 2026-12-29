//! Reads the last number of every "node x y z" row of a CalculiX .dat file, as ccx_dat.py does.
//!
//! The rules are the Python reader's, byte for byte: lines end at `\n` or `\r`; a row is four
//! tokens split on ASCII whitespace (space, tab, `\x0b`, `\x0c`); the first must be all ASCII
//! digits; the fourth must be a number, or the whole read fails (an underscore is refused, as
//! the Python side refuses it). Anything else is skipped.

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

fn is_space(b: u8) -> bool {
    matches!(b, b' ' | b'\t' | 0x0b | 0x0c)
}

fn number(token: &[u8]) -> Result<f64, String> {
    let text = std::str::from_utf8(token).map_err(|_| bad(token))?;
    if text.contains('_') {
        return Err(bad(token));
    }
    text.parse::<f64>().map_err(|_| bad(token))
}

fn bad(token: &[u8]) -> String {
    format!("not a number: {}", String::from_utf8_lossy(token))
}

/// The fourth token of every four-token row whose first token is a node number.
pub fn last_column(data: &[u8]) -> Result<Vec<f64>, String> {
    let mut out = Vec::new();
    for line in data.split(|&b| b == b'\n' || b == b'\r') {
        let mut tokens = line.split(|&b| is_space(b)).filter(|t| !t.is_empty());
        let (Some(node), Some(_), Some(_), Some(value), None) = (
            tokens.next(),
            tokens.next(),
            tokens.next(),
            tokens.next(),
            tokens.next(),
        ) else {
            continue;
        };
        if node.iter().all(u8::is_ascii_digit) {
            out.push(number(value)?);
        }
    }
    Ok(out)
}

/// Python: `uz_column(path) -> list[float]`; ValueError when a row's number can't be read.
#[pyfunction]
fn uz_column(py: Python<'_>, path: &str) -> PyResult<Vec<f64>> {
    let data = std::fs::read(path)?;
    py.detach(|| last_column(&data))
        .map_err(PyValueError::new_err)
}

#[pymodule]
fn c5t_ccx_read(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(uz_column, m)?)
}

#[cfg(test)]
mod tests {
    use super::last_column;

    #[test]
    fn reads_node_rows_and_skips_headers() {
        let text = b"\n displacements (vx,vy,vz) for set TIP and time  0.1E+01\n\n \
                     7 1.0E-03 2.0E-03 -3.5E-04\r\n 12 0 0 4.25E+00\n";
        assert_eq!(last_column(text).unwrap(), vec![-3.5e-4, 4.25]);
    }

    #[test]
    fn lines_split_at_carriage_returns_and_odd_spaces_count() {
        assert_eq!(
            last_column(b"1 0 0 1\r2\x0b0\x0c0\t2").unwrap(),
            vec![1.0, 2.0]
        );
    }

    #[test]
    fn rows_that_are_not_node_rows_are_skipped() {
        let text = b"x 1 2 3\n1 2 3\n1 2 3 4 5\n-1 0 0 9\n1.0 0 0 9\n";
        assert!(last_column(text).unwrap().is_empty());
    }

    #[test]
    fn a_bad_number_fails_the_read() {
        assert!(last_column(b"1 0 0 abc\n").is_err());
        assert!(last_column(b"1 0 0 1_0\n").is_err());
        assert!(last_column(b"1 0 0 \xff\n").is_err());
    }
}
