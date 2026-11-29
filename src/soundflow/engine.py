"""
ループBGMレンダラー
指示書(JSON)を読み込み、numpyだけで各パートを合成して、継ぎ目のないループ音源を書き出す。

ループのしくみ:
  ループ長 L + 余韻 T の長さでレンダリングし、L を超えた余韻を先頭に足し戻す(折り返し)。
  リバーブ・ディレイは長さ L の「循環」処理でかけるので、最後から最初へ音が自然につながる。
"""
import json
import re
import numpy as np
from scipy.signal import butter, lfilter

SR = 44100
NOTE_RE = re.compile(r"^([A-Ga-g])([#b]?)(-?\d)$")
NOTE_BASE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def note_to_midi(n):
    if isinstance(n, (int, float)):
        return float(n)
    m = NOTE_RE.match(n.strip())
    if not m:
        raise ValueError(f"音名が読めません: {n}")
    letter, acc, octv = m.groups()
    v = NOTE_BASE[letter.upper()] + (1 if acc == "#" else -1 if acc == "b" else 0)
    return float(v + (int(octv) + 1) * 12)


def mtof(m):
    return 440.0 * 2 ** ((m - 69) / 12)


def env_adsr(n, a, d, s, r, gate):
    """n: 全サンプル数, gate: 鍵盤を押している秒数"""
    t = np.arange(n) / SR
    a = max(a, 1e-4)
    d = max(d, 1e-4)
    e = np.where(t < a, t / a,
        np.where(t < a + d, 1 - (1 - s) * (t - a) / d, s))
    # リリース
    rel = t >= gate
    if r > 0:
        level_at_gate = np.interp(gate, t, e) if gate < t[-1] else e[-1]
        e = np.where(rel, level_at_gate * np.exp(-(t - gate) / (r / 5)), e)
    else:
        e = np.where(rel, 0, e)
    return e


def lp(x, cutoff, order=2):
    cutoff = min(cutoff, SR * 0.45)
    b, a = butter(order, cutoff / (SR / 2), "low")
    return lfilter(b, a, x)


def hp(x, cutoff, order=2):
    b, a = butter(order, cutoff / (SR / 2), "high")
    return lfilter(b, a, x)


def bp(x, lo, hi, order=2):
    b, a = butter(order, [lo / (SR / 2), min(hi, SR * 0.45) / (SR / 2)], "band")
    return lfilter(b, a, x)


