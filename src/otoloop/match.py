"""参考の音に近づける: 参考の音と自分の指示書の音を同じ物差しで測り、差と直し方を出す。

参考の音(録音・素材・ほかのゲームの音など)は**測るだけ**で、出力の音には一切使わない。
測るもの: 明るさ(スペクトルの重心)・ノイズっぽさ(スペクトルの平らさ)・帯域の割合・
立ち上がり(鳴り始めから一番大きくなるまで)・余韻(一番大きいところから -30dB まで)・長さ。
直し方は「指示書のどのキーをどう変えるか」まで書く(GUIDE.md の「音色を言葉で直す」と同じ考え方)。
"""
import os
import shutil
import subprocess
import tempfile
import warnings

import numpy as np
from scipy.signal import resample_poly

from .engine import SR, render_full, render_sfx

BANDS = [("低域", 20, 250), ("中域", 250, 2000), ("高域", 2000, 6000), ("超高域", 6000, 20000)]


def load_mono(path):
    """音声ファイルをモノラル・SR Hz で読む(WAV。ffmpeg があれば OGG・MP3 なども)"""
    from scipy.io import wavfile
    tmp = None
    src = path
    if not path.lower().endswith(".wav"):
        ff = shutil.which("ffmpeg")
        if not ff:
            raise RuntimeError("WAV 以外を読むには ffmpeg が必要です")
        fd, tmp = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        subprocess.run([ff, "-y", "-loglevel", "error", "-i", path, "-ac", "1", "-ar", str(SR), tmp], check=True)
        src = tmp
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            sr, x = wavfile.read(src)
    finally:
        if tmp:
            os.remove(tmp)
    if x.dtype == np.int16:
        x = x / 32768.0
    elif x.dtype == np.int32:
        x = x / 2147483648.0
    elif x.dtype == np.uint8:
        x = (x - 128.0) / 128.0
    x = np.asarray(x, dtype=float)
    if x.ndim == 2:
        x = x.mean(1)
    if sr != SR:
        from math import gcd
        g = gcd(int(sr), SR)
        x = resample_poly(x, SR // g, int(sr) // g)
    return x


def features(x, kind="sfx"):
    """音の特徴。kind="sfx" なら立ち上がり・余韻・長さも測る(ループ曲では意味が薄いので測らない)"""
    x = np.asarray(x, dtype=float)
    if x.ndim == 2:
        x = x.mean(1)
    if not np.any(x):
        raise ValueError("無音です")
    hop = int(0.005 * SR)
    n = len(x) // hop
    env = np.sqrt(np.mean(x[: n * hop].reshape(n, hop) ** 2, axis=1) + 1e-20)
    env_db = 20 * np.log10(env / env.max())
    out = {}
    active = env_db > -40  # 鳴っているところだけで音色を測る
    if kind == "sfx":
        on = int(np.argmax(env_db > -40))
        # 立ち上がりは最初の音で測る(ノックのように何度か鳴る音で、一番大きい回までを数えないように)
        first = on + int(np.argmax(env[on:on + int(0.3 * SR / hop)]))
        pk = int(np.argmax(env))
        after = np.nonzero(env_db[pk:] > -30)[0]
        end = pk + (int(after[-1]) if len(after) else 0)
        out["attack_ms"] = round((first - on) * hop / SR * 1000, 1)
        out["decay_sec"] = round((end - pk) * hop / SR, 3)
        out["length_sec"] = round((end - on) * hop / SR, 3)
    # 音色: 鳴っているフレームのパワースペクトルを足し合わせる
    frame = 4096
    w = np.hanning(frame)
    idx = [i * hop for i in np.nonzero(active)[0] if i * hop + frame <= len(x)]
    if len(idx) > 400:  # 長い音は間引く
        idx = idx[:: len(idx) // 400 + 1]
    if not idx:
        idx = [0]
        x = np.pad(x, (0, max(0, frame - len(x))))
    P = np.zeros(frame // 2 + 1)
    flat = []
    for i in idx:
        s = np.abs(np.fft.rfft(x[i:i + frame] * w)) ** 2
        P += s
        band = s[5:int(16000 / SR * frame)] + 1e-20
        flat.append(np.exp(np.mean(np.log(band))) / np.mean(band))
    f = np.fft.rfftfreq(frame, 1 / SR)
    sel = (f >= 20) & (f <= 20000)
    out["centroid_hz"] = round(float(np.sum(f[sel] * P[sel]) / (np.sum(P[sel]) + 1e-20)), 1)
    out["noisiness"] = round(float(np.mean(flat)), 4)
    total = np.sum(P[sel]) + 1e-20
    out["bands"] = {name: round(float(np.sum(P[(f >= lo) & (f < hi)]) / total), 4) for name, lo, hi in BANDS}
    return out


def render_spec_mono(spec):
    if spec.get("type") == "sfx":
        a = render_sfx(spec)
    else:
        a = render_full(spec)["audio"]
    return np.asarray(a).mean(1) if np.ndim(a) == 2 else np.asarray(a)


def _keys(spec):
    """指示書にあるトラックと、そのトラックで動かせるキー"""
    rows = []
    if spec.get("type") == "sfx":  # 効果音は events(同じ楽器は1つにまとめる)
        seen = {}
        for i, ev in enumerate(spec.get("events", [])):
            inst = ev.get("instrument", "")
            seen.setdefault(inst, (f"events の {inst}", inst, ev.get("params", {})))
        return list(seen.values())
    for tr in spec.get("tracks", []):
        inst = tr.get("instrument", "")
        rows.append((tr.get("name", inst), inst, tr.get("params", {})))
    return rows


def _bright_key(inst):
    """その楽器で明るさを動かすキー。楽器の関数が読む params の名前から決める"""
    import inspect
    from .engine import TONAL, PERC
    fn = TONAL.get(inst) or PERC.get(inst)
    if fn is None:
        return None
    src = inspect.getsource(fn)
    for key in ("cutoff", "brightness", "hardness", "body", "pitch", "tone"):
        if f'"{key}"' in src:
            return key
    return None


def suggest(ref, mine, spec):
    """差から直し方を作る。差が小さいものは出さない"""
    tips = []
    tracks = _keys(spec)
    is_sfx = spec.get("type") == "sfx"
    names = lambda pred: [n for n, inst, p in tracks if pred(inst, p)] or [n for n, _, _ in tracks][:3] or ["各トラック"]
    r = mine["centroid_hz"] / max(ref["centroid_hz"], 1)
    if r < 0.8 or r > 1.25:
        darker = r > 1
        word = "暗く(こもらせる)" if darker else "明るく"
        how = "下げる" if darker else "上げる"
        parts = []
        for n, inst, p in tracks:
            k = _bright_key(inst)
            if k == "cutoff":
                parts.append(f"{n} の `params.cutoff` を約 {1 / r:.2f} 倍に")
            elif k in ("brightness", "hardness", "tone"):
                parts.append(f"{n} の `params.{k}` を{how}")
            elif k in ("body", "pitch"):
                parts.append(f"{n} の `params.{k}`(音の高さ)を{how}")
        tips.append(f"明るさ: 参考より{'明るい' if darker else '暗い'}(重心 {mine['centroid_hz']:.0f}Hz / 参考 {ref['centroid_hz']:.0f}Hz)。"
                    f"{word}するには、" + ("、".join(parts[:4]) + "、" if parts else "")
                    + f"`master.high_cut` を{'下げる' if darker else '上げる(または外す)'}")
    d = mine["noisiness"] - ref["noisiness"]
    if abs(d) > 0.04 and max(mine["noisiness"], ref["noisiness"]) > 0.05:
        if d < 0:
            tips.append(f"ノイズっぽさ: 参考のほうがザラザラしている({mine['noisiness']:.2f} / 参考 {ref['noisiness']:.2f})。"
                        "strings は `bow`、choir は `breath` を上げる。効果音ならノイズの楽器(`whoosh`・`impact`・`hat`・`shaker`)を薄く重ねる、"
                        "`textures` に `static` や `air` を少し")
        else:
            tips.append(f"ノイズっぽさ: 参考のほうが澄んでいる({mine['noisiness']:.2f} / 参考 {ref['noisiness']:.2f})。"
                        "ノイズの楽器や textures の `volume` を下げる、`bow`・`breath` を下げる、`master.drive` を 0 に")
    for band, _, _ in BANDS:
        a, b = mine["bands"][band], ref["bands"][band]
        if max(a, b) > 0.03 and (a / max(b, 1e-4) > 2.5 or b / max(a, 1e-4) > 2.5):
            more = a < b
            fix = {"低域": ("低い音のトラック(bass・kick など)の `volume` を上げる、`eq.low_cut` を下げる",
                           "`eq.low_cut` を上げる(150〜300)、低い音のトラックの `gain_db` を下げる"),
                   "中域": ("中音域の楽器の `volume` を上げる", "中音域の楽器の `gain_db` を下げる"),
                   "高域": ("`cutoff` を上げる、高い音の楽器を薄く重ねる", "`cutoff` か `eq.high_cut` を下げる"),
                   "超高域": ("`master.high_cut` を上げる(14000〜16000)、ノイズの楽器を薄く", "`master.high_cut` を下げる(8000〜11000)")}[band]
            tips.append(f"{band}: 参考より{'少ない' if more else '多い'}({a * 100:.0f}% / 参考 {b * 100:.0f}%)。{fix[0] if more else fix[1]}")
    if is_sfx and "attack_ms" in ref:
        a, b = mine["attack_ms"], ref["attack_ms"]
        if abs(a - b) > max(10, 0.5 * b):
            if a > b:
                tips.append(f"立ち上がり: 参考より遅い({a:.0f}ms / 参考 {b:.0f}ms)。`attack` を短く(0.002〜0.01)、knock は `hardness` を上げる、"
                            "鳴り始めに短い `impact` や `click` を重ねる")
            else:
                tips.append(f"立ち上がり: 参考より速い({a:.0f}ms / 参考 {b:.0f}ms)。`attack` を {b / 1000:.2f} 秒前後に、"
                            "`whoosh` や `riser` で前からふくらませる")
        a, b = mine["decay_sec"], ref["decay_sec"]
        if abs(a - b) > max(0.08, 0.35 * b):
            tips.append(f"余韻: 参考より{'長い' if a > b else '短い'}({a:.2f}秒 / 参考 {b:.2f}秒)。"
                        f"`decay`・`ring`・`release` を約 {b / max(a, 1e-3):.2f} 倍に、全体の `reverb.seconds`・`reverb.level` を"
                        f"{'下げる' if a > b else '上げる'}")
            if b > a and spec.get("duration") and spec["duration"] < b + 0.3:
                tips.append(f"長さ: `duration` が短くて余韻が切れている。{b + 0.5:.1f} 秒くらいに")
    if not tips:
        tips.append("参考とかなり近い。ここから先は耳で決める")
    return tips


def match(ref_path, spec):
    """参考の音(ファイル)と指示書の音を比べる。参考の音は測るだけで、何も書き出さない"""
    kind = "sfx" if spec.get("type") == "sfx" else "loop"
    ref = features(load_mono(ref_path), kind)
    mine = features(render_spec_mono(spec), kind)
    return {"kind": kind, "reference": ref, "mine": mine, "suggestions": suggest(ref, mine, spec)}


def text_report(rep, ref_name="参考", spec_name="指示書"):
    r, m = rep["reference"], rep["mine"]
    L = [f"# 参考の音と比べる({'効果音' if rep['kind'] == 'sfx' else 'ループ曲'})", "",
         f"| 項目 | {spec_name} | {ref_name} |", "|---|---|---|",
         f"| 明るさ(重心) | {m['centroid_hz']:.0f} Hz | {r['centroid_hz']:.0f} Hz |",
         f"| ノイズっぽさ(0〜1) | {m['noisiness']:.2f} | {r['noisiness']:.2f} |"]
    for band, _, _ in BANDS:
        L.append(f"| {band} | {m['bands'][band] * 100:.0f}% | {r['bands'][band] * 100:.0f}% |")
    if rep["kind"] == "sfx":
        L += [f"| 立ち上がり | {m['attack_ms']:.0f} ms | {r['attack_ms']:.0f} ms |",
              f"| 余韻(-30dB まで) | {m['decay_sec']:.2f} 秒 | {r['decay_sec']:.2f} 秒 |",
              f"| 長さ | {m['length_sec']:.2f} 秒 | {r['length_sec']:.2f} 秒 |"]
    L += ["", "## 直し方(一度に動かすのは1〜2か所)", ""] + [f"- {t}" for t in rep["suggestions"]]
    L += ["", "参考の音は測っただけで、書き出す音には使っていない。"]
    return "\n".join(L)
