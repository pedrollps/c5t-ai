# c5t-oracle: a small model on the Oracle VM, all day

The router model (and optionally a second small helper model) runs on the owner's Oracle VM with
llama.cpp's own server, so the PC's GPU stays free and the router answers while the PC sleeps
its work. No Ollama, no OpenRouter.

**How c5t reaches it.** The server listens on the VM's 127.0.0.1 only. The PC opens an SSH
tunnel that makes each VM port appear on the PC's own 127.0.0.1, so the gateway's rule that
the router lives on loopback still holds: point `[router] base_url` at the tunnel port.

    c5t-oracle --config oracle.toml tunnel           # opens the tunnel, reopens it when it drops
    c5t-oracle --config oracle.toml tunnel --print   # just the ssh command
    c5t-oracle --config oracle.toml check            # health, model name, key required, JSON shape
    c5t-oracle --config oracle.toml vm-files --out vm/   # files to copy to the VM
    c5t-oracle --config oracle.toml key-line tunnel.pub  # the tunnel key's authorized_keys line

**How it's locked down.**
- No open port but SSH; the model server is never on the network.
- Two keys: their hardware key for logging in to the VM, and a separate tunnel key whose
  `authorized_keys` line allows only forwarding to the listed ports (no shell, no other ports,
  no agent). A stolen tunnel key can reach the model and nothing else.
- The server needs its own key (`--api-key-file`), kept in the `C5T_ORACLE_KEY` environment
  variable on the PC; settings files hold only the variable's name.
- The service runs as its own user with systemd's lock-downs (read-only system, no new
  privileges, loopback-only networking, memory cap); systemd's own score: 3.4, "OK".
- The PC uses the system ssh, never one found on PATH, with strict host-key checking.
- `check-vm.sh` (read-only) reports whether the server is on 127.0.0.1 only, whether SSH
  passwords and root login are off, and which ports are open.

**Tested in the cloud** with llama.cpp b13689 built from source, a tiny random-weight test model
and a real SSH server: the check passed through the tunnel; the server refused calls without
its key; the tunnel key could not open a shell or forward to another port; the gateway's router
reached the model through the tunnel and safely refused its (random) answer. Even the random
model kept the JSON shape, because llama.cpp enforces it while writing. 17 tests.

**Still the owner's, on the VM** (it needs sudo there, never on the PC): copy the `vm-files`
output and the models with their checksums, run `setup-vm.sh`, read the server key with
`sudo cat`, add the tunnel key's line, then `check-vm.sh`. Which models to run and how fast
they are on the VM get measured there; nothing is guessed here.
