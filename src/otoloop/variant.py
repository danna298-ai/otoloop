"""1つの指示書から、雰囲気違いの指示書を作る(夜版・緊迫版・静か版・ファミコン版など)。

音ではなく指示書(JSON)を出力するので、出来上がりをさらに手で(またはAIが)直せる。
seed とトラック名は変えないので、変えていない部分の揺らぎは元の曲と同じになる。
"""
import copy

from .engine import note_to_midi, PERC, TONAL

NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def midi_to_name(m):
    m = int(round(m))
    return f"{NAMES[m % 12]}{m // 12 - 1}"


def _shift(n, semi):
    if isinstance(n, list):
        return [_shift(x, semi) for x in n]
    return midi_to_name(note_to_midi(n) + semi)


def _is_tonal(tr):
    return tr["instrument"] in TONAL and tr["instrument"] not in ("riser", "whoosh", "crawl")


# ---------------------------------------------------------------- 個別の操作
def transpose(spec, semi, log):
    if not semi:
        return
    for ch in spec.get("progression", []):
        ch["notes"] = _shift(ch["notes"], semi)
        if "bass" in ch:
            ch["bass"] = _shift(ch["bass"], semi)
    for tr in spec["tracks"]:
        if _is_tonal(tr) and "notes" in tr:
            tr["notes"] = [[a, b, _shift(c, semi), d] for a, b, c, d in tr["notes"]]
    log.append(f"移調 {semi:+d} 半音")


def tempo(spec, factor, log):
    if factor and factor != 1:
        old = spec["bpm"]
        spec["bpm"] = round(old * factor, 2)
        log.append(f"テンポ {old} → {spec['bpm']}")


def perc_gain(spec, db, log, mute=False):
    names = []
    for tr in spec["tracks"]:
        if tr["instrument"] in PERC:
            if mute:
                tr["mute"] = True
            else:
                tr["gain_db"] = round(tr.get("gain_db", 0) + db, 2)
            names.append(tr.get("name", tr["instrument"]))
    if names:
        log.append(("打楽器をミュート: " if mute else f"打楽器 {db:+} dB: ") + ", ".join(names))


def brightness(spec, factor, log):
    if factor == 1:
        return
    n = 0
    for tr in spec["tracks"]:
        p = tr.setdefault("params", {})
        if "cutoff" in p:
            p["cutoff"] = int(p["cutoff"] * factor)
            n += 1
        elif tr["instrument"] in ("pad", "epiano", "bass", "bell", "drone", "metal", "musicbox"):
            defaults = {"pad": 2200, "epiano": 3500, "bass": 600, "bell": 6000, "drone": 1500, "metal": 9000, "musicbox": 7000}
            p["cutoff"] = int(defaults[tr["instrument"]] * factor)
            n += 1
    m = spec.setdefault("master", {})
    m["high_cut"] = int(min(18000, m.get("high_cut", 14000) * factor))
    log.append(f"明るさ ×{factor}({n}パートの cutoff と master.high_cut)")


def reverb_scale(spec, factor, log):
    if factor == 1:
        return
    rv = spec.setdefault("reverb", {"seconds": 4.0, "damp": 5000})
    rv["level"] = round(rv.get("level", 1.0) * factor, 3)
    rv["seconds"] = round(rv.get("seconds", 4.0) * (1 + (factor - 1) * 0.5), 2)
    log.append(f"リバーブ ×{factor}")


def role_gain(spec, instruments, db, log, label):
    names = []
    for tr in spec["tracks"]:
        if tr["instrument"] in instruments:
            tr["gain_db"] = round(tr.get("gain_db", 0) + db, 2)
            names.append(tr.get("name", tr["instrument"]))
    if names:
        log.append(f"{label} {db:+} dB: " + ", ".join(names))


CHIP_DRUM = {"kick": {"period": 12, "decay": 1, "length": 0.12}, "heartbeat": {"period": 13, "decay": 2, "length": 0.2},
             "rim": {"period": 6, "decay": 2, "length": 0.18}, "knock": {"period": 9, "decay": 1, "length": 0.1},
             "hat": {"period": 1, "decay": 1, "length": 0.06}, "shaker": {"period": 0, "decay": 1, "length": 0.05},
             "impact": {"period": 14, "decay": 3, "length": 0.5}}


