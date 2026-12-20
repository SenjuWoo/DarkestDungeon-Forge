"""Record-level merges for files the game would otherwise replace whole.

When two mods ship the same path the game loads one file and hides the other.
For registry-style formats the hidden file's records can be restored by a
merged copy placed in a higher-priority patch mod:

  *.loc2              union by string-id hash (loc2.merge)
  *.json              arrays of records merged by id/name/key (+level/difficulty/dungeon)
  *.effects.darkest   records merged by .name
  *.colours.darkest   records merged by .id
  *.mash.darkest      encounter lines: each distinct line kept as often as the file that
                      repeats it most (weights stay, every mod's new monsters can spawn)

Every merge takes inputs ordered low -> high priority; the higher one wins a
shared key. A merge raises MergeError when it cannot prove a clean result;
the caller then falls back to whole-file priority.
"""
from __future__ import annotations

import json
import re
from typing import Any

from . import loc2

KEY_FIELDS = ("id", "name", "key")
SUB_KEYS = ("level", "difficulty", "dungeon")
DARKEST_MERGE = {".effects.darkest": "name", ".colours.darkest": "id"}
NEVER_MERGE = (".info.darkest", ".art.darkest", ".layout.darkest", "modfiles.txt")


class MergeError(ValueError):
    pass


def kind_for(rel: str) -> str | None:
    if rel.endswith(NEVER_MERGE):
        return None
    if rel.endswith(".loc2"):
        return "loc2"
    if rel.endswith(".mash.darkest"):
        return "mash"
    if rel.endswith(".json"):
        return "json"
    for ext in DARKEST_MERGE:
        if rel.endswith(ext):
            return "darkest"
    return None


def merge_files(rel: str, blobs_low_to_high: list[bytes]) -> bytes:
    k = kind_for(rel)
    if k == "loc2":
        try:
            return loc2.merge(blobs_low_to_high)
        except loc2.Loc2Error as e:
            raise MergeError(str(e)) from e
    if k == "json":
        return merge_json(blobs_low_to_high)
    if k == "mash":
        return merge_mash(blobs_low_to_high)
    if k == "darkest":
        field = next(v for ext, v in DARKEST_MERGE.items() if rel.endswith(ext))
        return merge_darkest(blobs_low_to_high, field)
    raise MergeError(f"no merge rule for {rel}")


# ---- JSON -----------------------------------------------------------------

