# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Listen-before-talk helpers for sounder.tx: sensitivity check of the listening device and the manual listen.

Detection threshold (dBm in 34 kHz) = calibrated noise floor of the listening device at the gain setting used
(`noise_dbm_34k` of the setting in its calibration file, analysis/rx_calibration*.json) + DETECTION_MARGIN_DB. The margin
is the one the occupancy rule of analysis.listen uses: a channel second counts as occupied when its power is more than
10 dB above the channel floor (threshold_db = LBT_MAX_OVER_FLOOR_DB = 10). A device/setting without calibration has an
unknown threshold: refused unless --lbt-allow-uncalibrated (typed by the owner, logged).
"""
import json
import time
from pathlib import Path

from analysis import listen, rx_calibration as RXC

from .sigmf import utc_now

DETECTION_MARGIN_DB = listen.LBT_MAX_OVER_FLOOR_DB
DEFAULT_MAX_THRESHOLD_DBM = -105.0   # in 34 kHz
MANUAL_MIN_WAIT_S = 60.0
CAL_FREQ_TOLERANCE_HZ = 1e6

# tests replace these (fake clock)
monotonic = time.monotonic
sleep = time.sleep
say = print


class SensitivityRefused(Exception):
    def __init__(self, message, info):
        super().__init__(message)
        self.info = info


def sensitivity(device, gain_elements, freq_hz, limit_dbm=DEFAULT_MAX_THRESHOLD_DBM, allow_uncalibrated=False,
                cal_path=None, margin_db=DETECTION_MARGIN_DB):
    """Threshold of the listening device for the gain setting `gain_elements` (dict of read-back gains).
    Returns the info dict for the log; raises SensitivityRefused when the threshold is above `limit_dbm` or unknown
    (unless allow_uncalibrated)."""
    path = Path(cal_path) if cal_path else RXC.calibration_path(device)
    key = RXC.setting_key(gain_elements) if gain_elements else None
    info = {"device": device, "setting_key": key, "gain_elements": dict(gain_elements or {}), "margin_db": margin_db,
            "limit_dbm": limit_dbm, "calibration_file": str(path.name), "calibration_measured": None,
            "noise_dbm_34k": None, "threshold_dbm": None, "uncalibrated_override": False}
    missing = None
    cal = None
    if not path.exists():
        missing = f"no calibration file {path.name} for device {device!r}"
    else:
        try:
            cal = json.loads(path.read_text())
        except ValueError:
            missing = f"calibration file {path.name} is unreadable"
    if cal is not None:
        info["calibration_measured"] = cal.get("measured")
        if cal.get("device") not in (None, device):
            missing = f"calibration file {path.name} is for {cal.get('device')!r}, not {device!r}"
        elif cal.get("freq_hz") and abs(freq_hz - cal["freq_hz"]) > CAL_FREQ_TOLERANCE_HZ:
            missing = (f"calibration file {path.name} is for {cal['freq_hz'] / 1e6:.3f} MHz, not {freq_hz / 1e6:.3f} MHz")
        else:
            s = (cal.get("settings") or {}).get(key) if key else None
            if not s or s.get("noise_dbm_34k") is None:
                missing = f"gain setting {key!r} of {device!r} is not calibrated in {path.name} (no noise_dbm_34k)"
            else:
                info["noise_dbm_34k"] = float(s["noise_dbm_34k"])
                info["threshold_dbm"] = info["noise_dbm_34k"] + margin_db
    if info["threshold_dbm"] is None:
        if allow_uncalibrated:
            info |= {"uncalibrated_override": True, "reason": missing}
            return info
        raise SensitivityRefused(f"listen-before-talk sensitivity unknown: {missing}; calibrate it "
                                 f"(analysis.rx_calibration) or, on the owner's decision only, --lbt-allow-uncalibrated", info)
    if info["threshold_dbm"] > limit_dbm:
        raise SensitivityRefused(
            f"listening device {device} at {key} is too insensitive: detection threshold {info['threshold_dbm']:.1f} dBm "
            f"in 34 kHz (noise floor {info['noise_dbm_34k']:.1f} + margin {margin_db:g} dB) is above the limit "
            f"{limit_dbm:g} dBm (--lbt-max-threshold-dbm)", info)
    return info


def manual(text, wait_s=MANUAL_MIN_WAIT_S, utc=utc_now):
    """Manual listen: `text` is the operator's statement of what was heard. The wait starts here, inside the running tool,
    and Ctrl-C aborts it (SystemExit). Returns the lbt record (clear = True) after wait_s seconds."""
    text = (text or "").strip()
    if len(text) < 3:
        raise SystemExit("--lbt-manual-confirmed needs a statement of what was heard on the channel")
    if wait_s < MANUAL_MIN_WAIT_S:
        raise SystemExit(f"manual listen wait must be at least {MANUAL_MIN_WAIT_S:g} s")
    confirmed, t0 = utc(), monotonic()
    say(f"Manual listen-before-talk recorded at {confirmed}: {text!r}. Keep listening; transmission starts after "
        f"{wait_s:g} s. Press Ctrl-C to abort.")
    last = None
    try:
        while True:
            left = wait_s - (monotonic() - t0)
            if left <= 0:
                break
            if last is None or last - left >= 10:
                say(f"  {left:.0f} s to go")
                last = left
            sleep(min(1.0, left))
    except KeyboardInterrupt:
        raise SystemExit("aborted by the operator during the manual listen: not transmitting") from None
    return {"device": "manual", "manual": True, "manual_text": text, "manual_confirmed_utc": confirmed,
            "manual_wait_s": wait_s, "waited_s": monotonic() - t0, "sensitivity_check": "skipped (manual)",
            "threshold_dbm": None, "clear": True, "seconds": None}
