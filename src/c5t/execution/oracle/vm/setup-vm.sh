#!/usr/bin/env bash
# c5t: sets up llama-server on the owner's Oracle VM. The owner runs it there with sudo; never on their PC.
# Put each model at ./models/<service>.gguf and its sha256 in ./models.sha256 first
# (lines: "<hex>  <service>.gguf"). Re-running is safe: it rebuilds and restarts.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
tag="@LLAMA_TAG@"
prefix=/opt/c5t-llama

[ "$(id -u)" -eq 0 ] || { echo "run with sudo on the VM"; exit 1; }
( cd "$here/models" && sha256sum --check --strict "$here/models.sha256" ) || { echo "model checksum mismatch"; exit 1; }

missing=""
for p in git cmake g++ make; do command -v "$p" >/dev/null || missing="$missing $p"; done
if [ -n "$missing" ]; then apt-get update && apt-get install -y git cmake build-essential; fi

id c5t-llama >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin c5t-llama
install -d -m 755 "$prefix/bin" "$prefix/models" /etc/c5t-llama

work="$(mktemp -d)"
git clone --quiet --depth 1 --branch "$tag" https://github.com/ggml-org/llama.cpp "$work/llama.cpp"
cmake -S "$work/llama.cpp" -B "$work/build" -DLLAMA_CURL=OFF -DGGML_NATIVE=ON \
  -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_SERVER=ON >/dev/null
cmake --build "$work/build" --target llama-server -j"$(nproc)" >/dev/null
install -m 755 "$work/build/bin/llama-server" "$prefix/bin/llama-server"
find "$work/build/bin" -name '*.so*' -exec install -m 644 {} "$prefix/bin/" \;
rm -rf "$work"

if [ ! -s /etc/c5t-llama/api-key ]; then
  umask 027; head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n' > /etc/c5t-llama/api-key
fi
chown root:c5t-llama /etc/c5t-llama/api-key; chmod 640 /etc/c5t-llama/api-key

for unit in "$here"/c5t-llama-*.service; do
  name="$(basename "$unit" .service)"; name="${name#c5t-llama-}"
  install -m 644 "$here/models/$name.gguf" "$prefix/models/$name.gguf"
  install -m 644 "$here/$name.env" "/etc/c5t-llama/$name.env"
  install -m 644 "$unit" /etc/systemd/system/
done
systemctl daemon-reload
for unit in "$here"/c5t-llama-*.service; do systemctl enable --now "$(basename "$unit")"; systemctl restart "$(basename "$unit")"; done

echo "done. The server key is in /etc/c5t-llama/api-key (read it with sudo cat on the VM and"
echo "put it in the C5T_ORACLE_KEY environment variable on the PC). Then run ./check-vm.sh."
