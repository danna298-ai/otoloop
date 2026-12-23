"""書き間違いの検査(check.py)と JSON Schema(schema.py)"""
import ast
import copy
import inspect
import io
import json

import pytest

from otoloop import engine, example_path, list_examples, load_spec
from otoloop.check import SHOW_SAME, check, check_text, format_problems
from otoloop.cli import main
from otoloop.schema import INSTRUMENT_PARAMS, KINDS, TEXTURE_PARAMS, json_schema


def song():
    return {
        "bpm": 120, "bars": 2, "seed": 1,
        "progression": [{"bass": "C2", "notes": ["C4", "E4", "G4"]}, {"bass": "G1", "notes": ["B3", "D4", "G4"]}],
        "tracks": [
            {"name": "pad", "instrument": "pad", "source": "progression", "style": "sustain", "volume": 0.4},
            {"name": "bass", "instrument": "bass", "source": "progression", "style": "root", "pattern": [[0, 2, 0.8]]},
            {"name": "bell", "instrument": "bell", "notes": [[6, 2, "E5", 0.5]]},
            {"name": "kick", "instrument": "kick", "pattern_steps": "x...x...x...x..."},
        ],
        "textures": [{"type": "vinyl", "volume": 0.03}],
    }


def form():
    return {
        "bpm": 120,
        "sections": {"A": {"bars": 2, "progression": [{"notes": ["C4", "E4"]}, {"notes": ["D4", "F4"]}]},
                     "B": {"bars": 1, "progression": [{"notes": ["G3", "B3"]}]}},
        "form": ["A", "B", {"section": "A", "mute": ["kick"]}],
        "tracks": [
            {"name": "pad", "instrument": "pad", "source": "progression"},
            {"name": "lead", "instrument": "bell", "section_notes": {"B": [[0, 1, "G5", 0.6]]}},
            {"name": "kick", "instrument": "kick", "pattern_steps": "x...x...", "play_in": ["A"]},
        ],
    }


def sfx():
    return {"type": "sfx", "duration": 1.0, "events": [
        {"name": "beep", "instrument": "tone", "at": 0, "length": 0.2, "pitch": "C5"}, {"instrument": "click", "at": 0.5}]}


def errors(spec):
    return {p["path"]: p["message"] for p in check(spec) if p["level"] == "error"}


def edit(spec, path, value):
    """spec の path(キーの並び)を value にする。value が ... なら消す"""
    *head, last = path
    x = spec
    for k in head:
        x = x[k]
    if value is ...:
        del x[last]
    else:
        x[last] = value
    return spec


@pytest.mark.parametrize("name", list_examples())
def test_examples_pass(name):
    spec = load_spec(example_path(name))
    before = copy.deepcopy(spec)
    assert errors(spec) == {}
    assert [p["path"] for p in check(spec) if p["code"] == "ignored"] == []  # 書いたのに効かない項目が無い
    assert spec == before  # 調べるだけで、指示書は変えない


@pytest.mark.parametrize("make", [song, form, sfx])
def test_clean_spec_has_no_problems(make):
    assert check(make()) == []


