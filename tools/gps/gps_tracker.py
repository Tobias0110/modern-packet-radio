#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""
GPS tracker for u-blox MAX-M10M.

1. Finds the module's current baud rate (460800 if already switched, else 9600).
2. Switches UART1 to 460800 baud (first config change), closes and re-opens the
   serial port with the new rate and verifies the link.
3. Applies the remaining configuration (from new-pr-logger.ucf / u-center 2).
4. Reads UBX-NAV-PVT (25 Hz) and sends each one as a JSON UDP datagram.

All configuration is written to the RAM layer only (like the .ucf export), so a
power cycle returns the module to its defaults and the script re-configures it.

Requires: pyserial   (pip install pyserial  |  sudo apt install python3-serial)
"""

import argparse
import json
import logging
import signal
import socket
import struct
import sys
import time
from datetime import datetime, timedelta, timezone

import serial

log = logging.getLogger("gps_tracker")

# --------------------------------------------------------------------------- #
# UBX protocol constants
# --------------------------------------------------------------------------- #
SYNC = b"\xb5\x62"
MAX_PAYLOAD = 1024  # sanity limit when resyncing on garbage / NMEA

CLS_NAV, ID_NAV_PVT = 0x01, 0x07
CLS_ACK, ID_ACK_NAK, ID_ACK_ACK = 0x05, 0x00, 0x01
CLS_CFG, ID_CFG_VALSET = 0x06, 0x8A
CLS_MON, ID_MON_VER = 0x0A, 0x04

LAYER_RAM = 0x01  # VALSET layers bitmask: bit0 RAM, bit1 BBR, bit2 Flash

PVT_FMT = "<IHBBBBBBIiBBBBiiiiIIiiiiiIIHH4xihH"
PVT_LEN = struct.calcsize(PVT_FMT)  # 92

# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
DEFAULT_BAUD = 9600
TARGET_BAUD = 460800

# (name, key id, value) -- step 1: baudrate only
CFG_BAUDRATE = [
    ("CFG-UART1-BAUDRATE", 0x40520001, TARGET_BAUD),
]

# step 2: everything else, applied after re-opening the port at TARGET_BAUD
CFG_REST = [
    ("CFG-SIGNAL-GPS_ENA",           0x1031001F, 1),
    ("CFG-SIGNAL-SBAS_ENA",          0x10310020, 1),
    ("CFG-SIGNAL-GAL_ENA",           0x10310021, 0),
    ("CFG-SIGNAL-BDS_ENA",           0x10310022, 0),
    ("CFG-SIGNAL-GLO_ENA",           0x10310025, 0),
    ("CFG-RATE-MEAS",                0x30210001, 40),  # 40 ms -> 25 Hz
    ("CFG-RATE-NAV",                 0x30210002, 1),
    ("CFG-MSGOUT-UBX_NAV_PVT_UART1", 0x20910007, 1),
    ("CFG-UART1OUTPROT-NMEA",        0x10740002, 0),
    ("CFG-UART1INPROT-NMEA",         0x10730002, 0),
    ("CFG-NAVSPG-DYNMODEL",          0x20110021, 4),   # automotive
]

# Timing (module-level so tests can shorten them)
PROBE_ATTEMPTS = 3
PROBE_TIMEOUT = 0.8      # s per attempt
ACK_TIMEOUT = 2.0        # s
PVT_WATCHDOG = 5.0       # s without NAV-PVT -> reconfigure
STATS_INTERVAL = 10.0    # s


# --------------------------------------------------------------------------- #
# UBX framing helpers
# --------------------------------------------------------------------------- #
def ubx_checksum(data: bytes) -> bytes:
    """8-bit Fletcher over class, id, length and payload."""
    a = b = 0
    for byte in data:
        a = (a + byte) & 0xFF
        b = (b + a) & 0xFF
    return bytes((a, b))


def ubx_frame(cls: int, msg_id: int, payload: bytes = b"") -> bytes:
    body = bytes((cls, msg_id)) + struct.pack("<H", len(payload)) + payload
    return SYNC + body + ubx_checksum(body)


def cfg_value_size(key: int) -> int:
    """Value size in bytes, encoded in bits 28..30 of the key ID."""
    sizes = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8}  # 1 = single bit (L), stored in 1 byte
    return sizes[(key >> 28) & 0x7]


def build_valset(items, layers: int = LAYER_RAM) -> bytes:
    """UBX-CFG-VALSET frame for a list of (name, key, unsigned value)."""
    payload = struct.pack("<BBH", 0, layers, 0)  # version, layers, reserved
    for _name, key, value in items:
        payload += struct.pack("<I", key)
        payload += int(value).to_bytes(cfg_value_size(key), "little")
    return ubx_frame(CLS_CFG, ID_CFG_VALSET, payload)


class UbxParser:
    """Incremental UBX frame extractor. Skips NMEA / garbage, checks checksums."""

    def __init__(self):
        self.buf = bytearray()
        self.checksum_errors = 0

    def reset(self):
        self.buf.clear()

    def feed(self, data: bytes):
        """Returns a list of (cls, id, payload) for every complete valid frame."""
        self.buf += data
        out = []
        while True:
            i = self.buf.find(SYNC)
            if i < 0:
                # keep a trailing 0xB5, it may be the first half of a sync
                if self.buf and self.buf[-1] == SYNC[0]:
                    del self.buf[:-1]
                else:
                    self.buf.clear()
                break
            if i > 0:
                del self.buf[:i]
            if len(self.buf) < 6:
                break
            length = self.buf[4] | (self.buf[5] << 8)
            if length > MAX_PAYLOAD:
                del self.buf[:2]
                continue
            total = length + 8
            if len(self.buf) < total:
                break
            frame = bytes(self.buf[:total])
            if ubx_checksum(frame[2:-2]) == frame[-2:]:
                out.append((frame[2], frame[3], frame[6:-2]))
                del self.buf[:total]
            else:
                self.checksum_errors += 1
                del self.buf[:2]  # drop this sync, look for the next one
        return out


# --------------------------------------------------------------------------- #
# NAV-PVT decoding
# --------------------------------------------------------------------------- #
def decode_pvt(payload: bytes) -> dict:
    (itow, year, month, day, hour, minute, sec, valid, t_acc, nano,
     fix_type, flags, flags2, num_sv,
     lon, lat, height, hmsl, h_acc, v_acc,
     vel_n, vel_e, vel_d, gspeed, head_mot,
     s_acc, head_acc, pdop, flags3,
     head_veh, mag_dec, mag_acc) = struct.unpack(PVT_FMT, payload[:PVT_LEN])

    valid_date = bool(valid & 0x01)
    valid_time = bool(valid & 0x02)
    utc = None
    if valid_date and valid_time:
        try:
            dt = datetime(year, month, day, hour, minute, sec, tzinfo=timezone.utc)
            dt += timedelta(microseconds=nano / 1000.0)
            utc = dt.isoformat(timespec="milliseconds")
        except ValueError:  # e.g. leap second (sec == 60)
            utc = None

    return {
        "type": "pvt",
        "host_time": round(time.time(), 3),
        "itow_ms": itow,
        "utc": utc,
        "valid_date": valid_date,
        "valid_time": valid_time,
        "fully_resolved": bool(valid & 0x04),
        "t_acc_ns": t_acc,
        "fix_type": fix_type,              # 0 none, 1 DR, 2 2D, 3 3D, 4 GNSS+DR, 5 time only
        "fix_ok": bool(flags & 0x01),
        "diff_soln": bool((flags >> 1) & 0x01),
        "psm_state": (flags >> 2) & 0x07,
        "carr_soln": (flags >> 6) & 0x03,
        "num_sv": num_sv,
        "lat": round(lat * 1e-7, 7),       # deg
        "lon": round(lon * 1e-7, 7),       # deg
        "height_m": height / 1000.0,       # above ellipsoid
        "hmsl_m": hmsl / 1000.0,           # above mean sea level
        "h_acc_m": h_acc / 1000.0,
        "v_acc_m": v_acc / 1000.0,
        "vel_n_ms": vel_n / 1000.0,
        "vel_e_ms": vel_e / 1000.0,
        "vel_d_ms": vel_d / 1000.0,
        "gspeed_ms": gspeed / 1000.0,
        "heading_deg": round(head_mot * 1e-5, 5),
        "s_acc_ms": s_acc / 1000.0,
        "head_acc_deg": round(head_acc * 1e-5, 5),
        "pdop": round(pdop * 0.01, 2),
    }


# --------------------------------------------------------------------------- #
# Receiver / serial handling
# --------------------------------------------------------------------------- #
class Gnss:
    def __init__(self, port: str):
        self.port = port
        self.ser = None
        self.parser = UbxParser()

    # -- port handling -------------------------------------------------------
    def open(self, baud: int):
        self.close()
        self.ser = serial.Serial(self.port, baudrate=baud, timeout=0.05)
        self.ser.reset_input_buffer()
        self.parser.reset()
        log.debug("opened %s @ %d baud", self.port, baud)

    def close(self):
        if self.ser is not None:
            try:
                self.ser.close()
            finally:
                self.ser = None

    # -- low level I/O ---------------------------------------------------------
    def send(self, frame: bytes):
        self.ser.write(frame)
        self.ser.flush()  # block until everything has left the UART

    def read_messages(self):
        n = max(1, self.ser.in_waiting)
        data = self.ser.read(n)
        return self.parser.feed(data) if data else []

    def wait_for(self, predicate, timeout: float):
        """Read until a message satisfying predicate(cls, id, payload) arrives."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for msg in self.read_messages():
                if predicate(*msg):
                    return msg
        return None

    # -- link detection & configuration -----------------------------------------
    def probe(self) -> bool:
        """True if the module answers a UBX-MON-VER poll at the current baud rate."""
        poll = ubx_frame(CLS_MON, ID_MON_VER)
        for _ in range(PROBE_ATTEMPTS):
            self.send(poll)
            if self.wait_for(lambda c, i, p: (c, i) == (CLS_MON, ID_MON_VER), PROBE_TIMEOUT):
                return True
        return False

    def send_valset(self, items, label: str) -> bool:
        """Send VALSET and wait for ACK/NAK. Returns True on ACK."""
        self.send(build_valset(items))
        ref = bytes((CLS_CFG, ID_CFG_VALSET))
        msg = self.wait_for(
            lambda c, i, p: c == CLS_ACK and i in (ID_ACK_ACK, ID_ACK_NAK) and p == ref,
            ACK_TIMEOUT,
        )
        if msg is None:
            log.error("%s: no ACK/NAK received", label)
            return False
        if msg[1] == ID_ACK_NAK:
            log.error("%s: module answered NAK (rejected)", label)
            return False
        log.info("%s: ACK", label)
        return True

    def configure(self):
        # 1) find current baud rate. 460800 first: RAM config survives a script
        #    restart, so the module may already be switched.
        current = None
        for baud in (TARGET_BAUD, DEFAULT_BAUD):
            self.open(baud)
            if self.probe():
                current = baud
                break
        if current is None:
            raise RuntimeError(
                f"module on {self.port} does not answer at {TARGET_BAUD} or {DEFAULT_BAUD} baud"
            )
        log.info("module found at %d baud", current)

        # 2) first config change: baud rate, then close & re-open port
        if current != TARGET_BAUD:
            self.send(build_valset(CFG_BAUDRATE))  # ACK may arrive at either rate -> don't rely on it
            time.sleep(0.2)                         # let the module switch its UART
            self.open(TARGET_BAUD)
            if not self.probe():
                raise RuntimeError(f"no response after switching to {TARGET_BAUD} baud")
            log.info("switched to %d baud", TARGET_BAUD)

        # 3) rest of the configuration (single atomic VALSET, RAM layer)
        if not self.send_valset(CFG_REST, "configuration"):
            raise RuntimeError("module rejected / did not acknowledge configuration")


