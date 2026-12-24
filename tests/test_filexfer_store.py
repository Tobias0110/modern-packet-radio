# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""pmft quarantine (task 0041): hostile names, caps, free space, never overwrite, resume, hash and deflate checks."""
import hashlib
import os
import zlib

import pytest

from apps.filexfer import protocol as P
from apps.filexfer import store
from apps.filexfer.store import MB, Quarantine, StoreError, sanitize_name


def mk_offer(data, block=64, deflate=False, name="a.txt", **kw):
    stored = zlib.compress(data) if deflate else data
    o = P.Offer(1, len(data), len(stored), block, 1700000000, P.FLAG_DEFLATE if deflate else 0, zlib.crc32(data) & 0xFFFFFFFF,
                hashlib.sha256(data).digest(), name, "OE3AAA")
    for k, v in kw.items():
        setattr(o, k, v)
    return o, stored


def fill(part, stored, order=None):
    o = part.offer
    seqs = list(range(o.nblocks)) if order is None else order
    for s in seqs:
        part.write_block(s, stored[s * o.block:(s + 1) * o.block])


@pytest.mark.parametrize("bad,expect_in", [
    ("../x", "x"), ("..\\..\\windows\\system32\\evil.dll", "evil.dll"), ("/etc/passwd", "passwd"), ("C:\\boot.ini", "boot.ini"),
    ("a/b/c.txt", "c.txt"), ("...", "file"), ("", "file"), (".hidden", "hidden"), ("name.", "name"), ("na\x00me.txt", "name.txt"),
    ("tab\tname", "tabname"), ("evil\u202egnp.exe", "evilgnp.exe"), ("a:b*c?.txt", "a_b_c_.txt"),
])
def test_sanitize_hostile_names(bad, expect_in):
    s = sanitize_name(bad)
    assert s == expect_in
    assert "/" not in s and "\\" not in s and not s.startswith(".") and s != ""


@pytest.mark.parametrize("dev", ["CON", "con", "PRN", "AUX", "NUL", "COM1", "LPT9", "CON.txt", "nul.tar.gz", "COM0.bin"])
def test_device_names_are_prefixed(dev):
    s = sanitize_name(dev)
    assert s.startswith("_") and s.split(".")[0].upper().lstrip("_") in store.RESERVED_NAMES


def test_sanitize_length_and_extension_kept():
    s = sanitize_name("x" * 500 + ".tar.gz")
    assert len(s.encode()) <= P.MAX_NAME and s.endswith(".gz")
    s = sanitize_name("é" * 200 + ".txt")
    assert len(s.encode()) <= P.MAX_NAME and s.endswith(".txt")
    assert len(sanitize_name("a." + "e" * 300).encode()) <= P.MAX_NAME


def test_hostile_name_stays_inside_folder(tmp_path):
    q = Quarantine(tmp_path / "q")
    data = b"hello world" * 20
    for bad in ["../x", "/abs/path.txt", "CON", "..\\..\\y", "a/../../z"]:
        o, st = mk_offer(data, name=bad)
        p = q.open_partial(o, "OE3AAA")
        fill(p, st)
        dest = p.finish()
        assert os.path.dirname(os.path.abspath(dest)) == q.root
        assert open(dest, "rb").read() == data
    assert not (tmp_path / "x").exists() and not (tmp_path / "y").exists()


def test_never_overwrites(tmp_path):
    q = Quarantine(tmp_path)
    (tmp_path / "a.txt").write_bytes(b"precious")
    data = b"new content" * 10
    names = []
    for _ in range(3):
        o, st = mk_offer(data)
        p = q.open_partial(o, "OE3AAA")
        fill(p, st)
        names.append(os.path.basename(p.finish()))
    assert names == ["a (1).txt", "a (2).txt", "a (3).txt"] or len(set(names)) == 3
    assert (tmp_path / "a.txt").read_bytes() == b"precious"


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits")
def test_no_execute_bit(tmp_path):
    q = Quarantine(tmp_path)
    o, st = mk_offer(b"#!/bin/sh\necho hi\n" * 5, name="run.sh")
    p = q.open_partial(o, "OE3AAA")
    fill(p, st)
    dest = p.finish()
    assert os.stat(dest).st_mode & 0o111 == 0


def test_size_cap_and_total_cap(tmp_path):
    q = Quarantine(tmp_path, cap_file=1000, cap_total=1500, min_free=0)
    big, _ = mk_offer(b"x" * 1001)
    assert q.check_offer(big)[0] == P.TOO_LARGE
    ok, _ = mk_offer(b"x" * 1000)
    assert q.check_offer(ok) is None
    (tmp_path / "old.bin").write_bytes(b"y" * 800)
    assert q.check_offer(ok)[0] == P.NO_SPACE                 # 800 + 1000 > 1500
    q5 = Quarantine(tmp_path / "q5")
    assert q5.cap_file == 5 * MB
    huge, _ = mk_offer(b"z" * 10, size=6 * MB, stored=6 * MB)
    assert q5.check_offer(huge)[0] == P.TOO_LARGE


def test_zip_bomb_offer_is_rejected_by_cap_on_stored_or_size(tmp_path):
    q = Quarantine(tmp_path, cap_file=5 * MB)
    o, _ = mk_offer(b"a" * 100, deflate=True, size=100 * MB)
    assert q.check_offer(o)[0] == P.TOO_LARGE


