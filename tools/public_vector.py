# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""public_vector.py : builds the example of docs/public/callsign-encoding.md (section 6) with the implemented code and checks
the statements of the public specification that can be checked mechanically. `python3 tools/public_vector.py` prints everything;
tests/test_public_doc.py compares the numbers with the document."""
import sys, re, pathlib
import numpy as np
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from modem import fec
from sounder import frame_v1 as f1
from sounder.coding import bytes_to_bits, prbs9_period, crc16_ccitt

def vector():
    h = f1.Header(type=f1.TYPE_DATA, source="OE3TEC", dest=0xFFFF, seq=1, mode=0, rate=2, length=24, ack=0, sinr=255)
    raw = h.pack()
    bits = bytes_to_bits(raw)
    coded = fec.conv_encode(bits)                       # 364 bits, A1 B1 A2 B2 ...
    perm = fec.interleaver(len(coded))
    tx = coded[perm]
    sym = fec.qam_map(tx, 2)
    mask = f1.pilot_mask(182)
    return dict(
        header_hex=" ".join(f"{b:02X}" for b in raw), crc16=crc16_ccitt(raw[:20]),
        coded32="".join(map(str, coded[:32])), perm8=[int(x) for x in perm[:8]], inter32="".join(map(str, tx[:32])),
        symbols6=[(int(round(s.real * np.sqrt(2))), int(round(s.imag * np.sqrt(2)))) for s in sym[:6]],
        n_coded=len(coded), n_symbols=len(sym), pilot_positions=[int(i) for i in np.where(mask)[0]],
        prbs9_16="".join(map(str, prbs9_period()[:16])), block_symbols=len(mask),
        frank_first=[complex(np.round(z, 4)) for z in f1.PREAMBLE[:4]], preamble_len=len(f1.PREAMBLE))

def ssid_vectors():
    """Section 6.1 of the public specification: data burst OE3TEC-B -> OE3TEC-1 and its acknowledgement, destination hashes."""
    d = f1.Header(type=f1.TYPE_DATA, source="OE3TEC", src_ssid=17, dest="OE3TEC-1", seq=1, mode=0, rate=2, length=24, ack=0, sinr=255)
    a = f1.ack_for(d, [True, False, True], "OE3TEC-1", sinr_db=12.0)
    hx = lambda h: " ".join(f"{b:02X}" for b in h.pack())
    return dict(data_hex=hx(d), data_crc=crc16_ccitt(d.pack()[:20]), ack_hex=hx(a), ack_crc=crc16_ccitt(a.pack()[:20]), ack_sinr=a.sinr,
                hashes={c: f1.address_hash(c) for c in ("OE3TEC", "OE3TEC-1", "OE3TEC-B", "OE3TEC-15", "OE3TEC-Z", "OE3TEC-0")})

if __name__ == "__main__":
    v = vector()
    for k, val in v.items(): print(f"{k}: {val}")
