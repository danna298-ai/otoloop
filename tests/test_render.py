import numpy as np
import pytest
from soundflow import render_spec, load_spec, example_path, note_to_midi, SR
from soundflow.engine import validate


def tiny_spec():
    return {
        "bpm": 120, "bars": 2, "seed": 1,
        "progression": [
            {"bass": "C2", "notes": ["C4", "E4", "G4"]},
            {"bass": "G1", "notes": ["B3", "D4", "G4"]},
        ],
        "tracks": [
            {"name": "pad", "instrument": "pad", "source": "progression", "style": "sustain", "volume": 0.4, "reverb": 0.5},
            {"name": "bass", "instrument": "bass", "source": "progression", "style": "root", "pattern": [[0, 2, 0.8]]},
            {"name": "bell", "instrument": "bell", "notes": [[6, 2, "E5", 0.5]], "delay": {"beats": 0.75}},
            {"name": "kick", "instrument": "kick", "pattern_steps": "x...x...x...x..."},
        ],
        "textures": [{"type": "vinyl", "volume": 0.03}],
    }


def test_note_to_midi():
    assert note_to_midi("A4") == 69
    assert note_to_midi("C4") == 60
    assert note_to_midi("C#4") == note_to_midi("Db4") == 61


def test_length_and_peak():
    a = render_spec(tiny_spec())
    assert a.shape == (int(round(2 * 4 * 0.5 * SR)), 2)
    assert np.abs(a).max() <= 0.9


def test_seamless_loop():
    a = render_spec(tiny_spec())
    jumps = np.abs(np.diff(np.concatenate([a, a[:1]]), axis=0)).max(1)
    seam = jumps[-1]
    assert seam < np.percentile(jumps, 99.5)


def test_validate_errors():
    s = tiny_spec()
    s["tracks"][0]["instrument"] = "violin"
    with pytest.raises(ValueError, match="violin"):
        validate(s)
    s = tiny_spec()
    s["bars"] = 3
    with pytest.raises(ValueError, match="progression"):
        validate(s)


def test_example_is_valid():
    validate(load_spec(example_path()))


def horror_tiny():
    return {
        "bpm": 120, "bars": 2, "seed": 2,
        "tracks": [
            {"name": "drone", "instrument": "drone", "notes": [[0, 8, "D2", 0.8]], "params": {"attack": 1, "release": 2}},
            {"name": "metal", "instrument": "metal", "notes": [[2, 2, "F#3", 0.6]]},
            {"name": "box", "instrument": "musicbox", "notes": [[1, 1, "D5", 0.5]], "params": {"detune": 30, "wow": 0.3}},
            {"name": "heart", "instrument": "heartbeat", "pattern_steps": "x...x..."},
            {"name": "knock", "instrument": "knock", "notes": [[3, 0.5, "C4", 0.7]]},
        ],
        "textures": [{"type": "wind", "volume": 0.05}, {"type": "static", "volume": 0.02}, {"type": "rumble", "volume": 0.05}],
    }


def test_horror_loop_seamless():
    a = render_spec(horror_tiny())
    assert not np.isnan(a).any()
    jumps = np.abs(np.diff(np.concatenate([a, a[:1]]), axis=0)).max(1)
    assert jumps[-1] < np.percentile(jumps, 99.5)


def test_sfx_render():
    spec = {
        "type": "sfx", "duration": 1.5,
        "events": [
            {"instrument": "riser", "at": 0, "length": 0.5, "pitch": "C3"},
            {"instrument": "impact", "at": 0.5},
            {"instrument": "whoosh", "at": 0.2, "length": 0.6, "pitch": "C5"},
        ],
        "textures": [{"type": "static", "at": 0.5, "length": 0.4}],
    }
    a = render_spec(spec)
    assert a.shape == (int(1.5 * SR), 2)
    assert np.abs(a).max() <= 0.9
    assert np.abs(a[-10:]).max() < 1e-3  # 末尾はフェードアウトして無音


def test_sfx_validate():
    from soundflow.engine import validate_sfx
    with pytest.raises(ValueError, match="pitch"):
        validate_sfx({"type": "sfx", "duration": 1, "events": [{"instrument": "metal"}]})


