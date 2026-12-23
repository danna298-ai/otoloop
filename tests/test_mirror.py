"""旋律を返すトラック(mirror)。Issue #6"""
import copy

import numpy as np
import pytest

from otoloop.analysis import analyze_spec
from otoloop.arrange import expand, key_scale
from otoloop.check import check
from otoloop.engine import note_to_midi, render_full
from otoloop.midi import spec_to_midi
from otoloop.variant import make_variant


def song(**mirror):
    c = {"name": "C", "bass": "C2", "notes": ["C3", "E3", "G3"]}
    return {"bpm": 120, "bars": 4, "seed": 3, "key": "C major", "progression": [c] * 4,
            "tracks": [{"name": "mel", "instrument": "pluck", "volume": 0.2,
                        "notes": [[0, 1, "C5", 0.6], [1, 1, "D5", 0.5], [2, 2, "G5", 0.7], [12, 1, "B4", 0.6], [14, 2, "E5", 0.6]]},
                       {"name": "back", "instrument": "bell", "volume": 0.1, "mirror": {"of": "mel", **mirror}}]}


def form(**mirror):
    s = song(**mirror)
    prog = s.pop("progression")
    del s["bars"], s["tracks"][0]["notes"]
    s["sections"] = {"A": {"bars": 2, "progression": prog[:2]}, "B": {"bars": 1, "progression": prog[:1]}}
    s["form"] = ["A", "B", {"section": "A", "transpose": 2}]
    s["tracks"][0]["section_notes"] = {"A": [[0, 1, "C5", 0.6], [6, 1, "E5", 0.6]], "B": [[0, 1, "G5", 0.6]]}
    return s


def reply(spec, name="back"):
    return [(n[0], n[1], n[2]) for t in expand(spec)["tracks"] if t.get("name") == name for n in t["notes"]]


def midi(*names):
    return [note_to_midi(n) for n in names]


def test_flips_in_scale_around_first_note():
    assert [n[2] for n in reply(song())] == midi("C5", "B4", "F4", "D5", "A4")
    assert [n[2] for n in reply(song(axis="E5", octave_shift=-1))] == midi("G4", "F4", "C4", "A4", "E4")
    assert [n[2] for n in reply(song(scale="C minor", flip="semitone"))] == midi("C5", "A#4", "F4", "C#5", "G#4")
    assert [n[2] for n in reply(song(flip="none", octave_shift=1))] == midi("C6", "D6", "G6", "B5", "E6")


@pytest.mark.parametrize("scale", ["C major", "A minor", "D harmonic", "F# penta"])
@pytest.mark.parametrize("axis", ["C5", "C#5", "Bb4"])  # 音階に無い高さで折り返しても、音階の音は音階の音へ
def test_scale_notes_stay_in_scale_and_move_the_other_way(scale, axis):
    from otoloop.arrange import _scale_pcs
    pcs = _scale_pcs(scale)
    s = song(scale=scale, axis=axis)
    pool = [m for m in range(60, 90) if m % 12 in pcs]
    s["tracks"][0]["notes"] = [[i % 16, 0.5, m, 0.5] for i, m in enumerate(pool)][:16]
    got = [n[2] for n in reply(s)]
    assert all(m % 12 in pcs for m in got)
    assert all(b < a for a, b in zip(got, got[1:]))


def test_follows_the_melody_and_leaves_spec_alone():
    s = song(delay=4)
    before = copy.deepcopy(s)
    first = reply(s)
    assert s == before
    s["tracks"][0]["notes"][2][2] = "F5"
    after = reply(s)
    assert [a != b for a, b in zip(first, after)].count(True) == 1
    s["tracks"][0]["mute"] = True
    assert reply(s) == after


def test_wraps_over_loop_end():
    s = song(delay=4, only=[4, 4])
    assert [n[0] for n in reply(s)] == [0, 2]
    s["intro_bars"] = 1
    assert [n[0] for n in reply(s)] == [4, 6]
    s.update(intro_bars=0, outro_bars=1)  # 最後の1周の返事はアウトロにも続く
    s["tracks"][1]["mirror"] = {"of": "mel", "delay": 12}
    assert [n[0] for n in reply(s)] == [0, 1, 2, 12, 13, 14]
    # イントロの旋律の返事は、ループの頭(毎周鳴る)に置かない
    s = song(delay=4, only=[1, 1])
    s["intro_bars"] = 1
    assert reply(s) == []


def test_wrapped_reply_sounds_the_same_as_written_out():
    s = song(delay=3)
    flat = expand(s)
    for t in flat["tracks"]:
        t.pop("_mirror_of", None)
    r = render_full(s)
    assert np.array_equal(r["audio"], render_full(flat)["audio"])
    y = r["audio"]
    assert np.abs(y[0] - y[-1]).max() <= np.abs(np.diff(y, axis=0)).max()