# --------------------------------------------------------------------------- #
# Main loop
# --------------------------------------------------------------------------- #
class Stop(Exception):
    pass


def run(args):
    stopping = False

    def on_signal(_sig, _frm):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    dest = (args.udp_host, args.udp_port)
    gnss = Gnss(args.serial)
    log.info("serial=%s  udp=%s:%d", args.serial, *dest)

    try:
        while not stopping:
            try:
                gnss.configure()
                stream(gnss, sock, dest, lambda: stopping)
            except Stop:
                break
            except (serial.SerialException, OSError, RuntimeError) as exc:
                log.error("%s -- retrying in 2 s", exc)
                gnss.close()
                for _ in range(20):
                    if stopping:
                        break
                    time.sleep(0.1)
    finally:
        gnss.close()
        sock.close()
        log.info("stopped")


def stream(gnss: Gnss, sock, dest, should_stop):
    count = total = 0
    last_pvt = time.monotonic()
    last_stats = last_pvt
    last = None
    log.info("streaming NAV-PVT as JSON to udp://%s:%d", *dest)

    while not should_stop():
        for cls, msg_id, payload in gnss.read_messages():
            if (cls, msg_id) != (CLS_NAV, ID_NAV_PVT) or len(payload) < PVT_LEN:
                continue
            last = decode_pvt(payload)
            sock.sendto(json.dumps(last, separators=(",", ":")).encode(), dest)
            count += 1
            total += 1
            last_pvt = time.monotonic()

        now = time.monotonic()
        if now - last_pvt > PVT_WATCHDOG:
            raise RuntimeError(f"no NAV-PVT for {PVT_WATCHDOG:.0f} s")
        if now - last_stats >= STATS_INTERVAL:
            log.info(
                "%.1f msg/s  total=%d  checksum_errors=%d  fix=%s sv=%s",
                count / (now - last_stats), total, gnss.parser.checksum_errors,
                last and last["fix_type"], last and last["num_sv"],
            )
            count = 0
            last_stats = now
    raise Stop


def main():
    ap = argparse.ArgumentParser(description="MAX-M10M GPS tracker: UBX NAV-PVT -> JSON over UDP")
    ap.add_argument("--serial", default="/dev/ttyUSB0", help="serial port (default: %(default)s)")
    ap.add_argument("--udp-host", default="127.0.0.1", help="UDP destination host (default: %(default)s)")
    ap.add_argument("--udp-port", type=int, default=5005, help="UDP destination port (default: %(default)s)")
    ap.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    args = ap.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
    )
    run(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
