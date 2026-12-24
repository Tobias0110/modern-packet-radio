#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
set -euo pipefail

if ! grep -qE '^(ssh-ed25519|ecdsa-sha2|sk-ssh-ed25519) ' /authorized_keys.in 2>/dev/null; then
    echo "ERROR: /authorized_keys.in is missing or holds no public key. Put the client's .pub line into ./authorized_keys next to docker-compose.yml." >&2
    exit 1
fi

# Root-owned copy: sshd StrictModes is strict about owner and permissions of bind-mounted files.
install -d -m 755 -o root -g root /etc/ssh/authorized_keys
install -m 644 -o root -g root /authorized_keys.in /etc/ssh/authorized_keys/sim

# Stable host key (kept in a named volume) so the client's known_hosts stays valid across recreations.
install -d -m 700 /etc/ssh/hostkeys
[ -f /etc/ssh/hostkeys/ssh_host_ed25519_key ] || ssh-keygen -q -t ed25519 -N "" -f /etc/ssh/hostkeys/ssh_host_ed25519_key

mkdir -p /run/sshd
/usr/sbin/sshd -t
exec /usr/sbin/sshd -D -e
