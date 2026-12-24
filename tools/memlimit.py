#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Memory limit for test programs (task 0096 F2).

The default is 4 GiB (env MODEM_TEST_MEM_GIB, option --mem-limit-gib of cpp/build.py). Mechanism, printed by ``describe``:
  cgroup   systemd-run --user --scope -p MemoryMax=N -p MemorySwapMax=0: counts resident memory, so it works with ASan / TSan (which reserve
           terabytes of address space); the program is killed (SIGKILL, exit 137) when it exceeds the limit.
  prlimit  prlimit --as=N (address space): only for builds without a sanitizer, used when no cgroup scope works.
  none     a sanitizer build and no cgroup scope: runs unlimited, with a warning.
Docker (cross builds): ``docker_args`` gives --memory / --memory-swap for ``docker run``.
Usage: python3 tools/memlimit.py [--mem-limit-gib N] [--sanitizer] -- CMD...   (runs CMD under the limit, clean message when killed)
"""
import argparse
import os
import shutil
import subprocess
import sys

DEFAULT_GIB = 4.0
KILLED = (137, -9)
_probe_cache = {}


def default_gib():
    v = os.environ.get("MODEM_TEST_MEM_GIB", "")
    try:
        g = float(v) if v else DEFAULT_GIB
    except ValueError:
        raise SystemExit(f"MODEM_TEST_MEM_GIB must be a number, got {v!r}")
    if g <= 0:
        raise SystemExit("memory limit must be positive")
    return g


def limit_bytes(gib):
    return int(gib * (1 << 30))


def cgroup_available():
    if "cgroup" not in _probe_cache:
        ok = False
        if shutil.which("systemd-run"):
            try:
                ok = subprocess.run(["systemd-run", "--user", "--scope", "-q", "-p", "MemoryMax=1G", "-p", "MemorySwapMax=0", "true"],
                                    capture_output=True, timeout=20).returncode == 0
            except (OSError, subprocess.SubprocessError):
                ok = False
        _probe_cache["cgroup"] = ok
    return _probe_cache["cgroup"]


def mechanism(sanitizer, cgroup=None):
    """'cgroup', 'prlimit' or 'none' (a sanitizer build without a cgroup scope is not limited: ulimit -v would break it)."""
    if cgroup is None:
        cgroup = cgroup_available()
    if cgroup:
        return "cgroup"
    if not sanitizer and shutil.which("prlimit"):
        return "prlimit"
    return "none"


def describe(gib, sanitizer, cgroup=None):
    m = mechanism(sanitizer, cgroup)
    what = {"cgroup": "cgroup MemoryMax (systemd-run --user --scope, no swap)", "prlimit": "prlimit --as (address space)",
            "none": "NONE (sanitizer build and no cgroup scope: ulimit -v would break ASan)"}[m]
    return f"memory limit {gib:g} GiB per test program: {what}"


def wrap(cmd, gib, sanitizer, cgroup=None):
    """cmd: list (argv). Returns the argv that runs it under the limit."""
    cmd = list(cmd)
    m = mechanism(sanitizer, cgroup)
    b = limit_bytes(gib)
    if m == "cgroup":
        return ["systemd-run", "--user", "--scope", "-q", "-p", f"MemoryMax={b}", "-p", "MemorySwapMax=0", *cmd]
    if m == "prlimit":
        return ["prlimit", f"--as={b}", *cmd]
    return cmd


def wrap_shell(cmdline, gib, sanitizer, cgroup=None):
    return wrap(["bash", "-c", cmdline], gib, sanitizer, cgroup)


def docker_args(gib):
    """Arguments for ``docker run`` (cross builds: no sanitizer, so the container limit counts the real memory)."""
    n = f"{limit_bytes(gib)}b"
    return [f"--memory={n}", f"--memory-swap={n}"]


def killed_message(name, gib):
    return f"test program {name} exceeded the memory limit of {gib:g} GiB (killed)"


def run(cmd, gib, sanitizer=False, name=None, shell=False, cgroup=None, **kw):
    """Runs cmd (argv list, or a shell string when shell=True) under the limit; returns the exit code. A kill is reported by a message."""
    argv = wrap_shell(cmd, gib, sanitizer, cgroup) if shell else wrap(cmd, gib, sanitizer, cgroup)
    rc = subprocess.run(argv, **kw).returncode
    if rc in KILLED:
        label = name or (cmd if isinstance(cmd, str) else cmd[0]).split()[0].rsplit("/", 1)[-1]
        print(killed_message(label, gib), file=sys.stderr)
    return rc


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mem-limit-gib", type=float, default=None)
    ap.add_argument("--sanitizer", action="store_true")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args(argv)
    cmd = [c for c in a.cmd if c != "--"][:1] + a.cmd[1:] if a.cmd and a.cmd[0] == "--" else a.cmd
    if not cmd:
        ap.error("no command")
    gib = a.mem_limit_gib or default_gib()
    print(describe(gib, a.sanitizer), file=sys.stderr)
    return run(cmd, gib, a.sanitizer)


if __name__ == "__main__":
    sys.exit(main())