@pytest.mark.parametrize("make, path, value, where, says", [
    # 項目名の誤字
    (song, ("tracks", 1, "volum"), 0.4, "tracks[1].volum", "「volume」の書き間違い"),
    (song, ("txtures",), [], "txtures", "「textures」の書き間違い"),
    (song, ("tracks", 0, "params"), {"cutof": 900}, "tracks[0].params.cutof", "「cutoff」の書き間違い"),
    (song, ("master",), {"target_luf": -18}, "master.target_luf", "「target_lufs」の書き間違い"),
    # ほかの楽器の項目・書けない場所の項目
    (song, ("tracks", 3, "params"), {"ring": 2}, "tracks[3].params.ring", "使える項目: cutoff, decay"),
    (song, ("tracks", 2, "pattern_steps"), "x...", "tracks[2].pattern_steps", "bell では使えません"),
    (song, ("tracks", 0, "play_in"), ["A"], "tracks[0].play_in", "sections と form"),
    # 選べない値
    (song, ("tracks", 1, "style"), "roots", "tracks[1].style", "「root」の書き間違い"),
    (song, ("tracks", 0, "instrument"), "violin", "tracks[0].instrument", "使えるもの: pad"),
    (song, ("textures", 0, "type"), "vinil", "textures[0].type", "「vinyl」の書き間違い"),
    (song, ("type",), "bgm", "type", "ループ曲なら type を書かない"),
    # 音を1つも書いていないトラック
    (song, ("tracks", 0, "source"), ..., "tracks[0]", 'source: "progression" も要ります'),
    (song, ("tracks", 2, "notes"), ..., "tracks[2]", "音が1つも書かれていません"),
    (song, ("tracks", 2, "notes"), [], "tracks[2]", "音が1つも書かれていません"),
    (song, ("tracks", 3, "pattern_steps"), ..., "tracks[3]", "音が1つも書かれていません"),
    (form, ("tracks", 1, "section_notes"), {}, "tracks[1]", "section_notes"),
    # 型・範囲
    (song, ("tracks", 0, "volume"), "0.4", "tracks[0].volume", "引用符を外して 0.4"),
    (song, ("bpm",), "120", "bpm", "引用符を外して 120"),
    (song, ("bars",), 2.0, "bars", "2 と書いて"),
    (song, ("tracks", 0, "mute"), "false", "tracks[0].mute", "引用符を外して false"),
    (song, ("tracks", 0, "pan"), -1.5, "tracks[0].pan", "-1 以上・1 以下"),
    (song, ("bpm",), 0, "bpm", "0 より大きく"),
    (song, ("bpm",), float("nan"), "bpm", "数値"),
    (song, ("tracks", 0, "volume"), True, "tracks[0].volume", "数値"),
    # 音名・音符・ドラム譜
    (song, ("tracks", 2, "notes", 0, 2), "H4", "tracks[2].notes[0][2]", "音名として読めません"),
    (song, ("tracks", 2, "notes", 0, 2), ["E5", "Xb"], "tracks[2].notes[0][2][1]", "音名として読めません"),
    (song, ("progression", 1, "notes", 0), "ド4", "progression[1].notes[0]", "音名として読めません"),
    (song, ("tracks", 2, "notes", 0), [6, 2, "E5"], "tracks[2].notes[0]", "4 個"),
    (song, ("tracks", 3, "pattern_steps"), "x-x-", "tracks[3].pattern_steps", "ドラム譜"),
    (sfx, ("events", 0, "pitch"), "C", "events[0].pitch", "音名として読めません"),
    # 項目どうしの関係
    (song, ("bars",), 4, "progression", "bars(4)と一致しません"),
    (song, ("intro_bars",), 2, "bars", "bars(2)未満"),
    (song, ("progression",), ..., "tracks[0].source", "progression がありません"),
    (song, ("tracks", 1, "pattern"), ..., "tracks[1]", "pattern"),
    (song, ("tracks", 0, "duck"), {"by": "kik"}, "tracks[0].duck.by", "「kick」の書き間違い"),
    (song, ("tracks", 1, "name"), "pad", "tracks[1].name", "重なっています"),
    (song, ("tracks", 2, "scatter"), {"range": ["C6", "C5"]}, "tracks[2].scatter.range", "[低い音, 高い音]"),
    (song, ("tracks", 2, "bars"), [2, 1], "tracks[2].bars", "より後"),
    (form, ("form", 1), "C", "form[1]", "区間「C」がありません"),
    (form, ("form", 2, "mute"), ["kik"], "form[2].mute[0]", "「kick」の書き間違い"),
    (form, ("form", 2, "once"), True, "form[2].once", "先頭"),
    (form, ("form", 0), {"section": "A", "ending": True}, "form[1]", "ending"),
    (form, ("sections", "B", "bars"), 2, "sections.B.progression", "bars(2)と一致しません"),
    (form, ("tracks", 1, "section_notes", "B", 0, 0), 4, "tracks[1].section_notes.B[0]", "この区間の長さ(4 拍)"),
    (form, ("tracks", 2, "play_in"), ["D"], "tracks[2].play_in[0]", "区間「D」がありません"),
    (form, ("tracks", 0, "bars"), [1, 2], "tracks[0].bars", "play_in"),
    (form, ("intro_bars",), 1, "intro_bars", '"once": true'),
    # 効果音
    (sfx, ("events", 0, "pitch"), ..., "events[0]", "pitch がありません"),
    (sfx, ("duration",), ..., "", "duration がありません"),
    (sfx, ("type",), ..., "", "type がありません"),
    (sfx, ("events", 0, "eq"), {}, "events[0].eq", "という項目はありません"),
])
def test_finds_mistake(make, path, value, where, says):
    got = errors(edit(make(), path, value))
    assert where in got, got
    assert says in got[where]


