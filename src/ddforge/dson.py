"""Darkest Dungeon binary save codec (DSON, magic 01 B1 00 00).

Lossless: decode() keeps every value's raw bytes, encode() rebuilds the header,
both meta blocks and the 4-byte alignment, so decode->encode is byte-identical
for untouched files (tested on real saves). Typed views (to_python) are
best-effort and only for reading; edits go through the explicit setters.

Layout (all little-endian int32):
  header 64 B: magic, revision, header_len=64, 0, meta1_size, meta1_count,
               meta1_off, 8x0, 8x0, meta2_count, meta2_off, 0, data_len, data_off
  meta1 16 B per object: parent_meta1_idx, meta2_idx, direct_children, all_descendants
  meta2 12 B per field:  name_hash, data_offset, field_info
      field_info bit0 = object, bits 2..10 = name length incl. NUL,
      bits 11..30 = meta1 index (objects); remaining bits are preserved as-is.
  data: per field NUL-terminated name, then the value. Values of 4+ bytes
        start on a 4-byte boundary relative to the data block; 1-byte bools
        and chars are not aligned.
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field as dc_field
from typing import Any, Iterator

MAGIC = b"\x01\xb1\x00\x00"
HEADER = struct.Struct("<4s4siiiii8s8siiiii")


def name_hash(name: str) -> int:
    """Field-name hash used by DSON meta2 (h = h*53 + byte, int32)."""
    h = 0
    for c in name.encode("utf-8"):
        h = (h * 53 + c) & 0xFFFFFFFF
    return h - (1 << 32) if h >= 1 << 31 else h


class DsonError(ValueError):
    pass


@dataclass
class Field:
    name: str
    children: list["Field"] | None = None  # set for objects
    raw: bytes = b""  # value payload for non-objects (padding stripped if aligned)
    aligned: bool = True
    info_hi: int = 0  # preserved high bits of field_info
    extra: bytes = b""  # bytes after an object's name (normally empty)

    @property
    def is_object(self) -> bool:
        return self.children is not None

    # ---- navigation -------------------------------------------------
    def get(self, name: str) -> "Field | None":
        for c in self.children or ():
            if c.name == name:
                return c
        return None

    def path(self, *names: str) -> "Field | None":
        cur: Field | None = self
        for n in names:
            cur = cur.get(n) if cur is not None else None
        return cur

    def walk(self) -> Iterator["Field"]:
        yield self
        for c in self.children or ():
            yield from c.walk()

    # ---- typed constructors ------------------------------------------
    @staticmethod
    def obj(name: str, children: list["Field"] | None = None) -> "Field":
        return Field(name, children=list(children or []))

    @staticmethod
    def string(name: str, value: str) -> "Field":
        b = value.encode("utf-8") + b"\0"
        return Field(name, raw=struct.pack("<i", len(b)) + b)

    @staticmethod
    def int32(name: str, value: int) -> "Field":
        return Field(name, raw=struct.pack("<i", value))

    @staticmethod
    def boolean(name: str, value: bool) -> "Field":
        return Field(name, raw=b"\x01" if value else b"\x00", aligned=False)

    # ---- typed readers -----------------------------------------------
    def as_string(self) -> str | None:
        r = self.raw
        if self.aligned and len(r) >= 5:
            n = struct.unpack_from("<i", r)[0]
            if n == len(r) - 4 and r[-1:] == b"\0":
                return r[4:-1].decode("utf-8", "replace")
        return None

    def as_int(self) -> int | None:
        if self.aligned and len(self.raw) == 4:
            return struct.unpack("<i", self.raw)[0]
        return None


@dataclass
class DsonFile:
    root: Field
    revision: bytes = b"\x00\x00\xe1\x6e"
    meta: dict = dc_field(default_factory=dict)


def is_dson(data: bytes) -> bool:
    return data[:4] == MAGIC


def decode(data: bytes) -> DsonFile:
    if len(data) < 64 or not is_dson(data):
        raise DsonError("not a DSON file (bad magic)")
    (_m, rev, hlen, _z, m1size, n1, m1off, _z2, _z3, n2, m2off, _z4, dlen, doff) = HEADER.unpack_from(data, 0)
    if hlen != 64 or doff + dlen > len(data) or n2 <= 0:
        raise DsonError("corrupt DSON header")
    meta1 = [struct.unpack_from("<4i", data, m1off + 16 * i) for i in range(n1)]
    meta2 = [struct.unpack_from("<3i", data, m2off + 12 * i) for i in range(n2)]
    blob = data[doff:doff + dlen]

    def read_field(i: int) -> tuple[Field, int]:
        _h, off, info = meta2[i]
        ui = info & 0xFFFFFFFF
        nl = (ui >> 2) & 0x1FF
        name = blob[off:off + nl - 1].decode("utf-8", "replace")
        end = meta2[i + 1][1] if i + 1 < n2 else dlen
        vstart = off + nl
        region = blob[vstart:end]
        if ui & 1:
            m1 = (ui >> 11) & 0xFFFFF
            if m1 >= n1:
                raise DsonError(f"field {name!r}: meta1 index out of range")
            nchild = meta1[m1][2]
            f = Field(name, children=[], info_hi=ui & 0x80000000, extra=region)
            j = i + 1
            for _ in range(nchild):
                c, j = read_field(j)
                f.children.append(c)
            return f, j
        pad = (-vstart) % 4
        if len(region) >= 4 and len(region) - pad >= 4 and region[:pad] == b"\0" * pad:
            f = Field(name, raw=region[pad:], aligned=True, info_hi=ui & 0xFFFFF800)
        else:
            f = Field(name, raw=region, aligned=False, info_hi=ui & 0xFFFFF800)
        return f, i + 1

    root, used = read_field(0)
    if used != n2:
        raise DsonError(f"parsed {used} of {n2} fields")
    return DsonFile(root=root, revision=rev)


def encode(doc: DsonFile) -> bytes:
    data = bytearray()
    meta1: list[list[int]] = []
    meta2: list[tuple[int, int, int]] = []

    def emit(f: Field, parent_m1: int) -> int:
        """Write field, return number of fields written (self + descendants)."""
        nb = f.name.encode("utf-8") + b"\0"
        if len(nb) > 0x1FF:
            raise DsonError(f"field name too long: {f.name!r}")
        off = len(data)
        data.extend(nb)
        idx2 = len(meta2)
        if f.is_object:
            m1 = len(meta1)
            meta1.append([parent_m1, idx2, len(f.children), 0])
            meta2.append((name_hash(f.name), off, 0))
            info = (f.info_hi & 0x80000000) | (m1 << 11) | (len(nb) << 2) | 1
            meta2[idx2] = (name_hash(f.name), off, _s32(info))
            data.extend(f.extra)
            total = 0
            for c in f.children:
                total += emit(c, m1)
            meta1[m1][3] = total
            return total + 1
        info = (f.info_hi & 0xFFFFF800) | (len(nb) << 2)
        meta2.append((name_hash(f.name), off, _s32(info)))
        if f.aligned:
            data.extend(b"\0" * ((-len(data)) % 4))
        data.extend(f.raw)
        return 1

    if not doc.root.is_object:
        raise DsonError("root must be an object")
    emit(doc.root, -1)
    n1, n2 = len(meta1), len(meta2)
    m1off = 64
    m2off = m1off + 16 * n1
    doff = m2off + 12 * n2
    out = bytearray(HEADER.pack(MAGIC, doc.revision, 64, 0, 16 * n1, n1, m1off, b"\0" * 8, b"\0" * 8,
                                n2, m2off, 0, len(data), doff))
    for e in meta1:
        out += struct.pack("<4i", *e)
    for e in meta2:
        out += struct.pack("<3i", *e)
    out += data
    return bytes(out)


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v >= 1 << 31 else v


# ---- best-effort typed view (read only) ----------------------------------

def _guess(f: Field) -> Any:
    r = f.raw
    if not f.aligned:
        if len(r) == 1:
            return bool(r[0]) if r[0] in (0, 1) else chr(r[0])
        return {"__hex__": r.hex()}
    s = f.as_string()
    if s is not None:
        inner = r[4:-1]
        if is_dson(inner):
            try:
                return {"__dson__": to_python(decode(inner).root)}
            except DsonError:
                pass
        return s
    if len(r) >= 4 and is_dson(r[4:8]) if len(r) >= 8 else False:
        try:
            return {"__dson__": to_python(decode(r[4:]).root)}
        except DsonError:
            pass
    if len(r) == 4:
        i = struct.unpack("<i", r)[0]
        fl = struct.unpack("<f", r)[0]
        if abs(i) > 10_000_000 and math.isfinite(fl) and 1e-6 < abs(fl) < 1e7:
            return fl
        return i
    if len(r) == 8:
        a, b = struct.unpack("<ii", r)
        if a == 1 and len(r) == 8:
            return [b]
        if a in (0, 1) and b in (0, 1):
            return [bool(a), bool(b)]
    if len(r) >= 4:
        n = struct.unpack_from("<i", r)[0]
        if 0 <= n and len(r) == 4 + 4 * n:
            return list(struct.unpack_from(f"<{n}i", r, 4))
        # string vector: n x (int len, bytes) with 4-byte alignment between items
        if 0 <= n < 10000:
            pos, out = 4, []
            try:
                for _ in range(n):
                    pos += (-pos) % 4
                    ln = struct.unpack_from("<i", r, pos)[0]
                    if ln <= 0 or pos + 4 + ln > len(r):
                        raise ValueError
                    out.append(r[pos + 4:pos + 4 + ln - 1].decode("utf-8", "replace"))
                    pos += 4 + ln
                if pos == len(r):
                    return out
            except (ValueError, struct.error):
                pass
    return {"__hex__": r.hex()}


def to_python(f: Field) -> Any:
    if f.is_object:
        out: dict[str, Any] = {}
        for c in f.children:
            key = c.name
            while key in out:
                key += "~"
            out[key] = to_python(c)
        return out
    return _guess(f)


# ---- mod list helpers -----------------------------------------------------

def read_applied_mods(doc: DsonFile) -> list[dict]:
    node = doc.root.get("applied_ugcs_1_0")
    out = []
    for c in (node.children if node and node.is_object else []):
        n, s = c.get("name"), c.get("source")
        out.append({"name": n.as_string() if n else None, "source": s.as_string() if s else None})
    return out


def set_applied_mods(doc: DsonFile, mods: list[dict]) -> None:
    """Replace applied_ugcs_1_0 with mods (list of {name, source}), index 0 first."""
    kids = [Field.obj(str(i), [Field.string("name", m["name"]), Field.string("source", m["source"])])
            for i, m in enumerate(mods)]
    node = doc.root.get("applied_ugcs_1_0")
    if node is not None and node.is_object:
        node.children = kids
        return
    new = Field.obj("applied_ugcs_1_0", kids)
    ch = doc.root.children
    anchor = next((i for i, c in enumerate(ch) if c.name == "persistent_ugcs"), len(ch))
    ch.insert(anchor, new)
