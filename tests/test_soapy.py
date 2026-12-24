# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""sounder.soapy.open_device with fake SoapySDR modules (no hardware)."""
from sounder.soapy import open_device


class Kwargs(dict):
    pass


class WithKwargs:
    SoapySDRKwargs = Kwargs

    @staticmethod
    def Device(args):
        return ("device", args)


class WithoutKwargs:
    @staticmethod
    def Device(args):
        return ("device", args)


def test_dict_becomes_kwargs_with_string_values():
    _, args = open_device(WithKwargs, {"driver": "lime", "serial": 0x1D})
    assert type(args) is Kwargs and args == {"driver": "lime", "serial": "29"}


def test_fake_without_kwargs_gets_the_dict():
    _, args = open_device(WithoutKwargs, {"driver": "rtlsdr"})
    assert args == {"driver": "rtlsdr"} and type(args) is dict


class FakeDev:
    def getDCOffsetMode(self, d, ch): return True
    def hasDCOffset(self, d, ch): return True
    def getDCOffset(self, d, ch): return 0j


def test_rx_dc_state_reads_and_tolerates_missing_calls():
    from sounder.soapy import rx_dc_state
    assert rx_dc_state(FakeDev(), 1) == {"dc_offset_mode": True, "dc_offset": "0j"}
    assert rx_dc_state(object(), 1) == {"dc_offset_mode": None, "dc_offset": None}
