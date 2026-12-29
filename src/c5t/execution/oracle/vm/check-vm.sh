#!/usr/bin/env bash
# c5t: read-only check of the Oracle VM; changes nothing. Run with sudo for the ssh and firewall lines.
set -uo pipefail
fail=0
say() { printf '%-5s %s\n' "$1" "$2"; [ "$1" = FAIL ] && fail=1; }

for unit in /etc/systemd/system/c5t-llama-*.service; do
  [ -e "$unit" ] || { say FAIL "no c5t-llama services installed"; break; }
  name="$(basename "$unit")"
  if systemctl is-active --quiet "$name"; then say PASS "$name running"; else say FAIL "$name not running"; fi
  port="$(grep -o -- '--port [0-9]*' "$unit" | awk '{print $2}')"
  listen="$(ss -ltnH "sport = :$port" | awk '{print $4}')"
  case "$listen" in
    127.0.0.1:*) say PASS "port $port listens on 127.0.0.1 only" ;;
    "") say FAIL "nothing listens on port $port" ;;
    *) say FAIL "port $port listens on $listen (must be 127.0.0.1)" ;;
  esac
done

if [ "$(id -u)" -eq 0 ]; then
  if sshd -T 2>/dev/null | grep -qi '^passwordauthentication no'; then say PASS "ssh: passwords off"
  else say FAIL "ssh: password login is on"; fi
  if sshd -T 2>/dev/null | grep -qi '^permitrootlogin no'; then say PASS "ssh: root login off"
  else say WARN "ssh: root login not 'no'"; fi
  public="$(ss -ltnH | awk '{print $4}' | grep -v -E '^(127\.|\[::1\]|::1)' | sed 's/.*://' | sort -u | tr '\n' ' ')"
  if [ "$public" = "22 " ]; then say PASS "only port 22 open to the network"
  else say WARN "ports open to the network: $public"; fi
else
  say SKIP "run with sudo to check ssh settings and open ports"
fi
exit $fail
