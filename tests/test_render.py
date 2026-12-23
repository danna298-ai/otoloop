import numpy as np
import pytest
from otoloop import render_spec, load_spec, example_path, note_to_midi, SR
from otoloop.engine import validate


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
    from otoloop.engine import validate_sfx
    with pytest.raises(ValueError, match="pitch"):
        validate_sfx({"type": "sfx", "duration": 1, "events": [{"instrument": "metal"}]})


from otoloop import list_examples as _list_examples


@pytest.mark.parametrize("name", _list_examples())
def test_all_examples_valid(name):
    from otoloop.engine import validate_sfx
    from otoloop import list_examples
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
    from otoloop import render_file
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
    from otoloop.engine import inst_pulse, inst_triangle, inst_wave, inst_noise
    r = np.random.default_rng(0)
    for y in [inst_pulse(440, 0.3, 0.8, r, {"duty": 0.125, "decay": 3}),
              inst_pulse(440, 0.3, 0.8, r, {"duty_seq": [0.125, 0.5], "_arp": [261.6, 329.6, 392.0], "_arp_frames": 1}),
              inst_triangle(110, 0.3, 1, r, {}),
              inst_wave(220, 0.3, 1, r, {"shift": 1}),
              inst_noise(1, r, {"period": 5, "short": True})]:
        assert len(y) > 0 and not np.isnan(y).any() and np.abs(y).max() < 1.0


def test_midi_export():
    from otoloop.midi import spec_to_midi
    data = spec_to_midi(load_spec(example_path("chip_field_01")))
    assert data[:4] == b"MThd"
    assert data.count(b"MTrk") == 7
    sfx = spec_to_midi(load_spec(example_path("sfx_door_knock")))
    assert sfx[:4] == b"MThd"


# ---------------------------------------------------------------- イントロ・ステム・ラウドネス・点検
def intro_spec():
    s = tiny_spec()
    s["bars"] = 4
    s["intro_bars"] = 1
    s["progression"] = s["progression"] * 2
    return s


def test_intro_loop_structure():
    from otoloop.engine import render_full
    r = render_full(intro_spec())
    a, I, Lp = r["audio"], r["loop_start"], r["loop_length"]
    assert I == int(round(4 * 0.5 * SR)) and len(a) == I + Lp
    d = np.abs(np.diff(a, axis=0)).max(1)
    typical = np.percentile(d, 99.5)
    assert d[I - 1] < typical                      # イントロ → ループ
    assert np.abs(a[-1] - a[I]).max() < typical    # ループ末尾 → ループ頭


def test_intro_bars_validation():
    s = tiny_spec()
    s["intro_bars"] = 2
    with pytest.raises(ValueError, match="intro_bars"):
        validate(s)


def test_stems_sum_to_mix_when_no_drive():
    from otoloop.engine import render_full
    s = intro_spec()
    s["master"] = {"drive": 0}
    r = render_full(s, stems=True)
    assert set(r["stems"]) >= {"pad", "bass", "bell", "kick"}
    total = sum(r["stems"].values())
    assert np.max(np.abs(total - r["audio"])) < 1e-5  # ステムは float32


def test_loop_metadata_files(tmp_path):
    import json, struct, shutil
    from otoloop import render_file
    from otoloop.analysis import read_loop_points
    p = tmp_path / "song.json"
    p.write_text(json.dumps(intro_spec()), encoding="utf-8")
    fmts = ["wav", "ogg"] if shutil.which("ffmpeg") else ["wav"]
    files, sec, info = render_file(str(p), str(tmp_path / "out"), fmts, stems=True)
    wav = [f for f in files if f.endswith("song_loop.wav")][0]
    assert read_loop_points(wav) == (info["loop_start"], info["loop_length"])
    if "ogg" in fmts:
        ogg = [f for f in files if f.endswith("song_loop.ogg")][0]
        assert read_loop_points(ogg) == (info["loop_start"], info["loop_length"])
    manifest = json.loads((tmp_path / "out" / "song_stems" / "stems.json").read_text(encoding="utf-8"))
    assert manifest["loop_start_samples"] == info["loop_start"]
    assert len(manifest["stems"]) == 5  # 4トラック + 環境音1


def test_target_lufs():
    from otoloop.loudness import lufs
    s = tiny_spec()
    s["master"] = {"target_lufs": -20}
    a = render_spec(s)
    assert abs(lufs(a, loop=True) - (-20)) < 0.5


def test_track_eq():
    s = tiny_spec()
    for t in s["tracks"]:
        t["mute"] = t["name"] != "pad"
    s["textures"] = []
    s["master"] = {"gain_db": 0, "drive": 0, "peak": 1.0}
    s["reverb"] = {"level": 0}
    a = render_spec(s)
    s["tracks"][0]["eq"] = {"high_cut": 300}
    b = render_spec(s)
    from otoloop.analysis import band_shares
    assert band_shares(b.mean(1))["中低域"] < band_shares(a.mean(1))["中低域"]


def test_analyze_spec_report():
    from otoloop.analysis import analyze_spec, text_report
    rep = analyze_spec(intro_spec())
    assert {"lufs", "true_peak_db", "bands", "parts", "clashes", "score", "suggestions", "bars_rms_db"} <= set(rep)
    assert len(rep["bars_rms_db"]) == 4
    assert "pad" in rep["parts"] and 0 <= rep["parts"]["pad"]["audibility"] <= 1
    txt = text_report(rep)
    assert "提案" in txt
    sfx = analyze_spec(load_spec(example_path("sfx_door_knock")))
    assert sfx["kind"] == "sfx"