# ---------------------------------------------------------------- 楽器
def inst_pad(f, gate, vel, rng, p):
    rel = p.get("release", 3.0)
    n = int((gate + rel) * SR)
    t = np.arange(n) / SR
    out = np.zeros(n)
    detunes = p.get("detune", [-0.08, 0.0, 0.07])
    bright = p.get("brightness", 1.6)  # 大きいほど暗い
    nh = int(min(24, (SR * 0.4) // (f * 1.01)))
    for dt in detunes:
        fd = f * 2 ** (dt / 12)
        ph = rng.uniform(0, 2 * np.pi)
        vib = 0.002 * np.sin(2 * np.pi * rng.uniform(0.15, 0.3) * t)
        for h in range(1, nh + 1):
            out += np.sin(2 * np.pi * fd * h * t * (1 + vib) + ph * h) / h ** bright
    out /= len(detunes)
    e = env_adsr(n, p.get("attack", 1.8), 1.0, 0.85, rel, gate)
    out = lp(out, p.get("cutoff", 2200))
    return out * e * vel


def inst_epiano(f, gate, vel, rng, p):
    rel = p.get("release", 1.2)
    n = int((gate + rel) * SR)
    t = np.arange(n) / SR
    idx = (1.2 + 1.8 * vel) * np.exp(-t * 3.0)
    mod = np.sin(2 * np.pi * f * t)
    body = np.sin(2 * np.pi * f * t + idx * mod)
    tine = 0.18 * vel * np.sin(2 * np.pi * f * 14 * t) * np.exp(-t * 18)
    trem = 1 + p.get("tremolo", 0.12) * np.sin(2 * np.pi * 4.2 * t)
    decay = np.exp(-t * p.get("decay", 0.9))
    e = env_adsr(n, 0.004, 0.1, 1.0, rel, gate) * decay
    out = (body + tine) * e * trem
    return lp(out, p.get("cutoff", 3500)) * vel


def inst_bass(f, gate, vel, rng, p):
    rel = p.get("release", 0.4)
    n = int((gate + rel) * SR)
    t = np.arange(n) / SR
    x = np.sin(2 * np.pi * f * t) + 0.35 * np.sin(2 * np.pi * 2 * f * t) + 0.1 * np.sin(2 * np.pi * 3 * f * t)
    x = np.tanh(1.3 * x)
    e = env_adsr(n, 0.015, 0.6, 0.7, rel, gate)
    return lp(x * e, p.get("cutoff", 600)) * vel


def inst_bell(f, gate, vel, rng, p):
    rel = p.get("release", 3.0)
    n = int((gate + rel) * SR)
    t = np.arange(n) / SR
    ratio = p.get("ratio", 3.5)
    idx = 2.0 * vel * np.exp(-t * 2.5)
    x = np.sin(2 * np.pi * f * t + idx * np.sin(2 * np.pi * f * ratio * t))
    x += 0.25 * np.sin(2 * np.pi * f * 2.0 * t) * np.exp(-t * 1.5)
    e = env_adsr(n, 0.003, 0.2, 1.0, rel, gate) * np.exp(-t * p.get("decay", 0.8))
    return lp(x * e, p.get("cutoff", 6000)) * vel


def inst_kick(vel, rng, p):
    n = int(0.6 * SR)
    t = np.arange(n) / SR
    fr = 45 + 80 * np.exp(-t * 30)
    ph = 2 * np.pi * np.cumsum(fr) / SR
    x = np.sin(ph) * np.exp(-t * p.get("decay", 7))
    click = rng.normal(0, 1, n) * np.exp(-t * 400) * 0.15
    return lp(x + click, p.get("cutoff", 1500)) * vel


def inst_rim(vel, rng, p):
    n = int(0.25 * SR)
    t = np.arange(n) / SR
    tone = np.sin(2 * np.pi * 820 * t) * np.exp(-t * 60)
    noise = bp(rng.normal(0, 1, n), 1500, 6000) * np.exp(-t * 35) * 0.6
    return (tone * 0.5 + noise) * vel


def inst_hat(vel, rng, p):
    n = int(0.15 * SR)
    t = np.arange(n) / SR
    x = hp(rng.normal(0, 1, n), 7000) * np.exp(-t * p.get("decay", 45))
    return lp(x, 12000) * vel


def inst_shaker(vel, rng, p):
    n = int(0.12 * SR)
    t = np.arange(n) / SR
    e = (t / 0.02).clip(0, 1) * np.exp(-t * 35)
    return bp(rng.normal(0, 1, n), 4000, 11000) * e * vel


TONAL = {"pad": inst_pad, "epiano": inst_epiano, "bass": inst_bass, "bell": inst_bell}
PERC = {"kick": inst_kick, "rim": inst_rim, "hat": inst_hat, "shaker": inst_shaker}


# ---------------------------------------------------------------- 環境音
def pink_noise(n, rng):
    X = np.fft.rfft(rng.normal(0, 1, n))
    fr = np.fft.rfftfreq(n, 1 / SR)
    fr[0] = 1
    X /= np.sqrt(fr)
    x = np.fft.irfft(X, n)
    return x / np.max(np.abs(x))


def texture_vinyl(L, rng, p):
    hiss = circ_filter(pink_noise(L, rng), lo=300, hi=9000) * 0.25
    crackle = np.zeros(L)
    cnt = int(L / SR * p.get("crackles_per_sec", 6))
    pos = rng.integers(0, L - 200, cnt)
    for ps in pos:
        k = rng.integers(10, 120)
        crackle[ps:ps + k] += rng.normal(0, 1, k) * np.exp(-np.arange(k) / (k / 4)) * rng.uniform(0.2, 1)
    crackle = circ_filter(crackle, lo=1000, hi=12000)
    return hiss + crackle * 0.8


def texture_air(L, rng, p):
    x = pink_noise(L, rng)
    x = circ_filter(x, lo=80, hi=1200)
    # ゆっくり揺れる音量(ループ長で1周期になるよう整数回)
    t = np.arange(L) / L
    mod = 0.7 + 0.3 * np.sin(2 * np.pi * 3 * t)
    return x * mod


def texture_rain(L, rng, p):
    x = circ_filter(pink_noise(L, rng), lo=400, hi=9000) * 0.6
    drops = np.zeros(L)
    for ps in rng.integers(0, L - 400, int(L / SR * 25)):
        k = 300
        drops[ps:ps + k] += np.sin(2 * np.pi * rng.uniform(2000, 5000) * np.arange(k) / SR) * np.exp(-np.arange(k) / 40) * rng.uniform(0.1, 0.5)
    return x + drops


TEXTURE = {"vinyl": texture_vinyl, "air": texture_air, "rain": texture_rain}


# ---------------------------------------------------------------- 循環エフェクト
def circ_filter(x, lo=None, hi=None):
    """FFT上でのフィルタ(循環なのでループの継ぎ目が出ない)"""
    n = len(x)
    X = np.fft.rfft(x)
    fr = np.fft.rfftfreq(n, 1 / SR)
    g = np.ones_like(fr)
    if lo:
        g *= 1 / np.sqrt(1 + (lo / np.maximum(fr, 1e-3)) ** 4)
    if hi:
        g *= 1 / np.sqrt(1 + (fr / hi) ** 4)
    return np.fft.irfft(X * g, n)


def circ_reverb(x, seconds, damp, rng):
    """長さ L の循環畳み込みでリバーブ。左右で別のIRを使って広がりを出す。"""
    L = len(x)
    n_ir = min(int(seconds * SR), L - 1)
    t = np.arange(n_ir) / SR
    outs = []
    X = np.fft.rfft(x)
    for ch in range(2):
        ir = rng.normal(0, 1, n_ir) * np.exp(-t * 6.9 / seconds)
        ir[: int(0.012 * SR)] *= np.linspace(0, 1, int(0.012 * SR))  # プリディレイ風
        ir = lp(ir, damp)
        ir /= np.sqrt(np.sum(ir ** 2))
        full = np.zeros(L)
        full[:n_ir] = ir
        outs.append(np.fft.irfft(X * np.fft.rfft(full), L))
    return np.stack(outs, 1)


def circ_delay(x, delay_samples, feedback, repeats=8):
    out = np.zeros_like(x)
    g = 1.0
    for k in range(1, repeats + 1):
        g *= feedback
        out += g * np.roll(x, k * delay_samples, axis=0)
    return out


# ---------------------------------------------------------------- レンダリング
def fold(buf, L):
    out = buf[:L].copy()
    tail = buf[L:]
    i = 0
    while i < len(tail):
        seg = tail[i:i + L]
        out[: len(seg)] += seg
        i += L
    return out


def pan_gains(p):
    p = np.clip(p, -1, 1)
    a = (p + 1) * np.pi / 4
    return np.cos(a), np.sin(a)


def validate(spec):
    """よくある書き間違いを分かりやすいエラーにする"""
    for k in ("bpm", "bars", "tracks"):
        if k not in spec:
            raise ValueError(f"指示書に '{k}' がありません")
    prog = spec.get("progression", [])
    for i, tr in enumerate(spec["tracks"]):
        nm = tr.get("name", f"#{i}")
        inst = tr.get("instrument")
        if inst not in TONAL and inst not in PERC:
            raise ValueError(f"トラック {nm}: 未知の instrument '{inst}'。使えるもの: {sorted(TONAL) + sorted(PERC)}")
        if tr.get("source") == "progression":
            if not prog:
                raise ValueError(f"トラック {nm}: source=progression ですが progression がありません")
            if tr.get("style", "sustain") != "sustain" and "pattern" not in tr:
                raise ValueError(f"トラック {nm}: style={tr.get('style')} には pattern が必要です")
        if inst in PERC and "pattern_steps" not in tr and "notes" not in tr:
            raise ValueError(f"トラック {nm}: 打楽器には pattern_steps か notes が必要です")
        for n in tr.get("notes", []):
            if len(n) != 4:
                raise ValueError(f"トラック {nm}: notes の要素は [開始拍, 長さ, 音名, 強さ] の4つです: {n}")
    if prog and len(prog) != spec["bars"]:
        raise ValueError(f"progression の長さ({len(prog)})が bars({spec['bars']})と一致しません")
    for tx in spec.get("textures", []):
        if tx.get("type") not in TEXTURE:
            raise ValueError(f"未知の texture '{tx.get('type')}'。使えるもの: {sorted(TEXTURE)}")


def render(spec):
    validate(spec)
    rng = np.random.default_rng(spec.get("seed", 1))
    bpm = spec["bpm"]
    bpb = spec.get("beats_per_bar", 4)
    bars = spec["bars"]
    spb = 60.0 / bpm
    L = int(round(bars * bpb * spb * SR))
    TAIL = int(8 * SR)
    swing = spec.get("swing", 0.0)

    def beat_to_sample(b):
        # スウィング: 8分裏を後ろにずらす
        frac = b % 1
        if swing and abs(frac - 0.5) < 1e-6:
            b += swing * 0.5
        return int(round(b * spb * SR))

    master = np.zeros((L, 2))
    reverb_send = np.zeros(L)
    prog = spec.get("progression", [])

    for tr in spec["tracks"]:
        if tr.get("mute"):
            continue
        kind = tr["instrument"]
        vol = tr.get("volume", 0.5)
        params = tr.get("params", {})
        hum_t = tr.get("humanize_ms", 8) / 1000
        hum_v = tr.get("humanize_vel", 0.08)
        bar_from, bar_to = tr.get("bars", [1, bars])
        buf = np.zeros(L + TAIL)

        events = []  # (start_beat, len_beats, [midi], vel)
        src = tr.get("source")
        if src == "progression":
            style = tr.get("style", "sustain")
            octv = tr.get("octave_shift", 0) * 12
            for bi, chord in enumerate(prog):
                bar_no = bi + 1
                if not (bar_from <= bar_no <= bar_to):
                    continue
                notes = [note_to_midi(n) + octv for n in chord["notes"]]
                root = note_to_midi(chord["bass"]) + octv if "bass" in chord else min(notes)
                b0 = bi * bpb
                if style == "sustain":
                    events.append((b0, bpb, notes, tr.get("velocity", 0.7)))
                elif style == "hits":
                    for (hb, hl, hv) in tr["pattern"]:
                        events.append((b0 + hb, hl, notes, hv))
                elif style == "root":
                    for (hb, hl, hv) in tr["pattern"]:
                        events.append((b0 + hb, hl, [root], hv))
                elif style == "arp":
                    seq = sorted(notes)
                    for k, (hb, hl, hv) in enumerate(tr["pattern"]):
                        events.append((b0 + hb, hl, [seq[k % len(seq)]], hv))
        for ev in tr.get("notes", []):
            sb, ln, pitch, v = ev
            bar_no = int(sb // bpb) + 1
            if not (bar_from <= bar_no <= bar_to):
                continue
            ps = pitch if isinstance(pitch, list) else [pitch]
            events.append((sb, ln, [note_to_midi(x) for x in ps], v))
        for bi in range(bars):
            bar_no = bi + 1
            if not (bar_from <= bar_no <= bar_to) or "pattern_steps" not in tr:
                continue
            steps = tr["pattern_steps"]
            n_steps = len(steps)
            for si, c in enumerate(steps):
                if c in "xX":
                    events.append((bi * bpb + si * bpb / n_steps, 0.25, [], 1.0 if c == "X" else 0.6))

        strum = tr.get("strum_ms", 0) / 1000
        for (sb, ln, midis, v) in events:
            v = max(0.05, v * (1 + rng.uniform(-hum_v, hum_v)))
            start = beat_to_sample(sb) + int(rng.uniform(-hum_t, hum_t) * SR)
            if kind in PERC:
                wav = PERC[kind](v, rng, params)
                s = start % L
                buf[s:s + len(wav)] += wav[: len(buf) - s]
                continue
            gate = ln * spb
            for k, m in enumerate(midis):
                wav = TONAL[kind](mtof(m), gate, v, rng, params)
                s = (start + int(k * strum * SR)) % L
                end = min(len(buf), s + len(wav))
                buf[s:end] += wav[: end - s]

        mono = fold(buf, L) * vol
        if "delay" in tr:
            d = tr["delay"]
            ds = int(round(d.get("beats", 0.75) * spb * SR))
            dl = circ_delay(mono, ds, d.get("feedback", 0.35))
            mono = mono + circ_filter(dl, lo=200, hi=d.get("hi", 4000)) * d.get("mix", 0.4)
        gl, gr = pan_gains(tr.get("pan", 0))
        master[:, 0] += mono * gl
        master[:, 1] += mono * gr
        reverb_send += mono * tr.get("reverb", 0.3)

    for tx in spec.get("textures", []):
        x = TEXTURE[tx["type"]](L, rng, tx.get("params", {}))
        x = x / (np.max(np.abs(x)) + 1e-9) * tx.get("volume", 0.05)
        x2 = np.roll(x, L // 3)  # 左右でずらして広がり
        master[:, 0] += x
        master[:, 1] += x2

    rv = spec.get("reverb", {"seconds": 4.0, "damp": 5000})
    wet = circ_reverb(reverb_send, rv.get("seconds", 4.0), rv.get("damp", 5000), rng)
    master += wet * rv.get("level", 1.0)

    # マスター: 循環EQ → ソフトサチュレーション → 正規化
    mq = spec.get("master", {})
    for ch in range(2):
        master[:, ch] = circ_filter(master[:, ch], lo=mq.get("low_cut", 30), hi=mq.get("high_cut", 14000))
    master /= np.max(np.abs(master)) + 1e-9
    master = np.tanh(master * mq.get("drive", 1.2)) / np.tanh(mq.get("drive", 1.2))
    master *= mq.get("peak", 0.89)
    return master


def load_spec(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)