def test_free_space_check_with_monkeypatch(tmp_path, monkeypatch):
    q = Quarantine(tmp_path, min_free=1000)
    o, _ = mk_offer(b"x" * 500)
    monkeypatch.setattr(store, "disk_free", lambda p: 1400)
    assert q.check_offer(o)[0] == P.NO_SPACE                  # 500 + 1000 reserve > 1400
    monkeypatch.setattr(store, "disk_free", lambda p: 1600)
    assert q.check_offer(o) is None
    def boom(p):
        raise OSError("gone")
    monkeypatch.setattr(store, "disk_free", boom)
    assert q.check_offer(o)[0] == P.NO_SPACE


def test_disk_full_on_write(tmp_path):
    q = Quarantine(tmp_path)
    o, st = mk_offer(b"x" * 300)
    p = q.open_partial(o, "OE3AAA")

    class Full:
        def seek(self, *a):
            pass

        def write(self, *a):
            raise OSError(28, "No space left on device")

        def close(self):
            pass
    p.fh = Full()
    with pytest.raises(StoreError) as e:
        p.write_block(0, st[:64])
    assert e.value.reason == P.NO_SPACE and not p.has(0)


def test_write_block_validation_and_duplicates(tmp_path):
    q = Quarantine(tmp_path)
    o, st = mk_offer(b"q" * 150)                              # 3 blocks: 64 64 22
    p = q.open_partial(o, "OE3AAA")
    assert p.write_block(0, st[:64]) is True
    assert p.write_block(0, st[:64]) is False
    for bad in [(3, b"x" * 64), (-1, b"x" * 64), (1, b"x" * 63), (2, b"x" * 64), (0, b"")]:
        with pytest.raises(ValueError):
            p.write_block(*bad)
    assert p.write_block(2, st[128:]) is True and p.count == 2 and p.cum == 1
    assert p.received_beyond() == frozenset({2})


def test_resume_after_restart(tmp_path):
    data = os.urandom(1000)
    o, st = mk_offer(data)
    q = Quarantine(tmp_path)
    p = q.open_partial(o, "OE3AAA")
    fill(p, st, order=[0, 1, 2, 5, 7])
    p.save()
    p.close()
    q2 = Quarantine(tmp_path)                                 # a new program run
    p2 = q2.open_partial(o, "OE3AAA")
    assert p2.count == 5 and p2.cum == 3 and p2.has(5) and not p2.has(4)
    fill(p2, st, order=[i for i in range(o.nblocks) if not p2.has(i)])
    assert open(p2.finish(), "rb").read() == data
    assert not os.listdir(q2.partial_dir)
    # another sender / another block size does not resume
    p3 = q2.open_partial(o, "OE3ZZZ")
    assert p3.count == 0


def test_corrupt_meta_is_ignored(tmp_path):
    o, st = mk_offer(b"x" * 200)
    q = Quarantine(tmp_path)
    p = q.open_partial(o, "OE3AAA")
    fill(p, st, order=[0])
    p.save()
    p.close()
    open(p.meta_path, "w").write("{not json")
    assert Quarantine(tmp_path).open_partial(o, "OE3AAA").count == 0
    open(p.meta_path, "w").write('{"bitmap": "zz"}')
    assert Quarantine(tmp_path).open_partial(o, "OE3AAA").count == 0


def test_hash_mismatch_discards(tmp_path):
    data = b"abc" * 100
    o, st = mk_offer(data)
    q = Quarantine(tmp_path)
    p = q.open_partial(o, "OE3AAA")
    fill(p, b"abd" + st[3:])
    with pytest.raises(StoreError):
        p.finish()
    assert [n for n in os.listdir(tmp_path) if not n.startswith(".")] == [] and os.listdir(q.partial_dir) == []


def test_deflate_ok_and_bomb(tmp_path):
    data = b"A" * 100000
    o, st = mk_offer(data, deflate=True, block=64, name="z.bin")
    q = Quarantine(tmp_path)
    p = q.open_partial(o, "OE3AAA")
    fill(p, st)
    assert open(p.finish(), "rb").read() == data
    # the offer claims 1000 bytes but the stream expands to 100000: refused, nothing left
    liar = zlib.compress(data)
    o2 = P.Offer(2, 1000, len(liar), 64, 0, P.FLAG_DEFLATE, 0, b"\0" * 32, "bomb.bin", "OE3AAA")
    p2 = q.open_partial(o2, "OE3AAA")
    fill(p2, liar)
    with pytest.raises(StoreError):
        p2.finish()
    assert os.listdir(q.partial_dir) == [] and sorted(os.listdir(tmp_path)) == [".partial", "z.bin"]


def test_truncated_deflate_stream(tmp_path):
    data = os.urandom(3000)
    full = zlib.compress(data)
    cut = full[:-20]
    o = P.Offer(2, len(data), len(cut), 64, 0, P.FLAG_DEFLATE, zlib.crc32(data), hashlib.sha256(data).digest(), "t.bin", "OE3AAA")
    q = Quarantine(tmp_path)
    p = q.open_partial(o, "OE3AAA")
    fill(p, cut)
    with pytest.raises(StoreError):
        p.finish()


def test_discard_cleans_up(tmp_path):
    o, st = mk_offer(b"x" * 200)
    q = Quarantine(tmp_path)
    p = q.open_partial(o, "OE3AAA")
    fill(p, st, order=[0, 1])
    p.save()
    assert os.listdir(q.partial_dir)
    p.discard()
    assert os.listdir(q.partial_dir) == []


def test_stale_partials_are_removed(tmp_path):
    q = Quarantine(tmp_path)
    o, st = mk_offer(b"x" * 200)
    p = q.open_partial(o, "OE3AAA")
    p.save()
    p.close()
    old = os.path.getmtime(p.path) - 10 * 86400
    for f in (p.path, p.meta_path):
        os.utime(f, (old, old))
    Quarantine(tmp_path, stale_days=7)
    assert os.listdir(q.partial_dir) == []