def test_texture_pan():
    from otoloop.engine import render_full, circ_filter
    s = tiny_spec()
    s["tracks"] = [s["tracks"][0]]
    s["textures"] = [{"name": "r", "type": "wind", "volume": 0.1, "pan": 0.9, "width": 0.1},
                     {"name": "l", "type": "static", "volume": 0.1, "pan": -0.9, "width": 0.1}]
    r = render_full(s, stems=True)

    def side(v):
        hp = np.stack([v[:, c] - circ_filter(v[:, c], hi=150) for c in range(2)], 1)
        eL, eR = (hp ** 2).sum(0)
        return eR / (eL + eR)
    assert side(r["stems"]["r"]) > 0.8
    assert side(r["stems"]["l"]) < 0.2
    lowL = circ_filter(r["stems"]["r"][:, 0], hi=60)
    lowR = circ_filter(r["stems"]["r"][:, 1], hi=60)
    bal = (lowR ** 2).sum() / ((lowL ** 2).sum() + (lowR ** 2).sum())
    assert 0.35 < bal < 0.65  # 低音はほぼ中央のまま(高めの音は右に寄っている)


# ---------------------------------------------------------------- 動き・這う音
def test_path_curve_wraps_in_loop():
    from otoloop.engine import path_curve
    c = path_curve([[0, -1], [2, 1], [3, 0]], 100, 400, offset=0, loop=(0, 400))
    assert c[0] == -1 and abs(c[200] - 1) < 1e-9 and abs(c[300]) < 1e-9
    assert abs(c[399] - (-1)) < 0.02  # 最後の点から最初の点へ回り込む


def test_moving_source_and_seam():
    from otoloop.engine import render_full
    s = tiny_spec()
    s["tracks"] = [{"name": "crawler", "instrument": "crawl", "volume": 0.6, "reverb": 0.0,
                    "notes": [[0, 8, "A2", 0.9]], "params": {"speed": 3},
                    "pan_path": [[0, -0.9], [7.5, 0.9]], "distance_path": [[0, 0.0], [7.5, 0.0]]}]
    s["textures"] = []
    s["reverb"] = {"level": 0}
    r = render_full(s, stems=True)
    v = r["stems"]["crawler"]
    q = len(v) // 4

    def right(seg):
        eL, eR = (seg ** 2).sum(0)
        return eR / (eL + eR)
    assert right(v[:q]) < 0.3 and right(v[-q:]) > 0.7
    a = r["audio"]
    d = np.abs(np.diff(np.concatenate([a, a[:1]]), axis=0)).max(1)
    assert d[-1] < np.percentile(d, 99.9) * 1.5


def test_new_instruments_and_textures():
    from otoloop.engine import inst_crawl, inst_tone, inst_hiss, inst_click, inst_clank, TEXTURE
    r = np.random.default_rng(0)
    for y in [inst_crawl(110, 2.0, 0.8, r, {"wet": 0.5}), inst_tone(880, 0.1, 1, r, {"wave": "square", "slide": 12}),
              inst_tone(440, 0.2, 1, r, {"wave": "saw"}), inst_hiss(0, 0.5, 1, r, {}), inst_click(1, r, {}), inst_clank(1, r, {"size": 1.5})]:
        assert len(y) > 0 and not np.isnan(y).any()
    for k in ("machine", "conveyor", "steam"):
        x = TEXTURE[k](SR * 2, r, {})
        assert not np.isnan(x).any() and np.abs(x).max() > 0


def test_sfx_motion():
    spec = {"type": "sfx", "duration": 2.0, "master": {"drive": 0},
            "events": [{"instrument": "crawl", "at": 0, "length": 1.8, "pitch": "A2", "params": {"speed": 3},
                        "pan_path": [[0, -1], [1.8, 1]], "reverb": 0}], "reverb": {"level": 0}}
    a = render_spec(spec)
    h = len(a) // 2
    assert (a[:h, 0] ** 2).sum() > (a[:h, 1] ** 2).sum()
    assert (a[h:, 1] ** 2).sum() > (a[h:, 0] ** 2).sum()


def test_lufs_peak_cap():
    from otoloop.engine import render_sfx
    spec = {"type": "sfx", "duration": 0.15, "events": [{"instrument": "click", "at": 0}], "master": {"target_lufs": -6, "drive": 0}}
    a = render_sfx(spec)
    assert np.abs(a).max() <= 0.9
    assert spec["_render_info"]["gain_mode"] == "lufs_peak_capped"


# ---------------------------------------------------------------- バリエーション・パック
@pytest.mark.parametrize("preset", ["night", "tense", "calm", "chip", "title"])
def test_variants_valid(preset):
    from otoloop.variant import make_variant
    base = load_spec(example_path("chill_ambient_01"))
    v, log = make_variant(base, preset)
    validate(v)
    assert log and v["seed"] == base["seed"]
    assert [t["name"] for t in v["tracks"]] == [t["name"] for t in base["tracks"]]


def test_variant_transpose_and_chip_render():
    from otoloop.variant import make_variant
    base = tiny_spec()
    v, _ = make_variant(base, None, semitones=2)
    assert v["progression"][0]["notes"][0] == "D4"
    assert v["tracks"][2]["notes"][0][2] == "F#5"
    c, _ = make_variant(base, "chip")
    a = render_spec(c)
    assert not np.isnan(a).any()


def test_pack(tmp_path):
    import json
    from otoloop.io import pack_members, render_pack
    ui = pack_members("ui")
    assert "sfx_ui_click" in ui and all(n.startswith("sfx_ui_") for n in ui)
    files, index = render_pack("ui", str(tmp_path), ["wav"])
    assert len(index) == len(ui)
    data = json.loads((tmp_path / "ui" / "pack.json").read_text(encoding="utf-8"))
    assert data["pack"] == "ui"


