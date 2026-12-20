"""Cross-mod reference validation and automatic repair.

The game asserts or crashes on dangling references between files (seen live:
a quirk naming a missing buff asserts; a damage-over-time entry naming a
missing effect crashes). This checks the effective file set - base game, DLC,
every enabled mod after load order and merges - and returns cleaned copies of
the offending files for the compatibility patch.

Checked: quirk -> buff, trinket -> buff, actor_dot -> effect, loot -> item.
A reference that only a DLC defines is reported (the campaign needs that DLC
on), not removed.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

_EFFECT = re.compile(r'^\s*effect:.*?\.name\s+(?:"([^"]*)"|(\S+))', re.M)
_ITEM = re.compile(r'^\s*inventory_item:.*?\.type\s+"?([^"\s]*)"?.*?\.id\s+"([^"]*)"', re.M)


@dataclass
class Finding:
    kind: str
    file: str
    owner: str
    ref: str
    detail: str
    fixed: bool = False

    def as_dict(self) -> dict:
        return self.__dict__.copy()


@dataclass
class Result:
    findings: list[Finding] = field(default_factory=list)
    fixes: dict[str, bytes] = field(default_factory=dict)  # rel -> cleaned content
    dlc_needed: dict[str, set[str]] = field(default_factory=dict)  # dlc -> owners


def dlc_name(parts: list[str]) -> str:
    """Campaign feature a dlc/ path belongs to: dlc/580100_crimson_court/features/districts/... ->
    districts; dlc/702540_shieldbreaker/... -> shieldbreaker (names match the save's dlc list)."""
    if len(parts) > 3 and parts[2] == "features":
        return parts[3]
    return parts[1].split("_", 1)[1] if len(parts) > 1 and "_" in parts[1] else parts[1]


def vanilla_files(game: Path, tops: set[str], everything: bool = False) -> dict[str, tuple[Path, str]]:
    """virtual path -> (file, origin 'base' or 'dlc:<name>'); only validated patterns unless everything."""
    want = (".effects.darkest", ".buffs.json", "quirk_library.json", ".entries.trinkets.json",
            ".actor_dot.json", ".inventory.items.darkest", ".loot.json", ".plot_quests.json",
            ".monster_brains.json", ".info.darkest")
    out: dict[str, tuple[Path, str]] = {}
    # first found wins: the base game, then DLC folders, the multiplayer arena (its own mode) last
    roots = [game / t for t in sorted(tops) if t != "dlc"]
    if (game / "dlc").is_dir():
        roots += sorted((d for d in (game / "dlc").iterdir() if d.is_dir()), key=lambda d: ("arena" in d.name, d.name))
    for base in roots:
        if not base.is_dir():
            continue
        for dirpath, _d, files in os.walk(base):
            for fn in files:
                low = fn.lower()
                if not everything and not low.endswith(want):
                    continue
                parts = [p.lower() for p in Path(dirpath).relative_to(game).parts] + [low]
                if parts[0] == "dlc":
                    j = 2
                    if len(parts) > 4 and parts[2] == "features":
                        j = 4
                    out.setdefault("/".join(parts[j:]), (Path(dirpath) / fn, "dlc:" + dlc_name(parts)))
                else:
                    out.setdefault("/".join(parts), (Path(dirpath) / fn, "base"))
    return out


def _json(b: bytes):
    try:
        return json.loads(b.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


def _text(b: bytes) -> str:
    try:
        return b.decode("utf-8-sig")
    except UnicodeDecodeError:
        return b.decode("latin-1")


def run(effective: dict[str, tuple[Callable[[], bytes], str]],
        features: set[str] | None = None, dungeons: dict[str, set[str]] | None = None) -> Result:
    """effective: rel -> (reader, origin). origin is 'base', 'dlc:<feature>' or a mod label.
    features: DLC features every target campaign has on; None = assume all on. A reference
    that only a feature outside this set defines counts as missing (the game asserts)."""
    res = Result()
    effects: dict[str, str] = {}
    buffs: dict[str, str] = {}
    items: dict[tuple[str, str], str] = {}
    cache: dict[str, bytes] = {}

    def data(rel: str) -> bytes:
        if rel not in cache:
            cache[rel] = effective[rel][0]()
        return cache[rel]

    for rel, (_r, origin) in effective.items():
        if rel.endswith(".effects.darkest"):
            for m in _EFFECT.finditer(_text(data(rel))):
                effects.setdefault(m.group(1) if m.group(1) is not None else m.group(2), origin)
        elif rel.endswith(".buffs.json"):
            j = _json(data(rel))
            for b in (j or {}).get("buffs", []) if isinstance(j, dict) else []:
                if isinstance(b, dict) and "id" in b:
                    buffs.setdefault(b["id"], origin)
        elif rel.endswith(".inventory.items.darkest"):
            for m in _ITEM.finditer(_text(data(rel))):
                items.setdefault((m.group(1), m.group(2)), origin)
        elif rel.endswith(".entries.trinkets.json"):
            j = _json(data(rel))
            for t in (j or {}).get("entries", []) if isinstance(j, dict) else []:
                if isinstance(t, dict) and "id" in t:
                    items.setdefault(("trinket", t["id"]), origin)

    def missing(defs: dict, key, owner: str, kind: str, rel: str) -> bool:
        org = defs.get(key)
        if org is None:
            return True
        if org.startswith("dlc:") and features is not None and org[4:] not in features:
            return True
        if org.startswith("dlc:") and not owner.startswith(("base", "dlc:")):
            res.dlc_needed.setdefault(org[4:], set()).add(owner)
        return False

    all_text = None

    for rel, (_r, owner) in sorted(effective.items()):
        if owner == "base" or owner.startswith("dlc:"):
            continue  # vanilla is the reference, not the patient
        changed = False
        if rel.endswith("quirk_library.json") or rel.endswith(".entries.trinkets.json"):
            j = _json(data(rel))
            key = "quirks" if rel.endswith("quirk_library.json") else "entries"
            for q in (j or {}).get(key, []) if isinstance(j, dict) else []:
                if not isinstance(q, dict) or not isinstance(q.get("buffs"), list):
                    continue
                keep = []
                for b in q["buffs"]:
                    if isinstance(b, str) and missing(buffs, b, owner, "buff", rel):
                        res.findings.append(Finding("missing_buff", rel, owner, b,
                                                    f"{'quirk' if key == 'quirks' else 'trinket'} {q.get('id')} names buff {b} that no file defines", True))
                        changed = True
                    else:
                        keep.append(b)
                q["buffs"] = keep
        elif rel.endswith(".actor_dot.json"):
            j = _json(data(rel))
            entries = (j or {}).get("entries") if isinstance(j, dict) else None
            if isinstance(entries, list):
                new_entries = []
                for e in entries:
                    if not isinstance(e, dict):
                        new_entries.append(e)
                        continue
                    remaining = 0
                    entry_changed = False
                    els = e.get("duration_elements")
                    for el in els if isinstance(els, list) else []:
                        if not isinstance(el, dict):
                            continue
                        for lst in ("increment_effects", "completion_effects"):
                            vals = el.get(lst)
                            if not isinstance(vals, list):
                                continue
                            ok = []
                            for name in vals:
                                if isinstance(name, str) and missing(effects, name, owner, "effect", rel):
                                    res.findings.append(Finding("missing_effect", rel, owner, name,
                                                                f"dot {e.get('id')} names effect {name!r} that no file defines (crashes the game)", True))
                                    changed = entry_changed = True
                                else:
                                    ok.append(name)
                            el[lst] = ok
                            remaining += len(ok)
                    if remaining == 0 and entry_changed:
                        if all_text is None:
                            all_text = "\n".join(_text(data(r)) for r in effective
                                                 if r != rel and r.endswith((".darkest", ".json")))
                        if not re.search(rf"(?<![\w]){re.escape(str(e.get('id')))}(?![\w])", all_text):
                            res.findings.append(Finding("dropped_dot", rel, owner, str(e.get("id")),
                                                        "dot had no valid effects left and nothing uses it; removed", True))
                            continue
                    new_entries.append(e)
                j["entries"] = new_entries
        elif rel.endswith(".loot.json"):
            j = _json(data(rel))
            for t in (j or {}).get("loot_tables", []) if isinstance(j, dict) else []:
                if not isinstance(t, dict) or not isinstance(t.get("entries"), list):
                    continue
                keep = []
                for en in t["entries"]:
                    d = en.get("data") if isinstance(en, dict) else None
                    if isinstance(en, dict) and en.get("type") == "item" and isinstance(d, dict) and d.get("id"):
                        k = (d.get("type", ""), d["id"])
                        if missing(items, k, owner, "item", rel):
                            res.findings.append(Finding("missing_item", rel, owner, f"{k[0]}-{k[1]}",
                                                        f"loot table {t.get('id')} drops item {k[0]}/{k[1]} that no file defines", True))
                            changed = True
                            continue
                    keep.append(en)
                if not keep and t["entries"]:
                    keep = [{"type": "nothing", "chances": 1, "data": {}}]
                t["entries"] = keep
        if changed:
            res.fixes[rel] = (json.dumps(j, indent=4, ensure_ascii=False) + "\n").encode("utf-8")
    if dungeons is not None:
        _plot_quests(effective, data, features, dungeons, res)
    _monster_brains(effective, data, res)
    return res


_BRAIN = re.compile(r'^\s*brain:\s*\.id\s+"?([\w\-]+)', re.M)


def _monster_brains(effective, data, res: "Result") -> None:
    """A monster whose AI brain no file defines asserts ('No monster brain class with id') when it
    spawns. Usually an add-on installed without its base mod: reported, not removed."""
    brains: set[str] = set()
    readable = False
    for rel in effective:
        if rel.endswith(".monster_brains.json"):
            j = _json(data(rel))
            if isinstance(j, dict):
                readable = True
                brains |= {b.get("id") for b in j.get("monster_brains", []) if isinstance(b, dict)}
    if not readable:
        return
    for rel, (_r, origin) in effective.items():
        if rel.startswith("monsters/") and rel.endswith(".info.darkest"):
            for b in _BRAIN.findall(_text(data(rel))):
                if b not in brains:
                    res.findings.append(Finding("missing_brain", rel, origin, b,
                                                f"monster uses AI brain {b!r} that no installed file defines; the game "
                                                "asserts when it spawns. Install the mod this one builds on, or exclude it",
                                                False))


def _dungeon_ok(origins: set[str] | None, features: set[str] | None) -> bool:
    if not origins:
        return False
    return any(not o.startswith("dlc:") or features is None or o[4:] in features for o in origins)


def _plot_quests(effective, data, features, dungeons, res: Result) -> None:
    """A plot quest in a dungeon the campaign does not have destroys the campaign while it is
    created or loaded (seen live: crash in roster setup). Drop such quests and any quest that
    depends on a dropped one."""
    files = {rel: _json(data(rel)) for rel, (_r, o) in effective.items()
             if rel.endswith(".plot_quests.json") and not (o == "base" or o.startswith("dlc:"))}
    gone: set[str] = set()
    for _round in range(5):
        before = len(gone)
        for rel, j in files.items():
            for q in (j or {}).get("plot_quests", []) if isinstance(j, dict) else []:
                if not isinstance(q, dict) or q.get("id") in gone:
                    continue
                d = (q.get("quest") or {}).get("dungeon")
                dep = q.get("plot_quest_dependency")
                why = None
                if d and not _dungeon_ok(dungeons.get(d), features):
                    why = f"plot quest {q.get('id')} is set in dungeon {d}, which this campaign setup does not have"
                elif dep and dep in gone:
                    why = f"plot quest {q.get('id')} depends on removed quest {dep}"
                if why:
                    gone.add(q.get("id"))
                    res.findings.append(Finding("plot_quest_unavailable", rel, effective[rel][1], str(q.get("id")), why, True))
        if len(gone) == before:
            break
    for rel, j in files.items():
        if not isinstance(j, dict):
            continue
        qs = j.get("plot_quests", [])
        keep = [q for q in qs if not (isinstance(q, dict) and q.get("id") in gone)]
        if len(keep) != len(qs):
            j["plot_quests"] = keep
            res.fixes[rel] = (json.dumps(j, indent=4, ensure_ascii=False) + "\n").encode("utf-8")
