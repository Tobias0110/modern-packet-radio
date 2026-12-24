# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0054 item 8: measured dev-radio profiles and the goodput table (2 kB, 64-QAM 5/6, rate index 0), hackrf min ACK delay 59.5 ms."""
import pytest

from tnc import airtime, hwprofile as H, limits


def test_sdr_dev_variants_derived_from_tx_latency():
    for name, lat in (("sdr-dev-stamped", 0.0005), ("sdr-dev-burststart", 0.0101), ("sdr-dev-stream", 0.1895)):
        p = H.load(name)
        assert p.tx_latency_s == lat and p.rx_latency_s == 0.005 and p.measured == ("prep_s",)
        assert p.exchange_overhead_s == pytest.approx(H.PROTOCOL.ta_s + H.PROTOCOL.ack_s + 2 * lat, rel=1e-15) and p.ta_s == pytest.approx(H.PROTOCOL.ta_s + 2 * lat)
        assert p.ack_timeout_s == pytest.approx(H.PROTOCOL.ack_timeout_s + 2 * lat)
    assert H.load("sdr-dev").tx_latency_s == H.SDR_DEV_STREAM.tx_latency_s


def test_goodput_table_2kb_64qam_5_6():
    b = airtime.burst_s(2000, 10, 0)
    g = {n: H.load(n).goodput_kbps(2000, b) for n in ("sdr-dev-stream", "sdr-dev-burststart", "sdr-dev-stamped", "protocol")}
    # task 0088 (one exchange definition: exact burst + TA + ACK): 25.3 / 58.7 / 63.1 / 63.4 kbit/s before (header counted twice)
    assert g["sdr-dev-stream"] == pytest.approx(26.95, abs=0.01)
    assert g["sdr-dev-burststart"] == pytest.approx(68.08, abs=0.01)
    assert g["sdr-dev-stamped"] == pytest.approx(74.14, abs=0.01)
    assert g["protocol"] == pytest.approx(74.49, abs=0.01)


def test_hackrf_ack_delay_cost():
    assert limits.HACKRF_MIN_ACK_DELAY_S == H.HACKRF.min_ack_delay_s == 0.0595 and H.HACKRF.blind_s == 0.0495
    for mode, before, after in ((10, 63.32, 59.88), (0, 21.60, 21.18)):      # task 0088: 55.1 / 52.5 and 20.6 / 20.2 before (header counted twice)
        b = airtime.burst_s(2000, mode, 0)
        old = H.HACKRF.goodput_kbps(2000, b, min_ack_delay_s=0.045)
        assert old == pytest.approx(before, abs=0.01) and H.HACKRF.goodput_kbps(2000, b) == pytest.approx(after, abs=0.01)