# ---------------------------------------------------------------- 音色・ダイナミクス・試聴画面・鼻歌
def test_pluck_tuning():
    from otoloop.engine import inst_pluck, mtof
    r = np.random.default_rng(0)
    for note in (45, 57, 69, 81):
        f = mtof(note)
        y = inst_pluck(f, 1.0, 0.8, r, {"body": 0})
        seg = y[int(0.1 * SR):int(0.6 * SR)]
        X = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), 8 * len(seg)))
        fr = np.fft.rfftfreq(8 * len(seg), 1 / SR)
        pk = fr[np.argmax(X * (fr > f * 0.7) * (fr < f * 1.3))]
        assert abs(1200 * np.log2(pk / f)) < 5  # 5セント以内


def test_strings_choir():
    from otoloop.engine import inst_strings, inst_choir
    r = np.random.default_rng(0)
    for v in ("a", "o", "u", "e", "i"):
        y = inst_choir(220, 0.5, 0.8, r, {"vowel": v, "voices": 2})
        assert not np.isnan(y).any() and np.abs(y).max() > 0.05
    y = inst_strings(330, 0.5, 0.8, r, {"players": 3})
    assert not np.isnan(y).any()


def dyn_spec():
    s = tiny_spec()
    s["bars"] = 4
    s["progression"] = s["progression"] * 2
    s["textures"] = []
    s["reverb"] = {"level": 0}
    s["master"] = {"gain_db": 0, "drive": 0, "peak": 1}
    return s


def test_duck_depth():
    from otoloop.engine import render_full
    import copy
    s = dyn_spec()
    a = render_full(copy.deepcopy(s), stems=True)["stems"]["pad"].mean(1)
    s["tracks"][0]["duck"] = {"by": "kick", "amount_db": 8, "release": 0.2}
    b = render_full(s, stems=True)["stems"]["pad"].mean(1)
    k = int(0.03 * SR)  # キック(拍の頭)の直後
    beat = int(0.5 * SR)
    rms = lambda x: np.sqrt((x ** 2).mean())
    vals = [20 * np.log10(rms(b[i * beat + k:i * beat + 2 * k]) / rms(a[i * beat + k:i * beat + 2 * k])) for i in range(1, 15)]
    assert -9 < np.mean(vals) < -6


def test_duck_missing_source():
    s = dyn_spec()
    s["tracks"][0]["duck"] = {"by": "nothing"}
    with pytest.raises(ValueError, match="nothing"):
        render_spec(s)


def test_compressor_reduces_peaks():
    from otoloop.engine import render_full
    import copy
    s = dyn_spec()
    a = render_full(copy.deepcopy(s), stems=True)["stems"]["bass"]
    s["tracks"][1]["comp"] = {"threshold_db": -40, "ratio": 6, "attack": 0.001, "release": 0.1}
    b = render_full(s, stems=True)["stems"]["bass"]
    crest = lambda x: 20 * np.log10(np.abs(x).max() / np.sqrt((x ** 2).mean()))
    assert crest(b) < crest(a) - 1


def test_dynamics_keep_seam():
    s = dyn_spec()
    s["tracks"][0]["duck"] = {"by": "kick", "amount_db": 8}
    s["tracks"][1]["comp"] = {"threshold_db": -30, "ratio": 4}
    a = render_spec(s)
    d = np.abs(np.diff(np.concatenate([a, a[:1]]), axis=0)).max(1)
    assert d[-1] <= d[10:-10].max()


def test_preview_html():
    from otoloop.preview import build_preview
    s = tiny_spec()
    h = build_preview(s, compare_spec=tiny_spec())
    assert h.startswith("<!DOCTYPE html>")
    assert h.count('"name":') == 5 and '"mixB": "data:audio/' in h


def _synth_hum(truth, bpm, seed=3):
    rng = np.random.default_rng(seed)
    spb = 60 / bpm
    x = np.zeros(int(((truth[-1][0] + truth[-1][1]) * spb + 1) * SR))
    prev = None
    for b, l, m in truth:
        s0 = int((0.25 + b * spb + rng.uniform(-0.03, 0.03)) * SR)
        n = int(l * spb * 0.92 * SR)
        t = np.arange(n) / SR
        glide = 0 if prev is None else (prev - m) * np.exp(-t / 0.04)
        vib = 0.25 * np.sin(2 * np.pi * 5.5 * t) * np.clip((t - 0.2) / 0.2, 0, 1)
        ph = 2 * np.pi * np.cumsum(440 * 2 ** ((m - 69 + glide + vib) / 12)) / SR
        v = sum(np.sin(h * ph) / h ** 1.5 for h in range(1, 8))
        x[s0:s0 + n] += v * np.clip(t / 0.03, 0, 1) * np.clip((n / SR - t) / 0.04, 0, 1) * 0.3
        prev = m
    return x + rng.normal(0, 0.01, len(x))


def test_hum_transcribe(tmp_path):
    from scipy.io import wavfile
    from otoloop.hum import transcribe, load_audio, insert_into_spec
    truth = [(0, 1, 60), (1, 0.5, 62), (1.5, 0.5, 64), (2, 1, 65), (3, 1, 67), (4, 0.5, 67), (4.5, 0.5, 69), (5, 1.5, 67)]
    x = _synth_hum(truth, 100)
    p = tmp_path / "hum.wav"
    wavfile.write(p, SR, (x * 32767).astype(np.int16))
    notes, info = transcribe(load_audio(str(p)), bpm=100, grid=0.5)
    from otoloop.variant import midi_to_name
    assert [n[:3] for n in notes] == [[b, l, midi_to_name(m)] for b, l, m in truth]
    spec, how = insert_into_spec(tiny_spec(), notes, "hummed", "bell", 4)
    assert how == "added" and spec["tracks"][-1]["notes"][0][0] == 4


