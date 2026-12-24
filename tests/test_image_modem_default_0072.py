# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0072 items 1b and 2c: the three defaults, the image default file, MODEM_HW_PROFILE precedence, verify.sh preset list, JSON with ack_floor_s.
Task 0080 item 3b: the product image tree is image/raspi (default = hwprofile.PRODUCT_PRESET = pi4_hat150 since the owner's decision of 2026-12-16, task 0094; unknown peer pi4_unknown_peer); image/nanopi is the frozen H3 reference
(its file and preset list stay as they were: one image test per tree)."""
from dataclasses import replace
import json
import re
from pathlib import Path

import pytest

from tnc import hwprofile, server

ROOT = Path(__file__).resolve().parent.parent
IMAGE = ROOT / "image" / "raspi"            # the product image tree (task 0080)
IMAGE_H3 = ROOT / "image" / "nanopi"        # frozen H3 reference (task 0080): not changed


@pytest.fixture(autouse=True)
def _no_default_file(monkeypatch, tmp_path):
    """The server also reads /etc/default/modem (task 0095): keep these tests independent of the machine's file."""
    monkeypatch.setattr(server, "DEFAULT_FILE", str(tmp_path / "no-such-default-file"))


def _image_default(tree):
    f = tree / "files" / "etc" / "default" / "modem"
    return [ln for ln in f.read_text().splitlines() if ln.strip() and not ln.startswith("#")]


def test_the_three_defaults():
    assert hwprofile.load("protocol") is hwprofile.PROTOCOL and not hwprofile.PROTOCOL.has_decode_model           # 1. Python / PC stack: protocol
    assert server.resolve_hw_profile(None, {}) == "protocol"                                                       # (also the server without configuration)
    assert hwprofile.UNKNOWN_PEER_PRESET == "pi4_unknown_peer" and "pi4_batch_scalar" in hwprofile.PRESETS          # 2. peer without a configuration (task 0080)
    u, n = hwprofile.PRESETS[hwprofile.UNKNOWN_PEER_PRESET], hwprofile.PRESETS["pi4_batch_neon"]                   # NEON coefficients, k 1.5, m 12.5 ms (owner 2026-12-16, task 0094 B; the H3 presets keep 10 ms)
    assert (u.ack_ready_k, u.ack_ready_margin_s) == (1.5, 0.0125) and n.ack_ready_k == 1.0
    assert replace(u, name=n.name, ack_ready_k=n.ack_ready_k) == n
    lines = _image_default(IMAGE)                                                                                  # 3. product: the image configuration
    assert lines == ["MODEM_HW_PROFILE=pi4_hat150"] and hwprofile.PRODUCT_PRESET == "pi4_hat150"        # task 0094: the product is the HAT profile
    assert lines[0].split("=")[1] in hwprofile.PRESETS


def test_frozen_h3_tree_and_presets_unchanged():
    assert _image_default(IMAGE_H3) == ["MODEM_HW_PROFILE=h3_batch_neon"]                                         # frozen (task 0080)
    h3u, h3n = hwprofile.PRESETS["h3_unknown_peer"], hwprofile.PRESETS["h3_batch_neon"]                             # the H3 pair keeps its structure
    assert (h3u.ack_ready_k, h3n.ack_ready_k) == (1.5, 1.0) and replace(h3u, name=h3n.name, ack_ready_k=1.0) == h3n


def test_hw_profile_precedence_argument_then_environment_then_protocol():
    env = {server.HW_PROFILE_ENV: "h3_batch_neon"}
    assert server.HW_PROFILE_ENV == "MODEM_HW_PROFILE"
    assert server.resolve_hw_profile("hackrf", env) == "hackrf"                    # --hw-profile wins
    assert server.resolve_hw_profile(None, env) == "h3_batch_neon"                 # then the environment variable
    assert server.resolve_hw_profile("", {server.HW_PROFILE_ENV: ""}) == "protocol"
    assert server.resolve_hw_profile(None, {}) == "protocol"                       # then protocol


def test_server_main_reads_the_environment(monkeypatch):
    seen = []

    class Stop(Exception):
        pass

    def fake_make_link(*a, **k):
        raise Stop
    monkeypatch.setattr(server, "make_link", fake_make_link)
    real_load = hwprofile.load
    monkeypatch.setattr(server.hwprofile, "load", lambda n: (seen.append(n), real_load(n))[1])
    monkeypatch.setenv("MODEM_HW_PROFILE", "h3_streaming")
    with pytest.raises(Stop):
        server.main([])
    with pytest.raises(Stop):
        server.main(["--hw-profile", "hackrf"])
    monkeypatch.delenv("MODEM_HW_PROFILE")
    with pytest.raises(Stop):
        server.main([])
    assert seen == ["h3_streaming", "hackrf", "protocol"]


def _known(tree):
    m = re.search(r'^KNOWN_HW_PROFILES="([^"]*)"', (tree / "verify.sh").read_text(), re.M)
    assert m
    return tuple(m.group(1).split())


def test_verify_sh_preset_list_equals_hwprofile():
    assert _known(IMAGE) == hwprofile.PRESET_NAMES                                                                 # product tree: the full list
    assert "files/etc/default/modem" in (IMAGE / "README.md").read_text()                                          # change table row
    k = _known(IMAGE_H3)                                                                                          # frozen tree: the list of its time,
    assert k == hwprofile.PRESET_NAMES[:len(k)] and "pi4_batch_neon" not in k                                      # a prefix (PRESETS is append only)
    assert "files/etc/default/modem" in (IMAGE_H3 / "README.md").read_text()


def test_json_profile_with_the_removed_ack_floor_s_is_refused(tmp_path):
    p = tmp_path / "old.json"
    p.write_text(json.dumps({"ack_floor_s": 0.02}))
    with pytest.raises(ValueError, match="unknown hardware profile field"):
        hwprofile.load(str(p))
