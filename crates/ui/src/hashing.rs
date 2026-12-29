//! sha256 of bytes, files and canonical JSON (sorted keys, no spaces), as hex.

use sha2::{Digest, Sha256};
use std::fmt::Write;
use std::path::Path;

pub fn sha256_hex(bytes: &[u8]) -> String {
    let digest = Sha256::digest(bytes);
    digest.iter().fold(String::with_capacity(64), |mut out, b| {
        let _ = write!(out, "{b:02x}");
        out
    })
}

pub fn sha256_file(path: &Path) -> std::io::Result<String> {
    Ok(sha256_hex(&std::fs::read(path)?))
}

/// Canonical JSON text: object keys sorted (serde_json's default map), no spaces.
/// Python's `json.dumps(sort_keys=True, separators=(",", ":"))` gives the same text for strings
/// and integers; floats can be written differently, see the README.
pub fn sha256_json(value: &serde_json::Value) -> String {
    sha256_hex(serde_json::to_string(value).unwrap_or_default().as_bytes())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn known_hashes() {
        assert_eq!(
            sha256_hex(b"abc"),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );
        // Same as Python: hashlib.sha256(json.dumps(["b", "a"], ...).encode()).hexdigest()
        let v = serde_json::json!({"b": 1, "a": "é"});
        assert_eq!(serde_json::to_string(&v).unwrap(), "{\"a\":\"é\",\"b\":1}");
        assert_eq!(sha256_json(&v).len(), 64);
    }
}