def test_footstep_surfaces_differ():
    import numpy as np
    from otoloop.engine import inst_footstep
    from otoloop.analysis import band_shares
    rng = lambda: np.random.default_rng(0)
    hi = {}
    for s in ("wood", "stone", "grass", "gravel", "metal", "snow"):
        x = inst_footstep(0.9, rng(), {"surface": s})
        assert np.isfinite(x).all() and np.max(np.abs(x)) > 0.05
        sh = band_shares(x)
        hi[s] = sh["高域"] + sh["超高域"]
    assert hi["grass"] > hi["wood"]  # 草は木より高い成分が多い
    with pytest.raises(ValueError):
        inst_footstep(0.9, rng(), {"surface": "lava"})


def test_explosion_and_sparkle():
    import numpy as np
    from otoloop.engine import inst_explosion, inst_sparkle
    small = inst_explosion(0.9, np.random.default_rng(1), {"size": 0.5})
    big = inst_explosion(0.9, np.random.default_rng(1), {"size": 1.6})
    assert len(big) > len(small)
    sp = inst_sparkle(1046.5, 0.6, 0.8, np.random.default_rng(2), {"density": 30})
    assert np.isfinite(sp).all() and np.max(np.abs(sp)) > 0.01


def test_new_packs():
    from otoloop.io import pack_members
    assert len(pack_members("footsteps")) >= 4
    assert len(pack_members("action")) >= 7
    assert len(pack_members("retro")) >= 4


def test_brief_signature_and_similarity():
    import random
    from otoloop.brief import signature, similarity, draw_brief, compliance, TOO_SIMILAR
    a = signature(load_spec(example_path("horror_ambient_01")))
    b = signature(load_spec(example_path("horror_layers_01")))
    c = signature(load_spec(example_path("gb_town_01")))
    assert "チップ音源" in c["ensemble"] and c["tempo"] == "軽快"
    assert similarity(a, b) >= TOO_SIMILAR > similarity(a, c)
    rng = random.Random(0)
    recent = [a, c]
    for _ in range(20):
        br = draw_brief(rng, avoid=recent)
        assert max(br.nearest) < 0.5
        recent.append(br.signature())
        recent = recent[-6:]
    score, missed = compliance(br.signature(), br)
    assert score == 1.0 and missed == []
    assert "bpm" in br.text() and br.as_dict()["scale"]["notes"]


def test_brief_cli(capsys):
    from otoloop.cli import main
    main(["brief", "--seed", "1", "--avoid", example_path("gb_town_01")])
    assert "お題" in capsys.readouterr().out
    main(["similar", example_path("horror_room_01"), example_path("horror_crawl_01")])
    assert "似すぎ" in capsys.readouterr().out


# ---------------------------------------------------------------- 曲の構成(sections + form)
def _form_spec():
    ch = lambda n, b, ns: {"name": n, "bass": b, "notes": ns}
    C, F, G, Am = ch("C", "C2", ["E3", "G3", "C4"]), ch("F", "F2", ["F3", "A3", "C4"]), \
        ch("G", "G2", ["D3", "G3", "B3"]), ch("Am", "A1", ["E3", "A3", "C4"])
    return {
        "bpm": 120, "seed": 5,
        "sections": {"in": {"bars": 1, "progression": [C]}, "A": {"bars": 2, "progression": [C, G]},
                     "B": {"bars": 2, "progression": [Am, F]}},
        "form": [{"section": "in", "once": True}, "A", "B", {"section": "A", "mute": ["mel"], "transpose": 2}],
        "tracks": [
            {"name": "keys", "instrument": "epiano", "source": "progression", "style": "sustain"},
            {"name": "mel", "instrument": "bell", "play_in": ["A"], "section_notes": {"A": [[0, 1, "E5", 0.6], [4, 2, "D5", 0.5]]}},
            {"name": "kick", "instrument": "kick", "play_in": ["A", "B"], "pattern_steps": "x...x...",
             "section_steps": {"B": "x.x.x.x."}},
        ],
        "reverb": {"seconds": 1.0, "level": 0.3},
    }


def test_form_expand():
    from otoloop.arrange import expand, form_summary
    s = _form_spec()
    f = expand(s)
    assert "form" not in f and "sections" in s  # 元は変えない
    assert f["bars"] == 7 and f["intro_bars"] == 1 and len(f["progression"]) == 7
    assert f["progression"][5]["notes"][0] == note_to_midi("E3") + 2  # 最後の A は全音上
    tr = {t["name"]: t for t in f["tracks"]}
    assert tr["keys"]["bars"] == [[1, 7]]
    assert tr["mel"]["bars"] == [[2, 3]]  # 最後の A は mute
    assert tr["mel"]["notes"] == [[4, 1, "E5", 0.6], [8, 2, "D5", 0.5]]  # 区間の頭(2小節目 = 4拍)からの拍
    assert tr["kick"]["bars"] == [[2, 7]] and "pattern_steps" not in tr["kick"]
    beats = [n[0] for n in tr["kick"]["notes"]]
    assert beats[:4] == [4, 6, 8, 10] and 12 + 0.5 * 4 / 4 * 2 in beats  # B は8分刻み
    assert form_summary(f) == "in(1) → A(2) → B(2) → A(2)"
    validate(s)


def test_form_errors():
    from otoloop.arrange import expand
    bad = [
        lambda s: s["form"].append("X"),
        lambda s: s["form"].append({"section": "in", "once": True}),
        lambda s: s["tracks"][0].update(bars=[1, 2]),
        lambda s: s["tracks"][1]["section_notes"]["A"].append([9, 1, "C5", 0.5]),
        lambda s: s["sections"]["B"]["progression"].pop(),
        lambda s: s["form"][1:2] and s["form"].__setitem__(1, {"section": "A", "loud": 1}),
    ]
    for f in bad:
        s = _form_spec()
        f(s)
        with pytest.raises(ValueError):
            expand(s)


