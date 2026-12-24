# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0084: the HAT option of image/raspi/apply.sh (block, refusals, revert), against a scratch RASPI_ROOT."""
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent / "image" / "raspi"
CONFIG = "# base\n[pi5]\ndtoverlay=nospi10\n\n[all]\n"


@pytest.fixture()
def board(tmp_path):
    (tmp_path / "boot/firmware").mkdir(parents=True)
    (tmp_path / "boot/firmware/cmdline.txt").write_text("console=tty1 root=PARTUUID=x isolcpus=2-3 irqaffinity=0-1\n")
    (tmp_path / "boot/firmware/config.txt").write_text(CONFIG)
    return tmp_path


def apply(board, *args):
    r = subprocess.run(["bash", str(ROOT / "apply.sh"), "--no-packages", *args], capture_output=True, text=True,
                       env={"PATH": os.environ["PATH"] + ":/usr/sbin:/sbin", "RASPI_ROOT": str(board)})
    return r.returncode, r.stdout + r.stderr


def config(board):
    return (board / "boot/firmware/config.txt").read_text()


def set_hat(board):
    d = board / "proc/device-tree/hat"
    d.mkdir(parents=True)
    (d / "product_id").write_bytes(b"0x1255\0")


def test_syntax():
    for f in ("apply.sh", "verify.sh"):
        assert subprocess.run(["bash", "-n", str(ROOT / f)]).returncode == 0


def test_hat_block_written_idempotent_and_reverted(board):
    rc, out = apply(board, "--with-hat")
    assert rc == 0, out
    c = config(board)
    assert "# image/raspi HAT begin" in c and "force_eeprom_read=0\ndtoverlay=spi0-1cs\ngpio=5=ip,pn\ngpio=22,23=ip,pd\n# image/raspi HAT end" in c
    assert c.index("[all]", c.index("HAT begin") - 1) > c.index("HAT begin")          # block carries its own [all]
    assert (board / "boot/firmware/config.txt.orig-0084").read_text() == CONFIG
    assert apply(board, "--check")[0] == 0                                           # second run changes nothing
    rc, out = apply(board, "--without-hat")
    assert rc == 0, out
    assert config(board).strip() == CONFIG.strip()


def test_loopback_refused_with_hat_block_or_hat_present(board):
    assert apply(board, "--with-hat")[0] == 0
    rc, out = apply(board, "--with-i2s-loopback")
    assert rc == 2 and "refused" in out
    assert apply(board, "--with-hat", "--with-i2s-loopback")[0] == 2
    assert apply(board, "--without-hat")[0] == 0
    set_hat(board)                                                                   # HAT EEPROM id 0x1255, no block
    assert apply(board, "--with-i2s-loopback")[0] == 2


def test_slave32_needs_the_hat_block(board):
    rc, out = apply(board, "--with-i2s-slave32")
    assert rc == 2 and "HAT block" in out
    assert "slave32" not in config(board)
    rc, out = apply(board, "--with-hat", "--with-i2s-slave32")                       # same call is allowed
    assert rc in (0, 1), out
    assert "dtoverlay=sx1255-i2s-slave32" in config(board) and "HAT begin" in config(board)
    assert apply(board, "--without-hat")[0] == 2                                     # slave32 would stay without SPI
    assert apply(board, "--without-hat", "--without-i2s")[0] == 0


def test_hat_with_loopback_block_refused_and_exclusive(board):
    assert apply(board, "--with-i2s-loopback")[0] == 0
    assert apply(board, "--with-hat")[0] == 2
    assert apply(board, "--with-hat", "--without-i2s")[0] == 0
    assert apply(board, "--with-hat", "--without-hat")[0] == 2


def test_packages_scope_hat_and_verify_lines():
    pk = (ROOT / "packages.txt").read_text()
    for name in ("python3-spidev", "gpiod", "python3-libgpiod"):
        assert any(l.split()[:2] == [name, "hat"] for l in pk.splitlines())
    v = (ROOT / "verify.sh").read_text()
    assert "spidev0.1" in v and "pinctrl get" in v and "product_id" in v and '"$scope" = hat' in v
