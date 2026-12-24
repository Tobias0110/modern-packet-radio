# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""First-contact rate start, age of the rate estimate and station profiles (task 0048 item 6; design: docs/native-interface.md sections 4.4, 6, 6a, 6b).

Everything here is an OPTION of the `tnc.aggregator.RateBook`: `RateBook(policy=None)` (the default) is today's behaviour, bit-identical
(tests/test_ratestart.py). A policy is a `RateStart`:

    rs = RateStart(first_contact="b2", expiry="cost", profile="mobile")     # --first-contact b2 --expiry cost --profile mobile
    book = RateBook(policy=rs)         # Aggregator(rates=book): build(now) asks the policy, run_exchange feeds it the reports

First contact (a hop without an estimate; `first_contact`):
  a   today: base mode, first burst as large as the caps allow (the burst asks for an ACK, so its report is the first estimate)
  b   the first burst is limited to ONE codeword (`first_cap`, 496 user bytes; carries data; a single frame always goes)
  b2  header-only probe burst first (`Burst.probe`; frame v1 type 0, payload mode id 15, no payload, 39 ms on the air) when the burst
      would be longer than `ping_air_s`; answered by the header-only ACK whose SINR report is the HEADER SINR at the base rate
  c   first estimate from a burst HEARD from that station (`RateBook.heard`: header SINR), reduced by `c_margin_db` (0, 2, 4 dB)
  d   c when a burst was heard, else `d_fallback` (b or b2)
ACK rule for a burst without codeword 0 (the probe, `RxAssembly.ack_wanted(probe=True)`): a header-only data burst is always
acknowledged (nothing else could carry the ACK flag); the ACK bitmap is 0 and the report is the header SINR. Mapping to the payload
quantity the controller uses: the header is sent at the base rate 7.075 ksym/s, so snr34 = Es/N0(header) - 10 log10(34 kHz / 7.075 kHz) -
`hdr_bias_db` (default 0; `header_to_snr34`; a float, or a tuple of 3 per payload rate index with `header_estimate`, task 0051 item 5a, option only). Field data (task 0048 item 3, 17500 bursts of the remote sites, analysis/field_gaps_0048.py):
payload minus header snr34 is 0.0 dB at 7.08 k payloads, +0.7 dB at 14.15 / 28.3 k (+1.0 dB above 20 dB SNR), standard deviation 1.2 dB
(both estimators together): the header estimate is slightly conservative for the fast rates and a little noisier than a payload report.

Age (6a; `expiry`): the estimate of a hop has the time of its last report (ACK report of a data burst or a probe, heard burst).
  none    today: no expiry
  always  a ping before every burst longer than `ping_air_s` (the naive reference of the goodput warning)
  cost    ping only when age > T_valid AND the burst (in the mode the stale estimate would choose) is longer than `ping_air_s`; otherwise the
          message is its own probe (its ACK is requested, the report refreshes the age); the margin grows with the age
          (`growth_db` per doubling beyond T_valid, at most `max_extra_db`)
A ping is `ping_tries` (3) transmissions of the probe burst; none answered = `unreachable`: the estimate is dropped (next burst in the
base mode), the queued frames of that hop fail fast (`Aggregator.fail_queue`, `BurstResult.status == "unreachable"`), and the next
message to that hop starts with a ping again until a report arrives.

