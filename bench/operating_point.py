# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Operating-point table: sounder output power versus Lime TX gain, at the Lime connector and at the antenna port
(task 0009 part 2, ADR 0013).

    python3 -m bench.operating_point                      measure (Lime -> switch RF2 -> Homemade1 -> cable -> FSU)
    python3 -m bench.operating_point --lookup -10         print the settings for -10 dBm at the antenna port
    python3 -m bench.operating_point --chain direct --ext-att-db 0 --fsu-att-db 20 --freq 144.880e6
                                                          measure Lime -> Homemade1 -> (pads) -> FSU, no switch,
                                                          writes bench/operating_point_direct.json
    python3 -m bench.operating_point --lookup -10 --path direct   same lookup for the direct path

Measurement: sounder waveform at -12 dBFS RMS, TX gain 0-64 in 2 dB steps, FSU channel power (RMS detector, RBW
1 kHz, 10 averages, integrated over +-20 kHz). The FSU reading is the power after switch + filter (+ cable, taken as
0 dB as in every bench result); Lime connector = reading + switch RF2 loss + filter loss. Antenna port = Lime
connector - antenna-path loss (switch RF3, assumed equal to RF2 until measured, + filter). Writes
bench/operating_point.json (used by sounder.tx) and bench/results/operating_point_<UTC>/ (CSV, JSON, plot).

Per-path loss (task 0043 part 2): antenna_dbm = lime_dbm - loss of the path. The table's "path_loss_db" block names the
loss per path ("antenna": switch RF3 assumed 1.32 + Homemade1 0.17 = 1.49; "direct": Homemade1 only, 0.17, antenna cable not
included until measured); the old field "antenna_path_loss_db" is still written and read (as the "antenna" loss). The direct
chain (--chain direct) is measured at the Homemade1 output (the field antenna cable is NOT in the chain; its loss is unknown)
into bench/operating_point_direct.json, which sounder.tx --path direct prefers; there lime_dbm is the nominal value
antenna_dbm + filter loss, the selection is on the measured antenna_dbm either way.

