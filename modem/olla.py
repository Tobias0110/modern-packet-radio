# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""OLLA rate controller of ADR 0016 (task 0011 part 3): mode x symbol-rate selection from the SINR reports of the ACKs.

    ctrl = Olla()                      options with the ADR 0014 design thresholds, payload rates 28.3 / 14.15 / 7.075 ksym/s
    opt = ctrl.choose()                Option(mode id, symbol-rate index, ...) for the next burst (base mode until the first report)
    ctrl.update(True, cw_ok, sinr_db=17.3, used=opt)      ACK received: bitmap flags of the codewords + payload SINR report
    ctrl.update(False)                                    no ACK decoded (report-less fallback)

Quantities. The report of frame v1 is the equalizer SINR of the payload = Es/N0 at the symbol rate of the burst (average power
convention, no PAPR term). The controller keeps the SNR in the 34 kHz reference bandwidth, snr34 = Es/N0 - 10 log10(34 kHz / Rs)
(which does not depend on the symbol rate used), filtered with an exponential filter (alpha 0.5). An option (mode, Rs) is usable when
snr34 + 10 log10(34 kHz / Rs) >= threshold + margin; the threshold is an Es/N0 and the same at every symbol rate (equivalently the
34 kHz SNR it needs falls by 3 dB per halving of Rs). The highest information rate Rs x bits/symbol among the usable options wins
(first in the order 28.3 k, 14.15 k, 7.075 k x ladder on ties); none usable: base mode (QPSK 1/2 at 7.075 ksym/s).
Margin (outer loop): +0.3 dB per failed codeword, -0.033 dB per good one (10 % codeword error in equilibrium), start 1 dB, clipped to
-2 .. +12 dB once per ACK. Report-less fallback: a lost ACK raises the margin by 1 dB (the caller repeats the burst); after
`lost_to_base` (2) consecutive lost ACKs the next burst uses the base mode; any ACK resets the count. The ADR 0016 rule to stay in the
base mode below about 17 dB peak-power SNR in fading is off by default (min_snr_db).
Dropout recovery (task 0033, `dropout_rule`, default "none" = the behaviour above, bit-identical): after a run of >= drop_n (2) lost ACKs
(a shadowing dropout, not a single loss) the margin has been pushed up by the run, and the normal -0.033 dB per good codeword takes minutes
to bring it back. "a": from the first ACK after the run the margin falls by fast_step (0.5 dB) per good codeword while it is above its
value just before the run, then normally; "b": on that first ACK the margin is set back to its pre-run value when the reported SNR is within
reset_snr_db (3 dB) of the filtered SNR before the run; "c": b where its condition holds, else a. Failed codewords always add `up`. Reference: sim/ratecontrol.py (same arithmetic;
tests/test_olla.py runs both on the same input).
"""
import json
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import numpy as np

from . import fec

REF_BW = 34e3
RATES = (28300.0, 14150.0, 7075.0)
DESIGN_DB = {"QPSK 1/2": 4.6, "QPSK 2/3": 6.4, "QPSK 3/4": 7.2, "QPSK 5/6": 8.2, "16-QAM 1/2": 10.6, "16-QAM 2/3": 12.6,
             "16-QAM 3/4": 13.7, "16-QAM 5/6": 14.9, "64-QAM 2/3": 18.2, "64-QAM 3/4": 19.5, "64-QAM 5/6": 20.8}  # ADR 0014, Es/N0 dB
SIM_LOSS = {"qpsk": 0.6, "16qam": 0.75, "64qam": 1.05}     # sim/ratecontrol.py implementation loss per constellation
SIM_PAPR = {"qpsk": 5.41, "16qam": 7.12, "64qam": 7.22}    # sim/ratecontrol.py (peak-power SNR convention)
DROPOUT_RULES = ("none", "a", "b", "c")
REPO = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Option:
    """One transmit option: ladder mode id, symbol-rate index (0 / 1 / 2 = 28.3 / 14.15 / 7.075 k), Es/N0 threshold (dB)."""
    mode: int
    rate: int
    symbol_rate: float
    threshold_db: float
    bps: float                  # information bits per symbol (code rate x bits per symbol)
    papr_db: float = 0.0        # only for the peak-power convention of sim/ratecontrol.py

    @property
    def info_rate(self):
        return self.symbol_rate * self.bps

    @property
    def name(self):
        return f"{fec.MODES[self.mode]['name']} @ {self.symbol_rate / 1e3:.2f} k"


def _bps(md):
    return md["bits_per_symbol"] * float(Fraction(md["rate"]))


def _find(name):
    try:
        return fec.mode(name)
    except KeyError:    # modes outside the ladder (e.g. 64-QAM 1/2 in the simulation tables)
        return None


def build_options(thresholds, rates=RATES, papr=None, lower_db=0.0):
    """Ladder of the modes with increasing threshold and strictly increasing information rate (as sim/ratecontrol.py),
    crossed with the symbol rates (outer loop: rates in the given order). thresholds: {mode name: Es/N0 dB}; lower_db (task 0032
    candidate, default 0 = unchanged) is subtracted from every threshold."""
    if lower_db:
        thresholds = {n: t - lower_db for n, t in thresholds.items()}
    ms = sorted(((thr, md) for n, thr in thresholds.items() if (md := _find(n))), key=lambda t: t[0])
    ladder, best = [], 0.0
    for thr, md in ms:
        if _bps(md) > best + 1e-9:
            ladder.append((thr, md))
            best = _bps(md)
    return [Option(md["id"], i, float(rs), float(thr), _bps(md), 0.0 if papr is None else papr[md["modulation"]])
            for i, rs in enumerate(rates) for thr, md in ladder]


def design_options(rates=RATES, lower_db=0.0):
    """Options with the ADR 0014 design thresholds (Es/N0 dB), all lowered by lower_db (default 0)."""
    return build_options(DESIGN_DB, rates, lower_db=lower_db)


def sim_options(rates=(28300.0, 14150.0, 7080.0), sim_dir=REPO / "sim", lower_db=0.0):
    """The options of sim/ratecontrol.py: ideal-receiver PER 10 % threshold + implementation loss, peak-power convention."""
    t = json.loads((Path(sim_dir) / "fec_K2000_thresholds.json").read_text())
    thr = {k: v["EsN0_dB_PER10"] + SIM_LOSS[_find(k)["modulation"]] for k, v in t.items() if _find(k)}
    return build_options(thr, rates, SIM_PAPR, lower_db)


def snr34_from_report(sinr_db, used):
    """SNR in 34 kHz from the Es/N0 report of a burst sent with option `used` (peak-power convention: plus its PAPR)."""
    return sinr_db - 10 * np.log10(REF_BW / used.symbol_rate) + used.papr_db


class Olla:
    """Outer-loop link adaptation, see the module docstring."""

    def __init__(self, options=None, base=None, alpha=0.5, up=0.3, down=0.033, margin=1.0, lo=-2.0, hi=12.0,
                 lost_margin=1.0, lost_to_base=2, min_snr_db=None, lower_db=0.0, dropout_rule="none", drop_n=2, fast_step=0.5,
                 reset_snr_db=3.0):
        """lower_db: design thresholds lowered by this much (candidate of task 0032); applies to the default options only, pass
        design_options(lower_db=...) / sim_options(lower_db=...) for explicit ones."""
        if dropout_rule not in DROPOUT_RULES:
            raise ValueError(f"dropout_rule must be one of {DROPOUT_RULES}")
        self.dropout_rule, self.drop_n, self.fast_step, self.reset_snr_db = dropout_rule, int(drop_n), fast_step, reset_snr_db
        self._run_margin = self._run_est = None     # margin / filtered SNR just before the current run of lost ACKs
        self._fast_target = None                    # rule a: fast decay active until the margin is down to this value
        self.options = list(options if options is not None else design_options(lower_db=lower_db))
        self.base = base or min((o for o in self.options if o.mode == 0), key=lambda o: o.symbol_rate)
        self.alpha, self.up, self.down, self.lo, self.hi = alpha, up, down, lo, hi
        self.lost_margin, self.lost_to_base, self.min_snr_db = lost_margin, lost_to_base, min_snr_db
        self.margin, self.est, self.lost = float(margin), None, 0
        self.n_ack = self.n_lost = self.cw_ok = self.cw_fail = 0

    def usable(self, o, snr34=None, extra_db=0.0):
        snr34 = self.est if snr34 is None else snr34
        return snr34 - o.papr_db + 10 * np.log10(REF_BW / o.symbol_rate) >= o.threshold_db + self.margin + extra_db

    def choose(self, extra_db=0.0):
        """Option for the next burst. extra_db: temporary margin on top of the loop margin (task 0048: margin growing with the age of
        the estimate, tnc.ratestart); 0 = unchanged."""
        if self.est is None or self.lost >= self.lost_to_base or (self.min_snr_db is not None and self.est < self.min_snr_db):
            return self.base
        best, opt = -1.0, self.base
        for o in self.options:
            if self.usable(o, None, extra_db) and o.info_rate > best:
                best, opt = o.info_rate, o
        return opt

    def update(self, ack, cw_ok=(), sinr_db=None, used=None, snr34_db=None):
        """Feedback of one burst. ack: ACK decoded; cw_ok: per-codeword results from its bitmap; the SNR report either as
        sinr_db (Es/N0 of the burst, needs `used`, the option it was sent with) or directly as snr34_db."""
        if ack:
            run, self.lost = self.lost, 0
            self.n_ack += 1
            rep = snr34_db if snr34_db is not None else (None if sinr_db is None else snr34_from_report(sinr_db, used))
            if self.dropout_rule != "none" and run >= self.drop_n and self._run_margin is not None:
                reset = self.dropout_rule in ("b", "c") and rep is not None and self._run_est is not None \
                    and abs(rep - self._run_est) <= self.reset_snr_db
                if reset:
                    self.margin = min(self.margin, self._run_margin)
                elif self.dropout_rule in ("a", "c"):
                    self._fast_target = self._run_margin
            self._run_margin = self._run_est = None
            for ok in cw_ok:
                if ok and self._fast_target is not None:
                    if self.margin > self._fast_target:
                        self.margin = max(self._fast_target, self.margin - self.fast_step)
                    else:
                        self._fast_target = None
                        self.margin -= self.down
                else:
                    self.margin += -self.down if ok else self.up
                self.cw_ok += bool(ok)
                self.cw_fail += not ok
            if rep is not None:
                self.est = rep if self.est is None else (1 - self.alpha) * self.est + self.alpha * rep
        else:
            if self.lost == 0:
                self._run_margin, self._run_est = self.margin, self.est
            self.lost += 1
            self.n_lost += 1
            self.margin += self.lost_margin
        self.margin = float(np.clip(self.margin, self.lo, self.hi))
        return self.margin

    def state(self):
        return {"snr34_db": self.est, "margin_db": self.margin, "lost_acks": self.lost}