def test_reports_everything_at_once():
    s = song()
    s["tracks"][0]["volum"] = 0.4
    s["tracks"][1]["style"] = "rooot"
    s["tracks"][2]["notes"] = []
    s["tracks"][3]["volume"] = "0.3"
    s["progression"][0]["bass"] = "C"
    assert set(errors(s)) == {"tracks[0].volum", "tracks[1].style", "tracks[2]", "tracks[3].volume", "progression[0].bass"}
    named = {p["path"]: p.get("name") for p in check(s)}
    assert named["tracks[3].volume"] == "kick"
    assert named["progression[0].bass"] is None


def test_unknown_instrument_still_checks_other_keys():
    s = song()
    s["tracks"][2].update(instrument="violin", volume="1", params={"bow": 1})
    assert set(errors(s)) == {"tracks[2].instrument", "tracks[2].volume"}


def test_same_mistake_is_collapsed():
    s = song()
    s["tracks"][2]["notes"] = [[i % 8, 1, "E5", "0.5"] for i in range(40)]
    s["tracks"][0]["volum"] = s["tracks"][1]["volum"] = 0.5
    got = check(s)
    notes = [p for p in got if p["path"].startswith("tracks[2]")]
    assert len(notes) == SHOW_SAME and notes[-1]["more"] == 40 - SHOW_SAME
    assert {"tracks[0].volum", "tracks[1].volum"} <= {p["path"] for p in got}
    assert f"ほかに {40 - SHOW_SAME} 件" in format_problems(got)


@pytest.mark.parametrize("make, path, value, where", [
    (song, ("tracks", 2, "notes"), [[0, 1, "E5", 0.5], [8, 1, "E5", 0.5]], "tracks[2].notes[1]"),  # 曲の長さを超えた音符
    (song, ("tracks", 1, "pattern"), [[4, 1, 0.8]], "tracks[1].pattern[0]"),
    (song, ("tracks", 2, "bars"), [1, 1], "tracks[2]"),  # 音符はあるが、鳴らす範囲に無い
    (song, ("tracks", 3, "bars"), [1, 9], "tracks[3].bars"),
    (form, ("bars",), 5, "bars"),
    (sfx, ("events", 1), {"instrument": "pipe", "at": 0, "pitch": 900}, "events[1].pitch"),
    (sfx, ("events", 1, "at"), 2, "events[1].at"),
])
def test_warnings_do_not_fail(make, path, value, where):
    got = check(edit(make(), path, value))
    assert [(p["level"], p["path"]) for p in got] == [("warning", where)]


def _paths(x, at=()):
    yield at
    for k, v in (x.items() if isinstance(x, dict) else enumerate(x) if isinstance(x, list) else ()):
        yield from _paths(v, at + (k,))


@pytest.mark.parametrize("make", [song, form, sfx])
@pytest.mark.parametrize("junk", [None, 7, -1, "x", [], {}, [[]], {"a": 1}, True, ...])
def test_never_crashes(make, junk):
    """LLM は何でも書いてくるので、どこが何に化けても一覧を返す(例外にしない)"""
    for path in _paths(make()):
        if path:
            for p in check(edit(make(), path, junk)):
                assert p["message"] and p["level"] in ("error", "warning")


@pytest.mark.parametrize("spec", [None, [], "x", 3, {}])
def test_not_a_spec(spec):
    assert errors(spec)


def test_broken_json():
    p, = check_text('{\n  "bpm": 120,\n  "bars" 2\n}')
    assert p["code"] == "json" and p["path"] == "3行10文字目" and '"bars' in p["message"]
    assert check_text("")[0]["code"] == "json"


def test_check_is_at_least_as_strict_as_engine():
    s = song()
    s["tracks"][0]["duck"] = {"by": "kick"}
    assert check(s) == []
    engine.validate(s)


# ---------------------------------------------------------------- engine.py との食い違い
def _read_keys(fn, var="p"):
    """関数が params から読むキー(p.get("x")・p["x"]・"x" in p)。p を渡している補助関数の中も見る"""
    keys = set()
    for n in ast.walk(ast.parse(inspect.getsource(fn))):
        if isinstance(n, ast.Call):
            f = n.func
            if isinstance(f, ast.Attribute) and f.attr == "get" and ast.unparse(f.value) == var:
                keys.add(n.args[0].value)
            elif isinstance(f, ast.Name) and f.id.startswith("_chip") and any(ast.unparse(a) == var for a in n.args):
                keys |= _read_keys(getattr(engine, f.id))
        elif isinstance(n, ast.Subscript) and ast.unparse(n.value) == var and isinstance(n.slice, ast.Constant):
            keys.add(n.slice.value)
        elif isinstance(n, ast.Compare) and isinstance(n.left, ast.Constant) and ast.unparse(n.comparators[0]) == var:
            keys.add(n.left.value)
    return {k for k in keys if not k.startswith("_")}


