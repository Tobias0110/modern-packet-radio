# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0056 item 1: the paired statistic (synthetic records) and the variant patches."""
import numpy as np

from analysis import paired_compare_0056 as P


def rec(src, start, hdr=1, pay=1, **k):
    return {"src": src, "start": start, "hdr": hdr, "pay": pay, "mode": "QPSK 1/2", "rate": "7.08k", "length": 250, "snr_db": 5.0,
            "sinr_hdr": 6.0, "sinr_pay": 6.0, "sfo_ppm": 0.0, "bit_errors": 0} | k


def test_exact_sign_p():
    assert P.exact_sign_p(0, 0) == 1.0
    assert P.exact_sign_p(5, 5) == 1.0
    assert abs(P.exact_sign_p(0, 5) - 2 / 32) < 1e-12
    assert abs(P.exact_sign_p(1, 2) - 1.0) < 1e-12
    assert P.exact_sign_p(10, 0) < 0.01


def test_match_tolerance_and_unmatched():
    a = [rec("x", 1000), rec("x", 50000), rec("y", 1000)]
    b = [rec("x", 1100), rec("x", 90000), rec("y", 1500)]
    pairs, oa, ob = P.match_bursts(a, b, tol=200)
    assert len(pairs) == 1 and pairs[0][1]["start"] == 1100
    assert len(oa) == 2 and len(ob) == 2


def test_paired_stats_discordant():
    a = [rec("r", 1000 + 30000 * i, pay=1) for i in range(10)]
    b = [rec("r", 1005 + 30000 * i, pay=1) for i in range(10)]
    b[2]["pay"] = 0      # A ok, B fail
    b[3]["pay"] = 0
    a[7]["pay"] = 0      # B ok, A fail
    b.append(rec("r", 999999, pay=1))     # seen by B only: counts as B ok, A fail
    s = P.paired_stats(a, b)
    p = s["pay"]
    assert (s["detected"], s["matched"], s["only_b"]) == (11, 10, 1)
    assert (p["a_only"], p["b_only"], p["both_ok"], p["discordant"]) == (2, 2, 7, 4)
    assert p["ok_a"] == 9 and p["ok_b"] == 9
    assert p["p"] == 1.0
    assert abs(p["share_detected"] - 4 / 11) < 1e-12 and abs(p["share_pass"] - 4 / 11) < 1e-12
    assert s["hdr"]["discordant"] == 1      # the extra B burst
    rows = P.discordant_table(s, "A", "B")
    assert len(rows) == 4 and {r["which"] for r in rows} == {"A ok / B fail", "B ok / A fail"}


def test_header_fail_counts_as_payload_fail():
    a = [rec("r", 100)]
    b = [rec("r", 100, hdr=0, pay=-1)]
    s = P.paired_stats(a, b)
    assert s["pay"]["a_only"] == 1 and s["hdr"]["a_only"] == 1


def test_field_json_counts():
    """The 8 recordings of field.json (task 0054) that differ: 3 payload CRCs net in favour of full, from stored counts."""
    import json
    f = P.REPO / "analysis" / "results" / "clock_grid_0054" / "field.json"
    if not f.exists():
        return
    items = [i for i in json.load(open(f)) if i["kind"] == "recording"]
    a, b = [], []
    for it in items:
        for v, lst in (("full", a), ("rec", b)):
            lst += [rec(it["item"], 30000 * j, pay=1 if j < it[v]["payload_ok"] else 0) for j in range(it[v]["bursts"])]
    s = P.paired_stats(b, a)       # synthetic order: counts only, the discordant numbers are bounds
    assert s["pay"]["ok_a"] == sum(i["rec"]["payload_ok"] for i in items)
    assert s["pay"]["ok_b"] == sum(i["full"]["payload_ok"] for i in items)


def test_control_and_scan_grid():
    """The control grid is the full grid on points shifted by 7.5 ppm; scan:d adds d to the full estimate."""
    true = 21.0
    cost = lambda e: (e - true) ** 2   # noqa: E731
    full = P._cgs("full", cost, 5000)[0]
    ctl = P._cgs("control", cost, 5000)[0]
    assert abs(full - true) < 1e-6 and abs(ctl - true) < 1e-6      # parabola: exact on a quadratic cost
    assert abs(P._cgs("scan:+3", cost, 5000)[0] - (full + 3)) < 1e-9
    seen = []
    P._cgs("control", lambda e: seen.append(e) or e * e, 5000)
    assert seen[0] == -90 + 7.5 and len(seen) == 13


def test_fused_front_end_equals_idle_study():
    from analysis import idle_load_0054 as IL, channel_filter as CF
    rng = np.random.default_rng(1)
    y = rng.standard_normal(4000) + 1j * rng.standard_normal(4000)
    yf = CF.apply(y)
    a = IL.FRONT_ENDS["fused"](y)
    assert np.allclose(a[20:-20], yf[::4][20:-20], atol=1e-9)


def test_variant_patches_reset():
    P.apply_variant("fused+gateB")
    assert P.RS.decimate is not P._ORIG["decimate"] and P.RS.search_edge is not P._ORIG["search_edge"]
    P.apply_variant("full")
    assert P.RS.decimate is P._ORIG["decimate"] and P.RS.search_edge is P._ORIG["search_edge"] and P.rx_v1.SFO_GRID == "full"