def test_form_renders_like_flat_spec():
    """構成で書いた曲と、展開した指示書を直接書いた曲は同じ音になる"""
    from otoloop.arrange import expand
    from otoloop.engine import render_full
    s = _form_spec()
    flat = copy.deepcopy(expand(s))
    flat.pop("_form")
    a = render_full(s)["audio"]
    b = render_full(flat)["audio"]
    assert a.shape == b.shape and np.max(np.abs(a - b)) < 1e-9
    assert "gain_db" in s["_render_info"]  # 元の指示書にも書かれる


def test_form_with_other_commands(tmp_path):
    from otoloop.brief import signature
    from otoloop.midi import spec_to_midi
    from otoloop.variant import make_variant
    s = _form_spec()
    assert signature(s)["meter"] == "4拍子"
    assert spec_to_midi(s)[:4] == b"MThd"
    v, log = make_variant(s, "night")
    assert v["bars"] == 7 and "form" not in v
    from otoloop.analysis import analyze_spec
    rep = analyze_spec(_form_spec())
    assert rep["form"] == "in(1) → A(2) → B(2) → A(2)" and len(rep["bars_rms_db"]) == 7


def test_bar_ranges_multi():
    from otoloop.engine import track_events
    s = {"bpm": 120, "bars": 6, "tracks": []}
    tr = {"instrument": "kick", "pattern_steps": "x...", "bars": [[1, 2], [5, 5]]}
    assert [e[0] for e in track_events(s, tr)] == [0, 4, 16]


def test_fast_loop_len():
    from otoloop.engine import _fast_loop_len, _largest_prime_factor, SR
    n = 8355789  # 大きな素因数を含む長さ
    m = _fast_loop_len(n)
    assert _largest_prime_factor(m) <= 31 and abs(m - n) <= n * 0.0005
    assert _fast_loop_len(SR * 10 + 1) == SR * 10 + 1  # 短いループは変えない


def test_brief_allow():
    import random
    from otoloop.brief import draw_brief
    rng = random.Random(1)
    allow = {"tempo": ["ゆったり", "歩く速さ"], "meter": [4], "ensemble": ["シンセ", "撥弦"], "space": ["部屋"]}
    for _ in range(20):
        b = draw_brief(rng, allow=allow)
        assert b.tempo[0] in allow["tempo"] and b.meter[0] == 4 and b.ensemble[0] in allow["ensemble"]
        assert b.space[0] == "部屋"
    with pytest.raises(ValueError):
        draw_brief(rng, allow={"meter": [5]})


def test_duck_makeup_keeps_level_when_kick_drops_out():
    """構成で書いた曲では、キックが抜けた区間でもダッキングされるパートの音量が変わらない"""
    from otoloop.engine import render_full
    ch = {"name": "C", "bass": "C2", "notes": ["E3", "G3", "C4"]}
    s = {"bpm": 120, "seed": 1,
         "sections": {"A": {"bars": 4, "progression": [ch] * 4}, "B": {"bars": 4, "progression": [ch] * 4}},
         "form": ["A", "B"],
         "tracks": [{"name": "pad", "instrument": "pad", "source": "progression", "duck": {"by": "kick", "amount_db": 8}},
                    {"name": "kick", "instrument": "kick", "pattern_steps": "x...", "play_in": ["A"]}],
         "reverb": {"level": 0}}
    pad = render_full(s, stems=True)["stems"]["pad"].mean(1)
    half = len(pad) // 2
    rms = lambda x: 20 * np.log10(np.sqrt(np.mean(x ** 2)))
    a, b = rms(pad[SR:half - SR]), rms(pad[half + SR:-SR])
    assert abs(a - b) < 1.0


def _ending_spec():
    ch = {"name": "C", "bass": "C2", "notes": ["E3", "G3", "C4"]}
    return {"bpm": 120, "seed": 2,
            "sections": {"A": {"bars": 4, "progression": [ch] * 4}, "E": {"bars": 2, "progression": [ch] * 2}},
            "form": ["A", {"section": "E", "ending": True}],
            "tracks": [{"name": "keys", "instrument": "epiano", "humanize_ms": 0,
                        "section_notes": {"A": [[4, 2, "C4", 0.6], [12, 3.5, "E4", 0.6]], "E": [[4, 4, "C4", 0.5]]}},
                       {"name": "kick", "instrument": "kick", "pattern_steps": "..x.", "play_in": ["A"], "humanize_ms": 0}],
            "reverb": {"seconds": 1.5, "level": 0.5}, "master": {"drive": 0}}


def test_ending_continues_from_loop_end():
    """アウトロの頭は、ループの頭と同じ余韻(前の周の終わりの音)から始まる。ループに戻らずアウトロへ移っても途切れない"""
    from otoloop.arrange import expand
    from otoloop.engine import render_full
    s = _ending_spec()
    f = expand(s)
    assert f["bars"] == 6 and f["outro_bars"] == 2
    r = render_full(s)
    a, lead = r["audio"], r["outro_lead"]
    o = r["outro"][lead:]  # 頭の lead はループの終わりと重なる部分
    assert len(a) == 4 * 2 * SR  # ループ4小節(120BPM = 2秒/小節)だけ
    assert len(o) > 2 * 2 * SR  # アウトロ2小節 + 余韻
    bar = 2 * SR
    # 最初の1拍は新しい音が無く、どちらも前の周の余韻だけ
    n = int(0.9 * bar / 4)
    np.testing.assert_allclose(o[:n], a[:n], atol=2e-3)
    # 重なる部分はループの終わりとほぼ同じ(クロスフェードで段差なくつながる)
    np.testing.assert_allclose(r["outro"][:lead], a[-lead:], atol=5e-3)
    assert np.max(np.abs(o[-100:])) < 1e-3  # 最後は無音へ
    assert render_full(_form_spec())["outro"] is None


