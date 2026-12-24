# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0094 A: one answer to "which profile is the product": `tnc.hwprofile.PRODUCT_PRESET` equals the image's `MODEM_HW_PROFILE`, the profile `verify.sh`
expects and the product row of `docs/hardware/hw-profiles.md`; every preset has a row in the guide."""
import hashlib
import re
import subprocess
from pathlib import Path

import pytest

from tnc import hwprofile, server

ROOT = Path(__file__).resolve().parent.parent
GUIDE = (ROOT / "docs" / "hardware" / "hw-profiles.md").read_text()


def _image_value():
    f = ROOT / "image" / "raspi" / "files" / "etc" / "default" / "modem"
    vals = [ln.split("=", 1)[1].strip() for ln in f.read_text().splitlines() if ln.startswith("MODEM_HW_PROFILE=")]
    assert len(vals) == 1
    return vals[0]


def _guide_rows():
    """preset name(s) of the first cell -> the row; a first cell may list several names in backticks."""
    rows = {}
    for ln in GUIDE.splitlines():
        if ln.startswith("| `"):
            cell = ln.split("|")[1]
            for n in re.findall(r"`([^`]+)`", cell):
                rows[n] = ln
    return rows


def test_the_image_default_is_the_product_preset():
    assert hwprofile.PRODUCT_PRESET in hwprofile.PRESETS
    assert _image_value() == hwprofile.PRODUCT_PRESET == "pi4_hat150"


def test_verify_sh_expects_the_product_preset():
    m = re.search(r'^PRODUCT_HW_PROFILE="([^"]*)"', (ROOT / "image" / "raspi" / "verify.sh").read_text(), re.M)
    assert m and m.group(1) == hwprofile.PRODUCT_PRESET


def test_the_guide_names_the_product_and_has_a_row_for_every_preset():
    rows = _guide_rows()
    assert not set(hwprofile.PRESET_NAMES) - set(rows), f"presets without a row in docs/hardware/hw-profiles.md: {sorted(set(hwprofile.PRESET_NAMES) - set(rows))}"
    assert not {n for n in rows if n not in hwprofile.PRESETS}, "the guide has a row for a name that is no preset"
    assert "**the product**" in rows[hwprofile.PRODUCT_PRESET]
    for n, ln in rows.items():
        if n != hwprofile.PRODUCT_PRESET:
            assert "**the product**" not in ln, f"the guide calls {n} the product"
    assert f"the product profile is `{hwprofile.PRODUCT_PRESET}`" in GUIDE


def test_ack_ready_margin_12_5_ms_in_the_pi_presets_only():
    """Owner 2026-12-16 (task 0094 B): m = 12.5 ms in the Pi presets that use policy A, the frozen H3 presets keep 10 ms."""
    for n in ("pi4_hat150", "pi4_batch_neon", "pi4_batch_scalar", "pi4_unknown_peer"):
        assert hwprofile.PRESETS[n].ack_ready_margin_s == 0.0125 == hwprofile.PI4_ACK_READY_MARGIN_S, n
    for n in ("h3_batch_neon", "h3_batch_scalar", "h3_streaming", "h3_unknown_peer"):
        assert hwprofile.PRESETS[n].ack_ready_margin_s == 0.010, n


# ---- task 0095 A: every default that names a profile is the product or on the exception list ------------------------------------------------------------

_NAMES = "|".join(sorted(hwprofile.PRESET_NAMES, key=len, reverse=True))
_VAL = rf'(?:hwprofile\.(?!PRESETS|load)[A-Z_]+|\bPROTOCOL\b|[\w.]*PRODUCT_PRESET|["\'](?:{_NAMES})["\'])'
_PATTERNS = [re.compile(p) for p in (
    rf'\bhw(?:_profile|_name)?\s*(?::\s*\w+\s*)?[:=]\s*({_VAL})',                  # hw=..., hw_profile: str = "...", hw = ... (keyword defaults, fields, class attributes)
    rf'(?=.*(?:hw|profile)).*\bdefault\s*=\s*({_VAL})',                              # argparse default= on a line about a profile
    rf'\bor\s+({_VAL}|hwprofile\.PRESETS\[\w+\])',                                   # `x or "name"` fallbacks
    rf'["\']hw["\']\s*:\s*({_VAL})',                                                # DEFAULTS dict entries
    rf'getattr\([^)]*,\s*({_VAL})\s*\)',                                              # getattr(obj, "hw", PROTOCOL)
    rf'^\s*return\s+({_VAL})(?!\w)',                                                  # a function returning a profile name
    r'^[A-Z_]*HW[A-Z_]*\s*=\s*(hwprofile\.(?:PRESETS|load))',                          # module constants
)]
_PRODUCT_TOKENS = {"hwprofile.PRODUCT_PRESET", "PRODUCT_PRESET", f'"{hwprofile.PRODUCT_PRESET}"', f"'{hwprofile.PRODUCT_PRESET}'", "hwprofile.PRESETS[PRODUCT_PROFILE]"}
_PC = "the protocol default of the Python / PC stack (docs/tnc-design.md section 17, tnc/hwprofile.py: the three defaults); no behaviour change on the PC"
_HIST = "historic analysis script that reproduces published numbers made with the protocol constants"
EXCEPTIONS = {          # (file, matched value) -> reason
    ("tnc/links.py", "hwprofile.PROTOCOL"): _PC,
    ("tnc/radiolink.py", "hwprofile.PROTOCOL"): _PC,
    ("tnc/radio_ack.py", "PROTOCOL"): _PC,
    ("tnc/native.py", "hwprofile.PROTOCOL"): _PC + " (name of a link that has no profile attribute)",
    ("tnc/native_wire.py", '"protocol"'): _PC + " (Limits field of a peer without configuration data)",
    ("tnc/server.py", "hwprofile.PROTOCOL"): _PC + " (name of a link without a profile attribute)",
    ("tnc/server.py", '"protocol"'): _PC + " (last step of the precedence --hw-profile > MODEM_HW_PROFILE > /etc/default/modem > protocol)",
    ("analysis/ack_delay_cost_0047.py", '"protocol"'): _HIST,
    ("analysis/native_goodput_0048.py", '"protocol"'): _HIST,
    ("analysis/items123_goodput.py", "hwprofile.PROTOCOL"): _HIST,
    ("analysis/blanker_order_0063.py", "PROTOCOL"): _HIST,
}


def _scan_files():
    files = []
    for d in ("tnc", "sim", "tools", "apps", "bench"):
        if (ROOT / d).is_dir():
            files += [p for p in (ROOT / d).rglob("*") if p.suffix in (".py", ".sh") and "__pycache__" not in p.parts]
    files += list((ROOT / "analysis").glob("*.py")) + list(ROOT.glob("*.sh"))      # not analysis/results, tests, sync, .claude
    return sorted(f for f in files if f.relative_to(ROOT).as_posix() != "tnc/hwprofile.py")


def _profile_defaults():
    found = {}
    for f in _scan_files():
        rel = f.relative_to(ROOT).as_posix()
        for n, ln in enumerate(f.read_text(errors="replace").splitlines(), 1):
            if ln.lstrip().startswith("#"):
                continue
            for p in _PATTERNS:
                m = p.search(ln)
                if m:
                    found.setdefault((rel, m.group(1)), []).append(n)
                    break
    return found


def test_every_profile_default_is_the_product_or_on_the_exception_list():
    found = _profile_defaults()
    assert ("sim/iqloop/run.py", "hwprofile.PRODUCT_PRESET") in found, "the scan no longer finds the DEFAULTS hw of the loop harness: the patterns broke"
    assert sum(1 for k in found if k[1] in ("hwprofile.PROTOCOL", '"protocol"')) >= 6, "the scan finds too few protocol defaults: the patterns broke"
    bad = {k: v for k, v in found.items() if k[1] not in _PRODUCT_TOKENS and k not in EXCEPTIONS}
    assert not bad, f"a default names a profile that is neither the product ({hwprofile.PRODUCT_PRESET}) nor on EXCEPTIONS (file, value -> lines): {bad}"
    stale = [k for k in EXCEPTIONS if k not in found]
    assert not stale, f"EXCEPTIONS entries that no longer match a line (remove them): {stale}"
    assert all(len(r) > 20 for r in EXCEPTIONS.values())


def test_the_scan_catches_a_new_default(tmp_path, monkeypatch):
    f = ROOT / "tools" / "_scan_probe_0095.py"
    f.write_text('def f(hw=hwprofile.PRESETS["x"], hw_profile="hackrf"):\n    pass\n')
    try:
        assert ("tools/_scan_probe_0095.py", '"hackrf"') in _profile_defaults()
    finally:
        f.unlink()


# ---- server precedence including the file /etc/default/modem -------------------------------------------------------------------------------------------

def test_default_file_parsing(tmp_path):
    f = tmp_path / "modem"
    f.write_text("# MODEM_HW_PROFILE=commented\nMODEM_HW_PROFILE=hackrf\n  # x\nMODEM_HW_PROFILE=pi4_hat150\nOTHER=1\n")
    assert server.read_default_file(f) == "pi4_hat150"                 # the last line counts
    f.write_text('MODEM_HW_PROFILE="sdr-dev"\n')
    assert server.read_default_file(f) == "sdr-dev"
    f.write_text("MODEM_HW_PROFILE=\n")
    assert server.read_default_file(f) is None                           # empty = not set
    f.write_text("# only comments\nMODEM_HW_PROFILE_X=1\n")
    assert server.read_default_file(f) is None
    assert server.read_default_file(tmp_path / "missing") is None


def test_server_precedence_argument_environment_file_protocol(tmp_path, monkeypatch):
    f = tmp_path / "modem"
    f.write_text("MODEM_HW_PROFILE=pi4_hat150\n")
    env = {server.HW_PROFILE_ENV: "hackrf"}
    assert server.resolve_hw_profile_source("sdr-dev", env, f) == ("sdr-dev", "argument --hw-profile")
    assert server.resolve_hw_profile_source(None, env, f)[0] == "hackrf"                       # the environment wins over the file
    assert server.resolve_hw_profile_source(None, {}, f)[0] == "pi4_hat150"                    # then the file
    assert server.resolve_hw_profile_source(None, {server.HW_PROFILE_ENV: ""}, f)[0] == "pi4_hat150"   # empty environment = not set
    assert server.resolve_hw_profile_source("", {}, f)[0] == "pi4_hat150"                      # empty argument = not set
    f.write_text("MODEM_HW_PROFILE=\n")
    assert server.resolve_hw_profile_source(None, {}, f) == ("protocol", "built-in default")   # empty file value: protocol
    monkeypatch.setattr(server, "DEFAULT_FILE", str(f))                                         # the module constant is what main() uses
    f.write_text("MODEM_HW_PROFILE=pi4_hat150\n")
    assert server.resolve_hw_profile(None, {}) == "pi4_hat150"
    monkeypatch.setattr(server, "DEFAULT_FILE", str(tmp_path / "none"))
    assert server.resolve_hw_profile(None, {}) == "protocol"


# ---- verify.sh: effective profile and tree id; the tree id helper ---------------------------------------------------------------------------------------

IMAGE_TREE = ROOT / "image" / "raspi"


def _tree_id_python(tree):
    names = sorted(str(p.relative_to(tree)) for sub in ("apply.sh", "verify.sh", "kernel-args.txt", "packages.txt", "files", "i2s")
                   for p in ([tree / sub] if (tree / sub).is_file() else (tree / sub).rglob("*")) if p.is_file())
    names.sort(key=lambda n: n.encode())                                  # LC_ALL=C byte order
    lines = "".join(f"{hashlib.sha256((tree / n).read_bytes()).hexdigest()}  {n}\n" for n in names)
    return hashlib.sha256(lines.encode()).hexdigest()[:16]


def test_tree_id_helper_agrees_with_python():
    out = subprocess.run([str(ROOT / "tools" / "raspi-board" / "raspi-image-id")], capture_output=True, text=True, check=True).stdout.strip()
    assert re.fullmatch(r"[0-9a-f]{16}", out) and out == _tree_id_python(IMAGE_TREE)


def test_tree_id_ignores_the_readme_and_sees_a_change(tmp_path):
    t = tmp_path / "raspi"
    subprocess.run(["cp", "-r", str(IMAGE_TREE), str(t)], check=True)
    base = subprocess.run([str(ROOT / "tools" / "raspi-board" / "raspi-image-id"), str(t)], capture_output=True, text=True, check=True).stdout.strip()
    (t / "README.md").write_text("changed")
    assert subprocess.run([str(ROOT / "tools" / "raspi-board" / "raspi-image-id"), str(t)], capture_output=True, text=True, check=True).stdout.strip() == base
    (t / "files" / "etc" / "default" / "modem").write_text("MODEM_HW_PROFILE=pi4_batch_neon\n")
    assert subprocess.run([str(ROOT / "tools" / "raspi-board" / "raspi-image-id"), str(t)], capture_output=True, text=True, check=True).stdout.strip() != base


def test_verify_and_apply_sh_print_the_tree_id_and_the_effective_profile():
    v = (IMAGE_TREE / "verify.sh").read_text()
    a = (IMAGE_TREE / "apply.sh").read_text()
    idcmd = "find apply.sh verify.sh kernel-args.txt packages.txt files i2s -type f | LC_ALL=C sort | xargs sha256sum | sha256sum | cut -c1-16"
    assert idcmd in v and idcmd in a and idcmd in (ROOT / "tools" / "raspi-board" / "raspi-image-id").read_text()
    assert "tree id" in v and 'tree id %s' in a
    assert "/proc/$pid/cmdline" in v and "/proc/$pid/environ" in v and "a tnc.server started now would use" in v
    assert "--hw-profile" in v and "MODEM_HW_PROFILE" in v and "/etc/default/modem" in v and 'eff_check' in v
    assert 'fail "$1 uses $n' in v                                        # a wrong effective profile fails unless it was given explicitly
