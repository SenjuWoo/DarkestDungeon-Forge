"""Darkest Dungeon compiled localization (.loc2) codec and merger.

Layout (little-endian uint32), reverse-engineered from shipped files:
  0x000  sec2_off, sec3_off, blob_off
  0x00C  512 buckets of (entry_file_offset, entry_count); bucket = hash >> 23
  0x100C entries sorted by hash: (hash, sec2_index, sec2_count)
  sec2   groups: (sec3_index, sec3_count)
  sec3   strings: (blob_offset, byte_len incl. NUL, flags)
  blob   NUL-terminated UTF-8 strings

The game stores only the hash of each string id, so a merge works on hashes:
records from higher-priority files replace lower ones with the same hash.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

BUCKETS = 512
TABLE_OFF = 12 + BUCKETS * 8  # 0x100C


class Loc2Error(ValueError):
    pass


# group = list of (text_bytes_without_nul, flags); entry = list of groups
Entry = list[list[tuple[bytes, int]]]


@dataclass
class Loc2:
    entries: dict[int, Entry]

    def __len__(self) -> int:
        return len(self.entries)

    def texts(self, h: int) -> list[str]:
        return [t.decode("utf-8", "replace") for g in self.entries.get(h, []) for t, _ in g]


def decode(data: bytes) -> Loc2:
    if len(data) < TABLE_OFF:
        raise Loc2Error("file too small for a loc2 table")
    s2, s3, blob = struct.unpack_from("<3I", data, 0)
    if not (TABLE_OFF <= s2 <= s3 <= blob <= len(data)) or (s2 - TABLE_OFF) % 12 or (s3 - s2) % 8 or (blob - s3) % 12:
        raise Loc2Error("bad loc2 section offsets")
    sec2 = [struct.unpack_from("<2I", data, s2 + 8 * i) for i in range((s3 - s2) // 8)]
    sec3 = [struct.unpack_from("<3I", data, s3 + 12 * i) for i in range((blob - s3) // 12)]
    entries: dict[int, Entry] = {}
    for i in range((s2 - TABLE_OFF) // 12):
        h, gi, gn = struct.unpack_from("<3I", data, TABLE_OFF + 12 * i)
        groups: Entry = []
        for a, n in sec2[gi:gi + gn]:
            g = []
            for off, ln, fl in sec3[a:a + n]:
                raw = data[blob + off:blob + off + ln]
                g.append((raw[:-1] if raw.endswith(b"\0") else raw, fl))
            groups.append(g)
        if h in entries:  # duplicate hash inside one file: keep the first, like keyed lookup
            continue
        entries[h] = groups
    return Loc2(entries)


def encode(loc: Loc2) -> bytes:
    hashes = sorted(loc.entries)
    ent, sec2, sec3, blob = bytearray(), bytearray(), bytearray(), bytearray()
    buckets = [[0, 0] for _ in range(BUCKETS)]
    n2 = n3 = 0
    for k, h in enumerate(hashes):
        groups = loc.entries[h]
        b = (h >> 23) & (BUCKETS - 1)
        if buckets[b][1] == 0:
            buckets[b][0] = TABLE_OFF + 12 * k
        buckets[b][1] += 1
        ent += struct.pack("<3I", h, n2, len(groups))
        for g in groups:
            sec2 += struct.pack("<2I", n3, len(g))
            n2 += 1
            for text, fl in g:
                sec3 += struct.pack("<3I", len(blob), len(text) + 1, fl)
                blob += text + b"\0"
                n3 += 1
    s2 = TABLE_OFF + len(ent)
    s3 = s2 + len(sec2)
    bo = s3 + len(sec3)
    out = bytearray(struct.pack("<3I", s2, s3, bo))
    for off, cnt in buckets:
        out += struct.pack("<2I", off if cnt else 0, cnt)
    return bytes(out + ent + sec2 + sec3 + blob)


def merge(files_low_to_high: list[bytes]) -> bytes:
    """Union of entries; later (higher priority) files win on equal hashes."""
    merged: dict[int, Entry] = {}
    for data in files_low_to_high:
        merged.update(decode(data).entries)
    return encode(Loc2(merged))


def string_hash(sid: str) -> int:
    h = 0
    for b in sid.encode("utf-8"):
        h = (h * 53 + b) & 0xFFFFFFFF
    return h


def parse_string_tables(xml_blobs: list[bytes]) -> dict[str, list[tuple[str, str]]]:
    """string_table.xml contents -> {language: [(id, text), ...]} in file order."""
    import xml.etree.ElementTree as ET
    out: dict[str, list[tuple[str, str]]] = {}
    for blob in xml_blobs:
        root = ET.fromstring(blob)
        crlf = b"\r\n" in blob  # XML parsing folds CRLF to LF; the game's compiler keeps the bytes
        for lang in root.iter("language"):
            rows = out.setdefault(lang.get("id", "english"), [])
            for e in lang.iter("entry"):
                t = e.text or ""
                rows.append((e.get("id", ""), t.replace("\n", "\r\n") if crlf else t))
    return out


def compile_rows(rows: list[tuple[str, str]]) -> bytes:
    """One language's (id, text) rows -> .loc2 bytes. Repeated ids become variants of one entry,
    as the game's own compiler does (random pick lines such as barks)."""
    entries: dict[int, Entry] = {}
    for sid, text in rows:
        data = text.encode("utf-8")
        # flag 256 = single-line text, 0 = text with line breaks (or empty): matches the game's
        # compiler on 13329 of 13330 vanilla english strings
        entries.setdefault(string_hash(sid), [[]])[0].append((data, 256 if data and b"\n" not in data else 0))
    return encode(Loc2(entries))
