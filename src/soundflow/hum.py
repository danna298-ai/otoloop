"""鼻歌(歌声・口笛・楽器の単音)の録音から、メロディの notes を起こす。

手順:
  1. YIN 法で 1 フレームごと(約6ms)に音の高さを測る
  2. 音の高さが安定している区間ごとに音符に区切る(音程の跳び・音量の立ち上がりでも区切る)
  3. 音程を半音(またはキーの音階)に丸め、時間を拍のグリッドに合わせる
出力は指示書の notes 形式 [[開始拍, 長さ拍, 音名, 強さ], ...]
"""
import os
import shutil
import subprocess
import tempfile
import warnings

import numpy as np
import scipy.fft as sfft
from scipy.io import wavfile
from scipy.signal import resample_poly, medfilt

from .variant import midi_to_name

FS = 16000  # 解析用のサンプリング周波数(声の高さを測るには十分)

SCALES = {"major": [0, 2, 4, 5, 7, 9, 11], "minor": [0, 2, 3, 5, 7, 8, 10],
          "dorian": [0, 2, 3, 5, 7, 9, 10], "pentatonic": [0, 2, 4, 7, 9], "minor_pentatonic": [0, 3, 5, 7, 10]}
ROOTS = {"C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5, "F#": 6, "Gb": 6, "G": 7, "G#": 8, "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11}


def load_audio(path):
    tmp = None
    if not path.lower().endswith(".wav"):
        ff = shutil.which("ffmpeg")
        if not ff:
            raise RuntimeError("WAV 以外を読むには ffmpeg が必要です")
        fd, tmp = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        subprocess.run([ff, "-y", "-loglevel", "error", "-i", path, "-ac", "1", "-ar", str(FS), tmp], check=True)
        path = tmp
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        sr, x = wavfile.read(path)
    if tmp:
        os.remove(tmp)
    x = x.astype(float)
    if x.dtype != np.float32 and np.max(np.abs(x)) > 1.5:
        x /= 32768.0
    if x.ndim == 2:
        x = x.mean(1)
    if sr != FS:
        from math import gcd
        g = gcd(sr, FS)
        x = resample_poly(x, FS // g, sr // g)
    return x


def yin_track(x, fmin=70, fmax=1100, frame=1024, hop=96, threshold=0.15):
    """フレームごとの (時刻秒, 周波数Hz or nan, 非周期性, 音量dB)"""
    tau_min = int(FS / fmax)
    tau_max = min(int(FS / fmin), frame // 2)
    n_frames = max(0, (len(x) - frame) // hop)
    times, f0s, aps, dbs = [], [], [], []
    for i in range(n_frames):
        seg = x[i * hop: i * hop + frame]
        seg = seg - seg.mean()
        db = 10 * np.log10(np.mean(seg ** 2) + 1e-12)
        W = frame // 2
        # 差分関数 d(τ) = Σ (x[j] - x[j+τ])^2 を自己相関から計算
        cs = np.concatenate([[0], np.cumsum(seg ** 2)])
        taus = np.arange(W + 1)
        e0 = cs[W]
        et = cs[taus + W] - cs[taus]
        X = sfft.rfft(seg, 2 * frame)
        Y = sfft.rfft(seg[:W], 2 * frame)
        cross = sfft.irfft(X * np.conj(Y), 2 * frame)[: W + 1]  # Σ seg[j+τ]·seg[j](j < W)
        d = e0 + et - 2 * cross
        d[0] = 0
        cmnd = np.ones_like(d)
        cum = np.cumsum(d[1:])
        cmnd[1:] = d[1:] * np.arange(1, len(d)) / (cum + 1e-12)
        sub = cmnd[tau_min: tau_max + 1]
        below = np.where(sub < threshold)[0]
        if len(below):
            k = below[0]
            while k + 1 < len(sub) and sub[k + 1] < sub[k]:
                k += 1
        else:
            k = int(np.argmin(sub))
        tau = k + tau_min
        ap = float(cmnd[tau])
        if 1 <= tau < len(cmnd) - 1:  # 放物線補間で細かい位置を出す
            a, b, c = cmnd[tau - 1], cmnd[tau], cmnd[tau + 1]
            den = a - 2 * b + c
            shift = 0.5 * (a - c) / den if abs(den) > 1e-12 else 0
            tau_f = tau + shift
        else:
            tau_f = tau
        times.append((i * hop + frame / 2) / FS)
        f0s.append(FS / tau_f if tau_f > 0 else np.nan)
        aps.append(ap)
        dbs.append(db)
    return np.array(times), np.array(f0s), np.array(aps), np.array(dbs)


def _snap(m, key):
    if not key:
        return int(round(m))
    root_name, _, mode = key.partition(" ")
    root = ROOTS[root_name]
    scale = SCALES.get(mode or "major", SCALES["major"])
    cands = [o * 12 + root + s for o in range(0, 11) for s in scale]
    return int(min(cands, key=lambda c: abs(c - m)))


def transcribe(x, bpm=90, grid=0.5, key=None, octave=0, min_note=0.08, voiced_ap=0.35, gate_db=35, keep_offset=False):
    """音声 → notes。grid は拍単位(0.5 = 8分音符)"""
    t, f0, ap, db_long = yin_track(x)
    if len(t) == 0:
        return [], {"frames": 0}
    # 音量は短い窓(16ms)で測り直す: 同じ音を続けて歌ったときの小さな切れ目も拾うため
    w = int(0.016 * FS)
    centers = (t * FS).astype(int)
    db = np.array([10 * np.log10(np.mean(x[max(0, c - w // 2): c + w // 2] ** 2) + 1e-12) for c in centers])
    voiced = (ap < voiced_ap) & (db > np.max(db) - gate_db) & np.isfinite(f0)
    midi = np.where(voiced, 69 + 12 * np.log2(np.where(voiced, f0, 440) / 440), np.nan)
    # 小さな揺れを均す(声のビブラートやノイズで音符が細切れにならないように)
    m_filled = np.where(np.isnan(midi), 0, midi)
    m_med = medfilt(m_filled, 7)
    midi = np.where(voiced, m_med, np.nan)
    hop_s = t[1] - t[0] if len(t) > 1 else 0.006

    segs = []
    i = 0
    n = len(midi)
    while i < n:
        if np.isnan(midi[i]):
            i += 1
            continue
        j = i
        ref = midi[i]
        while j + 1 < n and not np.isnan(midi[j + 1]):
            cur = np.median(midi[max(i, j - 8): j + 1])
            nxt = midi[j + 1: j + 4]
            nxt = nxt[~np.isnan(nxt)]
            jump = len(nxt) >= 2 and np.all(np.abs(nxt - cur) > 0.7)  # 音程が跳んだら区切る
            dip = np.min(db[max(i, j - 6): j + 1])
            onset = (db[j + 1] - dip > 6) and (np.max(db[i: j + 1]) - dip > 6) and j - i > 10  # 同じ音の言い直し(音量が一度下がって、また上がる)
            if jump or onset:
                break
            j += 1
        if (j - i + 1) * hop_s >= min_note:
            core = midi[i + (j - i) // 6: j + 1 - (j - i) // 6 or j + 1]
            core = core[~np.isnan(core)]
            segs.append({"start": t[i] - hop_s / 2, "end": t[j] + hop_s / 2, "midi": float(np.median(core)),
                         "db": float(np.max(db[i:j + 1]))})
        i = j + 1

    if not segs:
        return [], {"frames": int(n), "voiced_ratio": float(voiced.mean())}
    spb = 60 / bpm
    t0 = 0.0 if keep_offset else segs[0]["start"]
    peak_db = max(s["db"] for s in segs)
    notes = []
    last_end = -1e9
    for sg in segs:
        sb = round((sg["start"] - t0) / spb / grid) * grid
        eb = round((sg["end"] - t0) / spb / grid) * grid
        if sb < last_end:
            sb = last_end
        ln = max(grid, eb - sb)
        m = _snap(sg["midi"], key) + 12 * octave
        vel = round(float(np.clip(0.9 + (sg["db"] - peak_db) / 30, 0.3, 1.0)), 2)
        notes.append([round(sb, 4), round(ln, 4), midi_to_name(m), vel])
        last_end = sb + ln
    info = {"frames": int(n), "voiced_ratio": round(float(voiced.mean()), 3), "segments": len(segs),
            "detected_midi": [round(s["midi"], 2) for s in segs]}
    return notes, info


def insert_into_spec(spec, notes, track="melody", instrument="bell", start_beat=0.0):
    """指示書に notes を書き込む(同名トラックがあれば notes を差し替え、なければ追加)"""
    shifted = [[round(n[0] + start_beat, 4), n[1], n[2], n[3]] for n in notes]
    for tr in spec["tracks"]:
        if tr.get("name") == track:
            tr.pop("source", None)
            tr["notes"] = shifted
            return spec, "replaced"
    spec["tracks"].append({"name": track, "instrument": instrument, "volume": 0.35, "reverb": 0.3, "notes": shifted})
    return spec, "added"
