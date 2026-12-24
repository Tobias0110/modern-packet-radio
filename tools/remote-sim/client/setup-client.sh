#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Run once on YOUR PC. Creates a dedicated key pair and the "sim-box" entry in ~/.ssh/config.
# Usage: ./setup-client.sh SERVER_LAN_IP [PORT]
set -euo pipefail
HOST=${1:?usage: $0 SERVER_LAN_IP [PORT]}
PORT=${2:-2222}
KEY="$HOME/.ssh/id_ed25519_simbox"

mkdir -p "$HOME/.ssh" && chmod 700 "$HOME/.ssh"
# No passphrase on purpose: Claude Code then never has to handle a login. The key only opens the container.
[ -f "$KEY" ] || ssh-keygen -q -t ed25519 -N "" -C "sim-box (claude code)" -f "$KEY"

if ! grep -q '^Host sim-box$' "$HOME/.ssh/config" 2>/dev/null; then
cat >> "$HOME/.ssh/config" <<CFG

Host sim-box
    HostName $HOST
    Port $PORT
    User sim
    IdentityFile $KEY
    IdentitiesOnly yes
    PasswordAuthentication no
    BatchMode yes
    StrictHostKeyChecking accept-new
    UserKnownHostsFile ~/.ssh/known_hosts_simbox
    ForwardAgent no
    ForwardX11 no
    ServerAliveInterval 30
    ServerAliveCountMax 4
    ControlMaster auto
    ControlPath ~/.ssh/cm-%C
    ControlPersist 10m
CFG
chmod 600 "$HOME/.ssh/config"
echo "Added Host sim-box to ~/.ssh/config"
else
echo "Host sim-box already in ~/.ssh/config (left unchanged)"
fi

echo
echo "Public key to install on the server (file ./authorized_keys next to docker-compose.yml):"
cat "$KEY.pub"