def _load(b: bytes) -> Any:
    try:
        return json.loads(b.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise MergeError(f"invalid JSON: {e}") from e


def _record_key(rec: Any, fields: tuple[str, ...]) -> tuple | None:
    if not isinstance(rec, dict):
        return None
    vals = tuple(json.dumps(rec.get(f), sort_keys=True) for f in fields)
    return vals if any(f in rec for f in fields[:1]) else None


def _key_fields(lists: list[list]) -> tuple[str, ...] | None:
    """Key for record arrays: the first of id/name/key that every record has,
    extended by level/difficulty/dungeon when present (loot tables, camping skills)."""
    recs = [r for lst in lists for r in lst]
    if not recs or not all(isinstance(r, dict) for r in recs):
        return None
    for kf in KEY_FIELDS:
        if all(kf in r for r in recs):
            return (kf,) + tuple(s for s in SUB_KEYS if any(s in r for r in recs))
    return None


def _merge_value(values: list[Any]) -> Any:
    """values low -> high priority."""
    top = values[-1]
    if all(isinstance(v, dict) for v in values):
        out: dict = {}
        for v in values:
            for k in v:
                if k not in out:
                    out[k] = None
        for k in list(out):
            vs = [v[k] for v in values if k in v]
            out[k] = _merge_value(vs)
        return out
    if all(isinstance(v, list) for v in values):
        if all(all(not isinstance(x, (dict, list)) for x in v) for v in values):
            if all(len(set(map(json.dumps, v))) == len(v) for v in values):  # set-like lists only
                seen, out = set(), []
                for v in values:
                    for x in v:
                        s = json.dumps(x, sort_keys=True)
                        if s not in seen:
                            seen.add(s)
                            out.append(x)
                return out
            return top
        fields = _key_fields(values)
        if fields is None:
            return top
        # The top file is kept exactly (its order and any in-file duplicates); records
        # from lower files are added only when no higher file defines their key.
        out = list(top)
        claimed = {_record_key(r, fields) for r in top}
        extra: list[list] = []
        for v in reversed(values[:-1]):  # next-highest first
            add = [r for r in v if _record_key(r, fields) not in claimed]
            claimed |= {_record_key(r, fields) for r in v}
            extra.append(add)
        for add in reversed(extra):  # lowest first, like load order
            out.extend(add)
        return out
    return top


def merge_json(blobs: list[bytes]) -> bytes:
    docs = [_load(b) for b in blobs]
    if not all(isinstance(d, dict) for d in docs):
        raise MergeError("top level is not an object")
    return (json.dumps(_merge_value(docs), indent=4, ensure_ascii=False) + "\n").encode("utf-8")


# ---- .darkest line records -------------------------------------------------

_REC = re.compile(r"^\s*([A-Za-z_][\w]*)\s*:(.*)$")


def _darkest_key(line: str, field: str) -> tuple[str, str] | None:
    m = _REC.match(line)
    if not m:
        return None
    km = re.search(rf"\.{field}\s+(\"[^\"]*\"|\S+)", m.group(2))
    return (m.group(1), km.group(1).strip('"')) if km else None


def merge_darkest(blobs: list[bytes], field: str) -> bytes:
    texts = []
    for b in blobs:
        try:
            texts.append(b.decode("utf-8-sig"))
        except UnicodeDecodeError:
            texts.append(b.decode("latin-1"))
    order: list[tuple] = []
    recs: dict[tuple, str] = {}
    for t in texts:
        cur: tuple | None = None
        for line in t.splitlines():
            s = line.strip()
            if not s or s.startswith("//"):
                continue
            if _REC.match(line):
                k = _darkest_key(line, field)
                if k is None:
                    raise MergeError(f"record without .{field}: {line[:60]!r}")
                if k not in recs:
                    order.append(k)
                recs[k] = line.rstrip()
                cur = k
            elif cur is not None and s.startswith("."):
                recs[cur] += "\n" + line.rstrip()  # continuation of a multi-line record
            else:
                raise MergeError(f"unrecognised line: {line[:60]!r}")
    if not recs:
        raise MergeError("no records found")
    return ("// merged by ddforge (record union, higher priority wins)\n" + "\n".join(recs[k] for k in order) + "\n").encode("utf-8")


_MASH = re.compile(r"^\s*[a-z_]+:\s*\.")


def merge_mash(blobs: list[bytes]) -> bytes:
    """Dungeon encounter tables (hall:/room:/boss:/... lines). Multiset union: a line appears as
    many times as in the file that has it most, in first-seen order."""
    order: list[str] = []
    most: dict[str, int] = {}
    for b in blobs:
        try:
            t = b.decode("utf-8-sig")
        except UnicodeDecodeError:
            t = b.decode("latin-1")
        count: dict[str, int] = {}
        for line in t.splitlines():
            s = " ".join(line.split())
            if not s or s.startswith("//"):
                continue
            if not _MASH.match(s):
                raise MergeError(f"unrecognised mash line: {line[:60]!r}")
            count[s] = count.get(s, 0) + 1
            if s not in most and count[s] == 1:
                order.append(s)
                most[s] = 0
        for k, n in count.items():
            most[k] = max(most.get(k, 0), n)
    if not order:
        raise MergeError("no encounter lines")
    out = [ln for k in order for ln in [k] * most[k]]
    return ("\n".join(out) + "\n").encode("utf-8")
