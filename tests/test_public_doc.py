# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""The public specification docs/public/callsign-encoding.md must agree with the implementation (tools/public_vector.py)."""
import re, sys, pathlib
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.public_vector import vector

DOC = (ROOT / "docs" / "public" / "callsign-encoding.md").read_text()

def test_header_bytes_and_crc():
    v = vector()
    assert v["header_hex"] in DOC.replace("`", "")
    assert f"CRC-16 = 0x{v['crc16']:04X}" in DOC

def test_coded_and_interleaved_bits():
    v = vector()
    assert v["coded32"] in DOC and v["inter32"] in DOC

def test_permutation_entries():
    v = vector()
    assert ", ".join(map(str, v["perm8"])) in DOC

def test_first_symbols():
    v = vector()
    text = ", ".join(f"({a},{b})" for a, b in v["symbols6"])
    assert text in DOC

def test_structure_numbers_stated_in_the_document():
    v = vector()
    assert v["n_coded"] == 364 and v["n_symbols"] == 182 and v["block_symbols"] == 196 and v["preamble_len"] == 64
    assert v["pilot_positions"] == list(range(0, 193, 16)) + [195]
    assert "0, 16, 32, ..., 192 and 195" in DOC
    assert v["prbs9_16"] == "0000011110111110" and v["prbs9_16"] in DOC
    assert "7075 symbols per second" in DOC and "roll-off 0.2" in DOC


def test_ssid_vectors_section_6_1():
    from tools.public_vector import ssid_vectors
    v = ssid_vectors()
    doc = DOC.replace("`", "")
    assert v["data_hex"] in doc and f"CRC-16 = 0x{v['data_crc']:04X}" in doc
    assert v["ack_hex"] in doc and f"CRC-16 = 0x{v['ack_crc']:04X}" in doc and f"SINR report {v['ack_sinr']}" in doc
    for call, h in v["hashes"].items():
        if call == "OE3TEC-0":
            continue
        assert f"{call} = 0x{h:04X}" in doc
    assert v["hashes"]["OE3TEC-0"] == v["hashes"]["OE3TEC"]

def test_ssid_code_table_and_bytes():
    from tnc import callsign as cs
    assert cs.MAX_SSID_CODE == 41 and cs.ssid_code("1") == 1 and cs.ssid_code("15") == 15 and cs.ssid_code("A") == 16 and cs.ssid_code("Z") == 41
    assert "| 19 | src_ssid |" in DOC and "| 16 - 41 | letter A ... Z |" in DOC and "| 1 - 15 |" in DOC and "42 - 63" in DOC
    assert "Change log 1.0 -> 1.1" in DOC and "version 1.1" in DOC
