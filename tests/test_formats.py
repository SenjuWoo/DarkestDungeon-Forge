import json

from ddforge import dson, loc2, merge, validate


def test_dson_roundtrip_and_mods():
    root = dson.Field.obj("base_root", [
        dson.Field.int32("version", 1),
        dson.Field.string("estatename", "Hamlet"),
        dson.Field.boolean("inraid", False),
        dson.Field.obj("persistent_ugcs", []),
    ])
    doc = dson.DsonFile(root=root)
    data = dson.encode(doc)
    assert dson.is_dson(data)
    back = dson.decode(data)
    assert dson.encode(back) == data
    mods = [{"name": "123", "source": "Steam"}, {"name": "My Mod", "source": "mod_local_source"}]
    dson.set_applied_mods(back, mods)
    again = dson.decode(dson.encode(back))
    assert dson.read_applied_mods(again) == mods
    assert dson.to_python(again.root)["estatename"] == "Hamlet"


def test_loc2_compile_decode():
    rows = loc2.parse_string_tables([
        b'<?xml version="1.0"?><root><language id="english">'
        b'<entry id="a"><![CDATA[Alpha]]></entry><entry id="b"><![CDATA[x]]></entry>'
        b'<entry id="b"><![CDATA[y]]></entry><entry id="e"></entry></language></root>'])
    L = loc2.decode(loc2.compile_rows(rows["english"]))
    assert L.texts(loc2.string_hash("a")) == ["Alpha"]
    assert L.texts(loc2.string_hash("b")) == ["x", "y"]
    assert loc2.encode(L) == loc2.compile_rows(rows["english"])


def test_loc2_merge_high_wins():
    lo = loc2.compile_rows([("k", "low"), ("only_low", "1")])
    hi = loc2.compile_rows([("k", "high")])
    m = loc2.decode(loc2.merge([lo, hi]))
    assert m.texts(loc2.string_hash("k")) == ["high"]
    assert m.texts(loc2.string_hash("only_low")) == ["1"]


def test_json_record_merge_keeps_top_and_adds_missing():
    lo = json.dumps({"buffs": [{"id": "a", "amount": 1}, {"id": "b", "amount": 1}]}).encode()
    hi = json.dumps({"buffs": [{"id": "a", "amount": 9}, {"id": "c", "amount": 3}]}).encode()
    out = json.loads(merge.merge_files("shared/buffs/x.buffs.json", [lo, hi]))
    by = {b["id"]: b["amount"] for b in out["buffs"]}
    assert by == {"a": 9, "b": 1, "c": 3}


def test_darkest_effects_merge():
    lo = b'effect: .name "A" .target "target" .chance 100%\neffect: .name "B" .target "target"\n'
    hi = b'effect: .name "A" .target "performer" .chance 50%\n'
    out = merge.merge_files("effects/x.effects.darkest", [lo, hi]).decode()
    assert '.name "B"' in out and '"performer"' in out and out.count('.name "A"') == 1


def _eff(files):
    return {rel: ((lambda d=data: d), origin) for rel, (data, origin) in files.items()}


def test_validate_strips_dangling_refs_and_respects_dlc():
    files = {
        "shared/buffs/base.buffs.json": (json.dumps({"buffs": [{"id": "OK"}]}).encode(), "base"),
        "shared/buffs/cc.buffs.json": (json.dumps({"buffs": [{"id": "CCBUFF"}]}).encode(), "dlc:crimson_court"),
        "trinkets/m.entries.trinkets.json": (json.dumps({"entries": [
            {"id": "t", "buffs": ["OK", "GONE", "CCBUFF"]}]}).encode(), "Mod T"),
        "raid/actor_dot/m.actor_dot.json": (json.dumps({"entries": [{"id": "d", "duration_elements": [
            {"increment_effects": ["nope"], "completion_effects": []}]}]}).encode(), "Mod D"),
        "loot/m.loot.json": (json.dumps({"loot_tables": [{"id": "L", "entries": [
            {"type": "item", "chances": 1, "data": {"type": "estate", "id": "the_blood"}}]}]}).encode(), "Mod L"),
    }
    res = validate.run(_eff(files), features={"musketeer"})
    t = json.loads(res.fixes["trinkets/m.entries.trinkets.json"])
    assert t["entries"][0]["buffs"] == ["OK"]
    assert json.loads(res.fixes["raid/actor_dot/m.actor_dot.json"])["entries"] == []
    loot = json.loads(res.fixes["loot/m.loot.json"])["loot_tables"][0]["entries"]
    assert loot == [{"type": "nothing", "chances": 1, "data": {}}]
    keep = validate.run(_eff(files), features=None)
    assert json.loads(keep.fixes["trinkets/m.entries.trinkets.json"])["entries"][0]["buffs"] == ["OK", "CCBUFF"]


def test_plot_quest_in_missing_dungeon_is_dropped_with_dependents():
    pq = {"plot_quests": [
        {"id": "q1", "quest": {"dungeon": "courtyard"}},
        {"id": "q2", "plot_quest_dependency": "q1", "quest": {"dungeon": "crypts"}},
        {"id": "q3", "quest": {"dungeon": "crypts"}}]}
    eff = _eff({"campaign/quest/m.quest.plot_quests.json": (json.dumps(pq).encode(), "Mod Q")})
    dungeons = {"crypts": {"base"}, "courtyard": {"dlc:crimson_court"}}
    res = validate.run(eff, features={"musketeer"}, dungeons=dungeons)
    kept = json.loads(res.fixes["campaign/quest/m.quest.plot_quests.json"])["plot_quests"]
    assert [q["id"] for q in kept] == ["q3"]
    ok = validate.run(eff, features={"crimson_court"}, dungeons=dungeons)
    assert "campaign/quest/m.quest.plot_quests.json" not in ok.fixes


def test_hero_id_swap():
    from ddforge.cli import _swap
    assert _swap("crusader_weapon_0 combat_skill_name_crusader_smite crusader.info", "crusader", "paladin") == \
        "paladin_weapon_0 combat_skill_name_paladin_smite paladin.info"
    assert _swap("crusaders", "crusader", "paladin") == "crusaders"


def test_missing_monster_brain_is_reported_not_removed():
    from ddforge import validate
    eff = {"raid/ai/base.monster_brains.json": (lambda: b'{"monster_brains":[{"id":"cultist_b"}]}', "base"),
           "monsters/x/x_A/x_A.info.darkest": (lambda: b'brain: .id bakekujira\n', "AddOn")}
    r = validate.run(eff)
    assert [(f.kind, f.ref, f.fixed) for f in r.findings] == [("missing_brain", "bakekujira", False)]
    assert not r.fixes


def test_arena_dlc_files_are_not_campaign_files():
    from ddforge.mods import virtual_path
    tops = {"heroes", "dlc"}
    assert virtual_path(["dlc", "1117860_arena_mp", "heroes", "crusader", "anim", "x.atlas"], tops) is None
    assert virtual_path(["dlc", "580100_crimson_court", "features", "flagellant", "heroes", "flagellant", "x.png"],
                        tops) == "heroes/flagellant/x.png"
