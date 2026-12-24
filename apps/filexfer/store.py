# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Quarantine folder of the receiver (task 0041): name sanitising, caps, free-space check, partial files for resume, verification.

Rules (all tested in tests/test_filexfer_store.py):
- A received file is written under a sanitised plain name inside the quarantine folder, never outside it, never over an existing file
  (a numeric suffix is added; creation is exclusive), never executed or opened, mode 0644 without execute bits where the OS has modes.
- Per-file cap (default 5 MB, a program limit) and a cap for the whole folder including partial files (default 100 MB).
- Free-space check before accepting (`disk_free`, replaceable in tests) and again on every write error.
- Partial transfers live in `<quarantine>/.partial/<key>.part` with a JSON side file (offer data and the bitmap of received
  blocks); the key is sha256(sender call, file sha256, stored size, block size), so a repeated offer of the same file resumes.
  Partial files older than `stale_days` are removed at start-up. Aborting or rejecting deletes the partial file.
- Verification: CRC-32 and SHA-256 of the original file; a deflate stream is expanded with a hard output limit of the offered size.
"""
import hashlib
import json
import os
import re
import shutil
import time
import unicodedata
import zlib

from . import protocol as P

MB = 1 << 20
RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL", "CLOCK$", "CONIN$", "CONOUT$"} | {f"COM{i}" for i in range(0, 10)} | {f"LPT{i}" for i in range(0, 10)}
_BAD_CHARS = re.compile(r'[<>:"|?*\x00-\x1f\x7f]')


class StoreError(Exception):
    def __init__(self, reason, text=""):
        super().__init__(text or P.REASON_TEXT.get(reason, str(reason)))
        self.reason = reason


def disk_free(path):
    return shutil.disk_usage(path).free


def sanitize_name(name, max_bytes=P.MAX_NAME):
    """A safe plain file name: no directories, no device names, no control or format characters, no leading dot, not empty,
    at most max_bytes bytes of UTF-8 (the extension is kept)."""
    s = unicodedata.normalize("NFC", str(name))
    s = s.replace("\\", "/").split("/")[-1]                                      # last component only
    s = "".join(c for c in s if unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"))
    s = _BAD_CHARS.sub("_", s).strip(" .")
    s = s.lstrip(".")
    if s.split(".")[0].upper().rstrip(" ") in RESERVED_NAMES:
        s = "_" + s
    if not s:
        s = "file"
    stem, dot, ext = s.rpartition(".")
    if not dot:
        stem, ext = s, ""
    else:
        ext = "." + ext
    while len((stem + ext).encode("utf-8")) > max_bytes and len(stem) > 1:
        stem = stem[:-1]
    if len((stem + ext).encode("utf-8")) > max_bytes:
        ext = ext.encode("utf-8")[:16].decode("utf-8", "ignore")
        stem = stem[:max(1, max_bytes - len(ext.encode("utf-8")))]
    return (stem + ext).rstrip(" .") or "file"


def _dir_size(path):
    total = 0
    try:
        with os.scandir(path) as it:
            for e in it:
                try:
                    total += e.stat(follow_symlinks=False).st_size if e.is_file(follow_symlinks=False) else 0
                except OSError:
                    pass
    except OSError:
        pass
    return total


class Partial:
    """One transfer in progress on disk. Memory: the bitmap only (nblocks / 8 bytes)."""

    def __init__(self, store, offer, src, key, meta):
        self.store, self.offer, self.src, self.key, self.meta = store, offer, src, key, meta
        self.path = os.path.join(store.partial_dir, key + ".part")
        self.meta_path = os.path.join(store.partial_dir, key + ".json")
        n = offer.nblocks
        bm = meta.get("bitmap")
        self.bits = bytearray((n + 7) // 8)
        try:
            if isinstance(bm, str) and len(bm) == 2 * ((n + 7) // 8):
                self.bits = bytearray(bytes.fromhex(bm))
                last = max((i for i in range(n) if self.bits[i >> 3] >> (i & 7) & 1), default=-1)
                if last >= 0 and os.path.getsize(self.path) < last * offer.block + 1:     # data file shorter than the bitmap claims
                    self.bits = bytearray((n + 7) // 8)
        except (ValueError, OSError):
            self.bits = bytearray((n + 7) // 8)
        self.count = sum(bin(b).count("1") for b in self.bits)
        self.cum = 0
        self._advance()
        self.fh = None
        self.dirty = False

    def _advance(self):
        n = self.offer.nblocks
        while self.cum < n and self.has(self.cum):
            self.cum += 1

    def has(self, i):
        return 0 <= i < self.offer.nblocks and bool(self.bits[i >> 3] >> (i & 7) & 1)

    @property
    def complete(self):
        return self.count >= self.offer.nblocks

    def block_len(self, seq):
        o = self.offer
        return o.block if seq < o.nblocks - 1 else o.stored - (o.nblocks - 1) * o.block

    def received_beyond(self):
        cum, n = self.cum, self.offer.nblocks
        return frozenset(i for i in range(cum + 1, min(n, cum + P.MAX_BITS)) if self.has(i))

    def write_block(self, seq, payload):
        """True if new, False for a duplicate; ValueError for a block of the wrong length; StoreError(NO_SPACE) on a write error."""
        if not 0 <= seq < self.offer.nblocks or len(payload) != self.block_len(seq):
            raise ValueError("bad block")
        if self.has(seq):
            return False
        try:
            if self.fh is None:
                self.fh = open(self.path, "r+b" if os.path.exists(self.path) else "w+b")
            self.fh.seek(seq * self.offer.block)
            self.fh.write(payload)
        except OSError as e:
            raise StoreError(P.NO_SPACE, f"write error: {e}")
        self.bits[seq >> 3] |= 1 << (seq & 7)
        self.count += 1
        self.dirty = True
        if seq == self.cum:
            self._advance()
        return True

    def save(self):
        if self.fh is not None:
            try:
                self.fh.flush()
            except OSError:
                pass
        self.meta["bitmap"] = bytes(self.bits).hex()
        self.meta["saved"] = time.time()
        tmp = self.meta_path + ".tmp"
        try:
            with open(tmp, "w") as f:
                json.dump(self.meta, f)
            os.replace(tmp, self.meta_path)
        except OSError:
            pass
        self.dirty = False

    def close(self):
        if self.fh is not None:
            try:
                self.fh.close()
            except OSError:
                pass
            self.fh = None

    def discard(self):
        self.close()
        for p in (self.path, self.meta_path, self.meta_path + ".tmp", self.path + ".out"):
            try:
                os.remove(p)
            except OSError:
                pass

    def finish(self):
        """Verify and move to the quarantine folder. Returns the final path; raises StoreError(BAD_OFFER) on a hash mismatch
        (the partial file is deleted)."""
        self.save()
        self.close()
        o = self.offer
        out = self.path
        try:
            if o.deflate:
                out = self.path + ".out"
                self._inflate(self.path, out, o.size)
            crc, sha, n = 0, hashlib.sha256(), 0
            with open(out, "rb") as f:
                while True:
                    c = f.read(65536)
                    if not c:
                        break
                    crc = zlib.crc32(c, crc)
                    sha.update(c)
                    n += len(c)
            if n != o.size or crc & 0xFFFFFFFF != o.crc32 or sha.digest() != o.sha256:
                raise StoreError(P.BAD_OFFER, "checksum mismatch")
        except StoreError:
            self.discard()
            raise
        except (OSError, zlib.error) as e:
            self.discard()
            raise StoreError(P.BAD_OFFER, f"verification failed: {e}")
        dest = self.store._claim_name(self.meta["name"])
        os.replace(out, dest)
        if o.deflate:
            try:
                os.remove(self.path)
            except OSError:
                pass
        try:
            os.remove(self.meta_path)
        except OSError:
            pass
        try:
            os.chmod(dest, 0o644)
            if o.mtime and 0 < o.mtime < 4102444800:
                os.utime(dest, (o.mtime, o.mtime))
        except OSError:
            pass
        return dest

    @staticmethod
    def _inflate(src, dst, limit):
        d = zlib.decompressobj()
        total = 0
        with open(src, "rb") as f, open(dst, "wb") as g:
            while True:
                c = f.read(65536)
                if not c:
                    break
                data = d.decompress(c, limit - total + 1)
                while True:
                    total += len(data)
                    if total > limit:
                        raise StoreError(P.BAD_OFFER, "expanded data larger than offered")
                    g.write(data)
                    if not d.unconsumed_tail:
                        break
                    data = d.decompress(d.unconsumed_tail, limit - total + 1)
            data = d.flush()
            total += len(data)
            if total > limit:
                raise StoreError(P.BAD_OFFER, "expanded data larger than offered")
            g.write(data)
            if not d.eof:
                raise StoreError(P.BAD_OFFER, "truncated deflate stream")


class Quarantine:
    def __init__(self, root, cap_file=5 * MB, cap_total=100 * MB, min_free=20 * MB, stale_days=7.0):
        self.root, self.cap_file, self.cap_total, self.min_free = os.path.abspath(root), int(cap_file), int(cap_total), int(min_free)
        self.partial_dir = os.path.join(self.root, ".partial")
        os.makedirs(self.partial_dir, exist_ok=True)
        self.cleanup_stale(stale_days)

    # ------------------------------------------------------------ checks
    def check_offer(self, offer):
        """None if acceptable, else (reason, text)."""
        need = offer.stored + (offer.size if offer.deflate else 0)
        if offer.size > self.cap_file or offer.stored > self.cap_file:
            return P.TOO_LARGE, f"larger than the {self.cap_file // MB} MB limit"
        if _dir_size(self.root) + _dir_size(self.partial_dir) + need > self.cap_total:
            return P.NO_SPACE, "quarantine folder full"
        try:
            free = disk_free(self.root)
        except OSError:
            free = 0
        if free < need + self.min_free:
            return P.NO_SPACE, "not enough free disk space"
        return None

    def key(self, src, offer):
        h = hashlib.sha256(f"{src}|{offer.stored}|{offer.block}|".encode() + offer.sha256).hexdigest()
        return h[:24]

    # ------------------------------------------------------------ partial files
    def open_partial(self, offer, src):
        key = self.key(src, offer)
        meta, mp = {}, os.path.join(self.partial_dir, key + ".json")
        if os.path.exists(mp) and os.path.exists(os.path.join(self.partial_dir, key + ".part")):
            try:
                with open(mp) as f:
                    meta = json.load(f)
                if not isinstance(meta, dict):
                    meta = {}
            except (OSError, ValueError):
                meta = {}
        if not meta:
            meta = {"src": src, "name": sanitize_name(offer.name), "orig_name": offer.name[:P.MAX_NAME], "created": time.time(),
                    "size": offer.size, "stored": offer.stored, "block": offer.block, "sha256": offer.sha256.hex()}
        p = Partial(self, offer, src, key, meta)
        if p.count == 0:
            try:
                with open(p.path, "wb"):
                    pass
            except OSError as e:
                raise StoreError(P.NO_SPACE, str(e))
        p.save()
        return p

    def _claim_name(self, name):
        stem, dot, ext = name.rpartition(".")
        if not dot:
            stem, ext = name, ""
        else:
            ext = "." + ext
        for i in range(0, 10000):
            cand = name if i == 0 else f"{stem} ({i}){ext}"
            path = os.path.join(self.root, cand)
            try:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            except FileExistsError:
                continue
            os.close(fd)
            if os.path.dirname(os.path.abspath(path)) != self.root:      # defensive: sanitising must make this impossible
                os.remove(path)
                raise StoreError(P.BAD_OFFER, "path escape")
            return path
        raise StoreError(P.NO_SPACE, "no free file name")

    def cleanup_stale(self, days):
        limit = time.time() - days * 86400
        try:
            names = os.listdir(self.partial_dir)
        except OSError:
            return
        for n in names:
            p = os.path.join(self.partial_dir, n)
            try:
                if os.path.getmtime(p) < limit:
                    os.remove(p)
            except OSError:
                pass

    def list_files(self):
        out = []
        try:
            for e in sorted(os.scandir(self.root), key=lambda e: -e.stat().st_mtime):
                if e.is_file(follow_symlinks=False) and not e.name.startswith("."):
                    st = e.stat()
                    out.append({"name": e.name, "size": st.st_size, "mtime": st.st_mtime})
        except OSError:
            pass
        return out