def to_chip(spec, log):
    """ファミコン風に置き換える: 和音→矩形波の高速アルペジオ、メロディ→矩形波、ベース→三角波、打楽器→ノイズ"""
    bpb = spec.get("beats_per_bar", 4)
    dropped = []
    for tr in spec["tracks"]:
        kind = tr["instrument"]
        name = tr.get("name", kind)
        if kind in CHIP_DRUM:
            tr["instrument"] = "noise"
            tr["params"] = dict(CHIP_DRUM[kind])
            tr["volume"] = 0.35 if kind in ("kick", "impact", "heartbeat") else 0.28 if kind in ("rim", "knock") else 0.14
        elif kind == "bass":
            tr["instrument"] = "triangle"
            tr["params"] = {}
            tr["volume"] = 0.45
            # 三角波は低すぎると重くこもるので、C2 より下を弾くならオクターブ上げる
            lows = [note_to_midi(c["bass"]) for c in spec.get("progression", []) if "bass" in c] if tr.get("source") == "progression" else \
                   [note_to_midi(x) for n in tr.get("notes", []) for x in (n[2] if isinstance(n[2], list) else [n[2]])]
            if lows and min(lows) < 36:
                if tr.get("source") == "progression":
                    tr["octave_shift"] = tr.get("octave_shift", 0) + 1
                else:
                    tr["notes"] = [[a, b, _shift(c, 12), d] for a, b, c, d in tr["notes"]]
                log.append(f"三角波のベース「{name}」を1オクターブ上げた(低すぎると重くこもるため)")
        elif kind in ("pad", "epiano") or tr.get("source") == "progression" and kind not in ("bass",):
            tr["instrument"] = "pulse"
            tr["params"] = {"duty": 0.125, "decay": 2, "sustain": 5, "release": 1}
            tr["fast_arp"] = 1
            tr["volume"] = 0.18
            if tr.get("source") == "progression" and tr.get("style", "sustain") == "sustain":
                tr["style"] = "hits"
                tr["pattern"] = [[b, 0.9, 0.7 if b % 2 == 0 else 0.55] for b in range(bpb)]
        elif kind in ("bell", "musicbox", "epiano"):
            tr["instrument"] = "pulse"
            tr["params"] = {"duty": 0.25, "decay": 5, "sustain": 9, "release": 1, "vibrato": 0.2, "vibrato_delay": 0.22}
            tr["volume"] = 0.38
        elif kind in ("drone", "metal"):
            tr["instrument"] = "pulse"
            tr["params"] = {"duty": 0.5, "sustain": 15, "vibrato": 0.15, "vibrato_delay": 0.5}
            tr["volume"] = 0.12
        elif kind in ("pulse", "triangle", "wave", "noise"):
            pass
        else:
            tr["mute"] = True
            dropped.append(name)
        for k in ("strum_ms", "delay", "eq"):
            tr.pop(k, None)
        tr["humanize_ms"] = 0
        tr["humanize_vel"] = 0
        tr["reverb"] = min(tr.get("reverb", 0.3), 0.1)
    if spec.get("textures"):
        dropped += [t.get("name", t["type"]) for t in spec["textures"]]
        spec["textures"] = []
    spec["swing"] = 0
    spec["reverb"] = {"seconds": 1.2, "damp": 6000, "level": 0.5}
    m = spec.setdefault("master", {})
    m.update({"drive": 0, "high_cut": 16000, "peak": 0.82})  # 矩形波はサンプル間のピークが出やすいので少し余裕を持たせる
    log.append("ファミコン風に置き換え(和音→矩形波アルペジオ、メロディ→矩形波、ベース→三角波、打楽器→ノイズ)")
    if dropped:
        log.append("チップ音源で置き換えられないので外した: " + ", ".join(dropped))


# ---------------------------------------------------------------- プリセット
PRESETS = {
    "night": "夜版: 少し遅く・暗く・響きを多く。打楽器とメロディを控えめに",
    "tense": "緊迫版: 速く・明るく(鋭く)・半音上げる。打楽器を強める",
    "calm": "静か版: 打楽器を抜き、少し遅く、響きを多く",
    "chip": "ファミコン版: 音色をチップ音源に置き換える",
    "title": "タイトル画面版: 少しゆったり、メロディを前に",
}


def make_variant(spec, preset=None, semitones=0, tempo_factor=None, title_suffix=None):
    """プリセットと個別の操作を当てた新しい指示書と、変更点のリストを返す"""
    from .arrange import expand
    s = copy.deepcopy(expand(spec))  # form のある曲は展開した形で作る(区間ごとの音符も一緒に移調できるように)
    log = []
    if s.get("type") == "sfx":
        raise ValueError("効果音の指示書にはバリエーションを作れません(ループ曲のみ)")
    if preset == "night":
        tempo(s, 0.88, log)
        brightness(s, 0.65, log)
        reverb_scale(s, 1.4, log)
        perc_gain(s, -6, log)
        role_gain(s, ("bell", "musicbox", "pulse"), -2, log, "メロディ")
    elif preset == "tense":
        tempo(s, 1.15, log)
        transpose(s, 1, log)
        brightness(s, 1.3, log)
        reverb_scale(s, 0.8, log)
        perc_gain(s, 2, log)
    elif preset == "calm":
        perc_gain(s, 0, log, mute=True)
        tempo(s, 0.9, log)
        reverb_scale(s, 1.3, log)
        brightness(s, 0.85, log)
    elif preset == "chip":
        to_chip(s, log)
    elif preset == "title":
        tempo(s, 0.95, log)
        role_gain(s, ("bell", "musicbox", "pulse"), 2, log, "メロディ")
        reverb_scale(s, 1.15, log)
    elif preset:
        raise ValueError(f"プリセットは {list(PRESETS)} のどれかです: {preset}")
    transpose(s, semitones, log)
    if tempo_factor:
        tempo(s, tempo_factor, log)
    m = s.get("master", {})
    if "gain_db" in m:
        m.pop("gain_db")
        log.append("master.gain_db を外した(音量は書き出し時に決め直す。必要なら --lock-gain で固定し直す)")
    suffix = title_suffix or (preset or "variant")
    s["title"] = f"{spec.get('title', 'untitled')} [{suffix}]"
    for k in ("_render_info", "_render_gain"):
        s.pop(k, None)
    return s, log