@pytest.mark.parametrize("table, funcs", [(INSTRUMENT_PARAMS, {**engine.TONAL, **engine.PERC}), (TEXTURE_PARAMS, engine.TEXTURE)])
def test_params_match_engine(table, funcs):
    assert set(table) == set(funcs)
    for name, fn in funcs.items():
        assert set(table[name]) == _read_keys(fn), name


# ---------------------------------------------------------------- JSON Schema
ALLOWED = {"$schema", "$defs", "$ref", "title", "description", "type", "properties", "required", "additionalProperties", "anyOf",
           "const", "enum", "pattern", "minimum", "maximum", "exclusiveMinimum", "items", "prefixItems", "minItems", "maxItems"}


@pytest.mark.parametrize("kind, llm", [("all", False)] + [(k, x) for k in KINDS for x in (False, True)])
def test_schema_uses_widely_supported_keywords(kind, llm):
    s = json_schema(kind, llm)
    names = set(s["$defs"])

    def walk(x):
        assert set(x) <= ALLOWED, set(x) - ALLOWED
        if "$ref" in x:
            assert x["$ref"].startswith("#/$defs/") and x["$ref"][8:] in names
        if "pattern" in x:  # llama.cpp は ^ で始まり $ で終わる形だけ
            assert x["pattern"][0] == "^" and x["pattern"][-1] == "$"
        if x.get("type") == "object" and "properties" in x:
            assert set(x["required"]) <= set(x["properties"]) and x["additionalProperties"] is False
        assert not ("items" in x and "prefixItems" in x)
        for v in [*x.get("properties", {}).values(), *x.get("anyOf", []), *x.get("prefixItems", [])]:
            walk(v)
        for k in ("items", "additionalProperties"):
            if isinstance(x.get(k), dict):
                walk(x[k])

    walk({k: v for k, v in s.items() if k != "$defs"})
    for d in s["$defs"].values():
        walk(d)
    json.dumps(s)


def test_schema_agrees_with_jsonschema():
    """外の検証器でも、見本はすべて通り、誤りは通らない(jsonschema が入っているときだけ)"""
    js = pytest.importorskip("jsonschema")
    v = js.Draft202012Validator(json_schema())
    v.check_schema(v.schema)
    for name in list_examples():
        assert v.is_valid(load_spec(example_path(name))), name
    for path, value in [(("tracks", 0, "volum"), 1), (("tracks", 1, "style"), "x"), (("bpm",), "120"), (("tracks", 2, "notes", 0, 2), "H4")]:
        assert v.is_valid(song()) and not v.is_valid(edit(song(), path, value))


def test_llm_schema_writes_chords_before_tracks():
    s = json_schema("song", llm=True)
    order = [k for k in s["properties"] if k in s["required"]]
    assert order.index("progression") < order.index("tracks")
    assert s["$defs"]["song_track_pad"]["required"] == ["name", "instrument", "volume"]
    assert next(iter(s["$defs"]["song_track_pad"]["properties"])) == "instrument"
    with pytest.raises(ValueError):
        json_schema("all", llm=True)


# ---------------------------------------------------------------- コマンド
def test_cli_validate(tmp_path, capsys, monkeypatch):
    good, bad = tmp_path / "good.json", tmp_path / "bad.json"
    good.write_text(json.dumps(song()), encoding="utf-8")
    bad.write_text(json.dumps(edit(song(), ("tracks", 1, "volum"), 0.4)), encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        main(["validate", str(good)])
    assert e.value.code == 0 and "問題ありません" in capsys.readouterr().out
    with pytest.raises(SystemExit) as e:
        main(["validate", str(good), str(bad), str(tmp_path / "none.json")])
    out = capsys.readouterr().out
    assert e.value.code == 1 and "エラー tracks[1].volum(bass)" in out and "ファイルを読めません" in out
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(bad.read_bytes()), encoding="utf-8"))
    with pytest.raises(SystemExit) as e:
        main(["validate", "-", "--json"])
    rep = json.loads(capsys.readouterr().out)
    assert e.value.code == 1 and not rep["ok"]
    assert rep["results"][0]["problems"][0]["path"] == "tracks[1].volum"


def test_cli_schema(tmp_path, capsys):
    out = tmp_path / "s.json"
    main(["schema", "--kind", "sfx", "--llm", "-o", str(out)])
    assert json.loads(out.read_text(encoding="utf-8")) == json_schema("sfx", llm=True)
    capsys.readouterr()
    main(["schema"])
    assert json.loads(capsys.readouterr().out) == json_schema()
    with pytest.raises(SystemExit):
        main(["schema", "--llm"])