Profiles (6b; `profile`): `fixed` / `mobile` bundle T_valid, growth, ping threshold, probe_every, lost_to_base and the adaptation speed of
the controller (the filter constant alpha). The effective profile of a link is mobile when this station is mobile, or the partner is
(per-peer override `set_peer`; a partner's station-info item is an open decision of the owner), or the measured variability of the reports
says so (`VariabilityDetector`: median absolute difference of consecutive reports 0.25 .. 60 s apart above `thr_db`, default 1.5 dB). An explicit per-peer
setting wins over everything. `profile=None` keeps today's constants (alpha 0.5, lost_to_base 2, probe_every 8).

Defaults since task 0051 (owner decisions of 2026-11-03): a RadioLink / radio_pair / TNC server WITHOUT an explicit `rate_start` uses
`make_policy("auto")`: first contact b2, expiry cost, profile fixed constants + variability detector (`--profile auto`, the default). The station
profile names are `fixed`, `mobile`, `auto`, `legacy` (`STATION_PROFILES`, codes `PROFILE_IDS`); `legacy` (`--profile legacy`,
`radio_pair(rate_start="legacy")`) is the behaviour before task 0048, bit-identical (tests/test_ratestart.py). A forced mode (RateBook.force) turns
every hook of the policy into a no-op, so first contact b2 never pings in a fixed mode. Listen-before-talk: a probe and the data burst that follows it
are ONE exchange (docs/tnc-design.md section 15, ADR 0020 addendum of 2026-11-03).
"""
from collections import deque
from dataclasses import dataclass, replace
from statistics import median

import numpy as np

from modem import olla

from . import airtime

FIRST_CONTACT = ("a", "b", "b2", "c", "d")
EXPIRY = ("none", "always", "cost")
HEADER_OFFSET_DB = 10 * np.log10(olla.REF_BW / olla.RATES[2])          # Es/N0 of the header (base rate) minus snr34: 6.8 dB


@dataclass(frozen=True)
class Profile:
    name: str
    t_valid_s: float
    growth_db: float            # extra margin per doubling of the age beyond t_valid_s
    ping_air_s: float           # a burst of more air time than this is worth a ping
    probe_every: int            # RateBook.probe_every
    lost_to_base: int           # consecutive lost ACKs before the base mode
    alpha: float                # filter constant of the SNR estimate (adaptation speed)
    max_extra_db: float = 6.0
    ping_weight: float = 1.0    # weight of a ping's (header) estimate against the old one: 1 replaces it, less blends (a single sample in fast fading is noisy)
    first_air_s: float = 0.3    # first contact (variant b2): ping before a first burst of more air time than this


TODAY = Profile("today", float("inf"), 0.0, 1.0, 8, 2, 0.5)
PROFILES = {   # values chosen by analysis/rate_start_0048.py, numbers in analysis/results/rate_start_0048/tables.md
    "fixed": Profile("fixed", 300.0, 0.0, 1.0, 16, 3, 0.15, 6.0, 1.0),
    "mobile": Profile("mobile", 30.0, 0.0, 0.3, 8, 2, 0.25, 6.0, 0.5),
}
PROFILE_IDS = {"fixed": 0, "mobile": 1, "auto": 2, "legacy": 0xFF}   # codes of SETHARDWARE 0x0D / 0x0E and native K_PROFILE (task 0051); a per-peer override is only 0 / 1
PROFILE_NAMES = {v: k for k, v in PROFILE_IDS.items()}
STATION_PROFILES = ("fixed", "mobile", "auto", "legacy")   # task 0051: auto = fixed constants + VariabilityDetector (the default), legacy = no policy at all (before task 0048)


def make_policy(profile="auto", first_contact=None, expiry=None):
    """The RateStart of a station profile (task 0051, owner decisions of 2026-11-03): defaults first contact b2 and expiry cost; `auto` = fixed
    constants + the variability detector switching a link to mobile, `fixed` = fixed constants, detector off, `mobile`, `legacy` = today's
    behaviour before task 0048 (first contact a, no expiry, alpha 0.5 ...: None, i.e. no policy at all, unless first_contact / expiry are given)."""
    if profile not in STATION_PROFILES:
        raise ValueError(f"profile must be one of {STATION_PROFILES}")
    legacy = profile == "legacy"
    fc, ex = first_contact or ("a" if legacy else "b2"), expiry or ("none" if legacy else "cost")
    if legacy and fc == "a" and ex == "none":
        return None
    return RateStart(fc, ex, {"auto": "fixed", "fixed": "fixed", "mobile": "mobile", "legacy": None}[profile], detect=profile == "auto")


def profile_label(pol):
    """Station profile name of a policy (inverse of make_policy): None / constants of before task 0048 = 'legacy'."""
    if pol is None or pol.local is None:
        return "legacy"
    return "mobile" if pol.local == "mobile" else ("auto" if pol.detect else "fixed")


FIELD_HDR_BIAS_DB = (-0.7, -0.7, 0.0)     # task 0051 item 5(a), NOT a default: per payload rate index (28.3 / 14.15 / 7.075 k), in the sign of `hdr_bias_db`
                                          # (header too high by this much): the header estimate is 0.7 dB LOW at the fast rates (payload minus header = +0.7 dB), equal at 7.08 k


def header_to_snr34(hdr_sinr_db, bias_db=0.0):
    """SNR in 34 kHz from the header SINR (Es/N0 of the header at the base rate) of a probe ACK or of a heard burst."""
    return float(hdr_sinr_db) - HEADER_OFFSET_DB - bias_db


def header_estimate(hdr_sinr_db, o, bias_db=0.0):
    """snr34 estimate for the controller `o` from a header SINR. `bias_db`: a float (one correction for every rate = header_to_snr34, the
    behaviour since task 0048, bit-identical) or a tuple of three, one per payload rate index (28.3 / 14.15 / 7.075 k; same sign: the header
    is too high by this much, field values FIELD_HDR_BIAS_DB = (-0.7, -0.7, 0.0)). The bias belongs to the payload rate, the probe does not
    know which rate will start: every rate r is tested with the estimate corrected by bias[r], the best usable option wins, and the estimate
    is stored with the bias of THAT rate (later payload reports blend into it). One consistency round: if the controller would pick, from
    the stored value, a faster option of another rate, the value is stored with that rate's bias instead (never above what a rate was tested at)."""
    if np.ndim(bias_db) == 0:
        return header_to_snr34(hdr_sinr_db, float(bias_db))
    x0 = header_to_snr34(hdr_sinr_db)
    best = None
    for opt in o.options:
        if o.usable(opt, x0 - bias_db[opt.rate]) and (best is None or opt.info_rate > best.info_rate):
            best = opt
    if best is None:
        return x0 - bias_db[o.base.rate]
    x = x0 - bias_db[best.rate]
    saved = o.est
    o.est = x
    try:
        pick = o.choose()
    finally:
        o.est = saved
    return x0 - bias_db[pick.rate] if pick.rate != best.rate and pick.info_rate > best.info_rate and bias_db[pick.rate] > bias_db[best.rate] else x


class VariabilityDetector:
    """Is the link moving? Median of the last `n` absolute differences between reports that are `min_gap_s` .. `max_gap_s` apart
    (the reports of one burst exchange are too close to say anything, pairs further apart than a minute mix regimes). Static AWGN with
    1 dB report noise: median about 1 dB, field data of stationary links 0.5 dB, driving / walking 1.6 .. 4 dB at 1 .. 30 s, Rayleigh
    5 Hz about 5 dB (analysis/field_gaps_0048.py). It measures variability, not motion. Needs `min_n` differences."""

    def __init__(self, n=8, min_n=4, thr_db=1.5, min_gap_s=0.25, max_gap_s=60.0):
        self.diffs, self.min_n, self.thr_db, self.min_gap, self.max_gap = deque(maxlen=n), min_n, thr_db, min_gap_s, max_gap_s
        self.ref = None

    def add(self, t, snr34_db):
        if self.ref is not None:
            gap = t - self.ref[0]
            if gap < self.min_gap:
                return
            if gap <= self.max_gap:
                self.diffs.append(abs(snr34_db - self.ref[1]))
        self.ref = (t, float(snr34_db))

    @property
    def mobile(self):
        return len(self.diffs) >= self.min_n and median(self.diffs) > self.thr_db


class _Hop:
    def __init__(self, det):
        self.t_last, self.unreach, self.override, self.det, self.fresh = None, False, None, det, None


class RateStart:
    """Policy object of one RateBook (state per next hop); see the module docstring. All numeric arguments default to the profile's value."""

    def __init__(self, first_contact="a", expiry="none", profile=None, c_margin_db=2.0, d_fallback="b2", passive="age", t_valid_s=None,
                 growth_db=None, ping_air_s=None, ping_tries=3, hdr_bias_db=0.0, detect=True, detector_thr_db=1.5, mobile_peers=(), overrides=None):
        if first_contact not in FIRST_CONTACT or expiry not in EXPIRY or passive not in ("age", "blend") or d_fallback not in ("b", "b2"):
            raise ValueError("bad first_contact / expiry / passive / d_fallback")
        if profile not in (None, *PROFILES):
            raise ValueError(f"profile must be one of {tuple(PROFILES)}")
        self.first_contact, self.expiry, self.local, self.c_margin_db, self.d_fallback = first_contact, expiry, profile, c_margin_db, d_fallback
        self.passive, self.ping_tries, self.hdr_bias_db, self.detect, self.thr = passive, ping_tries, hdr_bias_db, detect, detector_thr_db
        if np.ndim(hdr_bias_db) != 0 and len(hdr_bias_db) != 3:
            raise ValueError("hdr_bias_db: a float or one value per payload rate (28.3 / 14.15 / 7.075 k)")
        self.hdr_bias_db = hdr_bias_db if np.ndim(hdr_bias_db) == 0 else tuple(float(b) for b in hdr_bias_db)
        self.over = {k: v for k, v in dict(t_valid_s=t_valid_s, growth_db=growth_db, ping_air_s=ping_air_s).items() if v is not None}
        self.over.update(overrides or {})          # any other Profile field (studies: ping_weight, alpha, lost_to_base, probe_every, max_extra_db)
        self.hops = {}
        for k in mobile_peers:
            self.set_peer(k, "mobile")

    # ------------------------------------------------------------ profile
    def _hop(self, key):
        h = self.hops.get(key)
        if h is None:
            h = self.hops[key] = _Hop(VariabilityDetector(thr_db=self.thr))
        return h

    def set_local(self, name):
        """This station's profile ('fixed', 'mobile', None = today's constants)."""
        if name not in (None, *PROFILES):
            raise ValueError(name)
        self.local = name

    def set_peer(self, key, name):
        """Per-peer override of the effective profile ('fixed' / 'mobile'; None removes it)."""
        if name not in (None, *PROFILES):
            raise ValueError(name)
        self._hop(key).override = name

    def report_bias(self):
        """Scalar bias for reporting a header SINR as snr34 without a controller (BurstResult of a probe): 0 for a per-rate tuple."""
        return self.hdr_bias_db if np.ndim(self.hdr_bias_db) == 0 else 0.0

    def uses_heard(self):
        """Do heard bursts of the partner matter (first estimate c / d, or the age of an expiry rule or a profile)? An inert policy must not
        even draw the header report, so that it stays bit-identical with no policy."""
        return self.first_contact in ("c", "d") or self.expiry != "none" or self.local is not None or any(h.override for h in self.hops.values())

    def effective(self, key):
        """Name of the effective profile of the link to `key` (None = today's constants)."""
        h = self._hop(key)
        if h.override is not None:
            return h.override
        if self.local == "mobile" or (self.local is not None and self.detect and h.det.mobile):
            return "mobile"
        return self.local

    def params(self, key):
        p = TODAY if self.effective(key) is None else PROFILES[self.effective(key)]
        return replace(p, **self.over) if self.over else p

    def sync(self, key, o):
        """Apply the effective profile's controller parameters to the Olla of the hop."""
        p = self.params(key)
        o.alpha, o.lost_to_base = p.alpha, p.lost_to_base

    def probe_every(self, key, default):
        return default if self.local is None and self._hop(key).override is None else self.params(key).probe_every

    # ------------------------------------------------------------ age
    def age(self, key, now):
        t = self._hop(key).t_last
        return float("inf") if t is None else max(0.0, now - t)

    def note_report(self, key, now, snr34_db):
        """A report arrived (ACK report of a burst or probe, heard burst): refresh the age, feed the variability detector."""
        h = self._hop(key)
        h.t_last, h.unreach = now, False
        if snr34_db is not None:
            h.det.add(now, snr34_db)

    def extra_margin(self, key, now):
        if self.expiry != "cost":
            return 0.0
        p, age = self.params(key), self.age(key, now)
        if not age > p.t_valid_s or not np.isfinite(age):
            return 0.0
        return float(min(p.max_extra_db, p.growth_db * np.log2(age / p.t_valid_s)))

    # ------------------------------------------------------------ decisions
    def first_cap(self, key, has_est):
        """Byte cap of the first burst to a hop without estimate (b, or d without a heard burst), else None."""
        fc = self.d_fallback if self.first_contact == "d" else self.first_contact
        return airtime.CW_USER if (not has_est and fc == "b") else None

    def wants_ping(self, key, now, air_s, has_est):
        """Header-only ping before a burst of `air_s` seconds air time?"""
        h = self._hop(key)
        thr = self.params(key).ping_air_s
        thr_first = self.params(key).first_air_s
        if h.fresh is not None and now - h.fresh <= 1.0:        # the ping that was just answered is this burst's
            h.fresh = None
            return False
        if not has_est:
            fc = self.d_fallback if self.first_contact == "d" else self.first_contact
            return h.unreach or (fc == "b2" and air_s > thr_first)
        if self.expiry == "none" or air_s <= thr:
            return False
        return True if self.expiry == "always" else self.age(key, now) > self.params(key).t_valid_s

    def wants_feedback(self, key, now):
        """The message is its own probe: ask for its ACK when the estimate is stale."""
        return self.expiry == "cost" and self.age(key, now) > self.params(key).t_valid_s

    def ping_answered(self, key, now):
        self._hop(key).fresh = now

    def probe_failed(self, key):
        h = self._hop(key)
        h.unreach, h.t_last = True, None