def test_reverse():
    got = reply(song(flip="none", reverse=True, only=[[1, 1], [4, 4]]))
    assert [(t, ln) for t, ln, _ in got] == [(0, 2), (2, 1), (3, 1), (12, 2), (15, 1)]
    assert [n[2] for n in got] == midi("G5", "D5", "C5", "E5", "B4")


def test_fit_chord_moves_only_half_step_clashes():
    s = song(fit_chord=True)
    assert [n[2] for n in reply(s)] == midi("C5", "C5", "E4", "D5", "A4")  # B→C、F→E だけ寄る
    s["tracks"][0]["notes"] = [[a, 0.5, p, v] for a, _, p, v in s["tracks"][0]["notes"]]
    assert reply(s)[1][2] == note_to_midi("B4")  # 短い音はそのまま


def test_form_transpose_mute_and_only():
    assert reply(form()) == [(0, 1, 72), (6, 1, 69), (8, 1, 65), (12, 1, 74), (18, 1, 71)]
    assert [n[0] for n in reply(form(only={"A": [2, 2]}, delay=4))] == [2, 10]  # 最後の返事は頭へ回る
    s = form()
    s["form"][1] = {"section": "B", "only": ["back"]}
    flat = expand(s)
    assert 8 in [n[0] for n in reply(s)] and [3, 3] not in flat["tracks"][0]["bars"] and flat["tracks"][0]["bars"] == [[1, 2], [4, 5]]
    s["tracks"][1]["play_in"] = ["B"]
    assert expand(s)["tracks"][1]["bars"] == [[3, 3]]
    assert not any(k == "_mirror_src" for t in flat["tracks"] for k in t)
    assert np.isfinite(render_full(s)["audio"]).all()


def test_other_commands():
    s = song(delay=2)
    assert len(spec_to_midi(s)) > 100
    up = make_variant(s, semitones=2)[0]
    assert [note_to_midi(n[2]) for n in up["tracks"][1]["notes"]] == [n[2] + 2 for n in reply(s)]
    assert any("fit_chord" in x for x in analyze_spec(song())["suggestions"])
    assert not any("fit_chord" in x for x in analyze_spec(song(fit_chord=True, axis="E5"))["suggestions"])  # もう使っているなら勧めない


def test_key_scale():
    assert key_scale("D major (Lydian寄り)") == "D major"
    assert key_scale("F# Dorian") == "F# dorian"
    assert key_scale("ニ長調") is None and key_scale(None) is None


@pytest.mark.parametrize("make, mirror, where, says", [
    (song, {"of": "mell"}, "tracks[1].mirror.of", "「mel」の書き間違い"),
    (song, {"of": "back"}, "tracks[1].mirror.of", "mirror のトラック"),
    (song, {"flip": "up"}, "tracks[1].mirror.flip", "semitone"),
    (song, {"only": [3, 2]}, "tracks[1].mirror.only", "より後"),
    (song, {"only": {"A": [1, 1]}}, "tracks[1].mirror.only", "配列"),
    (song, {"delay": -1}, "tracks[1].mirror.delay", "0 以上"),
    (song, {"octave_shift": 6}, "", "高すぎる"),
    (song, {"only": [[1, 2], [2, 3]]}, "", "重なって"),
    (form, {"only": [[1, 1]]}, "tracks[1].mirror.only", "オブジェクト"),
    (form, {"only": {"C": [1, 1]}}, "tracks[1].mirror.only.C", "区間「C」がありません"),
])
def test_check_finds_mistakes(make, mirror, where, says):
    s = make(**mirror)
    got = {p["path"]: p["message"] for p in check(s) if p["level"] == "error"}
    assert where in got and says in got[where], got


def test_check_accepts_and_needs_scale():
    assert check(song(delay=4)) == [] and check(form(only={"A": [[1, 1]]}, delay=4)) == []
    s = song()
    del s["key"]
    assert any(p["path"] == "tracks[1].mirror" and "scale" in p["message"] for p in check(s))
    with pytest.raises(ValueError, match="scale"):
        expand(s)
    s["tracks"][0] = {"name": "mel", "instrument": "kick", "pattern_steps": "x..."}
    assert any(p["path"] == "tracks[1].mirror.of" and "旋律がありません" in p["message"] for p in check(s))


@pytest.mark.parametrize("mirror, says", [({"of": "mell"}, "ありません"), ({"of": "back"}, "mirror"), ({"flip": "up"}, "flip"),
                                          ({"axsi": "C5"}, "知らない項目"), ({"delay": -1}, "delay"), ({"only": {"A": [1, 1]}}, "only")])
def test_expand_errors(mirror, says):
    with pytest.raises(ValueError, match=says):
        expand(song(**mirror))