Lookup: the lowest table gain whose power at the path's antenna port reaches the target (Lime target = target + path
loss), then the digital level lowered by the excess (at most one 2 dB gain step); refuses more than MAX_ANTENNA_DBM
(0 dBm, ADR 0013) unless allow_high_power. No fallback between paths: "direct" without a direct loss in the table is an error.
"""
import argparse
import csv
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from sounder import common as C

TABLE = Path(__file__).resolve().parent / "operating_point.json"
DIRECT_TABLE = TABLE.with_name("operating_point_direct.json")  # measured on the direct chain (task 0043); preferred by --path direct
PATHS = ("antenna", "direct", "amplifier")
AMPLIFIER_FILE = Path(__file__).resolve().parent / "amplifier_path.json"  # task 0055: gain and measured power caps of the amplifier path
MAX_ANTENNA_DBM = 0.0
DEFAULT_ANTENNA_DBM = -10.0
FILTER_LOSS_DB = {"Homemade1": 0.17}  # task 0005 at 144.925 MHz
MIN_EXT_ATT_DB = 0.0  # direct chain: external pads in front of the FSU, none needed (owner 2026-10-31: Lime -> Homemade1 -> FSU); FSU attenuation >= 20 dB
MIN_FSU_ATT_DB = 20.0  # FSU input attenuation, CLAUDE.md
MIN_RMS_DBFS = -30.0  # below this the DAC resolution and LO leakage start to matter (task 0007 used down to -30)


class PowerLimitError(ValueError):
    pass


def load_table(path=TABLE):
    return json.loads(Path(path).read_text())


def path_loss_db(table, path="antenna"):
    """Loss Lime connector -> antenna port of `path` in the table. The old field antenna_path_loss_db counts as the
    "antenna" loss; a path without a stated loss is an error (never a silent reuse of another path's loss)."""
    if path not in PATHS:
        raise ValueError(f"unknown path {path!r}; allowed: {list(PATHS)}")
    loss = (table.get("path_loss_db") or {}).get(path)
    if loss is None and path == "antenna":
        loss = table.get("antenna_path_loss_db")
    if loss is None:
        raise ValueError(f"operating-point table has no antenna loss for path {path!r}")
    return float(loss)


def table_for_path(path, main=None, direct=None, direct_file=None, amplifier=None, amplifier_file=None):
    """(table, source text) for `path`. direct: the measured direct table (in-memory, tests) or the file
    DIRECT_TABLE if it exists, else the main table with its stated direct loss. Raises if neither applies.
    amplifier (task 0055): the measured direct table (never the main table) with the amplifier block of AMPLIFIER_FILE; the
    "loss" of the path is Homemade1 loss + low-pass loss - amplifier gain (negative), so antenna_dbm is the amplifier output."""
    if path == "amplifier":
        f = Path(direct_file or DIRECT_TABLE)
        if direct is None:
            if not f.exists():
                raise ValueError("--path amplifier needs the measured direct table bench/operating_point_direct.json")
            direct = load_table(f)
        amp = amplifier if amplifier is not None else json.loads(Path(amplifier_file or AMPLIFIER_FILE).read_text())
        t = dict(direct)
        filt = float((direct.get("path_loss_db") or {}).get("direct", FILTER_LOSS_DB["Homemade1"]))
        t["path_loss_db"] = dict(direct.get("path_loss_db") or {}) | {"amplifier": filt + float(amp["filter_loss_db"]) - float(amp["gain_db"])}
        t["amplifier"] = amp
        return t, (f"direct-chain table measured {direct.get('measured')} + amplifier {amp.get('amplifier')} "
                   f"({amp['gain_db']:g} dB, measured {amp.get('measured')}; +-{amp.get('uncertainty_db', 1.5):g} dB)")
    if path == "direct":
        f = Path(direct_file or DIRECT_TABLE)
        if direct is None and f.exists():
            direct = load_table(f)
        if direct is not None:
            return direct, f"direct-chain table measured {direct.get('measured')} (referred to the Homemade1 output; antenna cable loss not included)"
        t = main or load_table()
        loss = path_loss_db(t, "direct")
        return t, (f"main table {t.get('measured')} with {loss:g} dB direct loss (Homemade1 only; the direct chain "
                   "and the antenna cable are NOT measured)")
    t = main or load_table()
    return t, f"main table {t.get('measured')} with {path_loss_db(t, path):g} dB {path} loss"


def settings_for(target_dbm, table=None, modulation="qpsk", allow_high_power=False, freq=None, max_df=1e6, path="antenna",
                 qpsk_only=False):
    """TX settings for `target_dbm` at the antenna port of `path`: dict with gain, rms_dbfs, antenna_dbm, lime_dbm.
    path "amplifier": the cap is the measured one of the table's amplifier block (max_mean_dbm, or max_mean_qpsk_dbm when every
    burst is QPSK); --allow-high-power does not lift it."""
    if path == "amplifier":
        amp = (table or {}).get("amplifier")
        if not amp:
            raise ValueError("--path amplifier needs a table with the amplifier block (table_for_path)")
        cap = float(amp["max_mean_qpsk_dbm"] if qpsk_only else amp["max_mean_dbm"])
        if target_dbm > cap:
            raise PowerLimitError(f"{target_dbm:g} dBm at the amplifier output is above the measured maximum {cap:g} dBm "
                                  f"({'QPSK only' if qpsk_only else 'all modes'}; {AMPLIFIER_FILE.name}, task 0055)")
    elif target_dbm > MAX_ANTENNA_DBM and not allow_high_power:
        raise PowerLimitError(f"{target_dbm:g} dBm at the antenna port is above {MAX_ANTENNA_DBM:g} dBm (ADR 0013); "
                              "needs --allow-high-power after a new filter and spurious sweep")
    table = table or load_table()
    if freq is not None and abs(freq - table["freq_hz"]) > max_df:
        raise ValueError(f"operating-point table measured at {table['freq_hz'] / 1e6:.3f} MHz, not {freq / 1e6:.3f} MHz")
    rows = [r for r in table["rows"] if r["modulation"] == modulation] or table["rows"]
    loss = path_loss_db(table, path)
    lime_target = target_dbm + loss
    rows = sorted(rows, key=lambda r: r["lime_dbm"])
    above = [r for r in rows if r["lime_dbm"] >= lime_target - 0.05]
    if not above:
        raise PowerLimitError(f"{target_dbm:g} dBm is above the largest measured output "
                              f"({rows[-1]['lime_dbm'] - loss:.1f} dBm at the {path} port)")
    r = above[0]
    trim = r["lime_dbm"] - lime_target
    rms = r["rms_dbfs"] - trim
    if rms < MIN_RMS_DBFS:
        raise PowerLimitError(f"{target_dbm:g} dBm needs {rms:.1f} dBFS, below {MIN_RMS_DBFS:g} dBFS")
    return {"gain": r.get("gain_set", r["gain"]), "rms_dbfs": round(rms, 2), "antenna_dbm": target_dbm, "lime_dbm": r["lime_dbm"] - trim,
            "table_row": r, "table_measured": table.get("measured"), "antenna_path_loss_db": loss, "path": path}


def measure(radio, fsu, gains, modulations, rms_dbfs=C.RMS_DBFS, log=print, att=MIN_FSU_ATT_DB):
    from bench.fsu import band_power_dbm
    from bench.rs_measure import Streaming
    from sounder.pulse import sounder_blocks
    fc = radio.dev.getFrequency(radio.TX, radio.ch)
    fsu.setup(fc, 100e3, 1e3, points=1001, detector="RMS", mode="AVER", count=10, level_offset=0.0, att=att)
    rows = []
    for mod in modulations:
        with Streaming(radio, sounder_blocks(C.FrameConfig(modulation=mod), rms_dbfs)):
            for g in gains:
                radio.set_gain(float(g))
                fsu.single()
                f, y = fsu.trace()
                p = band_power_dbm(f, y, 1e3, fc - 20e3, fc + 20e3, 1.065)
                rows.append({"modulation": mod, "gain_set": float(g), "gain": radio.dev.getGain(radio.TX, radio.ch),
                             "rms_dbfs": rms_dbfs, "fsu_dbm": p, "overload": fsu.overload()["raw"]})
                log(f"{mod:6s} gain {g:4.0f}: {p:6.1f} dBm at the FSU input")
    return rows


def build_table(rows, chain, freq, filt, info, path, sw_loss=None, ext_att_db=None, cable_loss_db=0.0, filter_name="Homemade1"):
    """Table dict from the raw FSU rows (fsu_dbm = reading at the FSU input). chain "switch": Lime -> switch RF2 ->
    filter -> cable -> FSU, as always. chain "direct": Lime -> filter -> antenna cable -> ext_att_db -> FSU; antenna_dbm
    is the power at the Homemade1 output (reading + ext_att_db; the antenna cable is not in the chain), lime_dbm the
    nominal Lime power (antenna_dbm + filter loss + cable_loss_db, 0 unless a cable loss is known)."""
    from sounder.sigmf import software_versions, utc_now
    if chain == "direct":
        ant_loss = filt + cable_loss_db
        for r in rows:
            r["antenna_dbm"] = r["fsu_dbm"] + ext_att_db
            r["lime_dbm"] = r["antenna_dbm"] + ant_loss
        extra = {"chain": "Lime TX -> Homemade1 -> external attenuation (ext_att_db, 0 = none) -> FSU",
                 "ext_att_db": ext_att_db, "cable_loss_db": cable_loss_db, "antenna_cable": "not included",
                 "referred_to": "Homemade1 output",
                 "path_loss_db": {"direct": ant_loss},
                 "antenna_path_note": "direct path: antenna_dbm is the power at the Homemade1 output; the field antenna "
                                      "cable is NOT included (its loss is unknown, so the power at the antenna connector is "
                                      "lower by that loss); lime_dbm is nominal = antenna_dbm + filter loss + cable_loss_db"}
    else:
        ant_loss = sw_loss + filt  # RF3 assumed equal to RF2 until measured after the re-cabling
        for r in rows:
            r["lime_dbm"] = r["fsu_dbm"] + sw_loss + filt
            r["antenna_dbm"] = r["lime_dbm"] - ant_loss
        extra = {"switch_rf2_loss_db": sw_loss, "antenna_path_loss_db": ant_loss,
                 "path_loss_db": {"antenna": ant_loss, "direct": filt},
                 "antenna_path_note": "switch RF3 loss assumed equal to RF2 (1.32 dB) until measured; cable to the antenna "
                                      "not included. direct = Homemade1 only (task 0005), antenna cable not included"}
    return {"measured": utc_now(), "freq_hz": freq, "filter": filter_name, "measurement_path": path,
            "filter_loss_db": filt, **extra, "waveform": "sounder, -12 dBFS RMS", "software": software_versions(),
            "radio": {k: info[k] for k in ("frequency", "antenna", "calibration_mode", "calibration")},
            "rows": [{k: r[k] for k in ("modulation", "gain_set", "gain", "rms_dbfs", "lime_dbm", "antenna_dbm")}
                     for r in rows]}


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m bench.operating_point", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--lookup", type=float, help="antenna-port target in dBm: print the settings, no measurement")
    p.add_argument("--path", choices=PATHS, default=None,
                   help="--lookup: path whose loss is used (default antenna, or direct with --chain direct)")
    p.add_argument("--modulation", default="qpsk")
    p.add_argument("--allow-high-power", action="store_true")
    p.add_argument("--filter", default="Homemade1")
    p.add_argument("--modulations", default="qpsk,64qam")
    p.add_argument("--gains", default="0:64:2")
    p.add_argument("--ip", default="192.168.10.10")
    p.add_argument("--chain", choices=["switch", "direct"], default="switch",
                   help="switch: Lime -> bench switch RF2 -> filter -> FSU (writes operating_point.json); direct: Lime -> "
                        "Homemade1 -> --ext-att-db -> FSU, no switch (writes operating_point_direct.json)")
    p.add_argument("--ext-att-db", type=float, default=0.0,
                   help="direct chain: external attenuation between the Homemade1 output and the FSU, dB (default 0: none)")
    p.add_argument("--cable-loss-db", type=float, default=0.0,
                   help="direct chain: loss of the antenna cable if measured separately (not in the chain), only for the nominal lime_dbm column")
    p.add_argument("--fsu-att-db", type=float, default=20.0, help=f"FSU input attenuation, dB (at least {MIN_FSU_ATT_DB:g})")
    p.add_argument("--freq", type=float, default=C.CENTER_FREQ, help="measurement frequency (Lime LO), Hz")
    a = p.parse_args(argv)
    if a.lookup is not None:
        path = a.path or ("direct" if a.chain == "direct" else "antenna")
        table, source = table_for_path(path)
        print(source)
        print(json.dumps(settings_for(a.lookup, table, modulation=a.modulation, allow_high_power=a.allow_high_power,
                                      path=path), indent=1))
        return
    if a.chain == "direct":
        if a.ext_att_db < MIN_EXT_ATT_DB:
            p.error("--ext-att-db must not be negative")
        if a.fsu_att_db < MIN_FSU_ATT_DB:
            p.error(f"--fsu-att-db must be at least {MIN_FSU_ATT_DB:g} dB")
    from bench.fsu import FSU
    from sounder.lime import LimeTx
    lo, hi, st = (float(v) for v in a.gains.split(":"))
    gains = np.arange(lo, hi + st / 2, st)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    suffix = "_direct" if a.chain == "direct" else ""
    out = Path(__file__).resolve().parent / "results" / f"operating_point{suffix}_{stamp}"
    out.mkdir(parents=True)
    fsu, sw, path = FSU(a.ip), None, {"path": "direct", "note": "no switch"}
    try:
        if a.chain == "switch":
            from bench.switch import Switch
            sw = Switch()
            path = sw.select("fsu", mute=lambda: None)  # no Lime configured yet in this process
        radio = LimeTx()  # LimeTx sets the lowest gain first thing after opening
        try:
            radio.configure(C.SYMBOL_RATE * C.SPS, a.freq)
            rows = measure(radio, fsu, gains, a.modulations.split(","), att=a.fsu_att_db)
            info = radio.info()
        finally:
            radio.close()
    finally:
        if sw is not None:
            sw.close()
        fsu.continuous()
        fsu.close()
    filt = FILTER_LOSS_DB[a.filter]
    if a.chain == "direct":
        table = build_table(rows, "direct", a.freq, filt, info, path, ext_att_db=a.ext_att_db,
                            cable_loss_db=a.cable_loss_db, filter_name=a.filter)
        target = DIRECT_TABLE
    else:
        from bench.switch import loss_db
        table = build_table(rows, "switch", a.freq, filt, info, path, sw_loss=loss_db("fsu", a.freq), filter_name=a.filter)
        target = TABLE
    target.write_text(json.dumps(table, indent=1))
    (out / "results.json").write_text(json.dumps(table | {"raw_rows": rows}, indent=1))
    with open(out / "table.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    pth = "direct" if a.chain == "direct" else "antenna"
    for t in (-20, -10, 0):
        try:
            print(f"{t:4d} dBm at the antenna port:", {k: v for k, v in settings_for(t, table, path=pth).items() if k != "table_row"})
        except PowerLimitError as e:
            print(t, e)
    print("table written to", target, "and", out)


if __name__ == "__main__":
    main()
