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
