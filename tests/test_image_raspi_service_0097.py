# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0097 F.1: the modem service unit of image/raspi (fields, parse), apply.sh installs but never enables it, verify.sh knows it."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent / "image" / "raspi"
UNIT = ROOT / "files" / "etc" / "systemd" / "system" / "modem.service"


def fields():
    out = {}
    for ln in UNIT.read_text().splitlines():
        if ln.strip() and not ln.startswith("#") and "=" in ln:
            k, v = ln.split("=", 1)
            out.setdefault(k.strip(), v.strip())
    return out


def test_unit_fields():
    f = fields()
    assert f["ExecStart"] == "/usr/local/bin/modem-service" and f["ConditionPathExists"] == "/usr/local/bin/modem-service"
    assert f["EnvironmentFile"] == "/etc/default/modem" and f["User"] == "klaus"
    assert f["CPUAffinity"] == "0-3" and f["LimitRTPRIO"] == "80"
    assert f["Restart"] == "on-failure" and f["NoNewPrivileges"] == "yes"
    assert set(f["SupplementaryGroups"].split()) == {"spi", "gpio", "audio", "video"}
    assert "AmbientCapabilities" not in f and "CapabilityBoundingSet" not in f     # no invented privileges


def test_memlock_placeholder_equals_the_limits_file():
    lim = (ROOT / "files/etc/security/limits.d/98-klaus-memlock.conf").read_text()
    kb = int(re.search(r"^klaus\s+hard\s+memlock\s+(\d+)", lim, re.M).group(1))
    assert fields()["LimitMEMLOCK"] == "%dM" % (kb // 1024)       # F.2 changes both together


def test_profile_file_is_the_product_profile():
    lines = [ln for ln in (ROOT / "files/etc/default/modem").read_text().splitlines() if ln.strip() and not ln.startswith("#")]
    assert lines == ["MODEM_HW_PROFILE=pi4_hat150"]


@pytest.mark.skipif(shutil.which("systemd-analyze") is None, reason="no systemd-analyze")
def test_unit_parses():
    r = subprocess.run(["systemd-analyze", "verify", str(UNIT)], capture_output=True, text=True)
    bad = [ln for ln in (r.stdout + r.stderr).splitlines() if ln.strip() and "modem-service" not in ln]   # the program does not exist yet
    assert bad == []


def test_apply_never_enables_or_starts_the_modem_unit():
    s = (ROOT / "apply.sh").read_text()
    assert 'NOT_ENABLED=" modem.service "' in s
    assert not re.search(r"systemctl\s+(enable|start|restart)[^\n]*modem", s)       # the only enable is the generic one, guarded by the case on NOT_ENABLED
    blk = s[s.index("# --- 2b."):s.index("# --- 3.")]
    modem_branch = blk[blk.index('*" $u "*)'):blk.index("*)\n                if systemctl is-enabled")]
    assert "systemctl enable" not in modem_branch and "systemctl start" not in modem_branch and "daemon-reload" in modem_branch


def test_verify_skips_the_enabled_check_and_checks_the_unit():
    s = (ROOT / "verify.sh").read_text()
    assert "modem.service) continue ;;" in s and "systemd-analyze verify" in s and "not enabled (by design" in s
    for f in ("apply.sh", "verify.sh"):
        assert subprocess.run(["bash", "-n", str(ROOT / f)]).returncode == 0
