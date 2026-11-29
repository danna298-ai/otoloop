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
    assert np.abs(a).max() <= 0.96
    assert np.abs(a[-10:]).max() < 1e-3  # 末尾はフェードアウトして無音


def test_sfx_validate():
    from soundflow.engine import validate_sfx
    with pytest.raises(ValueError, match="pitch"):
        validate_sfx({"type": "sfx", "duration": 1, "events": [{"instrument": "metal"}]})


@pytest.mark.parametrize("name", ["chill_ambient_01", "horror_ambient_01", "sfx_jumpscare", "sfx_door_knock", "sfx_whoosh", "sfx_metal_hit"])
def test_all_examples_valid(name):
    from soundflow.engine import validate_sfx
    from soundflow import list_examples
    assert name in list_examples()
    s = load_spec(example_path(name))
    (validate_sfx if s.get("type") == "sfx" else validate)(s)
