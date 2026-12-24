# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""SoapySDR device opening that works with every binding build.

With Python 3.14 and the Ubuntu SoapySDR 0.8.1 bindings, a plain dict passed to SoapySDR.Device() matches no device
("make() no match", found 2026-10-21 on the new bench PC); a SoapySDRKwargs object or a "key=value" string works.
Cause (task 0018 part 0): the SWIG dispatch of these bindings picks the make(vector<Kwargs>) overload for a dict
(Device({}) returns a tuple), i.e. it iterates the keys and "driver" matches no device. Every other call (rates,
frequencies, gains, antenna, DC offset, IQ balance, streams) was checked by writing and reading back: no difference.
"""


def open_device(soapy, args):
    """soapy.Device(args) with args (dict) converted to SoapySDRKwargs when the module has it (test fakes do not)."""
    kw = soapy.SoapySDRKwargs({str(k): str(v) for k, v in args.items()}) if hasattr(soapy, "SoapySDRKwargs") else args
    return soapy.Device(kw)


def rx_dc_state(dev, rx, ch=0):
    """RX DC corrector state for the metadata, read only (task 0018 part 2): mode (automatic correction on/off) and
    offset; entries are None where the driver does not offer them."""
    out = {}
    for key, get in (("dc_offset_mode", lambda: bool(dev.getDCOffsetMode(rx, ch))),
                     ("dc_offset", lambda: str(dev.getDCOffset(rx, ch)) if dev.hasDCOffset(rx, ch) else None)):
        try:
            out[key] = get()
        except Exception:  # noqa: BLE001  (not offered by every driver / fake)
            out[key] = None
    return out
