# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Morse code (A1A, keyed carrier) for the optional identification beacon of sounder.tx (task 0058, docs/beacon.md).

Characters A-Z, 0-9 and '/' (a single space between words is also accepted); anything else is refused, never stripped.
Timing in dits (PARIS standard): dit = 6 / cpm s (60 ms at 100 characters per minute), dah 3, gap inside a character 1, between
characters 3, between words 7. "OE3TEC" is 55 dits = 3.3 s at 100 cpm. The keyed carrier is complex baseband at the stream rate:
constant amplitude, optional offset tone, raised-cosine rise and fall of 5 ms per element (no key clicks), exactly zero at both
ends. Sample counts are computed from text and speed before anything is generated.
"""
import numpy as np

CODE = {
    "A": ".-", "B": "-...", "C": "-.-.", "D": "-..", "E": ".", "F": "..-.", "G": "--.", "H": "....", "I": "..", "J": ".---",
    "K": "-.-", "L": ".-..", "M": "--", "N": "-.", "O": "---", "P": ".--.", "Q": "--.-", "R": ".-.", "S": "...", "T": "-",
    "U": "..-", "V": "...-", "W": ".--", "X": "-..-", "Y": "-.--", "Z": "--..",
    "0": "-----", "1": ".----", "2": "..---", "3": "...--", "4": "....-", "5": ".....", "6": "-....", "7": "--...", "8": "---..",
    "9": "----.", "/": "-..-.",
}
DECODE = {v: k for k, v in CODE.items()}
EDGE_S = 0.005
MAX_BEACON_S = 30.0
INTERVAL_RANGE = (30.0, 3600.0)
CPM_RANGE = (30.0, 200.0)
OFFSET_MAX_HZ = 3000.0
DEFAULT_INTERVAL_S, DEFAULT_CPM = 600.0, 100.0


def check_text(text):
    """Upper-case text if every character is supported (A-Z 0-9 '/', single inner spaces); else ValueError naming the character."""
    t = str(text).upper()
    if not t.strip() or t != t.strip() or "  " in t:
        raise ValueError("beacon text is empty or has leading, trailing or double spaces")
    for ch in t:
        if ch != " " and ch not in CODE:
            raise ValueError(f"beacon text: unsupported character {ch!r} (allowed: A-Z 0-9 / and single spaces)")
    return t


def check_params(interval_s, cpm, offset_hz):
    if not INTERVAL_RANGE[0] <= interval_s <= INTERVAL_RANGE[1]:
        raise ValueError(f"beacon interval {interval_s:g} s outside {INTERVAL_RANGE[0]:g}-{INTERVAL_RANGE[1]:g}")
    if not CPM_RANGE[0] <= cpm <= CPM_RANGE[1]:
        raise ValueError(f"beacon speed {cpm:g} cpm outside {CPM_RANGE[0]:g}-{CPM_RANGE[1]:g}")
    if not -OFFSET_MAX_HZ <= offset_hz <= OFFSET_MAX_HZ:
        raise ValueError(f"beacon offset {offset_hz:g} Hz outside +-{OFFSET_MAX_HZ:g}")


def elements(text):
    """[(on, dits), ...] of the whole text, no trailing gap."""
    out, words = [], check_text(text).split(" ")
    for wi, word in enumerate(words):
        if wi:
            out.append((False, 7))
        for ci, ch in enumerate(word):
            if ci:
                out.append((False, 3))
            for ei, sym in enumerate(CODE[ch]):
                if ei:
                    out.append((False, 1))
                out.append((True, 1 if sym == "." else 3))
    return out


def total_dits(text):
    return sum(d for _, d in elements(text))


def dit_s(cpm):
    return 6.0 / cpm


def duration_s(text, cpm):
    """Length of the keyed text in seconds (refuses more than 30 s)."""
    d = total_dits(text) * dit_s(cpm)
    if d > MAX_BEACON_S:
        raise ValueError(f"beacon of {d:.1f} s is longer than {MAX_BEACON_S:g} s")
    return d


def n_samples(text, cpm, fs):
    return int(round(total_dits(text) * dit_s(cpm) * fs))


def keyed_carrier(text, cpm, fs, amplitude=1.0, offset_hz=0.0):
    """Complex samples of the keyed carrier: amplitude * exp(2j pi offset t) * envelope. n_samples(text, cpm, fs) long."""
    duration_s(text, cpm)
    els, dit = elements(text), dit_s(cpm) * fs
    n = n_samples(text, cpm, fs)
    env, k = np.zeros(n), 0.0
    r = int(round(EDGE_S * fs))
    rise = 0.5 * (1 - np.cos(np.pi * np.arange(r) / r))
    for on, d in els:
        lo, hi = int(round(k * dit)), int(round((k + d) * dit))
        k += d
        if on:
            seg = np.ones(hi - lo)
            seg[:r] = rise
            seg[-r:] = np.minimum(seg[-r:], rise[::-1])
            env[lo:hi] = seg
    t = np.arange(n) / fs
    return amplitude * env * np.exp(2j * np.pi * offset_hz * t)