SCENE_TEXTURES = ["waves", "train", "bubbles", "cafe", "fire"]


@pytest.mark.parametrize("kind", SCENE_TEXTURES)
def test_scene_textures_loop_seamlessly(kind):
    """場面の環境音: 有限・無音でない・ループの継ぎ目に段差が無い(継ぎ目をまたいで同じ音が続く)"""
    from otoloop.engine import TEXTURE
    L = int(12.3 * SR)
    x = TEXTURE[kind](L, np.random.default_rng(3), {})
    assert np.isfinite(x).all() and np.std(x) > 1e-3
    typical = np.percentile(np.abs(np.diff(x)), 99.9)
    assert abs(x[0] - x[-1]) <= typical


def test_scene_texture_params():
    from otoloop.engine import TEXTURE
    L = int(20 * SR)
    rms = lambda x: float(np.sqrt(np.mean(x ** 2)))
    # 泡を増やすと音が増える、踏切は 0 回にできる、岩場は低い衝撃が加わる
    few = TEXTURE["bubbles"](L, np.random.default_rng(1), {"rate": 3, "pump": 0})
    many = TEXTURE["bubbles"](L, np.random.default_rng(1), {"rate": 30, "pump": 0})
    assert rms(many) > rms(few) * 1.5
    TEXTURE["train"](L, np.random.default_rng(1), {"crossings": 0, "speed": 120})
    TEXTURE["waves"](L, np.random.default_rng(1), {"shore": "rock", "period": 6})
    with pytest.raises(ValueError):
        TEXTURE["waves"](L, np.random.default_rng(1), {"shore": "mud"})


