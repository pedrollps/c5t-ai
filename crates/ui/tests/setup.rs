//! The Pop setup scripts: they only print without --yes, check sha256 before installing, and link.

#![cfg(unix)]

use c5t_ui::hashing::sha256_file;
use std::path::{Path, PathBuf};
use std::process::Command;

fn script(name: &str) -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("setup")
        .join(name)
}

fn sh(path: &Path, args: &[&str], env: &[(&str, &str)]) -> (bool, String) {
    let out = Command::new("sh")
        .arg(path)
        .args(args)
        .envs(env.iter().copied())
        .output()
        .unwrap();
    let text =
        String::from_utf8_lossy(&out.stdout).to_string() + &String::from_utf8_lossy(&out.stderr);
    (out.status.success(), text)
}

#[test]
fn herdr_install_prints_checks_and_installs() {
    let tmp = tempfile::tempdir().unwrap();
    let fake = tmp.path().join("herdr-linux-x86_64");
    std::fs::write(&fake, b"#!/bin/sh\necho herdr 0.9.5\n").unwrap();
    let sha = sha256_file(&fake).unwrap();
    let url = format!("file://{}", fake.display());
    let dest = tmp.path().join("bin");
    let env = [
        ("C5T_HERDR_URL", url.as_str()),
        ("HERDR_INSTALL_DIR", dest.to_str().unwrap()),
    ];
    let (ok, text) = sh(&script("install-herdr-pop.sh"), &[], &env);
    assert!(ok && text.contains("Nothing done") && !dest.exists());
    let (ok, text) = sh(&script("install-herdr-pop.sh"), &["--yes"], &env);
    assert!(!ok && text.contains("sha256 does not match"), "{text}");
    assert!(!dest.join("herdr").exists());
    let with_sha = [env[0], env[1], ("C5T_HERDR_SHA256", sha.as_str())];
    let (ok, text) = sh(&script("install-herdr-pop.sh"), &["--yes"], &with_sha);
    assert!(ok, "{text}");
    assert_eq!(
        std::fs::read(dest.join("herdr")).unwrap(),
        std::fs::read(&fake).unwrap()
    );
}

fn copy_tree(from: &Path, to: &Path) {
    std::fs::create_dir_all(to).unwrap();
    for e in std::fs::read_dir(from).unwrap().flatten() {
        let target = to.join(e.file_name());
        if e.path().is_dir() {
            copy_tree(&e.path(), &target)
        } else {
            std::fs::copy(e.path(), target).unwrap();
        }
    }
}

#[test]
fn plugin_setup_checks_the_binary_and_links() {
    let tmp = tempfile::tempdir().unwrap();
    let root = Path::new(env!("CARGO_MANIFEST_DIR"));
    let copy = tmp.path().join("ui-rs");
    for dir in ["dist", "herdr-plugin", "setup"] {
        copy_tree(&root.join(dir), &copy.join(dir));
    }
    let log = tmp.path().join("herdr.log");
    let config = tmp.path().join("config");
    let herdr = tmp.path().join("herdr");
    let body = format!(
        "#!/bin/sh\necho \"$@\" >> {}\n[ \"$2\" = config-dir ] && echo {}\nexit 0\n",
        log.display(),
        config.display()
    );
    std::fs::write(&herdr, body).unwrap();
    Command::new("chmod")
        .args(["+x", herdr.to_str().unwrap()])
        .status()
        .unwrap();
    let ui = tmp.path().join("ui.toml");
    std::fs::write(&ui, "[data]\n").unwrap();
    let env = [("HERDR_BIN", herdr.to_str().unwrap())];
    let setup = copy.join("setup/setup-c5t-plugin-pop.sh");
    assert!(sh(&setup, &[], &env).1.contains("Nothing done"));
    let (ok, text) = sh(&setup, &["--yes", ui.to_str().unwrap()], &env);
    assert!(ok, "{text}");
    assert!(copy.join("herdr-plugin/bin/c5t-ui").is_file());
    assert!(
        std::fs::read_to_string(&log)
            .unwrap()
            .contains("plugin link")
    );
    assert_eq!(
        std::fs::read_to_string(config.join("ui.toml")).unwrap(),
        "[data]\n"
    );
    std::fs::write(copy.join("dist/c5t-ui-linux-x86_64"), b"tampered").unwrap();
    let (ok, text) = sh(&setup, &["--yes"], &env);
    assert!(!ok && text.contains("does not match"), "{text}");
}
