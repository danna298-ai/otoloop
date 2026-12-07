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
    assert np.max(np.abs(total - r["audio"])) < 1e-9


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