@pytest.mark.parametrize("name", ["chill_ambient_01", "horror_ambient_01", "chip_field_01", "sfx_jumpscare", "sfx_door_knock", "sfx_whoosh", "sfx_metal_hit"])
def test_all_examples_valid(name):
    from soundflow.engine import validate_sfx
    from soundflow import list_examples
    assert name in list_examples()
    s = load_spec(example_path(name))
    (validate_sfx if s.get("type") == "sfx" else validate)(s)


# ---------------------------------------------------------------- 修正の安定性
import copy


def linear(spec, gain_db=0.0):
    s = copy.deepcopy(spec)
    s["master"] = {"gain_db": gain_db, "drive": 0, "peak": 1.0, "low_cut": 30, "high_cut": 14000}
    return s


def test_muting_one_part_keeps_others_identical():
    """パートごとに乱数が独立しているので、1パートを消しても他のパートの音は1サンプルも変わらない"""
    base = linear(tiny_spec(), -20)
    full = render_spec(copy.deepcopy(base))
    no_kick = copy.deepcopy(base)
    no_kick["tracks"][3]["mute"] = True
    only_kick = copy.deepcopy(base)
    for i, t in enumerate(only_kick["tracks"]):
        t["mute"] = i != 3
    only_kick["textures"] = []
    a = render_spec(no_kick)
    b = render_spec(only_kick)
    assert np.max(np.abs(full - (a + b))) < 1e-9


def test_drum_minus_6db_changes_only_drums():
    """音量を固定しておけば、ドラムだけ -6dB にしても他のパートの音量は変わらない"""
    base = linear(tiny_spec(), -20)
    before = render_spec(copy.deepcopy(base))
    edited = copy.deepcopy(base)
    edited["tracks"][3]["gain_db"] = -6
    after = render_spec(edited)
    only_kick = copy.deepcopy(base)
    for i, t in enumerate(only_kick["tracks"]):
        t["mute"] = i != 3
    only_kick["textures"] = []
    kick = render_spec(only_kick)
    expected = before - kick * (1 - 10 ** (-6 / 20))
    assert np.max(np.abs(after - expected)) < 1e-9


def test_render_info_and_lock(tmp_path):
    import json
    from soundflow import render_file
    p = tmp_path / "song.json"
    p.write_text(json.dumps(tiny_spec(), ensure_ascii=False, indent=2), encoding="utf-8")
    files, sec, info = render_file(str(p), str(tmp_path / "out"), ["wav"], lock_gain=True, seam=True)
    assert info["locked_now"]
    locked = json.loads(p.read_text(encoding="utf-8"))
    assert locked["master"]["gain_db"] == info["gain_db"]
    assert any(f.endswith("_seam.wav") for f in files)
    # 固定後にもう一度書き出しても同じ音になる
    a = render_spec(tiny_spec())
    b = render_spec(locked)
    assert np.max(np.abs(a - b)) < 1e-4  # gain_db は小数3桁で保存するのでごくわずかに違う(聞こえない)


# ---------------------------------------------------------------- チップチューン・MIDI
def test_chip_instruments():
    from soundflow.engine import inst_pulse, inst_triangle, inst_wave, inst_noise
    r = np.random.default_rng(0)
    for y in [inst_pulse(440, 0.3, 0.8, r, {"duty": 0.125, "decay": 3}),
              inst_pulse(440, 0.3, 0.8, r, {"duty_seq": [0.125, 0.5], "_arp": [261.6, 329.6, 392.0], "_arp_frames": 1}),
              inst_triangle(110, 0.3, 1, r, {}),
              inst_wave(220, 0.3, 1, r, {"shift": 1}),
              inst_noise(1, r, {"period": 5, "short": True})]:
        assert len(y) > 0 and not np.isnan(y).any() and np.abs(y).max() < 1.0


def test_midi_export():
    from soundflow.midi import spec_to_midi
    data = spec_to_midi(load_spec(example_path("chip_field_01")))
    assert data[:4] == b"MThd"
    assert data.count(b"MTrk") == 7
    sfx = spec_to_midi(load_spec(example_path("sfx_door_knock")))
    assert sfx[:4] == b"MThd"