def test_waves_keep_left_and_right_together():
    """波は左右の強弱がそろう(stereo linked)。spread なら今までどおり別々に動く"""
    from otoloop.engine import TEXTURE, texture_stereo
    L = int(40 * SR)
    x = TEXTURE["waves"](L, np.random.default_rng(3), {})
    def sides(tx):
        st = texture_stereo(x, {"type": "waves", "width": 0.8, **tx})
        env = np.sqrt((st[:L // 4410 * 4410].reshape(-1, 4410, 2) ** 2).mean(1))
        return np.corrcoef(env.T)[0, 1], np.corrcoef(st.T)[0, 1], st
    env, fine, st = sides({})
    assert env > 0.95 and fine < 0.95  # 動きはそろい、中身は違う(広がりは残る)
    assert abs(st[0] - st[-1]).max() <= np.percentile(np.abs(np.diff(st, axis=0)), 99.9)
    assert sides({"stereo": "spread"})[0] < 0.8


@pytest.mark.parametrize("kind, params", [("bubbles", {"pop": 1}), ("drips", {"wet": 1, "rate": 4})])
def test_watery_textures_loop_seamlessly(kind, params):
    from otoloop.engine import TEXTURE
    L = int(12.3 * SR)
    x = TEXTURE[kind](L, np.random.default_rng(3), params)
    assert np.isfinite(x).all() and np.std(x) > 1e-3
    assert abs(x[0] - x[-1]) <= np.percentile(np.abs(np.diff(x)), 99.9)


def test_drop_wet_and_creak_squeal():
    from otoloop.engine import inst_creak, inst_drop
    rng = lambda: np.random.default_rng(2)
    def high(x, hz):
        s = np.abs(np.fft.rfft(x)) ** 2
        return s[np.fft.rfftfreq(len(x), 1 / SR) > hz].sum() / s.sum()
    assert np.array_equal(inst_drop(0.7, rng(), {"pitch": 700}), inst_drop(0.7, rng(), {"pitch": 700, "wet": 0}))
    for f in (60, 700, 6000):
        y = inst_drop(0.7, rng(), {"pitch": f, "wet": 1, "splash": 1})
        assert np.isfinite(y).all() and np.max(np.abs(y)) <= 0.7
    plain, squeal = (inst_creak(0.9, rng(), {"squeal": s}) for s in (0, 1))
    assert high(squeal, 2700) > high(plain, 2700) * 1.5
    inst_creak(0.9, rng(), {"squeal": 1, "length": 0.05})  # 短くても落ちない


def test_ambience_pack():
    from otoloop.io import pack_members
    amb = pack_members("ambience")
    assert {"amb_seaside_waves", "amb_night_train", "amb_aquarium_bubbles", "amb_cafe_closed",
            "amb_winter_stove", "amb_furin_summer"} <= set(amb)
    assert not set(amb) & set(pack_members("bgm"))


def test_match_features_and_suggestions(tmp_path):
    from scipy.io import wavfile
    from otoloop.match import features, match, load_mono
    rng = np.random.default_rng(0)
    t = np.arange(int(0.5 * SR)) / SR
    tone = np.sin(2 * np.pi * 300 * t) * np.exp(-t * 4)  # 暗くて澄んだ、余韻の長い音
    noise = rng.normal(0, 0.3, len(t)) * np.exp(-t * 40)  # 明るくてザラザラ、余韻の短い音
    a, b = features(tone), features(noise)
    assert a["centroid_hz"] < b["centroid_hz"] and a["noisiness"] < b["noisiness"]
    assert a["decay_sec"] > b["decay_sec"]
    # 自分の音と同じ音を参考にすれば「近い」
    spec = {"type": "sfx", "duration": 0.6, "seed": 1, "events": [{"instrument": "bell", "at": 0.0, "pitch": "A4", "vel": 0.7}]}
    from otoloop.match import render_spec_mono
    p = tmp_path / "ref.wav"
    wavfile.write(p, SR, (render_spec_mono(spec) * 0.5 * 32767).astype(np.int16))
    assert np.max(np.abs(load_mono(str(p)))) > 0.1
    rep = match(str(p), spec)
    assert rep["suggestions"] == ["参考とかなり近い。ここから先は耳で決める"]
    # ノイズを参考にすると、明るさ・ノイズっぽさの直し方が出る
    wavfile.write(p, SR, (noise * 32767 * 0.8).astype(np.int16))
    tips = " ".join(match(str(p), spec)["suggestions"])
    assert "明るさ" in tips and "ノイズっぽさ" in tips


def test_match_cli(tmp_path, capsys):
    from scipy.io import wavfile
    from otoloop.cli import main
    p = tmp_path / "ref.wav"
    t = np.arange(int(0.3 * SR)) / SR
    wavfile.write(p, SR, (np.sin(2 * np.pi * 2000 * t) * np.exp(-t * 10) * 20000).astype(np.int16))
    main(["match", str(p), example_path("sfx_ui_click")])
    out = capsys.readouterr().out
    assert "明るさ(重心)" in out and "測っただけ" in out


@pytest.mark.parametrize("kind,params", [
    ("creak", {}), ("creak", {"pitch": 200, "sweep": 0.6, "wood": 500}), ("glass", {}), ("glass", {"break": False}),
    ("bird", {"call": "song"}), ("bird", {"call": "trill"}), ("bird", {"call": "chirp"}), ("bird", {"call": "coo"}),
    ("drop", {}), ("drop", {"surface": "hard"}), ("voice", {}), ("voice", {"whisper": 0, "far": 0.6, "vowels": "aiueo"}),
])
def test_new_sources(kind, params):
    from otoloop.engine import PERC
    from otoloop.midi import GM_DRUM
    x = PERC[kind](0.8, np.random.default_rng(1), params)
    assert np.isfinite(x).all() and 0.1 < np.max(np.abs(x)) <= 1.0
    assert kind in GM_DRUM


def test_new_sources_character():
    """きしみは木の響き(中域中心)、ガラスとさえずりは高い、声っぽい音は中域"""
    from otoloop.engine import PERC
    from otoloop.match import features
    c = lambda k, p={}: features(PERC[k](0.8, np.random.default_rng(2), p))["centroid_hz"]
    assert 600 < c("creak") < 2500
    assert c("glass") > 3000 and c("bird") > 2000
    assert 400 < c("voice") < 2000
    with pytest.raises(ValueError):
        PERC["bird"](0.8, np.random.default_rng(2), {"call": "caw"})


@pytest.mark.parametrize("kind", ["birds", "drips"])
def test_new_textures(kind):
    from otoloop.engine import TEXTURE
    x = TEXTURE[kind](int(15 * SR), np.random.default_rng(4), {})
    assert np.isfinite(x).all() and np.std(x) > 1e-4


# ---- Issue #8: 低い泡(bubbles の pitch / decay / rise)
def test_bubbles_without_new_keys_unchanged_shape_and_low_pitch():
    import numpy as np
    from otoloop.engine import TEXTURE, SR
    from otoloop.match import features
    L = int(6 * SR)
    a = TEXTURE["bubbles"](L, np.random.default_rng(1), {})
    b = TEXTURE["bubbles"](L, np.random.default_rng(1), {"decay": 1.0, "rise": 0.6})
    assert np.allclose(a, b)  # 既定値を書いても書かなくても同じ音
    low = TEXTURE["bubbles"](L, np.random.default_rng(1), {"pitch": [250, 400], "pump": 0, "rate": 6})
    high = TEXTURE["bubbles"](L, np.random.default_rng(1), {"pitch": [2000, 3000], "pump": 0, "rate": 6})
    assert features(low, "loop")["centroid_hz"] < 700 < features(high, "loop")["centroid_hz"]


def test_bubbles_pitch_validation():
    import numpy as np
    import pytest
    from otoloop.engine import TEXTURE, SR
    with pytest.raises(ValueError, match="pitch"):
        TEXTURE["bubbles"](SR, np.random.default_rng(1), {"pitch": [900, 300]})


# ---- Issue #7: 散らす音(scatter)
def _scatter_spec(**sc):
    prog = [{"name": "C", "bass": "C2", "notes": ["C3", "E3", "G3"]},
            {"name": "Am", "bass": "A1", "notes": ["A2", "C3", "E3"]}] * 4
    base = {"per_bar": 1, "notes": [3, 5], "gap": 0.25, "range": ["C5", "C7"], "pan": [-0.6, 0.6]}
    base.update(sc)
    return {"bpm": 90, "bars": 8, "seed": 4, "progression": prog,
            "tracks": [{"name": "mel", "instrument": "pluck", "notes": [[0, 2, "E5", 0.6]], "volume": 0.2},
                       {"name": "stars", "instrument": "bell", "volume": 0.1, "scatter": base}]}


def test_scatter_expands_to_chord_tones_and_is_stable():
    import copy
    from otoloop.arrange import expand
    s = _scatter_spec()
    a = expand(s)
    subs = [t for t in a["tracks"] if t.get("_scatter_of") == "stars"]
    assert subs and all("scatter" not in t for t in subs)
    notes = [n for t in subs for n in t["notes"]]
    assert notes
    for beat, _, m, _ in notes:
        assert 0 <= beat < 32
        bar = int(beat // 4)
        pcs = {0, 4, 7} if bar % 2 == 0 else {9, 0, 4}
        assert m % 12 in pcs and 72 <= m <= 96
    # ほかのトラックを直しても並びは同じ
    s2 = copy.deepcopy(s)
    s2["tracks"][0]["notes"] = [[1, 1, "G5", 0.5]]
    s2["tracks"][0]["volume"] = 0.5
    b = expand(s2)
    assert [t["notes"] for t in b["tracks"] if t.get("_scatter_of")] == [t["notes"] for t in subs]
    assert expand(s) is not s and "scatter" in s["tracks"][1]  # 元は変えない


def test_scatter_direction_avoid_and_errors():
    import pytest
    from otoloop.arrange import expand
    down = [t for t in expand(_scatter_spec(direction="down", notes=[4, 4]))["tracks"] if t.get("_scatter_of")]
    seq = sorted(n for t in down for n in t["notes"])
    # 列の中では下がっていく(4音ずつ)
    for i in range(0, len(seq) - 3, 4):
        grp = seq[i:i + 4]
        if abs(grp[3][0] - grp[0][0] - 0.75) < 1e-6:
            assert grp[0][2] >= grp[1][2] >= grp[2][2] >= grp[3][2]
    s = _scatter_spec(avoid="mel")
    for t in expand(s)["tracks"]:
        if t.get("_scatter_of"):
            assert all(n[0] >= 2 for n in t["notes"])  # mel が鳴る 0〜2 拍には置かない
    with pytest.raises(ValueError, match="direction"):
        expand(_scatter_spec(direction="sideways"))
    with pytest.raises(ValueError, match="知らない項目"):
        expand(_scatter_spec(speed=3))
    s = _scatter_spec()
    s.pop("progression")
    with pytest.raises(ValueError, match="scale"):
        expand(s)
    s["tracks"][1]["scatter"]["scale"] = "D dorian"
    assert any(t.get("_scatter_of") for t in expand(s)["tracks"])


def test_scatter_renders_seamless_and_in_midi():
    import numpy as np
    from otoloop.engine import render_full
    from otoloop.midi import spec_to_midi
    s = _scatter_spec()
    y = render_full(s)["audio"]
    assert np.isfinite(y).all() and np.abs(y).max() > 0
    assert len(spec_to_midi(s)) > 100


# ---- 重ねて使う版(layers)
def test_layers_sum_to_mix_and_split_roles():
    import numpy as np
    from otoloop import load_spec, example_path
    from otoloop.layers import make_layers
    r = make_layers(load_spec(example_path("horror_layers_01")))
    assert r["members"][1] and r["members"][2] and r["members"][3]
    assert all(n.startswith("l1_") for n in r["members"][1])  # 名前の l1_ / l2_ / l3_ に従う
    assert np.abs(sum(r["layers"].values()) - r["audio"]).max() < 1e-5


def test_layers_auto_classify_and_assign():
    from otoloop.layers import make_layers
    spec = {"bpm": 120, "bars": 2, "seed": 1,
            "progression": [{"name": "C", "bass": "C2", "notes": ["C3", "E3", "G3"]}] * 2,
            "tracks": [{"name": "pad", "instrument": "pad", "source": "progression", "style": "sustain", "volume": 0.2},
                       {"name": "bass", "instrument": "bass", "source": "progression", "style": "root",
                        "pattern": [[0, 1, 0.8]], "volume": 0.2},
                       {"name": "kick", "instrument": "kick", "pattern_steps": "X...X...X...X...", "volume": 0.3},
                       {"name": "mel", "instrument": "bell", "notes": [[0, 1, "E5", 0.6]], "volume": 0.1}]}
    r = make_layers(spec)
    assert r["members"] == {1: ["pad"], 2: ["bass", "kick"], 3: ["mel"]}
    r = make_layers(spec, assign={"kick": 3})
    assert "kick" in r["members"][3]


def test_layers_cli_writes_files(tmp_path):
    import json
    from otoloop.cli import main
    from otoloop import example_path
    main(["layers", example_path("chip_boss_01"), "--out", str(tmp_path), "--format", "wav"])
    d = tmp_path / "chip_boss_01_layers"
    m = json.loads((d / "layers.json").read_text(encoding="utf-8"))
    assert [e["layer"] for e in m["layers"]] == [1, 2, 3]
    assert (d / "chip_boss_01_1_bed.wav").exists()


def test_pattern_past_last_bar_wraps_to_loop_head():
    """pattern の拍が小節の長さ以上でも落ちない。最後の小節からはみ出した音はループの頭へ回る(アウトロの無い曲)"""
    from otoloop.engine import render_full
    spec = {"title": "t", "bpm": 120, "bars": 2, "progression": [{"name": "Dm", "notes": ["D3", "F3", "A3"]}] * 2,
            "tracks": [{"name": "a", "instrument": "pluck", "source": "progression", "style": "hits",
                        "humanize_ms": 0, "humanize_vel": 0, "pattern": [[4, 1, 0.8]]}]}
    over = render_full(spec)
    spec["tracks"][0]["pattern"] = [[0, 1, 0.8]]
    head = render_full(spec)
    key = next(k for k, v in head.items() if isinstance(v, np.ndarray) and v.ndim == 2)
    # どちらも1小節目と2小節目の頭で鳴るので、同じ大きさの音になる
    assert np.sqrt(np.mean(over[key] ** 2)) == pytest.approx(np.sqrt(np.mean(head[key] ** 2)), rel=0.05)


@pytest.mark.parametrize("length", [0.01, 0.3, 0.45, 1.0, 1.5, 1.9, 2.0, 2.8])
def test_voice_any_length(length):
    """声の音源は、母音を切り替える区切り(0.03 秒)で割り切れない長さでも落ちない"""
    from otoloop.engine import SR, inst_voice
    y = inst_voice(0.7, np.random.default_rng(1), {"length": length})
    assert len(y) == int(length * SR)
    assert np.all(np.isfinite(y)) and np.max(np.abs(y)) > 0.1
