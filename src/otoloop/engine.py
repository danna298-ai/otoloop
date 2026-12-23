"""
ループBGMレンダラー
指示書(JSON)を読み込み、numpyだけで各パートを合成して、継ぎ目のないループ音源を書き出す。

ループのしくみ:
  ループ長 L + 余韻 T の長さでレンダリングし、L を超えた余韻を先頭に足し戻す(折り返し)。
  リバーブ・ディレイは長さ L の「循環」処理でかけるので、最後から最初へ音が自然につながる。
"""
import json
import re
import zlib
import numpy as np
import scipy.fft as sfft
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
    # 倍音は cutoff の4倍まで(それより上は 1/h^bright とローパスで -50dB 以下になり聞こえない。長い曲で速くするため)
    nh = int(max(1, min(24, (SR * 0.4) // (f * 1.01), np.ceil(4 * p.get("cutoff", 2200) / f))))
    for dt in detunes:
        fd = f * 2 ** (dt / 12)
        ph = rng.uniform(0, 2 * np.pi)
        vib = 0.002 * np.sin(2 * np.pi * rng.uniform(0.15, 0.3) * t)
        # sin(h*θ) を毎回計算する代わりに、e^{iθ} を掛けていって倍音を作る(同じ結果で数倍速い)
        z = np.exp(1j * (2 * np.pi * fd * t * (1 + vib) + ph))
        zh = z.copy()
        for h in range(1, nh + 1):
            out += zh.imag / h ** bright
            zh *= z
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


# ---------------------------------------------------------------- ホラー・効果音向け
def _phase(freq_curve):
    return 2 * np.pi * np.cumsum(freq_curve) / SR


def inst_drone(f, gate, vel, rng, p):
    """うなりを含む持続音。intervals(半音)で重ねる音程、drift で音程の揺れ、motion で明るさの揺れ"""
    rel = p.get("release", 4.0)
    n = int((gate + rel) * SR)
    t = np.arange(n) / SR
    out = np.zeros(n)
    intervals = p.get("intervals", [0, 0.15, 7.0, 13.0])
    drift = p.get("drift", 0.25)  # 半音
    motion = p.get("motion", 0.6)
    for iv in intervals:
        fr = f * 2 ** (iv / 12)
        lfo = drift * np.sin(2 * np.pi * rng.uniform(0.03, 0.09) * t + rng.uniform(0, 6.28))
        ph = _phase(fr * 2 ** (lfo / 12))
        bright = 0.5 + 0.5 * motion * np.sin(2 * np.pi * rng.uniform(0.02, 0.07) * t + rng.uniform(0, 6.28))
        nh = int(min(10, (SR * 0.4) // (fr * 1.2)))
        for h in range(1, nh + 1):
            out += np.sin(h * ph) / h ** 1.5 * (bright ** (h - 1))
    out /= len(intervals)
    e = env_adsr(n, p.get("attack", 3.0), 1.0, 0.9, rel, gate)
    return lp(out * e, p.get("cutoff", 1500)) * vel


METAL_RATIOS = [1.0, 2.756, 5.404, 8.933, 13.344, 18.64]


def inst_metal(f, gate, vel, rng, p):
    """金属音。bowed=true で弓でこすったような持続音、false で叩いた音"""
    bowed = p.get("bowed", True)
    rel = p.get("release", 2.5 if bowed else 0.5)
    ring = p.get("ring", 4.0)
    n = int((gate + rel + (0 if bowed else ring)) * SR)
    t = np.arange(n) / SR
    out = np.zeros(n)
    for k, r in enumerate(METAL_RATIOS):
        fr = f * r * (1 + rng.uniform(-0.004, 0.004))
        if fr > SR * 0.45:
            break
        amp = 1 / (k + 1) ** 0.8
        if bowed:
            jitter = 1 + 0.25 * lp(rng.normal(0, 1, n), 8, 1) * 40
            beat = 1 + 0.3 * np.sin(2 * np.pi * rng.uniform(0.5, 3) * t)
            out += amp * np.sin(2 * np.pi * fr * t + rng.uniform(0, 6.28)) * jitter * beat
        else:
            out += amp * np.sin(2 * np.pi * fr * t) * np.exp(-t * (1.0 + k * 1.5) / ring * 3)
    if bowed:
        e = env_adsr(n, p.get("attack", 0.8), 0.5, 0.8, rel, gate)
        scrape = bp(rng.normal(0, 1, n), f * 2, min(f * 12, 12000)) * 0.15 * p.get("scrape", 1.0)
        out = (out + scrape) * e
    else:
        out *= env_adsr(n, 0.001, 0.05, 1.0, 0.0, n / SR)
        out[: int(0.004 * SR)] += rng.normal(0, 0.5, int(0.004 * SR))
    return lp(out, p.get("cutoff", 9000)) * vel * 0.6


def inst_musicbox(f, gate, vel, rng, p):
    """オルゴール。detune(セント)とwow(テープのよれ)で狂わせられる"""
    ring = p.get("ring", 2.2)
    n = int((ring + 0.2) * SR)
    t = np.arange(n) / SR
    cents = rng.uniform(-1, 1) * p.get("detune", 0)
    wow = p.get("wow", 0) * np.sin(2 * np.pi * p.get("wow_rate", 0.7) * t + rng.uniform(0, 6.28))
    fr = f * 2 ** ((cents + wow * 100) / 1200)
    ph = _phase(fr)
    x = np.sin(ph) + 0.35 * np.sin(ph * 3.01) * np.exp(-t * 6) + 0.2 * np.sin(ph * 5.43) * np.exp(-t * 12)
    x *= np.exp(-t * 4.5 / ring)
    x[: int(0.002 * SR)] *= np.linspace(0, 1, int(0.002 * SR))
    return lp(x, p.get("cutoff", 7000)) * vel


def inst_riser(f, gate, vel, rng, p):
    """だんだん高く・大きくなる音(長さ=gate)。semitones で上がる幅"""
    n = int((gate + p.get("release", 0.05)) * SR)
    t = np.arange(n) / SR
    prog = np.clip(t / max(gate, 1e-3), 0, 1)
    curve = prog ** p.get("curve", 2.0)
    fr = f * 2 ** (p.get("semitones", 24) * curve / 12)
    tone = np.sin(_phase(fr)) + 0.5 * np.sin(_phase(fr * 1.5 * 1.003))
    noise = rng.normal(0, 1, n)
    # 帯域を少しずつ上げたノイズを継ぎ合わせて、上昇するノイズにする
    bands = 6
    nz = np.zeros(n)
    for b in range(bands):
        c0 = 200 * 2 ** (b * 1.2)
        w = np.exp(-((curve * (bands - 1) - b) ** 2) / 0.8)
        nz += bp(noise, c0, c0 * 2.5) * w
    x = tone * p.get("tone", 0.5) + nz * p.get("noise", 0.8)
    amp = (0.05 + 0.95 * curve) * (t <= gate + 1e-9)
    tail = np.exp(-np.clip(t - gate, 0, None) / 0.01)
    return x * amp * tail * vel * 0.6


def inst_whoosh(f, gate, vel, rng, p):
    """風を切る音(長さ=gate)。f は中心の音の高さの目安"""
    n = int(gate * SR)
    t = np.arange(n) / SR
    prog = t / max(gate, 1e-3)
    noise = rng.normal(0, 1, n)
    out = np.zeros(n)
    bands = 7
    for b in range(bands):
        c0 = f * 2 ** (b * 0.6)
        w = np.exp(-((prog * (bands - 1) - b) ** 2) / 1.5)
        if p.get("down", False):
            w = w[::-1]
        out += bp(noise, c0, min(c0 * 2, SR * 0.44)) * w
    env = np.sin(np.pi * prog) ** p.get("sharpness", 2.0)
    return out * env * vel * 0.8


def inst_heartbeat(vel, rng, p):
    """心音(ドクン)。1回の打点で2つの鼓動を鳴らす"""
    n = int(0.9 * SR)
    t = np.arange(n) / SR
    out = np.zeros(n)
    for off, amp in [(0.0, 1.0), (p.get("gap", 0.22), 0.7)]:
        tt = np.clip(t - off, 0, None)
        on = t >= off
        fr = 38 + 30 * np.exp(-tt * 25)
        x = np.sin(_phase(fr * on)) * np.exp(-tt * 14) * on
        out += x * amp
    return lp(out, p.get("cutoff", 180)) * vel * 1.5


def inst_knock(vel, rng, p):
    """木のドアを拳で叩く「コン」。body(板の鳴る高さ Hz。低いほど厚い扉)、hardness(0〜1。硬い拳・薄い板ほど高く)"""
    n = int(0.35 * SR)
    t = np.arange(n) / SR
    hard = float(p.get("hardness", 0.6))
    body = float(p.get("body", 260))
    if body < 200:  # 古い指示書の値(150 前後)は「ポン」と丸く鳴るので、板の高さに引き上げる
        body = 200 + (body - 100) * 1.2
    body *= rng.uniform(0.97, 1.03)
    # 板の振動: 低いほど長く、高い成分ほどすぐ消える。純音にならないよう少しずつずらした成分を重ねる
    modes = [(1.0, 1.0, 55), (1.58, 0.7, 80), (2.37, 0.55, 110), (3.6, 0.35, 160), (5.1, 0.25, 220)]
    tone = np.zeros(n)
    for r, a, d in modes:
        f = body * r * rng.uniform(0.98, 1.02)
        tone += a * np.sin(2 * np.pi * f * t + rng.uniform(0, 6.28)) * np.exp(-t * d)
    # 拳が当たった瞬間の硬い音(数ミリ秒の明るいノイズ)と、板の中の空気が鳴る短いノイズ
    noise = rng.normal(0, 1, n)
    click = bp(noise, 1500 + 2500 * hard, 9000) * np.exp(-t * 400)
    knock = bp(noise, body * 0.8, body * 6) * np.exp(-t * 70)
    x = tone * 0.55 + knock * 1.4 + click * (0.5 + 0.8 * hard)
    x[: int(0.0015 * SR)] *= np.linspace(0, 1, int(0.0015 * SR))
    x = hp(x, 90)
    # 当たった瞬間だけが飛び出すと音量をそろえたとき全体が小さくなるので、頭を軽く丸める
    pk = float(np.max(np.abs(x))) + 1e-12
    x = np.tanh(x / pk * 2.0) / np.tanh(2.0) * pk
    return x * vel * 0.8


def inst_impact(vel, rng, p):
    """ドーンという衝撃音(ジャンプスケアの頭など)"""
    dur = p.get("length", 3.0)
    n = int(dur * SR)
    t = np.arange(n) / SR
    fr = 28 + 70 * np.exp(-t * 8)
    sub = np.sin(_phase(fr)) * np.exp(-t * 2.2 / dur * 3)
    crack = rng.normal(0, 1, n) * np.exp(-t * 18)
    crack = lp(crack, 3000) + 0.3 * hp(crack, 3000)
    x = np.tanh(2.0 * (sub + crack * p.get("crack", 0.6)))
    return x * vel


def inst_crawl(f, gate, vel, rng, p):
    """何かが床を這う音(長さ=音符の長さ)。体を引きずる摩擦音 + 床に手をつく鈍い音 + 爪のカチカチ。
    f は体の大きさの目安(低いほど大きい)。speed: 1秒あたりの動き / drag / clicks / wet(湿った音) / irregular(ぎこちなさ)"""
    n = int((gate + 0.4) * SR)
    out = np.zeros(n)
    speed = p.get("speed", 1.4)
    irregular = p.get("irregular", 0.4)
    t0 = rng.uniform(0, 0.15)
    strokes = []
    while t0 < gate:
        strokes.append(t0)
        t0 += (1 / speed) * (1 + irregular * rng.uniform(-1, 1))
    for ts in strokes:
        T = min((1 / speed) * rng.uniform(0.6, 1.0), gate - ts + 0.3)
        m = int(T * SR)
        s0 = int(ts * SR)
        if m <= 10 or s0 >= n:
            continue
        tt = np.arange(m) / SR
        # 引きずる摩擦: ざらついたノイズを、ゆっくり立ち上がってすっと消える形に
        env = np.sin(np.pi * np.clip(tt / T, 0, 1)) ** 1.5
        rough = np.abs(lp(rng.normal(0, 1, m), 35, 1)) * 25
        lo_f = rng.uniform(250, 600)
        drag = bp(rng.normal(0, 1, m), lo_f, lo_f * rng.uniform(4, 8)) * env * (0.4 + rough) * p.get("drag", 1.0)
        # 手(体)をつく鈍い音
        th = int(0.12 * SR)
        thump = np.sin(2 * np.pi * f * rng.uniform(0.8, 1.2) * np.arange(th) / SR) * np.exp(-np.arange(th) / SR * 35)
        thump = lp(thump + 0.3 * rng.normal(0, 1, th) * np.exp(-np.arange(th) / SR * 60), 900) * rng.uniform(0.6, 1.0)
        seg = drag * 0.6
        seg[:th] += thump * 0.9 if th <= m else 0
        # 爪のカチカチ
        for _ in range(rng.poisson(p.get("clicks", 1.5))):
            c0 = int(rng.uniform(0, max(T - 0.05, 0.01)) * SR)
            cl = int(0.006 * SR)
            if c0 + cl < m:
                seg[c0:c0 + cl] += bp(rng.normal(0, 1, cl), 2500, 7000) * np.exp(-np.arange(cl) / (cl / 4)) * rng.uniform(0.4, 1.0)
        # 湿った音(ぬちゃっ)
        if p.get("wet", 0) > 0:
            w = int(0.09 * SR)
            ww = np.arange(w) / SR
            sweep = np.sin(2 * np.pi * np.cumsum(300 + 900 * ww / 0.09) / SR) * np.exp(-ww * 30)
            sq = bp(rng.normal(0, 1, w), 300, 1500) * np.exp(-ww * 25)
            k0 = int(rng.uniform(0.1, 0.6) * m)
            if k0 + w < m:
                seg[k0:k0 + w] += (sweep * 0.4 + sq) * p["wet"]
        end = min(n, s0 + m)
        out[s0:end] += seg[: end - s0]
    return out * vel * 0.8


# ---------------------------------------------------------------- 生楽器っぽい音色
def inst_pluck(f, gate, vel, rng, p):
    """弦をはじく音(ギター・ハープ・ピチカート)。Karplus-Strong 法。
    decay: 響きが消えるまでの秒数(-60dB)、brightness: 0〜1(はじく強さ・硬さ)、position: はじく位置 0〜0.5(小さいほど硬い音)、
    release: 離した後の消え方(秒。弦を押さえて止める速さ)、body: 胴鳴りの量"""
    decay = p.get("decay", 3.0)
    rel = p.get("release", 0.15)
    n = int((min(gate, decay) + rel + 0.05) * SR)
    P = SR / f  # 1周期のサンプル数
    N = max(2, int(P - 0.5 - 0.1))
    d = P - 0.5 - N  # 残りを分数遅延(オールパス)で補って正確な音程にする
    c = (1 - d) / (1 + d)
    g = 10 ** (-3 * (P / SR) / decay)
    # はじいた瞬間の励振: 明るさに応じて削ったノイズ + はじく位置のくし形
    L = int(P)
    exc = rng.uniform(-1, 1, L)
    bright = p.get("brightness", 0.6)
    exc = lp(exc, 800 + 9000 * bright, 1)
    pos = int(L * p.get("position", 0.2))
    if pos > 0:
        exc[pos:] -= exc[:-pos]
    x = np.zeros(n)
    x[:L] = exc
    a = np.zeros(N + 3)
    a[0], a[1] = 1.0, c
    a[N] -= g / 2 * c
    a[N + 1] -= g / 2 * (c + 1)
    a[N + 2] -= g / 2
    y = lfilter([1.0, c], a, x)
    t = np.arange(n) / SR
    env = np.where(t < gate, 1.0, np.exp(-(t - gate) / max(rel / 5, 1e-3)))
    y = y * env
    if p.get("body", 0.3):
        y = y + bp(y, 90, 260) * p.get("body", 0.3) * 2
    y[: int(0.0015 * SR)] *= np.linspace(0, 1, int(0.0015 * SR))
    return y / (np.max(np.abs(y)) + 1e-9) * vel * 0.6


def inst_strings(f, gate, vel, rng, p):
    """弦楽合奏(バイオリン〜チェロの合奏っぽい持続音)。
    attack / release(秒)、vibrato(半音)、vibrato_delay、players(重ねる人数)、bow(弓のこすれる音の量)、cutoff"""
    rel = p.get("release", 0.6)
    n = int((gate + rel) * SR)
    t = np.arange(n) / SR
    players = p.get("players", 5)
    out = np.zeros(n)
    nh = int(min(30, (SR * 0.45) // (f * 1.03)))
    vib_on = np.clip((t - p.get("vibrato_delay", 0.25)) / 0.4, 0, 1)
    for k in range(players):
        det = rng.uniform(-0.12, 0.12)  # 人による音程のずれ(半音)
        rate = rng.uniform(4.8, 6.2)
        vib = p.get("vibrato", 0.12) * vib_on * np.sin(2 * np.pi * rate * t + rng.uniform(0, 6.28))
        fr = f * 2 ** ((det + vib) / 12)
        ph = 2 * np.pi * np.cumsum(fr) / SR + rng.uniform(0, 6.28)
        for h in range(1, nh + 1):
            out += np.sin(h * ph) / h ** 1.1
    out /= players
    bow = bp(rng.normal(0, 1, n), min(f * 4, 6000), min(f * 16, 14000)) * p.get("bow", 0.25) * (1 + 0.5 * lp(rng.normal(0, 1, n), 6, 1) * 30)
    env = env_adsr(n, p.get("attack", 0.35), 0.3, 0.9, rel, gate)
    y = lp(out + bow, p.get("cutoff", 5500))
    return y * env * vel * 0.7


VOWELS = {  # フォルマント(Hz)と帯域幅
    "a": [(800, 80), (1150, 90), (2900, 120), (3900, 130)],
    "o": [(450, 70), (800, 80), (2830, 100), (3800, 130)],
    "u": [(325, 50), (700, 60), (2530, 170), (3500, 180)],
    "e": [(400, 60), (1700, 90), (2600, 100), (3350, 120)],
    "i": [(290, 50), (1870, 90), (2800, 100), (3250, 120)],
}


def _resonator(x, fc, bw):
    r = np.exp(-np.pi * bw / SR)
    th = 2 * np.pi * fc / SR
    return lfilter([1 - r], [1, -2 * r * np.cos(th), r * r], x)


def inst_choir(f, gate, vel, rng, p):
    """合唱風の声(あー・おー など)。フォルマント合成。
    vowel: a / o / u / e / i、voices(重ねる人数)、vibrato、breath(息の量)、attack、release"""
    rel = p.get("release", 0.8)
    n = int((gate + rel) * SR)
    t = np.arange(n) / SR
    vowel = VOWELS.get(p.get("vowel", "a"), VOWELS["a"])
    voices = p.get("voices", 4)
    nh = int(min(60, 5000 // f))
    out = np.zeros(n)
    vib_on = np.clip((t - 0.3) / 0.5, 0, 1)
    for k in range(voices):
        det = rng.uniform(-0.15, 0.15)
        vib = p.get("vibrato", 0.15) * vib_on * np.sin(2 * np.pi * rng.uniform(4.5, 5.8) * t + rng.uniform(0, 6.28))
        jitter = 0.03 * lp(rng.normal(0, 1, n), 4, 1) * 30
        fr = f * 2 ** ((det + vib + jitter) / 12)
        ph = 2 * np.pi * np.cumsum(fr) / SR
        src = np.zeros(n)
        for h in range(1, nh + 1):
            src += np.sin(h * ph) / h ** 0.9  # 声帯の音(倍音の多い音)
        shift = rng.uniform(0.95, 1.06)  # 人による声の違い
        v = np.zeros(n)
        for i, (fc, bw) in enumerate(vowel):
            v += _resonator(src, fc * shift, bw) * (1.0, 0.6, 0.25, 0.15)[i]
        out += v
    out /= voices
    breath = bp(rng.normal(0, 1, n), 1500, 6000) * p.get("breath", 0.15) * 3
    env = env_adsr(n, p.get("attack", 0.4), 0.3, 0.9, rel, gate)
    y = out / (np.max(np.abs(out)) + 1e-9) + breath
    return lp(y, p.get("cutoff", 7000)) * env * vel * 0.6


# ---------------------------------------------------------------- UI・機械の効果音向け
def inst_tone(f, gate, vel, rng, p):
    """シンプルな電子音。UIの音(決定・キャンセル・通知など)向け。
    wave: sine / triangle / square / saw、slide(半音)と slide_time で音程を滑らせる、vibrato、attack、decay(秒)、release"""
    rel = p.get("release", 0.05)
    n = int((gate + rel + 0.01) * SR)
    t = np.arange(n) / SR
    fr = np.full(n, float(f))
    if p.get("slide"):
        fr = fr * 2 ** (p["slide"] * np.clip(t / max(p.get("slide_time", gate), 1e-3), 0, 1) ** p.get("slide_curve", 1.0) / 12)
    if p.get("vibrato"):
        fr = fr * 2 ** (p["vibrato"] * np.sin(2 * np.pi * p.get("vibrato_rate", 7) * t) / 12)
    ph = np.cumsum(fr / SR) % 1.0
    w = p.get("wave", "sine")
    if w == "sine":
        y = np.sin(2 * np.pi * ph)
    elif w == "triangle":
        y = 1 - 4 * np.abs(ph - 0.5)
    else:
        nh = int(min(40, (SR * 0.45) // max(np.max(fr), 1)))
        y = np.zeros(n)
        for h in range(1, nh + 1):
            if w == "square" and h % 2 == 0:
                continue
            y += np.sin(2 * np.pi * h * np.cumsum(fr / SR)) / h
        y *= 0.8 if w == "square" else 0.6
    env = env_adsr(n, p.get("attack", 0.003), p.get("decay", gate), p.get("sustain", 0.0 if "decay" in p else 1.0), rel, gate)
    return lp(y * env, p.get("cutoff", 12000)) * vel * 0.6


def inst_hiss(f, gate, vel, rng, p):
    """蒸気・空気が抜ける音(長さ=音符の長さ)。lo/hi で帯域、attack/release で立ち上がりと消え方"""
    rel = p.get("release", 0.3)
    n = int((gate + rel) * SR)
    x = bp(rng.normal(0, 1, n), p.get("lo", 1500), p.get("hi", 9000))
    t = np.arange(n) / SR
    flutter = 1 + p.get("flutter", 0.2) * lp(rng.normal(0, 1, n), 20, 1) * 20
    env = env_adsr(n, p.get("attack", 0.01), 0.1, 1.0, rel, gate)
    return x * env * flutter * vel * 0.7


def inst_click(vel, rng, p):
    """短いクリック音(ボタン・スイッチ)。tone で音の高さ、length(秒)"""
    length = p.get("length", 0.03)
    n = int(length * SR)
    t = np.arange(n) / SR
    tone = p.get("tone", 2500)
    body = np.sin(2 * np.pi * tone * t) * np.exp(-t * 400 / max(length / 0.03, 0.2))
    tick = bp(rng.normal(0, 1, n), tone * 0.8, min(tone * 3, 16000)) * np.exp(-t * 900)
    return (body * 0.6 + tick) * vel * 0.8


def inst_clank(vel, rng, p):
    """金属がぶつかる短い音(歯車・レバー・工具)。size が大きいほど低く長い"""
    size = p.get("size", 1.0)
    ring = 0.35 * size
    n = int((ring + 0.05) * SR)
    t = np.arange(n) / SR
    f0 = rng.uniform(380, 520) / size
    out = np.zeros(n)
    for k, r in enumerate(METAL_RATIOS):
        fr = f0 * r * (1 + rng.uniform(-0.01, 0.01))
        if fr > SR * 0.45:
            break
        out += np.sin(2 * np.pi * fr * t) * np.exp(-t * (6 + 4 * k) / size) / (k + 1) ** 0.6
    out += bp(rng.normal(0, 1, n), 1500, 8000) * np.exp(-t * 120) * 0.8
    return np.tanh(out * 1.5) * vel * 0.6


def _grains(n, rng, count, lo, hi, decay=900.0, spread=None):
    """細かい粒(パキッ・ジャリッ)を count 個ばらまいた音。spread 秒の範囲に、前ほど密に置く"""
    out = np.zeros(n)
    if count <= 0:
        return out
    m = int(0.006 * SR)
    tt = np.arange(m) / SR
    span = int((spread if spread is not None else n / SR) * SR)
    pos = (rng.power(0.6, count) * max(span - m, 1)).astype(int)
    for i in pos:
        g = rng.normal(0, 1, m) * np.exp(-tt * decay * rng.uniform(0.6, 1.4))
        out[i:i + m] += g[: n - i] * rng.uniform(0.3, 1.0)
    return bp(out, lo, min(hi, SR * 0.45))


FOOT_SURFACES = ("wood", "stone", "grass", "gravel", "metal", "snow")


def inst_footstep(vel, rng, p):
    """足音1歩(かかと→つま先)。surface: wood / stone / grass / gravel / metal / snow、
    weight(0.5〜1.5。重いほど低く強い)、roll(かかとからつま先までの秒。走るなら短く)。
    同じ指示でも1歩ごとに少しずつ変わる"""
    surf = p.get("surface", "stone")
    if surf not in FOOT_SURFACES:
        raise ValueError(f"footstep の surface は {', '.join(FOOT_SURFACES)} のどれか(指定: {surf})")
    w = float(p.get("weight", 1.0))
    roll = p.get("roll", 0.05) * rng.uniform(0.8, 1.25)
    n = int(0.45 * SR)
    t = np.arange(n) / SR
    out = np.zeros(n)
    for off, amp in [(0.0, 1.0), (roll, rng.uniform(0.45, 0.7))]:
        k = int(off * SR)
        tt = t[: n - k]
        m = len(tt)

        def norm(y):
            return y / (float(np.max(np.abs(y))) + 1e-9)

        noise = rng.normal(0, 1, m)
        # かかとの「ドッ」は低いノイズの塊(純音にすると太鼓に聞こえる)
        thump = norm(lp(noise, 180 / w ** 0.5) * np.exp(-tt * 40 / w))
        # 靴底がこすれる「ザッ」: 立ち上がりが少し遅く、30〜60ms 続くノイズ
        scuff_env = (1 - np.exp(-tt * 250)) * np.exp(-tt * 38)
        if surf == "wood":
            body = rng.uniform(220, 320) / w ** 0.4
            plank = norm(np.sin(2 * np.pi * body * tt) * np.exp(-tt * 70)
                         + 0.6 * np.sin(2 * np.pi * body * 2.3 * tt) * np.exp(-tt * 110))
            x = (0.55 * thump + 0.5 * norm(bp(noise, 500, 3500) * scuff_env)
                 + 0.35 * plank + 0.45 * norm(bp(noise, 1500, 6000) * np.exp(-tt * 220)))
        elif surf == "stone":
            x = (0.6 * thump + 0.6 * norm(bp(noise, 900, 6000) * scuff_env)
                 + 0.55 * norm(bp(noise, 2500, 9000) * np.exp(-tt * 180))
                 + 0.5 * norm(_grains(m, rng, 8, 2000, 8000, 1500, 0.06) + 1e-9))
        elif surf == "metal":
            f0 = rng.uniform(380, 520) / w ** 0.5
            ring = sum(np.sin(2 * np.pi * f0 * r * tt) * np.exp(-tt * (25 + 10 * j)) / (j + 1)
                       for j, r in enumerate((1.0, 2.756, 5.404)))
            x = (0.5 * thump + 0.4 * norm(bp(noise, 800, 5000) * scuff_env)
                 + 0.3 * norm(ring) + 0.55 * norm(hp(noise, 3000) * np.exp(-tt * 140)))
        elif surf == "grass":
            rustle = bp(noise, 1800, 8000) * np.exp(-tt * 22) * np.clip(1 + lp(rng.normal(0, 1, m), 60, 1) * 15, 0, None)
            x = 0.3 * thump + 0.7 * norm(rustle) + 0.5 * norm(_grains(m, rng, 14, 2500, 9000, 1400, 0.12) + 1e-9)
        elif surf == "gravel":
            x = (0.45 * thump + 0.3 * norm(bp(noise, 600, 4000) * scuff_env)
                 + 1.0 * norm(_grains(m, rng, 45, 1200, 7000, 1100, 0.16) + 1e-9))
        else:  # snow
            crunch = bp(noise, 600, 3500) * np.exp(-tt * 18) * np.clip(1 + lp(rng.normal(0, 1, m), 120, 1) * 20, 0, None)
            x = 0.35 * thump + 0.7 * norm(crunch) + 0.5 * norm(_grains(m, rng, 25, 1500, 5000, 700, 0.18) + 1e-9)
        out[k:] += x * amp
    # 粒や「コツッ」の頭だけが飛び出すと、音量を揃えたときに全体が小さくなるので、頭を軽く丸める
    out = lp(out, 11000)
    pk = float(np.max(np.abs(out))) + 1e-12
    out = np.tanh(out / pk * 2.2) / np.tanh(2.2) * pk
    return out * vel * 0.9 * min(w, 1.3)


def inst_pipe(vel, rng, p):
    """鉄パイプや鉄骨を叩く「ガン」「カーン」。打楽器扱い。pitch(いちばん低い成分の Hz。長く太いほど低い)、
    ring(響きが消えるまでの秒。地面に転がるなら短く、吊るしてあれば長く)、hit(0〜1。叩いた瞬間の衝撃の強さ)"""
    f0 = float(p.get("pitch", 420)) * rng.uniform(0.97, 1.03)
    ring = float(p.get("ring", 1.2))
    hitv = float(p.get("hit", 0.7))
    n = int((ring + 0.3) * SR)
    t = np.arange(n) / SR
    x = np.zeros(n)
    # 自由端の棒の固有振動(倍音にならない比)。それぞれ少しずれた2本を重ねて、うなり(ワウワウ)を出す
    for j, (r, a) in enumerate([(1.0, 1.0), (2.756, 0.8), (5.404, 0.55), (8.933, 0.35), (13.34, 0.22)]):
        fr = f0 * r
        if fr > SR * 0.45:
            break
        dec = (5.0 + 4.0 * j * j) / ring
        for det in (1.0, 1.0 + rng.uniform(0.002, 0.006)):
            x += a * 0.5 * np.sin(2 * np.pi * fr * det * t + rng.uniform(0, 6.28)) * np.exp(-t * dec)
    noise = rng.normal(0, 1, n)
    # 当たった瞬間の金属的な衝撃(明るいノイズ)と、パイプの中の空気の鳴り
    clank = hp(noise, 2500) * np.exp(-t * 90) + bp(noise, f0 * 1.5, f0 * 12) * np.exp(-t * 35)
    x = x * 0.45 + clank * hitv * 0.9
    x[: int(0.001 * SR)] *= np.linspace(0, 1, int(0.001 * SR))
    return x * vel * 0.8


def inst_explosion(vel, rng, p):
    """爆発。size(0.3〜2。大きいほど低く長い)、length(秒)、debris(0〜1。破片が落ちる音)、
    crack(0〜1。最初の破裂の鋭さ)"""
    size = float(p.get("size", 1.0))
    dur = p.get("length", 1.2 + 1.8 * size)
    n = int(dur * SR)
    t = np.arange(n) / SR
    fr = (30 + 90 * np.exp(-t * 6 / size)) / size ** 0.3
    boom = np.sin(_phase(fr)) * np.exp(-t * 2.5 / size)
    burst = rng.normal(0, 1, n) * np.exp(-t * 35 / size ** 0.5)
    burst = lp(burst, 6000) * p.get("crack", 0.7) + 0.2 * hp(burst, 6000)
    roll = lp(pink_noise(n, rng), 400 / size ** 0.5) * np.exp(-t * 1.6 / size)
    roll *= 1 + 0.5 * lp(rng.normal(0, 1, n), 4, 1) * 40
    x = np.tanh(2.2 * (boom * 1.2 + burst + roll * 3.0))
    deb = p.get("debris", 0.4)
    if deb > 0:
        start = int(min(0.25 * size, dur * 0.3) * SR)
        g = _grains(n - start, rng, int(60 * deb * size), 1500, 9000, 600, dur * 0.7)
        x[start:] += g * deb * 1.2 * np.exp(-t[: n - start] * 1.5)
    return x * vel * 0.9


def inst_sparkle(f, gate, vel, rng, p):
    """キラキラ(魔法・回復・アイテム取得)。音符の長さのあいだ高い粒が鳴る。音程は粒の基準。
    density(1秒あたりの粒の数)、rise(0〜1。だんだん上がる)、shimmer(0〜1。後ろのザーッという空気感)"""
    dens = p.get("density", 30)
    rise = p.get("rise", 0.5)
    rel = p.get("release", 0.6)
    n = int((gate + rel) * SR)
    out = np.zeros(n)
    count = max(int(dens * gate), 3)
    ratios = np.array([2, 3, 4, 5, 6, 8, 10, 12], float)
    m = int(rel * SR)
    tt = np.arange(m) / SR
    for i in range(count):
        pos = rng.uniform(0, gate)
        prog = pos / max(gate, 1e-6)
        r = ratios[min(int(rng.uniform(0, 1 - rise * 0.5) * len(ratios) + rise * prog * 4), len(ratios) - 1)]
        fr = min(f * r * rng.uniform(0.995, 1.005), SR * 0.42)
        ping = np.sin(2 * np.pi * fr * tt) * np.exp(-tt * rng.uniform(10, 25))
        ping[: int(0.002 * SR)] *= np.linspace(0, 1, int(0.002 * SR))
        k = int(pos * SR)
        out[k:k + m] += ping[: n - k] * rng.uniform(0.3, 1.0)
    air = hp(rng.normal(0, 1, n), 6000) * env_adsr(n, gate * 0.3, 0.1, 0.6, rel, gate)
    out = out / np.sqrt(max(count / 8, 1)) + air * p.get("shimmer", 0.3) * 0.4
    return out * vel * 0.6


# ---------------------------------------------------------------- ダイナミクス(コンプレッサー・ダッキング)
BLOCK = 32  # 音量を測る単位(サンプル)。0.7ms


def _block_level_db(x):
    nb = len(x) // BLOCK
    if nb == 0:
        return np.array([-120.0])
    ms = np.mean(x[: nb * BLOCK].reshape(nb, BLOCK) ** 2, axis=1)
    return 10 * np.log10(ms + 1e-12)


def _smooth(target, attack, release, loop):
    """ブロックごとの値をアタック/リリースでなめらかにする(下がる方向がアタック)。
    loop=True なら2周回して、ループの頭でも途切れない定常状態の値を返す"""
    a_a = np.exp(-BLOCK / (SR * max(attack, 1e-4)))
    a_r = np.exp(-BLOCK / (SR * max(release, 1e-4)))
    seq = np.concatenate([target, target]) if loop else target
    out = np.empty(len(seq))
    g = 0.0
    for i, v in enumerate(seq):
        coef = a_a if v < g else a_r
        g = coef * g + (1 - coef) * v
        out[i] = g
    return out[len(target):] if loop else out


def _to_samples(block_vals, n):
    pos = (np.arange(len(block_vals)) + 0.5) * BLOCK
    return np.interp(np.arange(n), pos, block_vals)


def _block_peak_db(x):
    nb = len(x) // BLOCK
    if nb == 0:
        return np.array([-120.0])
    pk = np.max(np.abs(x[: nb * BLOCK].reshape(nb, BLOCK)), axis=1)
    return 20 * np.log10(pk + 1e-9) - 3.0  # 正弦波のピークを実効値にそろえる


LOOKAHEAD = 3  # ブロック(約2ms)先を見て、立ち上がりの瞬間にはもう縮め始めている


def compress(x, cfg, loop):
    """コンプレッサー。threshold_db を超えた分を ratio で縮める。makeup_db で全体を持ち上げる。
    少し先を見て(先読み)ピークで判定するので、速いアタックなら立ち上がりもきちんと抑える"""
    lvl = _block_peak_db(x)
    lvl = np.roll(lvl, -LOOKAHEAD) if loop else np.concatenate([lvl[LOOKAHEAD:], np.full(LOOKAHEAD, lvl[-1])])
    over = lvl - cfg.get("threshold_db", -18)
    knee = cfg.get("knee_db", 6)
    ratio = cfg.get("ratio", 3)
    red = np.where(over <= -knee / 2, 0,
          np.where(over >= knee / 2, over * (1 - 1 / ratio), (over + knee / 2) ** 2 / (2 * knee) * (1 - 1 / ratio)))
    gr = _smooth(-red, cfg.get("attack", 0.01), cfg.get("release", 0.15), loop)
    g = 10 ** ((_to_samples(gr, len(x)) + cfg.get("makeup_db", 0)) / 20)
    return x * g


def duck_gain(src, cfg, loop, makeup=False):
    """サイドチェイン。src(キックなど)が鳴った瞬間だけ、こちらの音量を amount_db 下げる。
    makeup=True(cfg.makeup が優先)なら、src が鳴っている区間だけ下げた分の平均を持ち上げる。
    区間ごとにキックが出入りする長い曲で、キックが抜けたところだけこのパートが大きくなる、ということが起きない"""
    lvl = _block_level_db(src)
    peak = np.max(lvl)
    thr = peak - cfg.get("range_db", 20)  # 元の音の一番大きいところから range_db 以内で鳴っている間は「鳴っている」とみなす
    depth = np.clip((lvl - thr) / 6, 0, 1) * cfg.get("amount_db", 6)
    gr = _smooth(-depth, cfg.get("attack", 0.005), cfg.get("release", 0.15), loop)
    if cfg.get("makeup", makeup) and peak > -100:
        from scipy.ndimage import maximum_filter1d, uniform_filter1d
        mode = "wrap" if loop else "nearest"
        # src が「鳴っている区間」: 鳴った瞬間の前後 1.5 秒を含める(拍の間で持ち上げが途切れないように)
        span = int(1.5 * SR / BLOCK) * 2 + 1
        active = maximum_filter1d((lvl > thr).astype(float), size=span, mode=mode)
        if active.any():
            mean_db = 20 * np.log10(np.mean(10 ** (gr[active > 0] / 20)))
            mask = uniform_filter1d(active, size=int(0.4 * SR / BLOCK), mode=mode)  # 出入りを 0.4 秒でなめらかに
            gr = gr - mean_db * mask
    return 10 ** (_to_samples(gr, len(src)) / 20)


# ---------------------------------------------------------------- 動き(位置・距離・音量の時間変化)
MOTION_KEYS = ("pan_path", "distance_path", "gain_path")


def has_motion(item):
    return any(k in item for k in MOTION_KEYS)


def path_curve(points, unit, n, offset=0, loop=None):
    """[[時刻, 値], ...] を1サンプルごとの値にする(間は直線でつなぐ)。
    unit: 時刻1あたりのサンプル数。loop=(I, Lp) なら、その区間では最後の点から最初の点へ回り込んでつなぐ"""
    pts = sorted((float(t) * unit, float(v)) for t, v in points)
    xs = np.array([p[0] for p in pts])
    vs = np.array([p[1] for p in pts])
    pos = offset + np.arange(n, dtype=float)
    if loop is None:
        return np.interp(pos, xs, vs)
    I, Lp = loop
    inl = (xs >= I) & (xs < I + Lp)
    if not inl.any():
        return np.full(n, vs[-1])
    lx, lv = xs[inl], vs[inl]
    ex = np.concatenate([lx - Lp, lx, lx + Lp])
    ev = np.concatenate([lv, lv, lv])
    q = (pos - I) % Lp + I
    return np.interp(q, ex, ev)


def apply_motion(x, item, unit, offset=0, loop=None, base_send=0.3, dist_db=10.0):
    """モノラル音 x に、位置(pan)・距離・音量の動きをつけてステレオと送り量を返す。
    距離 1 は遠い: 小さく(-10dB)・こもって・響きが少し多くなる"""
    n = len(x)
    curve = lambda key, default: path_curve(item[key], unit, n, offset, loop) if key in item else np.full(n, default)
    pan = curve("pan_path", item.get("pan", 0))
    dist = np.clip(curve("distance_path", 0.0), 0, 1)
    gdb = curve("gain_path", 0.0)
    g = 10 ** ((gdb - dist * item.get("distance_db", dist_db)) / 20)
    y = x * g
    if "distance_path" in item:
        far = circ_filter(y, hi=item.get("far_cutoff", 1200))
        y = y * (1 - dist) + far * dist
    gl, gr = pan_gains(pan)
    st = np.stack([y * gl, y * gr], 1)
    send = y * base_send * (1 + 0.6 * dist)
    return st, send


# ---------------------------------------------------------------- チップチューン(ファミコン / ゲームボーイ風)
FRAME = 1 / 60  # 昔のゲーム機は画面の書き換え(60Hz)ごとに音量や音程を変えていた


def _chip_freq(f, n, p):
    """音程の時間変化: 高速アルペジオ(_arp)、ビブラート、スライド"""
    t = np.arange(n) / SR
    if p.get("_arp"):
        arp = np.array(p["_arp"])
        idx = (t / (FRAME * p.get("_arp_frames", 1))).astype(int) % len(arp)
        fr = arp[idx]
    else:
        fr = np.full(n, f)
    if p.get("slide"):
        fr = fr * 2 ** (p["slide"] * np.clip(t / max(p.get("slide_time", 0.1), 1e-3), 0, 1) / 12)
    if p.get("vibrato"):
        on = np.clip((t - p.get("vibrato_delay", 0.25)) / 0.1, 0, 1)
        fr = fr * 2 ** (p["vibrato"] * on * np.sin(2 * np.pi * p.get("vibrato_rate", 6.0) * t) / 12)
    return fr


def _chip_env(n, gate, p):
    """4bit(16段階)の音量エンベロープを60Hzごとに進める。decay/release はフレーム数/1段"""
    t = np.arange(n) / SR
    frames = np.floor(t / FRAME)
    level = np.full(n, 15.0)
    dec = p.get("decay", 0)
    if dec:
        level = np.maximum(15 - np.floor(frames / dec), p.get("sustain", 0))
    rel = p.get("release", 0)
    gate_frames = np.floor(gate / FRAME)
    after = t >= gate
    if rel:
        lv_gate = max(15 - np.floor(gate_frames / dec), p.get("sustain", 0)) if dec else 15
        level = np.where(after, np.maximum(lv_gate - np.floor((frames - gate_frames) / rel) - 1, 0), level)
    else:
        level = np.where(after, 0, level)
    env = level / 15
    ramp = int(0.001 * SR)  # 1msだけ角を丸めてプツッを和らげる
    k = np.ones(ramp) / ramp
    return np.convolve(env, k, mode="same")


def _chip_len(gate, p):
    rel = p.get("release", 0)
    return int((gate + (16 * rel * FRAME if rel else 0) + 0.01) * SR)


def _polyblep(t, dt):
    r = np.zeros_like(t)
    m = t < dt
    x = t[m] / dt[m]
    r[m] = x + x - x * x - 1
    m = t > 1 - dt
    x = (t[m] - 1) / dt[m]
    r[m] = x * x + x + x + 1
    return r


def inst_pulse(f, gate, vel, rng, p):
    """矩形波。duty は 0.125 / 0.25 / 0.5(音色が細い→太い)。duty_seq で1フレームごとに切り替え"""
    n = _chip_len(gate, p)
    fr = _chip_freq(f, n, p)
    ph = np.cumsum(fr / SR) % 1.0
    t = np.arange(n) / SR
    if p.get("duty_seq"):
        seq = np.array(p["duty_seq"])
        duty = seq[(t / FRAME).astype(int) % len(seq)]
    else:
        duty = np.full(n, p.get("duty", 0.5))
    y = np.where(ph < duty, 1.0, -1.0)
    if not p.get("raw", False):  # 折り返しノイズを抑える(raw=true で実機のような荒さ)
        dt = fr / SR
        y += _polyblep(ph, dt)
        y -= _polyblep((ph - duty) % 1.0, dt)
    y -= 2 * duty - 1
    return y * _chip_env(n, gate, p) * vel * 0.5


TRI_STEPS = np.concatenate([np.arange(15, -1, -1), np.arange(0, 16)]) / 7.5 - 1


def inst_triangle(f, gate, vel, rng, p):
    """ファミコンの三角波(32段の階段状)。ベースや低いメロディに"""
    n = _chip_len(gate, {**p, "release": 0})
    fr = _chip_freq(f, n, p)
    ph = np.cumsum(fr / SR) % 1.0
    y = TRI_STEPS[(ph * 32).astype(int) % 32]
    env = _chip_env(n, gate, {"release": 0})  # 実機の三角波は音量を変えられない(鳴るか止まるか)
    return lp(y, 14000) * env * vel * 0.6


GB_WAVE_DEFAULT = [8, 11, 13, 14, 15, 15, 14, 13, 11, 9, 8, 7, 6, 6, 5, 5, 5, 5, 6, 6, 7, 8, 9, 10, 10, 9, 7, 5, 3, 2, 3, 5]


def inst_wave(f, gate, vel, rng, p):
    """ゲームボーイの波形メモリ音源。table に 0〜15 の値を32個並べて音色を作る。shift は 0/1/2(音量100/50/25%)"""
    n = _chip_len(gate, p)
    fr = _chip_freq(f, n, p)
    ph = np.cumsum(fr / SR) % 1.0
    tab = np.array(p.get("table", GB_WAVE_DEFAULT), dtype=float)
    tab = (np.floor(tab) - 7.5) / 7.5
    y = tab[(ph * len(tab)).astype(int) % len(tab)]
    y -= y.mean()
    y *= 0.5 ** p.get("shift", 0)
    env = _chip_env(n, gate, p)
    return lp(y, 14000) * env * vel * 0.6


NES_NOISE_PERIODS = [4, 8, 16, 32, 64, 96, 128, 160, 202, 254, 380, 508, 762, 1016, 2034, 4068]
_LFSR_CACHE = {}


def _lfsr(short):
    if short not in _LFSR_CACHE:
        reg = 1
        tap = 6 if short else 1
        out = []
        length = 93 if short else 32767
        for _ in range(length):
            bit = (reg ^ (reg >> tap)) & 1
            reg = (reg >> 1) | (bit << 14)
            out.append(1.0 if reg & 1 else -1.0)
        _LFSR_CACHE[short] = np.array(out)
    return _LFSR_CACHE[short]


def inst_noise(vel, rng, p):
    """ファミコンのノイズ。period 0〜15(小さいほど高い音)、short=true で金属っぽい周期ノイズ。
    ハイハット: period 0〜3 / スネア: 5〜8 / キック風: 10〜13 を decay 短めで"""
    length = p.get("length", 0.25)
    n = int(length * SR)
    t = np.arange(n) / SR
    seq = _lfsr(bool(p.get("short", False)))
    period = NES_NOISE_PERIODS[int(np.clip(p.get("period", 4), 0, 15))]
    rate = 1789773 / period
    if p.get("period_slide"):
        steps = np.clip(np.floor(t / FRAME) * p["period_slide"], -15, 15)
        idx = np.clip(int(p.get("period", 4)) + steps, 0, 15).astype(int)
        rate = 1789773 / np.array(NES_NOISE_PERIODS)[idx]
        pos = np.cumsum(rate / SR)
    else:
        pos = t * rate
    y = seq[pos.astype(np.int64) % len(seq)]
    env = _chip_env(n, length, {"decay": p.get("decay", 1), "release": 0})
    return y * env * vel * 0.45


CHIP = {"pulse", "triangle", "wave"}

TONAL = {"pad": inst_pad, "epiano": inst_epiano, "bass": inst_bass, "bell": inst_bell,
         "drone": inst_drone, "metal": inst_metal, "musicbox": inst_musicbox,
         "riser": inst_riser, "whoosh": inst_whoosh, "crawl": inst_crawl,
         "tone": inst_tone, "hiss": inst_hiss,
         "pluck": inst_pluck, "strings": inst_strings, "choir": inst_choir,
         "pulse": inst_pulse, "triangle": inst_triangle, "wave": inst_wave,
         "sparkle": inst_sparkle}
PERC = {"kick": inst_kick, "rim": inst_rim, "hat": inst_hat, "shaker": inst_shaker,
        "heartbeat": inst_heartbeat, "knock": inst_knock, "impact": inst_impact,
        "noise": inst_noise, "click": inst_click, "clank": inst_clank,
        "footstep": inst_footstep, "explosion": inst_explosion, "pipe": inst_pipe}


# ---------------------------------------------------------------- 新しい音源(きしみ・ガラス・鳥・水滴・声っぽい音)
def _resonate(x, modes):
    """x を、いくつかの共鳴(中心 Hz, 幅 Hz, 量)に通して足す(木の板・ガラスの響き)"""
    from scipy.signal import iirpeak, lfilter
    y = np.zeros_like(x)
    for fc, bw, a in modes:
        if 20 < fc < SR * 0.45:
            b, c = iirpeak(fc, max(fc / max(bw, 1.0), 0.5), fs=SR)
            y += lfilter(b, c, x) * a
    return y


def inst_creak(vel, rng, p):
    """きしみ(ドア・床・木の船)。こすれ(引っかかって滑る)の細かい衝撃が、木の響きを鳴らす。
    length(秒。既定 1.2)、pitch(こすれの速さ Hz。高いほどキーッ、低いほどギギギ。既定 60)、
    sweep(終わりの速さ / 始めの速さ。既定 1.8)、wood(響きの中心 Hz。既定 900)、rough(0〜1。引っかかりの乱れ。既定 0.4)、
    squeal(0〜1。強くこすれた所で混じる、高く軋む「キィッ」の量。既定 0)"""
    length = float(p.get("length", 1.2))
    n = int(length * SR)
    f0 = float(p.get("pitch", 60))
    sweep = float(p.get("sweep", 1.8))
    rough = float(np.clip(p.get("rough", 0.4), 0, 1))
    wood = float(p.get("wood", 900))
    # こすれの速さはゆっくり上下しながら sweep へ(ドアを開ける手の動き)
    t = np.linspace(0, 1, n)
    rate = f0 * sweep ** t * (1 + 0.25 * np.sin(2 * np.pi * rng.uniform(0.6, 1.4) * t + rng.uniform(0, 6.28)))
    exc = np.zeros(n)
    pos = 0.0
    while True:
        k = int(pos)
        if k >= n:
            break
        exc[k] += rng.uniform(1 - 0.7 * rough, 1.0)
        pos += SR / rate[k] * (1 + rng.normal(0, 0.15 * rough))
    # 引っかかりの強さは途中で何度か強まる
    grip = 0.5 + 0.5 * np.clip(_smooth_noise(n, rng, 6), 0, None)
    exc = exc * grip
    modes = [(wood * r, wood * r * 0.12, a) for r, a in ((0.55, 0.8), (1.0, 1.0), (1.62, 0.7), (2.4, 0.45), (3.7, 0.25))]
    y = _resonate(exc, modes)
    y = lp(y, wood * 4) + bp(rng.normal(0, 1, n), 1200, 4000) * grip * 0.01 * np.max(np.abs(y))  # こすれのザラつき
    squeal = float(np.clip(p.get("squeal", 0), 0, 1))
    if squeal > 0:
        # 蝶番が強くこすれた瞬間だけ、狭い高音の共鳴が鳴く。山は何回か、強さも高さも変える
        bite = np.zeros(n)
        count = max(2, int(round(length * 3)))
        for j in range(count):
            m = int(rng.uniform(0.1, 0.24) * SR)
            s = int((j + rng.uniform(0.1, 0.7)) / count * n)
            e = np.sin(np.pi * np.arange(m) / m) ** 1.5 * rng.uniform(0.5, 1.0)
            bite[s:s + m] = np.maximum(bite[s:s + m], e[: n - s])
        high = _resonate(exc, [(wood * k, wood * k * 0.03, a) for k, a in ((3.1, 1.0), (4.3, 0.8), (6.2, 0.5))])
        high *= bite
        y = y / (np.max(np.abs(y)) + 1e-9) + high / (np.max(np.abs(high)) + 1e-9) * squeal
    env = np.minimum(1, np.arange(n) / (0.04 * SR)) * np.minimum(1, (n - np.arange(n)) / (0.08 * SR))
    y *= env
    y = np.tanh(y / (np.max(np.abs(y)) + 1e-9) * 2.5) / np.tanh(2.5)  # 引っかかりの粒の頭を丸める(跳ねすぎないように)
    return y * vel * 0.8


def _smooth_noise(n, rng, points):
    """ゆっくり変わる -1〜1 の揺れ(points 個の点をなめらかにつなぐ)"""
    xs = np.linspace(0, n, points + 2)
    ys = rng.uniform(-1, 1, points + 2)
    return np.interp(np.arange(n), xs, ys)


def _glass_ping(rng, f, decay, n_max):
    n = min(n_max, int(decay * 6 * SR))
    tt = np.arange(n) / SR
    y = np.zeros(n)
    for ratio, a in ((1.0, 1.0), (2.32, 0.6), (3.86, 0.4), (5.4, 0.2)):
        fr = f * ratio * rng.uniform(0.99, 1.01)
        if fr < SR * 0.45:
            y += a * np.sin(2 * np.pi * fr * tt + rng.uniform(0, 6.28)) * np.exp(-tt / (decay / ratio ** 0.6))
    return y


def inst_glass(vel, rng, p):
    """ガラス。break(true: 割れる / false: グラスがふれるチン)、size(0〜1。割れる物の大きさ。既定 0.5)、
    pitch(ふれる音の高さ Hz。既定 2600)、fall(0〜1。割れたかけらが落ちて散らばる量。既定 0.6)"""
    if not p.get("break", True):
        f = float(p.get("pitch", 2600))
        y = _glass_ping(rng, f, float(p.get("decay", 0.5)), int(3 * SR))
        m = int(0.003 * SR)
        y[:m] += rng.normal(0, 0.5, m) * np.linspace(1, 0, m)
        return y / (np.max(np.abs(y)) + 1e-9) * vel * 0.7
    size = float(np.clip(p.get("size", 0.5), 0, 1))
    fall = float(np.clip(p.get("fall", 0.6), 0, 1))
    n = int((1.2 + 1.5 * size * fall) * SR)
    out = np.zeros(n)
    # 割れる瞬間: 鋭い衝撃 + 低めの「ガシャ」
    m = int(0.05 * SR)
    tt = np.arange(m) / SR
    out[:m] += hp(rng.normal(0, 1, m), 2500) * np.exp(-tt * 70) * 1.2
    out[:m] += bp(rng.normal(0, 1, m), 400 + 600 * (1 - size), 3000) * np.exp(-tt * 40) * (0.6 + 0.6 * size)
    # かけら: 高い澄んだ響きがばらばらに鳴る(最初に密に、だんだんまばらに)
    count = int(25 + 70 * size)
    for i in range(count):
        at = rng.power(0.35) * 0.5 * (0.6 + size)
        f = np.exp(rng.uniform(np.log(2200), np.log(7500 - 2500 * size)))
        ping = _glass_ping(rng, f, rng.uniform(0.02, 0.12), n)
        k = int(at * SR)
        out[k:k + len(ping)] += ping[: n - k] * rng.uniform(0.1, 0.6)
    # 落ちたかけらが床で跳ねて散らばる
    for i in range(int(fall * (8 + 20 * size))):
        at = 0.25 + rng.power(0.8) * (n / SR - 0.45)
        ping = _glass_ping(rng, np.exp(rng.uniform(np.log(3000), np.log(8000))), rng.uniform(0.015, 0.05), n)
        k = int(at * SR)
        out[k:k + len(ping)] += ping[: n - k] * rng.uniform(0.05, 0.25)
    out = np.tanh(out / (np.max(np.abs(out)) + 1e-9) * 1.8)
    return out / (np.max(np.abs(out)) + 1e-9) * vel * 0.8


def inst_bird(vel, rng, p):
    """小鳥のさえずり1フレーズ。call: chirp(チュン・短く上がる)/ trill(ピロロロ)/ song(いくつかの音の節)/ coo(ハトのような低いホー)、
    pitch(基準の高さ Hz。既定 3200)。同じ指定でも乱数でフレーズが変わる"""
    call = p.get("call", "song")
    if call not in ("chirp", "trill", "song", "coo"):
        raise ValueError(f"bird の call は chirp / trill / song / coo のどれか(指定: {call})")
    f0 = float(p.get("pitch", 3200 if call != "coo" else 450))
    notes = []  # (始まり秒, 長さ秒, 始めの高さ, 終わりの高さ)
    if call == "chirp":
        for i in range(int(rng.integers(1, 4))):
            notes.append((i * rng.uniform(0.09, 0.15), rng.uniform(0.03, 0.06), f0 * rng.uniform(0.7, 0.9), f0 * rng.uniform(1.2, 1.5)))
    elif call == "trill":
        rate = rng.uniform(14, 24)
        fs = f0 * rng.uniform(0.9, 1.1)
        for i in range(int(rng.integers(6, 14))):
            notes.append((i / rate, 0.6 / rate, fs * 1.08, fs * 0.92))
    elif call == "song":
        t = 0.0
        for i in range(int(rng.integers(3, 7))):
            d = rng.uniform(0.04, 0.16)
            a, b = f0 * rng.uniform(0.7, 1.3), f0 * rng.uniform(0.7, 1.5)
            notes.append((t, d, a, b))
            t += d + rng.uniform(0.02, 0.08)
    else:  # coo
        for i, (d, a, b) in enumerate(((0.35, 1.0, 0.92), (0.25, 1.05, 1.0), (0.5, 1.0, 0.85))):
            notes.append((i * 0.45, d, f0 * a, f0 * b))
    end = max(s + d for s, d, _, _ in notes) + 0.05
    n = int(end * SR)
    out = np.zeros(n)
    for s, d, a, b in notes:
        m = int(d * SR)
        tt = np.linspace(0, 1, m)
        f = a * (b / a) ** tt
        if call != "coo":
            f = f * (1 + 0.03 * np.sin(2 * np.pi * rng.uniform(60, 120) * tt * d))  # 細かいふるえ
        ph = 2 * np.pi * np.cumsum(f) / SR
        env = np.sin(np.pi * tt) ** (1.5 if call != "coo" else 0.8)
        tone = np.sin(ph) + (0.15 * np.sin(2 * ph) if call != "coo" else 0.3 * np.sin(2 * ph) + 0.1 * np.sin(3 * ph))
        k = int(s * SR)
        out[k:k + m] += (tone * env)[: n - k]
    if call == "coo":
        out = lp(out + 0.05 * rng.normal(0, 1, n) * np.abs(out), 1800)
    return out / (np.max(np.abs(out)) + 1e-9) * vel * 0.7


def _wet_drop(f0, wet, splash, rng):
    """水っぽい水滴。長く鳴る1つの音は金属や電子音に聞こえるので、短い泡をいくつもずらして重ね、しぶきのノイズを足す"""
    n = int(0.35 * SR)
    out = np.zeros(n)
    bubbles = [(0.004, 1.0, 1.0)] + [(rng.uniform(0.012, 0.03 + 0.1 * wet), rng.uniform(0.55, 2.1), rng.uniform(0.2, 0.65))
                                     for _ in range(2 + int(5 * wet))]
    for at, ratio, a in bubbles:
        f = f0 * ratio
        d = rng.uniform(0.010, 0.018) * (1.8 - wet) * np.sqrt(900 / f)  # 低い泡ほど長い
        m = min(int(d * 6 * SR), n - int(at * SR))
        tt = np.arange(m) / SR
        fr = f * (1 + 0.35 * (tt / d) ** 1.5 / (1 + 0.35 * (tt / d) ** 1.5))  # 終わりぎわに少し上がる
        y = np.sin(2 * np.pi * np.cumsum(fr) / SR) * np.exp(-tt / d) * np.minimum(1, tt / 0.0015)
        out[int(at * SR):int(at * SR) + m] += y * a
    t = np.arange(n) / SR
    spray = bp(rng.normal(0, 1, n), 700, 6500) * np.minimum(1, t / 0.002) * np.exp(-t / (0.012 + 0.03 * splash))
    spray *= np.clip(1 + _smooth_noise(n, rng, 120), 0, None)  # しぶきの粒立ち
    out += spray / (np.max(np.abs(spray)) + 1e-9) * splash * (0.5 + 0.5 * wet)
    return out / (np.max(np.abs(out)) + 1e-9)


def inst_drop(vel, rng, p):
    """水滴(ポチャン・ピチョン)。pitch(Hz。小さい滴ほど高い。既定 1400)、splash(0〜1。はねる音。既定 0.3)、
    surface: water(水面に落ちる。音が上がる)/ hard(石や床に落ちる。短く乾いた音)、
    wet(0〜1。水っぽさ。上げると響きが短くなり、小さな泡としぶきが重なって「ピチャッ」になる。既定 0)"""
    f0 = float(p.get("pitch", 1400)) * rng.uniform(0.92, 1.08)
    surface = p.get("surface", "water")
    if surface not in ("water", "hard"):
        raise ValueError(f"drop の surface は water / hard のどちらか(指定: {surface})")
    if surface == "hard":
        m = int(0.06 * SR)
        tt = np.arange(m) / SR
        y = bp(rng.normal(0, 1, m), f0 * 0.8, min(f0 * 4, SR * 0.45)) * np.exp(-tt * 120)
        return y / (np.max(np.abs(y)) + 1e-9) * vel * 0.6
    wet = float(np.clip(p.get("wet", 0), 0, 1))
    if wet > 0:
        return _wet_drop(f0, wet, float(p.get("splash", 0.3)), rng) * vel * 0.6
    d = rng.uniform(0.04, 0.09)
    n = int(d * 5 * SR)
    tt = np.arange(n) / SR
    f = f0 * (1 + 1.2 * (1 - np.exp(-tt / (d * 0.6))))  # 空気の泡が閉じて音が上がる
    y = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-tt / d)
    m = int(0.012 * SR)
    y[:m] += bp(rng.normal(0, 1, m), 2000, 9000) * np.exp(-np.arange(m) / (0.002 * SR)) * p.get("splash", 0.3) * 2
    return y / (np.max(np.abs(y)) + 1e-9) * vel * 0.6


VOICE_VOWELS = {"a": (800, 1200, 2500), "i": (300, 2300, 3000), "u": (350, 1250, 2300),
          "e": (500, 1900, 2600), "o": (450, 850, 2600), "n": (280, 1700, 2600)}


def inst_voice(vel, rng, p):
    """声っぽい音(言葉にならない)。whisper(0〜1。1 でささやき、0 で声のうなり。既定 1)、vowels(母音の並び。例 "aiu"。既定 "oau")、
    length(秒。既定 1.5)、pitch(うなりの高さ Hz。既定 130)、far(0〜1。遠くでこもって聞こえる。既定 0)。
    意味のある言葉は作らない。ホラーのささやき・遠くの人の気配・モンスターのうめきに"""
    length = float(p.get("length", 1.5))
    n = int(length * SR)
    whisper = float(np.clip(p.get("whisper", 1.0), 0, 1))
    vs = [v for v in str(p.get("vowels", "oau")) if v in VOICE_VOWELS] or ["a"]
    f0 = float(p.get("pitch", 130))
    t = np.arange(n) / SR
    # 声の元: 息(ノイズ)と、声帯のうなり(のこぎり波に近いパルス)を混ぜる
    vib = 1 + 0.02 * np.sin(2 * np.pi * 5.5 * t) + 0.03 * _smooth_noise(n, rng, 4)
    ph = np.cumsum(f0 * vib) / SR
    voiced = (2 * (ph % 1) - 1) - 0.5 * (2 * ((2 * ph) % 1) - 1)
    breath = rng.normal(0, 1, n)
    src = voiced * (1 - whisper) + breath * (0.35 + 0.65 * whisper)
    # 母音の口の形を順に移す(フォルマントを時間で動かす。ブロックごとに帯域を変えて重ねる)
    blk = int(0.03 * SR)
    out = np.zeros(n + 2 * blk)  # 最後の区切りがはみ出す分まで取り、あとで n に切る
    win = np.hanning(2 * blk)
    k = 0
    while k < n:
        pos = k / max(n - 1, 1) * (len(vs) - 1)
        i = int(pos)
        w = pos - i
        a, b = VOICE_VOWELS[vs[i]], VOICE_VOWELS[vs[min(i + 1, len(vs) - 1)]]
        fm = [x * (1 - w) + y * w for x, y in zip(a, b)]
        seg = src[k:k + 2 * blk]
        seg = np.pad(seg, (0, 2 * blk - len(seg)))
        y = sum(bp(seg, f * 0.88, f * 1.12) * amp for f, amp in zip(fm, (1.0, 0.7, 0.35)))
        out[k:k + 2 * blk] += y * win
        k += blk
    out = out[:n]
    # 息づかいのように強さが揺れる、頭と終わりはなめらかに
    env = (0.6 + 0.4 * np.clip(_smooth_noise(n, rng, max(2, int(length * 3))), 0, None))
    env *= np.minimum(1, t / 0.12) * np.minimum(1, (length - t) / 0.25)
    out *= env
    far = float(np.clip(p.get("far", 0), 0, 1))
    if far > 0:
        out = lp(out, 3500 - 2500 * far)
    return out / (np.max(np.abs(out)) + 1e-9) * vel * 0.7


PERC.update({"creak": inst_creak, "glass": inst_glass, "bird": inst_bird, "drop": inst_drop, "voice": inst_voice})


# ---------------------------------------------------------------- 環境音
def pink_noise(n, rng):
    X = sfft.rfft(rng.normal(0, 1, n))
    fr = np.fft.rfftfreq(n, 1 / SR)
    fr[0] = 1
    X /= np.sqrt(fr)
    x = sfft.irfft(X, n)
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


def _periodic_lfo(L, rng, cycles):
    """ループ長でちょうど一周する(継ぎ目の出ない)ゆっくりした揺れ。0〜1"""
    t = np.arange(L) / L
    x = np.zeros(L)
    for c in cycles:
        x += np.sin(2 * np.pi * c * t + rng.uniform(0, 6.28))
    x /= len(cycles)
    return 0.5 + 0.5 * x


def texture_wind(L, rng, p):
    """隙間風。帯域ごとに強さを揺らして、ヒューという音程感を出す"""
    base = pink_noise(L, rng)
    out = np.zeros(L)
    centers = p.get("centers", [250, 450, 800, 1400])
    for k, c in enumerate(centers):
        band = circ_filter(base if k % 2 == 0 else np.roll(base, L // 5), lo=c * 0.8, hi=c * 1.25)
        g = _periodic_lfo(L, rng, [rng.integers(1, 4), rng.integers(3, 8)]) ** p.get("gust", 2.5)
        out += band * g
    return out


def texture_static(L, rng, p):
    """壊れたラジオのような砂嵐。ときどき強くなる"""
    x = circ_filter(rng.normal(0, 1, L), lo=800, hi=9000)
    bursts = _periodic_lfo(L, rng, [rng.integers(5, 12), rng.integers(13, 30)]) ** 4
    hum = np.sin(2 * np.pi * np.round(50 * L / SR) / L * np.arange(L)) * 0.3  # 50Hzのハム(ループで割り切れる周波数)
    return x * (0.15 + bursts) * p.get("noise", 1.0) + hum * p.get("hum", 1.0)


def texture_rumble(L, rng, p):
    """建物がうなるような低い響き"""
    x = circ_filter(pink_noise(L, rng), lo=20, hi=p.get("hi", 120))
    return x * _periodic_lfo(L, rng, [1, 2, 3])


def _loop_rate(L, hz):
    """ループ長で割り切れる(継ぎ目で途切れない)周波数に丸める"""
    cycles = max(1, int(round(hz * L / SR)))
    return cycles * SR / L


def texture_machine(L, rng, p):
    """工場の機械。電源のうなり(hum_hz とその倍音)+ 回転の周期的なガタつき(rpm)+ モーター音"""
    t = np.arange(L) / SR
    hum = _loop_rate(L, p.get("hum_hz", 50))
    x = np.zeros(L)
    for h, a in [(1, 1.0), (2, 0.6), (3, 0.35), (4, 0.2), (6, 0.1)]:
        x += a * np.sin(2 * np.pi * hum * h * t + rng.uniform(0, 6.28))
    x *= p.get("hum", 0.5)
    rot = _loop_rate(L, p.get("rpm", 240) / 60)
    phase = (t * rot) % 1.0
    knock = np.exp(-phase * 25) * (1 + 0.3 * np.sin(2 * np.pi * rot * 0.5 * t))
    clatter = circ_filter(rng.normal(0, 1, L), lo=200, hi=3000) * knock * p.get("clatter", 0.8)
    motor_f = _loop_rate(L, p.get("motor_hz", 180))
    motor = np.sin(2 * np.pi * motor_f * t) * 0.15 + circ_filter(rng.normal(0, 1, L), lo=motor_f * 0.8, hi=motor_f * 3) * 0.3
    return x + clatter + motor * p.get("motor", 1.0)


def texture_conveyor(L, rng, p):
    """ベルトコンベア。ローラーのカタカタ(rate 回/秒)とベルトがこすれる音"""
    t = np.arange(L) / SR
    rate = _loop_rate(L, p.get("rate", 6))
    phase = (t * rate) % 1.0
    tick = np.exp(-phase * 60) * (0.6 + 0.4 * _periodic_lfo(L, rng, [rng.integers(2, 5)]))
    rattle = circ_filter(rng.normal(0, 1, L), lo=800, hi=5000) * tick
    belt = circ_filter(pink_noise(L, rng), lo=100, hi=900) * 0.4
    return rattle * p.get("rattle", 1.0) + belt * p.get("belt", 1.0)


def texture_steam(L, rng, p):
    """配管から漏れ続ける蒸気。ときどき強くなる"""
    x = circ_filter(rng.normal(0, 1, L), lo=p.get("lo", 2000), hi=p.get("hi", 10000))
    puff = 0.4 + _periodic_lfo(L, rng, [rng.integers(2, 6), rng.integers(7, 15)]) ** 3
    return x * puff


# ---- 場面の環境音(波・電車・泡・店の物音・焚き火)
# 何時間流しても繰り返しが聞き取れないよう、粒(泡・パチパチ・食器の音など)は1つずつ位置・高さ・強さを変えて
# ループ全体にばらまく。周期のある音(波の寄せ返し・レールの継ぎ目)はループ長で割り切れる回数にする。
def _wrap_add(buf, start, seg):
    """seg を start から足す。ループの終わりをはみ出した分は頭へ回す(継ぎ目が出ない)"""
    L = len(buf)
    start %= L
    n = min(len(seg), L)
    first = min(n, L - start)
    buf[start:start + first] += seg[:first]
    if n > first:
        buf[:n - first] += seg[first:n]


def _loop_count(L, period_sec):
    """period_sec 秒ごとの出来事を、ループ長で割り切れる回数(1以上)にする"""
    return max(1, int(round(L / SR / period_sec)))


def texture_waves(L, rng, p):
    """寄せては返す波。period(秒。既定 9)、strength(0〜1。既定 0.6)、shore: sand(砂浜)/ rock(岩場)、
    irregular(0〜1。間隔と大きさのばらつき。既定 0.35)"""
    shore = p.get("shore", "sand")
    if shore not in ("sand", "rock"):
        raise ValueError(f"waves の shore は sand / rock のどちらか(指定: {shore})")
    strength = float(np.clip(p.get("strength", 0.6), 0, 1))
    irr = float(np.clip(p.get("irregular", 0.35), 0, 1))
    count = _loop_count(L, p.get("period", 9.0))
    step = L / count
    # 遠くの海鳴り(ずっと鳴っている低いざわめき)
    surf = circ_filter(pink_noise(L, rng), lo=40, hi=350) * (0.25 + 0.15 * _periodic_lfo(L, rng, [count, max(1, count // 3)]))
    body = np.zeros(L)  # 崩れる波(中域)
    wash = np.zeros(L)  # 引いていくシュワシュワ(高域)
    thump = np.zeros(L)  # 岩に当たる低い衝撃
    for k in range(count):
        size = (0.55 + 0.45 * strength) * rng.uniform(1 - 0.5 * irr, 1 + 0.3 * irr)
        start = int(k * step + rng.uniform(-0.3, 0.3) * irr * step)
        rise, fall = rng.uniform(1.5, 3.0), rng.uniform(1.8, 3.5) * (1.4 if shore == "sand" else 0.9)
        n_r, n_f = int(rise * SR), int(fall * SR)
        env = np.concatenate([np.linspace(0, 1, n_r) ** 2.2, np.exp(-np.arange(n_f) / (n_f / 3.5))]) * size
        _wrap_add(body, start, env)
        # 波が崩れたあと、少し遅れて泡が引いていく(砂浜ほど長い)
        n_w = int(fall * (1.8 if shore == "sand" else 1.0) * SR)
        w = np.minimum(np.arange(n_w) / (0.25 * SR), 1) * np.exp(-np.arange(n_w) / (n_w / 3)) * size
        _wrap_add(wash, start + n_r - int(0.2 * SR), w)
        if shore == "rock":
            m = int(0.35 * SR)
            _wrap_add(thump, start + n_r, np.exp(-np.arange(m) / (0.06 * SR)) * size * rng.uniform(0.6, 1.0))
    base = pink_noise(L, rng)
    x = surf + circ_filter(base, lo=150, hi=2500) * body
    x += circ_filter(rng.normal(0, 1, L), lo=2500 if shore == "sand" else 1800, hi=11000) * wash * 0.35
    if shore == "rock":
        x += circ_filter(np.roll(base, L // 3), lo=30, hi=200) * thump * 1.5
        x += _grains_wrap(L, rng, int(count * 25 * strength), 1500, 9000) * np.clip(wash * 2, 0, 1)  # しぶき
    return x


def _grains_wrap(L, rng, count, lo, hi, decay=900.0):
    """ループ全体に細かい粒を count 個ばらまく(継ぎ目をまたぐ粒は頭へ回す)"""
    out = np.zeros(L)
    m = int(0.006 * SR)
    tt = np.arange(m) / SR
    for s in rng.integers(0, L, max(0, count)):
        _wrap_add(out, s, rng.normal(0, 1, m) * np.exp(-tt * decay * rng.uniform(0.6, 1.4)) * rng.uniform(0.3, 1.0))
    return circ_filter(out, lo=lo, hi=min(hi, SR * 0.45))


def _rail_clack(rng, vel, muffle):
    """車輪がレールの継ぎ目を渡る「ガタン」1回。低い衝撃 + 短い金属音"""
    n = int(0.18 * SR)
    t = np.arange(n) / SR
    low = np.sin(2 * np.pi * rng.uniform(55, 85) * t) * np.exp(-t * 28)
    noise = rng.normal(0, 1, n)
    knock = bp(noise, 150, 900) * np.exp(-t * 45) * 0.8
    click = bp(noise[::-1], 1200, min(4000, muffle * 2.5)) * np.exp(-t * 120) * 0.35
    return (low + knock + click) * vel


def texture_train(L, rng, p):
    """電車の車内。speed(km/h。既定 60。レールの継ぎ目を渡るリズムが速くなる)、
    muffle(車内のこもり具合。高域を切る周波数 Hz。既定 1500)、crossings(ループ中の踏切の回数。既定 1。0 で無し)"""
    speed = max(10.0, float(p.get("speed", 60)))
    muffle = float(p.get("muffle", 1500))
    v = speed / 3.6
    joints = _loop_count(L, 25.0 / v)  # 25m のレールごとに継ぎ目
    step = L / joints
    # 走行のうなり(低い)と、車輪とレールのゴーという音(中域)。速さでゆっくり揺れる
    roar = circ_filter(pink_noise(L, rng), lo=25, hi=180) * (0.8 + 0.2 * _periodic_lfo(L, rng, [1, 3, 7]))
    roar += circ_filter(pink_noise(L, rng), lo=180, hi=muffle) * 0.35 * (0.7 + 0.3 * _periodic_lfo(L, rng, [2, 5, 11]))
    clacks = np.zeros(L)
    bogie, car = 2.1 / v, 13.8 / v  # 台車の2軸の間隔、前後の台車の間隔(秒)
    for k in range(joints):
        t0 = int((k + 0.5) * step)  # ループの頭ちょうどに音の立ち上がりが来ないように半周期ずらす
        base = rng.uniform(0.6, 1.0)
        for off, a in ((0, 1.0), (bogie, 0.8), (car, 0.9), (car + bogie, 0.7)):
            _wrap_add(clacks, t0 + int((off + rng.uniform(-0.004, 0.004)) * SR), _rail_clack(rng, base * a, muffle))
    clacks = circ_filter(clacks, hi=muffle * 1.6)
    clacks = np.tanh(clacks / (np.max(np.abs(clacks)) + 1e-9) * 2) / 2
    x = roar + clacks * 0.7
    # 踏切: 2つの音が交互に鳴り、近づいて遠ざかる(音の高さが少し下がる)
    for _ in range(int(p.get("crossings", 1))):
        dur = rng.uniform(3.5, 5.0)
        n = int(dur * SR)
        t = np.arange(n) / SR
        dop = np.linspace(1.03, 0.97, n)
        f = np.where((t * 2.2) % 1 < 0.5, 750.0, 650.0) * dop
        ph = 2 * np.cumsum(np.pi * f / SR)
        tone = (np.sign(np.sin(ph)) * 0.3 + np.sin(ph)) * np.sin(np.pi * t / dur) ** 2
        _wrap_add(x, int(rng.integers(0, L)), bp(tone, 400, min(muffle, SR * 0.45)) * 0.12)
    return x


def texture_bubbles(L, rng, p):
    """水槽の泡とポンプ。rate(泡の数/秒。既定 14)、size(0〜1。大きいほど低い音。既定 0.4)、
    pump(ポンプのうなりの量。既定 0.5)。
    pitch([低, 高] Hz。書くと size の代わりに泡の高さの範囲になる。例 [250, 900] で低く丸い「ポコ」)、
    decay(1粒の長さの倍率。既定 1。pitch のときは低い泡ほど自動で長くなる)、rise(泡の音が上がる量。既定 0.6)、
    pop(0〜1。泡が水面ではじける「プチッ」の量。既定 0)"""
    rate = float(p.get("rate", 14))
    size = float(np.clip(p.get("size", 0.4), 0, 1))
    rise = float(p.get("rise", 0.6))
    dmul = float(p.get("decay", 1.0))
    pop = float(np.clip(p.get("pop", 0), 0, 1))
    x = np.zeros(L)
    by_pitch = "pitch" in p
    if by_pitch:
        lo_f, hi_f = (float(v) for v in p["pitch"])
        if not (40 <= lo_f < hi_f <= 12000):
            raise ValueError(f"bubbles の pitch は [低, 高] Hz(40〜12000、低 < 高)にしてください(指定: {p['pitch']})")
    else:
        lo_f, hi_f = 3200 - 2400 * size, 6000 - 4200 * size  # 小さい泡ほど高い
    # 泡は列になって上がる: 短い間隔の連なりと、少し間があく所を混ぜる
    pos = 0.0
    total = int(L / SR * rate)
    last_pos, last_d = -1.0, 0.0
    for _ in range(total):
        pos += rng.exponential(1 / rate) * (0.4 if rng.random() < 0.6 else 1.6)
        f0 = np.exp(rng.uniform(np.log(lo_f), np.log(hi_f)))
        if by_pitch:
            d = rng.uniform(0.012, 0.03) * np.sqrt(900 / f0) * dmul  # 低い泡は長く鳴らないと「ポコ」にならない
        else:
            d = rng.uniform(0.006, 0.02) * (1 + size) * dmul
        n = int(d * 4 * SR)
        t = np.arange(n) / SR
        chirp = 2 * np.pi * np.cumsum(f0 * (1 + rise * t / d)) / SR  # 泡ができるとき音が少し上がる
        amp = rng.uniform(0.2, 1.0)
        if by_pitch and last_pos >= 0:
            # 前の泡がまだ鳴っているうちに重なると音量の山ができるので、重なった分だけ弱める
            amp *= float(np.clip((pos - last_pos) / (2.5 * last_d), 0.35, 1.0))
        last_pos, last_d = pos, d
        _wrap_add(x, int(pos * SR), np.sin(chirp) * np.exp(-t / d) * amp * (1 - 0.6 * pop))
        if pop > 0:  # はじける瞬間: 1〜2 ミリ秒の小さな粒。高さを泡ごとに変える
            m = int(0.012 * SR)
            tt = np.arange(m) / SR
            fp = rng.uniform(1800, 5200)
            tick = (np.sin(2 * np.pi * fp * tt) + 0.5 * rng.normal(0, 1, m)) * np.exp(-tt / rng.uniform(0.0008, 0.002))
            _wrap_add(x, int((pos + d) * SR), tick * np.minimum(1, tt / 0.0002) * amp * pop)
    x = circ_filter(x, lo=min(200, lo_f * 0.6), hi=9000)
    if pop > 0:  # はじける粒の頭を丸める
        x = np.tanh(x / (np.max(np.abs(x)) + 1e-9) * 1.8)
    t = np.arange(L) / SR
    hum_f = _loop_rate(L, 100)  # ポンプの振動(電源の2倍)
    hum = sum(a * np.sin(2 * np.pi * hum_f * h * t + rng.uniform(0, 6.28)) for h, a in ((1, 1), (2, 0.4), (3, 0.15)))
    water = circ_filter(pink_noise(L, rng), lo=300, hi=3000) * (0.6 + 0.4 * _periodic_lfo(L, rng, [3, 8]))
    return x + (hum * 0.05 + water * 0.12) * p.get("pump", 0.5) * 2


def _ceramic(rng, f0, vel, decay):
    """カップ・皿がふれる音(ずれた倍音の短い響き)"""
    n = int(decay * 5 * SR)
    t = np.arange(n) / SR
    y = np.zeros(n)
    for ratio, a in ((1, 1), (2.32, 0.5), (4.25, 0.3), (6.63, 0.15)):
        fr = f0 * ratio * rng.uniform(0.98, 1.02)
        if fr < SR * 0.45:
            y += a * np.sin(2 * np.pi * fr * t + rng.uniform(0, 6.28)) * np.exp(-t / (decay / ratio ** 0.5))
    m = int(0.004 * SR)
    y[:m] += rng.normal(0, 0.6, m) * np.exp(-np.arange(m) / (0.0008 * SR))
    return y * vel


def texture_cafe(L, rng, p):
    """閉店後の喫茶店の小さな物音。rate(物音の回数/分。既定 8)、distance(0〜1。遠いほどこもって小さい。既定 0.4)、
    fridge(冷蔵庫のうなりの量。既定 0.5)、clock(壁の時計のコチコチの量。既定 0)"""
    rate = float(p.get("rate", 8))
    dist = float(np.clip(p.get("distance", 0.4), 0, 1))
    ev = np.zeros(L)
    for _ in range(int(L / SR / 60 * rate)):
        s = int(rng.integers(0, L))
        kind = rng.choice(["clink", "saucer", "stir", "set"], p=[0.4, 0.25, 0.15, 0.2])
        if kind == "clink":  # カップどうし・スプーンがふれる
            _wrap_add(ev, s, _ceramic(rng, rng.uniform(1800, 3200), rng.uniform(0.2, 0.6), rng.uniform(0.05, 0.12)))
        elif kind == "saucer":  # カップを皿に置く: 低いコト + 響き
            _wrap_add(ev, s, _ceramic(rng, rng.uniform(900, 1500), rng.uniform(0.4, 0.8), rng.uniform(0.08, 0.18)))
        elif kind == "stir":  # スプーンでかき混ぜる: 小さなチリチリが続く
            f0 = rng.uniform(2500, 3800)
            for j in range(int(rng.integers(4, 9))):
                _wrap_add(ev, s + int(j * rng.uniform(0.13, 0.2) * SR), _ceramic(rng, f0, rng.uniform(0.08, 0.25), 0.04))
        else:  # 何かを置く・片付ける: 木の台にコトッ
            n = int(0.12 * SR)
            t = np.arange(n) / SR
            _wrap_add(ev, s, bp(rng.normal(0, 1, n), 200, 1500) * np.exp(-t * 60) * rng.uniform(0.3, 0.7))
    ev = circ_filter(ev, lo=120, hi=11000 - 8000 * dist)
    ev = np.tanh(ev / (np.max(np.abs(ev)) + 1e-9) * 4) / 4 * (1 - 0.5 * dist)  # 物音の頭を丸め、部屋の音とつり合うように
    t = np.arange(L) / SR
    hum_f = _loop_rate(L, 50)
    fridge = sum(a * np.sin(2 * np.pi * hum_f * h * t + rng.uniform(0, 6.28)) for h, a in ((1, 0.6), (2, 1), (3, 0.4), (4, 0.2)))
    fridge *= 0.6 + 0.4 * _periodic_lfo(L, rng, [1])
    room = circ_filter(pink_noise(L, rng), lo=60, hi=900) * 0.4  # 換気扇・空調のかすかな音
    x = ev + fridge * 0.02 * p.get("fridge", 0.5) * 2 + room
    clock = float(p.get("clock", 0))
    if clock > 0:
        ticks = np.zeros(L)
        n_t = _loop_count(L, 1.0)
        for k in range(n_t):
            n = int(0.03 * SR)
            tt = np.arange(n) / SR
            tick = bp(rng.normal(0, 1, n), 2000 if k % 2 else 2600, 7000) * np.exp(-tt * 300)
            _wrap_add(ticks, int(k * L / n_t), tick * rng.uniform(0.8, 1.0))
        x += ticks * 0.06 * clock
    return x


def texture_fire(L, rng, p):
    """ストーブ・焚き火。crackle(パチパチの回数/秒。既定 3)、roar(ゴーという燃焼音の量。既定 0.6)"""
    rate = float(p.get("crackle", 3))
    out = np.zeros(L)
    # パチパチ: まとまって起きる(弾けるときは数回続く)
    pos = 0.0
    for _ in range(int(L / SR * rate)):
        pos += rng.exponential(1 / rate) * (0.3 if rng.random() < 0.5 else 1.7)
        big = rng.random() < 0.12
        n = int((0.04 if big else 0.012) * SR)
        t = np.arange(n) / SR
        snap = rng.normal(0, 1, n) * np.exp(-t * (90 if big else 400)) * rng.uniform(0.3, 1.0) * (1.6 if big else 1)
        if big:
            snap += np.sin(2 * np.pi * rng.uniform(80, 160) * t) * np.exp(-t * 60) * 0.8  # ポンッと低い音
        _wrap_add(out, int(pos * SR), np.tanh(snap * 1.5) / 1.5)  # 大きなパチッでも跳ねすぎないように
    out = circ_filter(out, lo=300, hi=10000)
    flicker = 0.6 + 0.4 * _periodic_lfo(L, rng, [rng.integers(7, 15), rng.integers(17, 31), rng.integers(40, 70)])
    roar = circ_filter(pink_noise(L, rng), lo=35, hi=450) * flicker
    hiss = circ_filter(rng.normal(0, 1, L), lo=3000, hi=9000) * 0.05 * flicker
    out = np.tanh(out / (np.max(np.abs(out)) + 1e-9) * 2.5) / 2.5  # パチッの頭を丸める
    return out * 0.5 + (roar * 0.55 + hiss * 0.6) * p.get("roar", 0.6) / 0.6


def texture_birds(L, rng, p):
    """森の鳥。density(さえずりの回数/分。既定 18)、kinds(何種類の鳥がいるか。既定 3)、far(0〜1。遠くの鳥の割合。既定 0.5)。
    鳥ごとに鳴き方と高さが決まっていて、それぞれ間をあけて鳴く"""
    dens = float(p.get("density", 18))
    kinds = max(1, int(p.get("kinds", 3)))
    far = float(np.clip(p.get("far", 0.5), 0, 1))
    calls = ["song", "trill", "chirp", "coo"]
    species = [(calls[i % len(calls)] if i < 3 else rng.choice(calls[:3]), rng.uniform(2400, 4800)) for i in range(kinds)]
    out = np.zeros(L)
    for _ in range(int(L / SR / 60 * dens)):
        call, pitch = species[int(rng.integers(0, kinds))]
        ph = inst_bird(rng.uniform(0.4, 1.0), rng, {"call": call, "pitch": pitch if call != "coo" else 450})
        d = rng.random() < far
        if d:  # 遠くの鳥: 小さく、高域が落ちる
            ph = lp(ph, 3000) * 0.35
        # 同じ鳥はしばらく続けて鳴く
        s = int(rng.integers(0, L))
        for r in range(int(rng.integers(1, 4))):
            _wrap_add(out, s, ph * rng.uniform(0.7, 1.0))
            s += len(ph) + int(rng.uniform(0.15, 0.8) * SR)
    return out


def texture_drips(L, rng, p):
    """洞窟・地下の水滴。rate(1秒あたりの滴の数。既定 1.2)、pitch(滴の高さの中心 Hz。既定 1300)、
    echo(0〜1。洞窟の反響。既定 0.6)、wet(0〜1。水っぽさ。drop の wet と同じ。既定 0)。水滴ごとに高さと強さが違い、間隔も不規則"""
    rate = float(p.get("rate", 1.2))
    f0 = float(p.get("pitch", 1300))
    echo = float(np.clip(p.get("echo", 0.6), 0, 1))
    out = np.zeros(L)
    # いくつかの「落ちる場所」がそれぞれの間隔で滴る(同じ場所は同じくらいの高さ)
    spots = [(f0 * rng.uniform(0.6, 1.6), rng.uniform(0.4, 1.0)) for _ in range(5)]
    for _ in range(int(L / SR * rate)):
        f, a = spots[int(rng.integers(0, len(spots)))]
        _wrap_add(out, int(rng.integers(0, L)), inst_drop(a * rng.uniform(0.6, 1.0), rng, {"pitch": f, "splash": 0.2, "wet": p.get("wet", 0)}))
    if echo > 0:  # 短い反響を何度か(循環なので継ぎ目をまたいでも途切れない)
        y = out.copy()
        for k, g in ((0.11, 0.45), (0.23, 0.3), (0.41, 0.18)):
            y += np.roll(out, int(k * SR * (1 + echo))) * g * echo
        out = y
    if p.get("wet", 0):  # しぶきの頭だけが飛び出して全体が小さくならないように、頭を丸める
        out = np.tanh(out / (np.max(np.abs(out)) + 1e-9) * 2.5)
    return out


TEXTURE = {"vinyl": texture_vinyl, "air": texture_air, "rain": texture_rain,
           "machine": texture_machine, "conveyor": texture_conveyor, "steam": texture_steam,
           "wind": texture_wind, "static": texture_static, "rumble": texture_rumble,
           "waves": texture_waves, "train": texture_train, "bubbles": texture_bubbles,
           "cafe": texture_cafe, "fire": texture_fire, "birds": texture_birds, "drips": texture_drips}


# ---------------------------------------------------------------- 循環エフェクト
def circ_filter(x, lo=None, hi=None):
    """FFT上でのフィルタ(循環なのでループの継ぎ目が出ない)"""
    n = len(x)
    X = sfft.rfft(x)
    fr = np.fft.rfftfreq(n, 1 / SR)
    g = np.ones_like(fr)
    if lo:
        g *= 1 / np.sqrt(1 + (lo / np.maximum(fr, 1e-3)) ** 4)
    if hi:
        g *= 1 / np.sqrt(1 + (fr / hi) ** 4)
    return sfft.irfft(X * g, n)


def make_reverb_ir(seconds, damp, rng):
    """左右で別々のリバーブIR(インパルス応答)を作る"""
    n_ir = max(int(seconds * SR), 16)
    t = np.arange(n_ir) / SR
    irs = []
    for ch in range(2):
        ir = rng.normal(0, 1, n_ir) * np.exp(-t * 6.9 / seconds)
        ir[: int(0.012 * SR)] *= np.linspace(0, 1, int(0.012 * SR))  # プリディレイ風
        ir = lp(ir, damp)
        ir /= np.sqrt(np.sum(ir ** 2))
        irs.append(ir)
    return irs


def apply_ir(x, irs, cache=None):
    """長さ len(x) の循環畳み込み。IRが長すぎるときは切り詰める。
    cache(dict)を渡すと、同じ長さの IR のスペクトルを使い回す(パートごとのステムで何度も呼ぶため)"""
    L = len(x)
    X = sfft.rfft(x)
    out = np.empty((L, 2))
    for c, ir in enumerate(irs):
        key = (L, c)
        H = cache.get(key) if cache is not None else None
        if H is None:
            H = sfft.rfft(ir[: min(len(ir), L - 1)], L)
            if cache is not None:
                cache[key] = H
        out[:, c] = sfft.irfft(X * H, L)
    return out


def mono_lows(st, cutoff=150):
    """ステレオの低音(cutoff 以下)だけ左右共通にする。モノラル再生でも低音が痩せない"""
    lows = [circ_filter(st[:, c], hi=cutoff) for c in range(2)]
    common = (lows[0] + lows[1]) / 2
    out = st.copy()
    for c in range(2):
        out[:, c] += common - lows[c]
    return out


def texture_linked(tx):
    """左右で同じ動きをする環境音か。波は1つ1つが大きな出来事なので、既定で左右をそろえる"""
    return tx.get("stereo", "linked" if tx.get("type") == "waves" else "spread") == "linked"


def _linked_sides(high, width):
    """強弱の動きは左右そろえたまま、細かい中身だけを変えて広げる(短い拡散の差分を左右に逆向きに足す)"""
    n = len(high)
    m = min(int(0.03 * SR), n)
    ir = np.random.default_rng(7).normal(0, 1, m) * np.exp(-np.arange(m) / (0.008 * SR))
    ir /= np.sqrt(np.sum(ir ** 2)) + 1e-12
    side = sfft.irfft(sfft.rfft(high) * sfft.rfft(ir, n), n)
    a = np.clip(width, 0, 1) * np.pi / 5
    return high * np.cos(a) + side * np.sin(a), high * np.cos(a) - side * np.sin(a)


def texture_stereo(x, tx):
    """環境音をステレオにする。
    pan(-1左〜1右)で位置、width(0〜1)で広がり。低音(150Hz以下)は常に中央。
    pan を書かなければ、中央で左右いっぱいに広がる(width 1)。
    stereo が spread なら右に離れた時刻の音を使い、linked なら左右の強弱をそろえる(texture_linked)。"""
    n = len(x)
    width = tx.get("width", 1.0 if "pan" not in tx else 0.3)
    low = circ_filter(x, hi=150)
    high = x - low
    gl, gr = (np.array(pan_gains(tx["pan"])) * np.sqrt(2)) if "pan" in tx else (1.0, 1.0)
    out = np.empty((n, 2))  # 長い曲でもコピーを増やさないよう、左右を直接書き込む
    if texture_linked(tx):
        left, right = _linked_sides(high, width)
        out[:, 0] = low + left * gl
        out[:, 1] = low + right * gr
        return out
    out[:, 0] = low + high * gl
    out[:, 1] = np.roll(high, n // 3)
    out[:, 1] *= width
    out[:, 1] += (1 - width) * high
    out[:, 1] *= gr
    out[:, 1] += low
    return out


def circ_reverb(x, seconds, damp, rng):
    """長さ L の循環畳み込みでリバーブ。左右で別のIRを使って広がりを出す。"""
    return apply_ir(x, make_reverb_ir(seconds, damp, rng))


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
    from .arrange import expand
    spec = expand(spec)  # 構成・散らす音の書き間違いは展開のときにエラーになる
    for k in ("bpm", "bars", "tracks"):
        if k not in spec:
            raise ValueError(f"指示書に '{k}' がありません")
    ib = spec.get("intro_bars", 0)
    ob = spec.get("outro_bars", 0)
    if not (0 <= ib < spec["bars"]):
        raise ValueError(f"intro_bars({ib})は 0 以上 bars({spec['bars']})未満にしてください(bars はイントロを含む全体の小節数)")
    if not (0 <= ob and ib + ob < spec["bars"]):
        raise ValueError(f"intro_bars + outro_bars({ib + ob})は bars({spec['bars']})未満にしてください(ループする小節が残るように)")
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


def validate_sfx(spec):
    if "duration" not in spec:
        raise ValueError("効果音の指示書に 'duration'(秒)がありません")
    for i, ev in enumerate(spec.get("events", [])):
        inst = ev.get("instrument")
        if inst not in TONAL and inst not in PERC:
            raise ValueError(f"events[{i}]: 未知の instrument '{inst}'。使えるもの: {sorted(TONAL) + sorted(PERC)}")
        if inst in TONAL and "pitch" not in ev:
            raise ValueError(f"events[{i}] ({inst}): 音程のある楽器には pitch が必要です")
    for tx in spec.get("textures", []):
        if tx.get("type") not in TEXTURE:
            raise ValueError(f"未知の texture '{tx.get('type')}'。使えるもの: {sorted(TEXTURE)}")


def _finish_sfx(x, fade_in, fade_out):
    fi = int(fade_in * SR)
    fo = int(fade_out * SR)
    if fi:
        x[:fi] *= np.linspace(0, 1, fi)[:, None]
    if fo:
        x[-fo:] *= (np.linspace(1, 0, fo) ** 2)[:, None]
    return x


def part_rng(spec, key):
    """パートごとに独立した乱数。他のパートを足したり消したりしても、このパートの揺らぎは変わらない"""
    return np.random.default_rng([int(spec.get("seed", 1)), zlib.crc32(str(key).encode("utf-8"))])


def db_to_gain(db):
    return 10 ** (db / 20)


def part_volume(item, default):
    return item.get("volume", default) * db_to_gain(item.get("gain_db", 0.0))


def master_gain(x, spec, default_peak, default_drive, loop=False):
    """全体音量の倍率を決める。優先順: master.gain_db(固定) > master.target_lufs > ピーク合わせ"""
    mq = spec.get("master", {})
    peak = mq.get("peak", default_peak)
    drive = mq.get("drive", default_drive)
    if "gain_db" in mq:
        return db_to_gain(mq["gain_db"]), "locked"
    from .loudness import true_peak_db
    # ピーク合わせはサンプル間のピーク(true peak)で測る。サンプル値で合わせると、短く鋭い音で -1 dBTP を超える
    g = db_to_gain(-true_peak_db(x))
    if "target_lufs" in mq:
        from .loudness import lufs
        g_peak = g
        for _ in range(3):  # 歪み(drive)で音量が少し変わるので数回合わせ込む
            cur = lufs(x, loop=loop, pre=lambda c, g=g: finish_master(c * g, drive, peak))
            g *= db_to_gain(mq["target_lufs"] - cur)
        if g > g_peak:  # 目標まで上げるとピークを超える(短い音など)ときは、ピークで止める
            return g_peak, "lufs_peak_capped"
        return g, "lufs"
    return g, "peak"


def finish_master(x, drive, peak):
    if drive and drive > 0:
        x = np.tanh(x * drive) / np.tanh(drive)
    return x * peak


def apply_master(x, spec, default_peak, default_drive, loop=False, inplace=False):
    """マスター処理。master.gain_db があればその倍率で固定し、なければ target_lufs かピークで決める。
    固定しておくと、あるパートの音量を変えても他のパートの音量は変わらない。"""
    mq = spec.get("master", {})
    peak = mq.get("peak", default_peak)
    drive = mq.get("drive", default_drive)
    g, mode = master_gain(x, spec, default_peak, default_drive, loop)
    if inplace:  # 長い曲でコピーを作らない(x はもう使わないとき)
        x *= g
        if drive and drive > 0:
            x *= drive
            np.tanh(x, out=x)
            x *= peak / np.tanh(drive)
        else:
            x *= peak
    else:
        x = finish_master(x * g, drive, peak)
    over = float(np.max(np.abs(x)))
    if over > 0.999:
        x = np.clip(x, -0.999, 0.999)
    spec["_render_info"] = {
        "gain_db": round(20 * np.log10(g), 3),
        "locked": mode == "locked",
        "gain_mode": mode,
        "peak_db": round(20 * np.log10(max(min(over, 0.999), 1e-9)), 2),
        "clipped": over > 0.999,
    }
    spec["_render_gain"] = (g, peak)
    return x


def chip_freqs(midis):
    return [mtof(m) for m in midis]


def bar_ranges(tr, bars):
    """トラックの bars を [[開始, 終了], ...] にする。[1, 8] と [[1, 8], [17, 24]] のどちらの書き方も受ける"""
    b = tr.get("bars")
    if b is None:
        return [(1, bars)]
    if len(b) and isinstance(b[0], (list, tuple)):
        return [tuple(r) for r in b]
    return [tuple(b)]


def track_events(spec, tr):
    """トラックの音符を (開始拍, 長さ拍, [MIDI番号], 強さ) のリストにする。打楽器は MIDI番号が空"""
    bpb = spec.get("beats_per_bar", 4)
    bars = spec["bars"]
    prog = spec.get("progression", [])
    ranges = bar_ranges(tr, bars)
    on = lambda bar_no: any(a <= bar_no <= b for a, b in ranges)
    events = []
    if tr.get("source") == "progression":
        style = tr.get("style", "sustain")
        octv = tr.get("octave_shift", 0) * 12
        for bi, chord in enumerate(prog):
            if not on(bi + 1):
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
        if not on(int(sb // bpb) + 1):
            continue
        ps = pitch if isinstance(pitch, list) else [pitch]
        events.append((sb, ln, [note_to_midi(x) for x in ps], v))
    if "pattern_steps" in tr:
        steps = tr["pattern_steps"]
        for bi in range(bars):
            if not on(bi + 1):
                continue
            for si, c in enumerate(steps):
                if c in "xX":
                    events.append((bi * bpb + si * bpb / len(steps), 0.25, [], 1.0 if c == "X" else 0.6))
    return sorted(events, key=lambda e: e[0])


def render_sfx(spec):
    """ループしない単発の効果音。時間は秒で指定する"""
    validate_sfx(spec)
    N = int(spec["duration"] * SR)
    rv = spec.get("reverb", {"seconds": 2.5, "damp": 6000, "level": 0.8})
    pad = int(rv.get("seconds", 2.5) * SR) + 1
    M = N + pad  # 余白を足して循環処理を「普通の」畳み込みとして使う
    master = np.zeros((M, 2))
    send = np.zeros(M)

    for i, ev in enumerate(spec.get("events", [])):
        if ev.get("mute"):
            continue
        rng = part_rng(spec, ev.get("name", f"event{i}"))
        kind = ev["instrument"]
        v = ev.get("vel", 0.8)
        params = ev.get("params", {})
        start = int(ev.get("at", 0) * SR)
        buf = np.zeros(M)
        if kind in PERC:
            waves = [PERC[kind](v, rng, params)]
        else:
            ps = ev["pitch"] if isinstance(ev["pitch"], list) else [ev["pitch"]]
            gate = ev.get("length", 1.0)
            if kind in CHIP and ev.get("fast_arp") and len(ps) > 1:
                waves = [TONAL[kind](mtof(note_to_midi(ps[0])), gate, v, rng,
                                     {**params, "_arp": chip_freqs([note_to_midi(m) for m in ps]), "_arp_frames": ev["fast_arp"]})]
            else:
                waves = [TONAL[kind](mtof(note_to_midi(m)), gate, v, rng, params) for m in ps]
        for w in waves:
            end = min(M, start + len(w))
            if end > start:
                buf[start:end] += w[: end - start]
        buf *= part_volume(ev, 0.7)
        if "delay" in ev:
            d = ev["delay"]
            dl = circ_delay(buf, int(d.get("seconds", 0.3) * SR), d.get("feedback", 0.35))
            buf = buf + circ_filter(dl, lo=200, hi=d.get("hi", 4000)) * d.get("mix", 0.4)
        if has_motion(ev):
            st, sd = apply_motion(buf, ev, SR, 0, None, ev.get("reverb", 0.3))
            master += st
            send += sd
        else:
            gl, gr = pan_gains(ev.get("pan", 0))
            master[:, 0] += buf * gl
            master[:, 1] += buf * gr
            send += buf * ev.get("reverb", 0.3)

    for i, tx in enumerate(spec.get("textures", [])):
        if tx.get("mute"):
            continue
        rng = part_rng(spec, f"texture{i}:{tx['type']}")
        s = int(tx.get("at", 0) * SR)
        ln = int(tx.get("length", spec["duration"]) * SR)
        ln = max(1, min(ln, M - s))
        x = TEXTURE[tx["type"]](ln, rng, tx.get("params", {}))
        x = x / (np.max(np.abs(x)) + 1e-9) * part_volume(tx, 0.2)
        e = np.ones(ln)
        f = min(int(tx.get("fade", 0.05) * SR), ln // 2)
        if f:
            e[:f] = np.linspace(0, 1, f)
            e[-f:] = np.linspace(1, 0, f)
        if "pan" in tx or "width" in tx or texture_linked(tx):
            st = texture_stereo(x, tx)
            master[s:s + ln, 0] += st[:, 0] * e
            master[s:s + ln, 1] += st[:, 1] * e
        else:
            master[s:s + ln, 0] += x * e
            master[s:s + ln, 1] += np.roll(x, ln // 3) * e
        send[s:s + ln] += x * e * tx.get("reverb", 0.0)

    if rv.get("level", 0.8) > 0:
        master += mono_lows(circ_reverb(send, rv.get("seconds", 2.5), rv.get("damp", 6000), part_rng(spec, "reverb"))) * rv.get("level", 0.8)
    master = master[:N]
    mq = spec.get("master", {})
    for ch in range(2):
        master[:, ch] = circ_filter(np.concatenate([master[:, ch], np.zeros(SR // 10)]),
                                    lo=mq.get("low_cut", 25), hi=mq.get("high_cut", 16000))[:N]
    master = apply_master(master, spec, 0.89, 1.2)
    return _finish_sfx(master, spec.get("fade_in", 0.0), spec.get("fade_out", 0.1))


class Timeline:
    """イントロ(1回だけ・普通の時間)と ループ(循環)の2区間で音を持つ。
    イントロは余韻のために長めに確保し、最後にループ区間の先頭へつなぐ。"""

    def __init__(self, I, Lp, pad):
        self.I, self.Lp, self.pad = I, Lp, pad

    def zeros(self, ch=None):
        shape = lambda n: (n,) if ch is None else (n, ch)
        intro = np.zeros(shape(self.I + self.pad)) if self.I else None
        return [intro, np.zeros(shape(self.Lp))]

    def map(self, fn, regions):
        """区間ごとに同じ処理をする(循環処理は、余白のあるイントロ・アウトロ側では普通の処理になる)"""
        return [fn(a) if a is not None else None for a in regions]

    def assemble(self, regions, xfade_ms=30):
        """イントロの頭〜I と ループ1周 を並べる(アウトロは別に返す)。イントロの最後はループ末尾へ滑らかにつなぐ"""
        a, b = regions[0], regions[1]
        if a is None:
            return b
        head = a[: self.I].copy()
        n = min(int(xfade_ms / 1000 * SR), self.I, self.Lp)
        if n > 0:
            w = np.linspace(0, 1, n)
            if head.ndim == 2:
                w = w[:, None]
            head[-n:] = head[-n:] * (1 - w) + b[-n:] * w
        return np.concatenate([head, b])


def _delay_fx(mono, tr, spb):
    d = tr["delay"]
    ds = int(round(d.get("beats", 0.75) * spb * SR))
    dl = circ_delay(mono, ds, d.get("feedback", 0.35))
    return mono + circ_filter(dl, lo=200, hi=d.get("hi", 4000)) * d.get("mix", 0.4)


def _largest_prime_factor(n):
    big, p = 1, 2
    while p * p <= n:
        while n % p == 0:
            n //= p
            big = p
        p += 1
    return max(big, n)


def _fast_loop_len(n, min_len=20 * SR, max_prime=31, max_shift=0.0005):
    """長いループの長さを、FFT が速い長さ(小さい素因数だけの数)にそろえる。
    ループ長は循環処理の FFT の長さそのもので、大きな素因数を含むと数倍遅くなる。
    ずらすのは長さの 0.05% 以内(3分の曲で 0.1 秒未満。実際は数十サンプル = 1ms 前後)。短いループは変えない"""
    if n < min_len:
        return n
    for d in range(int(n * max_shift) + 1):
        for m in (n - d, n + d):
            if _largest_prime_factor(m) <= max_prime:
                return m
    return n


OUTRO_LEAD = int(0.05 * SR)  # アウトロの頭に付ける、ループの終わりと重なる部分(クロスフェード用)


def join_outro(loop_end, outro, lead=OUTRO_LEAD):
    """ループの終わり(最後の lead サンプルを含む)とアウトロを、重なる lead サンプルでクロスフェードしてつなぐ"""
    w = np.linspace(0, 1, lead)[:, None]
    mid = loop_end[-lead:] * (1 - w) + outro[:lead] * w
    return np.concatenate([loop_end[:-lead], mid, outro[lead:]])


def _f32(x):
    return x.astype(np.float32, copy=False)


def render_full(spec, stems=False):
    """ループ曲をレンダリングする。
    返り値: {"audio": (N,2), "loop_start": サンプル, "loop_length": サンプル, "stems": {名前: (N,2)} or None}
    stems=True のとき、パートごとの音(そのパートのリバーブ込み)も同じ音量基準で返す。drive=0 なら全ステムの和が audio と一致する。
    form(曲の構成)のある指示書は、展開してから合成する(_render_info は元の指示書にも書く)。"""
    from .arrange import expand
    flat = expand(spec)
    if flat is not spec:
        out = render_full(flat, stems)
        for k in ("_render_info", "_render_gain"):
            spec[k] = flat[k]
        out["spec"] = flat
        return out
    validate(spec)
    bpm = spec["bpm"]
    bpb = spec.get("beats_per_bar", 4)
    bars = spec["bars"]
    intro_bars = spec.get("intro_bars", 0)
    outro_bars = spec.get("outro_bars", 0)
    spb = 60.0 / bpm
    intro_beats = intro_bars * bpb
    loop_end_beats = (bars - outro_bars) * bpb
    I = int(round(intro_beats * spb * SR))
    Lp = int(round((bars - intro_bars - outro_bars) * bpb * spb * SR))
    TAIL = int(8 * SR)
    rv = spec.get("reverb", {"seconds": 4.0, "damp": 5000})
    max_delay = max([t["delay"].get("beats", 0.75) * spb * 8 for t in spec["tracks"] if "delay" in t] + [0])
    pad = TAIL + int((max_delay + rv.get("seconds", 4.0) + 1) * SR)
    if I:
        pad = sfft.next_fast_len(I + pad, real=True) - I  # 余白を少し足して FFT の速い長さにする(音は変わらない)
    Lp = _fast_loop_len(Lp)
    tl = Timeline(I, Lp, pad)
    # アウトロ: ループの最後の数小節(余韻のもと)から続けて普通の時間で合成し、ループの終わり以降を切り出す
    O = int(round(outro_bars * bpb * spb * SR))
    if O:
        ctx_bars = int(np.ceil(max(8.0, rv.get("seconds", 4.0) + max_delay + 2) / (bpb * spb)))
        ctx_beats = min(ctx_bars * bpb, loop_end_beats - intro_beats)
        C = int(round(ctx_beats * spb * SR))
        o_start = I + Lp - C  # アウトロ区間の頭(曲の頭からのサンプル)
        outro_shift = I + Lp - int(round(loop_end_beats * spb * SR))
        o_len = sfft.next_fast_len(C + O + pad, real=True)
    circ = [False, True, False]  # 区間ごとに循環処理か(イントロ・ループ・アウトロ)
    swing = spec.get("swing", 0.0)

    def beat_to_sample(b):
        # スウィング: 8分裏を後ろにずらす
        frac = b % 1
        if swing and abs(frac - 0.5) < 1e-6:
            b += swing * 0.5
        return int(round(b * spb * SR))

    irs = make_reverb_ir(rv.get("seconds", 4.0), rv.get("damp", 5000), part_rng(spec, "reverb")) if rv.get("level", 1.0) > 0 else None
    level = rv.get("level", 1.0)
    ir_cache = {}
    mq = spec.get("master", {})
    # パートの仕上げ(リバーブ・低音を中央に・マスターEQ)はすべて線形なので、周波数領域でまとめて1回で掛ける。
    # ステム = EQ × (dry + W × send)、W_c = level × (H_c × (1 - LP) + LP × (H_L + H_R) / 2)
    #   H: リバーブIRのスペクトル、LP: 150Hz 以下(mono_lows)。FFT の回数が少ないので長い曲でも速い
    spectra = {}

    def transfer(n):
        if n not in spectra:
            fr = np.fft.rfftfreq(n, 1 / SR)
            lo, hi = mq.get("low_cut", 30), mq.get("high_cut", 14000)
            g = np.ones_like(fr)
            if lo:
                g *= 1 / np.sqrt(1 + (lo / np.maximum(fr, 1e-3)) ** 4)
            if hi:
                g *= 1 / np.sqrt(1 + (fr / hi) ** 4)
            if irs is None:
                W = None
            else:
                lp = 1 / np.sqrt(1 + (fr / 150) ** 4)
                H = [sfft.rfft(ir[: min(len(ir), n - 1)], n) for ir in irs]
                common = lp * (H[0] + H[1]) / 2
                W = [level * (H[c] * (1 - lp) + common) * g for c in range(2)]
            spectra[n] = (g, W)
        return spectra[n]

    def finish(dry, send, mono=None, gains=None):
        """1区間ぶんのパートを仕上げたスペクトル(左右)。mono と gains があれば dry = mono × gains として FFT を省く"""
        n = len(send)
        g, W = transfer(n)
        if mono is not None:
            M = sfft.rfft(mono)
            D = [M * gains[0] * g, M * gains[1] * g]
            S = M * gains[2] if W is not None and gains[2] else None
        else:
            D = [sfft.rfft(dry[:, c]) * g for c in range(2)]
            S = sfft.rfft(send) if W is not None and np.any(send) else None
        if S is not None:
            D = [D[c] + W[c] * S for c in range(2)]
        return D

    def to_time(D, n):
        return np.stack([sfft.irfft(D[c], n) for c in range(2)], 1)

    # パートができたらすぐ仕上げて、全体の和に足す(長い曲でもメモリに収まるように、パートの音を最後まで溜めない)
    # stems のときはパートごとの音を持つ(線形なので、その和 = 全体のミックス)。持たないときはスペクトルのまま足す
    stem_parts = {}
    acc = {"spec": [None, None, None], "pre": None}

    def add_part(name, dry, send, mono=None, gains=None):
        Ds = [finish(dry[k], send[k], mono[k] if mono else None, gains) if send[k] is not None else None
              for k in range(len(send))]
        if len(Ds) > 2 and Ds[2] is not None:  # アウトロはステムを持たず、全体の和だけ
            acc["spec"][2] = Ds[2] if acc["spec"][2] is None else [acc["spec"][2][c] + Ds[2][c] for c in range(2)]
        if stems:
            st = tl.assemble([to_time(D, len(send[k])) if D is not None else None for k, D in enumerate(Ds[:2])])
            acc["pre"] = st.copy() if acc["pre"] is None else acc["pre"] + st
            stem_parts[name] = _f32(st)
        else:
            for k, D in enumerate(Ds[:2]):
                if D is not None:
                    acc["spec"][k] = D if acc["spec"][k] is None else [acc["spec"][k][c] + D[c] for c in range(2)]

    duck_sources = {t["duck"]["by"] for t in spec["tracks"] if "duck" in t and not t.get("mute")}
    pending = []  # 1周目: 各トラックのモノラル音(EQまで)。2周目でコンプ・ダッキング・ディレイ・定位
    for i, tr in enumerate(spec["tracks"]):
        if tr.get("mute") and tr.get("name", f"track{i}") not in duck_sources:
            continue
        name = tr.get("name", f"track{i}")
        rng = part_rng(spec, name)
        kind = tr["instrument"]
        params = tr.get("params", {})
        hum_t = tr.get("humanize_ms", 0 if kind in CHIP else 8) / 1000
        hum_v = tr.get("humanize_vel", 0 if kind in CHIP else 0.08)
        strum = tr.get("strum_ms", 0) / 1000
        fast_arp = tr.get("fast_arp", 0)
        buf_intro = np.zeros(I + pad) if I else None
        buf_loop = np.zeros(Lp + TAIL)
        buf_outro = np.zeros(o_len) if O else None

        def place_one(wav, s_abs, region):
            if region == 1:
                s0 = (s_abs - I) % Lp
                buf = buf_loop
            else:
                buf = buf_intro if region == 0 else buf_outro
                s0 = s_abs if region == 0 else s_abs - o_start
                if s0 < 0:
                    wav, s0 = wav[-s0:], 0
            end = min(len(buf), s0 + len(wav))
            if end > s0:
                buf[s0:end] += wav[: end - s0]

        def place(wav, s_abs, regions):
            for r in regions:
                place_one(wav, s_abs, r)

        for (sb, ln, midis, v) in track_events(spec, tr):
            if sb < intro_beats - 1e-9:
                in_intro = [0]
            elif not O or sb < loop_end_beats - 1e-9:  # アウトロが無ければ、終わりを越えた音はループの頭へ回る
                # ループの最後の数小節は、アウトロの頭の余韻のもとにもなる(同じ音を両方に置く)
                in_intro = [1, 2] if O and sb >= loop_end_beats - ctx_beats - 1e-9 else [1]
            else:
                in_intro = [2]
            v = max(0.05, v * (1 + rng.uniform(-hum_v, hum_v)))
            start = beat_to_sample(sb) + int(rng.uniform(-hum_t, hum_t) * SR)
            if O:
                # アウトロのある曲: 区間の頭の音が揺らぎで前の区間へはみ出さないようにする
                # (ループ末尾にはみ出すと、アウトロへ移るときにその音の頭だけが鳴ってプツッとなる)
                if in_intro[0] == 1:
                    start = max(start, I)
                elif in_intro[0] == 2:
                    start = max(start + outro_shift, I + Lp)  # ループ長をそろえたぶんのずれも直す
            if kind in PERC:
                place(PERC[kind](v, rng, params), start, in_intro)
                continue
            gate = ln * spb
            if kind in CHIP and fast_arp and len(midis) > 1:
                waves = [(0, TONAL[kind](mtof(midis[0]), gate, v, rng,
                                         {**params, "_arp": chip_freqs(midis), "_arp_frames": fast_arp}))]
            else:
                waves = [(k, TONAL[kind](mtof(m), gate, v, rng, params)) for k, m in enumerate(midis)]
            for k, wav in waves:
                place(wav, start + int(k * strum * SR), in_intro)

        vol = part_volume(tr, 0.5)
        mono = [buf_intro * vol if I else None, fold(buf_loop, Lp) * vol, buf_outro * vol if O else None]
        if "eq" in tr:  # パートごとの簡単なEQ(低域・高域カット)。ぶつかりを減らすのに使う
            e = tr["eq"]
            mono = tl.map(lambda x: circ_filter(x, lo=e.get("low_cut"), hi=e.get("high_cut")), mono)
        pending.append((name, kind, tr, mono))

    monos = {}
    for name, kind, tr, mono in pending:  # コンプレッサー
        if "comp" in tr:
            c = tr["comp"]
            mono = [compress(m, c, circ[k]) if m is not None else None for k, m in enumerate(mono)]
        monos[name] = mono
    for name, kind, tr, _ in pending:
        if tr.get("mute"):
            continue  # ダッキングの元としてだけ使ったトラック
        mono = monos[name]
        if "duck" in tr:  # サイドチェイン(キックが鳴るたびに少し下げる、など)
            d = tr["duck"]
            if d["by"] not in monos:
                raise ValueError(f"トラック {name}: duck.by の '{d['by']}' が見つかりません")
            src = monos[d["by"]]
            mk = bool(spec.get("_form"))  # 構成で書いた長い曲では、区間でキックが抜けても音量が変わらないように
            mono = [m * duck_gain(src[k], d, circ[k], mk) if m is not None else None for k, m in enumerate(mono)]
        if "delay" in tr:
            mono = tl.map(lambda x: _delay_fx(x, tr, spb), mono)
        if has_motion(tr):
            unit = spb * SR
            res = [apply_motion(mono[0], tr, unit, 0, None, tr.get("reverb", 0.3)) if I else None,
                   apply_motion(mono[1], tr, unit, I, (I, Lp), tr.get("reverb", 0.3)),
                   apply_motion(mono[2], tr, unit, o_start, None, tr.get("reverb", 0.3)) if O else None]
            dry = [r[0] if r else None for r in res]
            send = [r[1] if r else None for r in res]
        else:
            gl, gr = pan_gains(tr.get("pan", 0))
            dry = [None] * len(mono)
            send = list(mono)  # 長さだけ使う(音は mono と gains から作る)
        if has_motion(tr):
            add_part(name, dry, send)
        else:
            add_part(name, dry, send, mono=mono, gains=(gl, gr, tr.get("reverb", 0.3)))
        if name not in duck_sources:
            monos.pop(name, None)  # もう使わない
    del pending, monos

    for i, tx in enumerate(spec.get("textures", [])):
        if tx.get("mute"):
            continue
        x = TEXTURE[tx["type"]](Lp, part_rng(spec, f"texture{i}:{tx['type']}"), tx.get("params", {}))
        x = x / (np.max(np.abs(x)) + 1e-9) * part_volume(tx, 0.05)
        if has_motion(tx):
            st, tsend = apply_motion(x, tx, spb * SR, I, (I, Lp), tx.get("reverb", 0.0))
        else:
            st = texture_stereo(x, tx)
            tsend = x * tx.get("reverb", 0.0)
        intro = None
        intro_send = None
        if I:
            idx = (np.arange(I) - I) % Lp  # ループを後ろ向きに延ばして、イントロ末尾がループ頭へ自然につながる
            intro = np.zeros((I + pad, 2))
            intro[:I] = st[idx]
            intro_send = np.zeros(I + pad)
            intro_send[:I] = tsend[idx]
        outro = outro_send = None
        if O:
            # ループの続きとしてそのまま流し、アウトロの頭から終わりへ向けて消していく
            idx = (o_start + np.arange(o_len) - I) % Lp
            fade = np.ones(o_len)
            fade[C:] = np.cos(np.linspace(0, np.pi / 2, o_len - C)) ** 2
            outro, outro_send = st[idx] * fade[:, None], tsend[idx] * fade
        add_part(tx.get("name", f"texture{i}:{tx['type']}"), [intro, st, outro], [intro_send, tsend, outro_send])

    acc_outro = acc["spec"][2]
    if stems:
        pre = acc["pre"] if acc["pre"] is not None else tl.assemble(tl.zeros(2))
    else:
        lens = [I + pad if I else None, Lp]
        pre = tl.assemble([to_time(D, lens[k]) if D is not None else (np.zeros((lens[k], 2)) if lens[k] else None)
                           for k, D in enumerate(acc["spec"][:2])])
    del acc

    audio = apply_master(pre, spec, 0.89, 1.2, loop=(I == 0), inplace=True)
    g, peak = spec["_render_gain"]
    out = {"audio": audio, "loop_start": I, "loop_length": Lp, "stems": None, "outro": None}
    if O and acc_outro is not None:
        drive = mq.get("drive", 1.2)
        # ループの終わりの少し前(OUTRO_LEAD)から切り出す。ループからアウトロへはこの長さでクロスフェードする。
        # (循環処理のフィルタは、次の周の頭の音の「前ぶれ」をループの末尾に少し含むので、境目で切り替えると段差が出る)
        x = to_time(acc_outro, o_len)[C - OUTRO_LEAD:]
        x *= g
        x = finish_master(x, drive, peak)
        # 長さ: アウトロの小節 + 余韻。最後は少しだけフェードして無音で終える
        tail = int((rv.get("seconds", 4.0) + max_delay + 1.5) * SR)
        x = x[: min(len(x), OUTRO_LEAD + O + tail)]
        # 余韻が十分小さくなった(-50 dBFS 未満)ところで切る。無音を長く待たせずに次の曲へ移れるように
        blk = int(0.05 * SR)
        nb = len(x) // blk
        lv = 10 * np.log10(np.mean(x[: nb * blk].reshape(nb, blk * 2) ** 2, axis=1) + 1e-20)
        loud = np.nonzero(lv > -50)[0]
        end = max(OUTRO_LEAD + O, ((loud[-1] + 1) * blk if len(loud) else 0) + int(0.5 * SR))
        x = x[: min(len(x), end)]
        f = min(int(1.0 * SR), len(x))
        x[-f:] *= (np.cos(np.linspace(0, np.pi / 2, f)) ** 2)[:, None]
        out["outro"] = np.clip(x, -0.999, 0.999)
        out["outro_lead"] = OUTRO_LEAD
    if stems:
        scale = np.float32(g * peak)
        for st in stem_parts.values():
            st *= scale
        out["stems"] = stem_parts
    spec["_render_info"]["loop_start"] = I
    spec["_render_info"]["loop_length"] = Lp
    return out


def render(spec):
    if spec.get("type") == "sfx":
        return render_sfx(spec)
    return render_full(spec)["audio"]


def load_spec(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)
