"""AIエージェント向けの点検レポート。

AIは音を聴けないので、聴いて分かることを数値と言葉に直して返す。
  - 全体: ラウドネス(LUFS)、ピーク、帯域バランス、左右の広がり
  - 時間: 小節ごとの音量の起伏、無音に近い小節、ループの頭での段差
  - パート: 音量、聞こえやすさ(他のパートに埋もれていないか)、ぶつかっている帯域
  - 譜面: 小節ごとの音の数、強拍で長く鳴る非和声音
最後に「指示書のどこをどう直すか」の提案を付ける。
"""
import numpy as np
import scipy.fft as sfft
from scipy.signal import stft

from .engine import SR, render_full, track_events, note_to_midi, TONAL, PERC, CHIP, circ_filter
from .loudness import lufs, true_peak_db

BANDS = [("超低域", 20, 60), ("低域", 60, 250), ("中低域", 250, 1000), ("中域", 1000, 4000), ("高域", 4000, 8000), ("超高域", 8000, 16000)]
OCT_BANDS = [(31, 44, 88), (63, 44, 88), (125, 88, 177), (250, 177, 355), (500, 355, 710), (1000, 710, 1420),
             (2000, 1420, 2840), (4000, 2840, 5680), (8000, 5680, 11360), (16000, 11360, 22000)]
OCT_BANDS[0] = (31, 22, 44)

TARGETS = {
    "mobile": (-16, "スマホ・携帯機向け(GANGの目安 -16 LUFS)"),
    "portable": (-18, "携帯機・PC向け(ASWG-R001の目安 -18 LUFS)"),
    "console": (-24, "据え置き機向け(ASWG-R001 / GANGの目安 -24 LUFS)"),
}


def _db(x):
    return float(10 * np.log10(x + 1e-20))


def _rms_db(x):
    return float(20 * np.log10(np.sqrt(np.mean(np.asarray(x) ** 2)) + 1e-12))


def _spark(values, lo=None, hi=None):
    chars = "▁▂▃▄▅▆▇█"
    v = np.array(values, dtype=float)
    lo = np.min(v) if lo is None else lo
    hi = np.max(v) if hi is None else hi
    if hi - lo < 1e-6:
        return chars[3] * len(v)
    idx = np.clip(((v - lo) / (hi - lo) * 7).round().astype(int), 0, 7)
    return "".join(chars[i] for i in idx)


def _power_spec(mono, nper=4096):
    f, t, Z = stft(mono, SR, nperseg=nper, noverlap=nper // 2, boundary=None, padded=False)
    return f, (np.abs(Z) ** 2).astype(np.float32)


def band_shares(mono):
    X = np.abs(sfft.rfft(mono)) ** 2
    fr = np.fft.rfftfreq(len(mono), 1 / SR)
    tot = X[(fr >= 20) & (fr < 16000)].sum() + 1e-20
    return {name: float(X[(fr >= lo) & (fr < hi)].sum() / tot) for name, lo, hi in BANDS}


def _band_comment(sh):
    notes = []
    low = sh["超低域"] + sh["低域"]
    hi = sh["高域"] + sh["超高域"]
    if low > 0.8:
        notes.append(f"低音がかなり多い(超低域+低域で{low:.0%})。小さなスピーカーでは迫力が消え、ヘッドホンでは重く感じやすい")
    if hi < 0.004:
        notes.append(f"高域がほとんどない({hi:.2%})。こもった・遠い音に聞こえる")
    if sh["中域"] > 0.45:
        notes.append(f"中域(1〜4kHz)が強い({sh['中域']:.0%})。長く聴くと耳が疲れやすい")
    return notes


def analyze_audio(audio, loop_start=0, loop=True):
    """完成した音(ステレオ)だけで分かる項目"""
    mono = audio.mean(1)
    body = audio[loop_start:]
    rep = {
        "length_sec": round(len(audio) / SR, 2),
        "lufs": round(lufs(body, loop=loop), 1),
        "sample_peak_db": round(float(20 * np.log10(np.max(np.abs(audio)) + 1e-12)), 2),
        "true_peak_db": round(true_peak_db(audio), 2),
    }
    rep["plr_db"] = round(rep["true_peak_db"] - rep["lufs"], 1)  # ピークと平均の差。大きいほど抑揚がある
    rep["bands"] = {k: round(v, 4) for k, v in band_shares(mono).items()}
    # 左右
    L, R = audio[:, 0], audio[:, 1]
    rep["stereo_correlation"] = round(float(np.corrcoef(L, R)[0, 1]), 2)
    lowL, lowR = circ_filter(L, hi=150), circ_filter(R, hi=150)
    rep["low_correlation"] = round(float(np.corrcoef(lowL, lowR)[0, 1]), 2)
    # ループの頭
    if loop:
        lp = body
        d = np.abs(np.diff(np.concatenate([lp, lp[:1]]), axis=0)).max(1)
        n = int(0.5 * SR)
        k = int(0.01 * SR)
        rest = d[k:-k] if len(d) > 4 * k else d  # つなぎ目の前後10msを除いた、曲の中で一番大きい変化(打楽器や弦の立ち上がりなど)
        rep["seam"] = {
            "jump_ratio": round(float(d[-1] / (np.max(rest) + 1e-12)), 3),
            "level_step_db": round(_rms_db(lp[:n]) - _rms_db(lp[-n:]), 1),
        }
    return rep


def _part_metrics(stems, mix, loop_start):
    names = list(stems)
    monos = {k: v[loop_start:].mean(1) for k, v in stems.items()}
    f, P_mix = None, None
    specs = {}
    for k, m in monos.items():
        f, P = _power_spec(m)
        specs[k] = P
    total = sum(specs.values())
    mix_lufs = lufs(mix[loop_start:], loop=True)
    parts = {}
    for k in names:
        P = specs[k]
        others = total - P
        dom = P >= 0.5 * others  # 他の全パートの合計の半分以上の強さで鳴っている所
        aud = float((P * dom).sum() / (P.sum() + 1e-20))
        energy = P.mean(1)
        centroid = float((f * energy).sum() / (energy.sum() + 1e-20))
        st = stems[k][loop_start:]
        level = lufs(st, loop=True) if np.max(np.abs(st)) > 1e-6 else -70.0
        parts[k] = {
            "lufs": round(level, 1),
            "relative_db": round(level - mix_lufs, 1),
            "audibility": round(aud, 2),
            "center_hz": int(centroid),
            "peak_db": round(float(20 * np.log10(np.max(np.abs(st)) + 1e-12)), 1),
        }
    # 帯域ごとのぶつかり
    clashes = []
    band_tot = {}
    tot_all = total.mean(1).sum() + 1e-20
    for (c, lo, hi) in OCT_BANDS:
        sel = (f >= lo) & (f < hi)
        if not sel.any():
            continue
        e = {k: specs[k][sel].sum(0) for k in names}  # 時間ごとの帯域エネルギー
        mean_e = {k: float(v.mean()) for k, v in e.items()}
        bt = sum(mean_e.values()) + 1e-20
        band_tot[c] = bt
        share_band = bt / tot_all
        if share_band < 0.04:
            continue
        top = sorted(names, key=lambda k: -mean_e[k])[:3]
        for i in range(len(top)):
            for j in range(i + 1, len(top)):
                p, q = top[i], top[j]
                sp, sq = mean_e[p] / bt, mean_e[q] / bt
                if sp < 0.2 or sq < 0.2:
                    continue
                if abs(_db(mean_e[p]) - _db(mean_e[q])) > 6:
                    continue
                ap = e[p] > np.max(e[p]) * 10 ** (-3.0)
                aq = e[q] > np.max(e[q]) * 10 ** (-3.0)
                co = float(np.mean(ap & aq))
                if co < 0.3:
                    continue
                clashes.append({"parts": [p, q], "band_hz": c, "range_hz": [lo, hi],
                                "share": [round(sp, 2), round(sq, 2)], "band_weight": round(share_band, 2),
                                "together": round(co, 2), "severity": round(min(sp, sq) * share_band * co, 3)})
    clashes.sort(key=lambda c: -c["severity"])
    merged = {}
    for c in clashes:  # 同じ組み合わせは一番ひどい帯域にまとめる
        key = tuple(sorted(c["parts"]))
        if key not in merged:
            c["other_bands_hz"] = []
            merged[key] = c
        else:
            merged[key]["other_bands_hz"].append(c["band_hz"])
    return parts, list(merged.values())[:5]


def _score_checks(spec):
    """譜面から分かること: 小節ごとの音数、強拍で長く鳴る非和声音"""
    from .arrange import expand
    spec = expand(spec)
    bpb = spec.get("beats_per_bar", 4)
    bars = spec["bars"]
    prog = spec.get("progression", [])
    counts = np.zeros(bars, dtype=int)
    tensions = []
    for i, tr in enumerate(spec["tracks"]):
        if tr.get("mute"):
            continue
        evs = track_events(spec, tr)
        for (sb, ln, midis, v) in evs:
            b = int(sb // bpb)
            if 0 <= b < bars:
                counts[b] += max(1, len(midis))
        if tr["instrument"] in PERC or tr.get("source") == "progression" or not prog:
            continue
        for (sb, ln, midis, v) in evs:
            if ln < 1 or abs(sb - round(sb)) > 1e-6:
                continue
            b = int(sb // bpb)
            if not (0 <= b < len(prog)):
                continue
            chord = prog[b]
            pcs = {int(note_to_midi(n)) % 12 for n in chord["notes"]}
            if "bass" in chord:
                pcs.add(int(note_to_midi(chord["bass"])) % 12)
            for m in midis:
                if int(round(m)) % 12 not in pcs:
                    names = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
                    tensions.append({"track": tr.get("name", f"track{i}"), "beat": sb, "bar": b + 1,
                                     "note": f"{names[int(round(m)) % 12]}{int(round(m)) // 12 - 1}",
                                     "chord": chord.get("name", "/".join(chord["notes"])), "beats": ln})
    return {"notes_per_bar": counts.tolist(), "strong_beat_non_chord_tones": tensions}


def analyze_spec(spec, target="portable"):
    """指示書をレンダリングして点検する。返り値は辞書(text_report で文章にできる)"""
    if spec.get("type") == "sfx":
        from .engine import render_sfx
        audio = render_sfx(spec)
        rep = analyze_audio(audio, loop=False)
        rep["kind"] = "sfx"
        rep["suggestions"] = _suggest(rep, target)
        return rep
    res = render_full(spec, stems=True)
    raw, spec = spec, res.get("spec", spec)  # form のある指示書は展開した形で点検する
    audio, I = res["audio"], res["loop_start"]
    rep = analyze_audio(audio, I, loop=True)
    rep["kind"] = "loop"
    rep["loop"] = {"intro_sec": round(I / SR, 2), "loop_sec": round(res["loop_length"] / SR, 2)}
    rep["gain"] = spec.get("_render_info", {})
    if "_form" in spec:
        from .arrange import form_summary
        rep["form"] = form_summary(spec)
    bpb = spec.get("beats_per_bar", 4)
    bar_len = int(round(bpb * 60 / spec["bpm"] * SR))
    rep["bars_rms_db"] = [round(_rms_db(audio[i * bar_len:(i + 1) * bar_len]), 1)
                          for i in range(spec["bars"] - spec.get("outro_bars", 0))]
    rep["parts"], rep["clashes"] = _part_metrics(res["stems"], audio, I)
    rep["score"] = _score_checks(spec)
    rep["suggestions"] = _suggest(rep, target, spec)
    return rep


def _suggest(rep, target, spec=None):
    out = []
    if isinstance(target, (int, float)):
        tgt, label = float(target), f"{target} LUFS"
    elif target in TARGETS:
        tgt, label = TARGETS[target]
    else:
        raise ValueError(f"target は {list(TARGETS)} か数値で指定してください: {target}")
    diff = rep["lufs"] - tgt
    if abs(diff) > 2:
        out.append(f"ラウドネスが {rep['lufs']} LUFS で、目安の {label} から {diff:+.1f} LU ずれています。"
                   f" 揃えるなら master に \"target_lufs\": {tgt} を書く(master.gain_db があれば消してから)。")
    if rep["true_peak_db"] > -1.0:
        out.append(f"トゥルーピークが {rep['true_peak_db']} dBTP で、-1 dBTP を超えています。master.peak を下げるか、target_lufs を下げてください。")
    for n in _band_comment(rep["bands"]):
        out.append(n + "。意図していなければ、低い音のパートの gain_db を下げる / eq.low_cut を入れる / 高い音のパートを足す などで調整。")
    if rep.get("low_correlation", 1) < 0.7:
        out.append(f"150Hz以下の左右の相関が {rep['low_correlation']} と低く、低音が左右に広がっています。モノラルで聴くと低音が弱まります。低音のパートの pan を 0 に寄せてください。")
    seam = rep.get("seam")
    if seam:
        if seam["jump_ratio"] > 1.0:
            out.append(f"ループのつなぎ目の段差が、曲の中のどの音の立ち上がりよりも大きい(比 {seam['jump_ratio']})。プツッと聞こえる可能性。--seam で確認を。")
        if abs(seam["level_step_db"]) > 6:
            out.append(f"ループの頭で音量が {seam['level_step_db']:+.1f} dB 変わります。曲頭のアクセントなら問題なし。違和感があれば最後の小節を盛り上げる/最初の小節を抑える。")
    if "bars_rms_db" in rep:
        b = np.array(rep["bars_rms_db"])
        quiet = [i + 1 for i, v in enumerate(b) if v < -45]
        if quiet:
            out.append(f"ほぼ無音の小節があります(小節 {quiet})。意図した間でなければ、パートの bars の範囲を見直してください。")
    for name, p in rep.get("parts", {}).items():
        if p["audibility"] < 0.25 and p["relative_db"] > -15:
            out.append(f"「{name}」は音量はあるのに埋もれています(聞こえやすさ {p['audibility']:.2f})。"
                       f" 目立たせたいなら gain_db を +3 する、音域(オクターブ)をずらす、ぶつかっている相手を下げる。")
    parts = rep.get("parts", {})
    for c in rep.get("clashes", [])[:3]:
        p, q = c["parts"]
        lo_p, hi_p = sorted([p, q], key=lambda k: parts.get(k, {}).get("center_hz", 0))
        bands = [c["band_hz"]] + c.get("other_bands_hz", [])
        bands_s = "・".join(f"{b}Hz" for b in sorted(bands))
        eqs = {}
        if spec:
            for i, t in enumerate(spec.get("tracks", [])):
                eqs[t.get("name", f"track{i}")] = t.get("eq", {})
        split = []
        hc, lc = int(c["range_hz"][1]), int(c["range_hz"][0])
        if not (eqs.get(lo_p, {}).get("high_cut") and eqs[lo_p]["high_cut"] <= hc):
            split.append(f"低い側の「{lo_p}」に \"eq\": {{\"high_cut\": {hc}}}")
        if not (eqs.get(hi_p, {}).get("low_cut") and eqs[hi_p]["low_cut"] >= lc):
            split.append(f"高い側の「{hi_p}」に \"eq\": {{\"low_cut\": {lc}}}")
        tail = (" または帯域を分ける: " + "、".join(split) + "。") if split else " (EQはすでに入っているので、音量か音域で調整)。"
        out.append(f"「{p}」と「{q}」が {bands_s} 付近でぶつかっています(同時に鳴る割合 {c['together']:.0%})。"
                   f" 主役でない方を gain_db -3 する、音域(オクターブ・ボイシング)を離す、" + tail)
    sc = rep.get("score")
    if sc and sc["strong_beat_non_chord_tones"]:
        ex = sc["strong_beat_non_chord_tones"][:3]
        exs = "、".join(f"{t['track']} {t['bar']}小節目 {t['note']}(コード {t['chord']})" for t in ex)
        out.append(f"強拍で1拍以上鳴る非和声音が {len(sc['strong_beat_non_chord_tones'])} 個あります(例: {exs})。"
                   f" 狙った響きならそのまま、濁って聞こえるなら和音の構成音へ。")
        replies = {t.get("name", f"track{i}") for i, t in enumerate(spec["tracks"]) if "_mirror_of" in t and "_mirror_fit" not in t} if spec else set()
        hit = sorted(replies & {t["track"] for t in sc["strong_beat_non_chord_tones"]})
        if hit:
            out.append(f"上の非和声音のうち「{'」「'.join(hit)}」は mirror の返事です。mirror に \"fit_chord\": true を書くと、コードの音と半音でぶつかる音だけを寄せられます(折り返す高さ axis を変える手もあります)。")
    if not out:
        out.append("大きな問題は見つかりませんでした。")
    return out


def text_report(rep, title=""):
    L = []
    L.append(f"# 点検レポート {title}".rstrip())
    if rep["kind"] == "loop":
        lp = rep["loop"]
        L.append(f"長さ {rep['length_sec']}秒(イントロ {lp['intro_sec']}秒 / ループ {lp['loop_sec']}秒)")
        if rep.get("form"):
            L.append(f"構成: {rep['form']}")
    else:
        L.append(f"長さ {rep['length_sec']}秒(効果音)")
    L.append("")
    L.append("## 全体")
    L.append(f"- ラウドネス {rep['lufs']} LUFS / トゥルーピーク {rep['true_peak_db']} dBTP / 抑揚(PLR) {rep['plr_db']} dB")
    b = rep["bands"]
    L.append("- 帯域バランス: " + " / ".join(f"{k} {v:.0%}" if v >= 0.01 else f"{k} {v:.1%}" for k, v in b.items()))
    L.append(f"- 左右の相関 {rep['stereo_correlation']}(1=モノラル、0付近=広い) / 150Hz以下 {rep['low_correlation']}")
    if "seam" in rep:
        s = rep["seam"]
        L.append(f"- ループのつなぎ目: 段差の比 {s['jump_ratio']}(曲の中で一番大きい変化に対する割合。1未満なら問題なし) / 頭での音量変化 {s['level_step_db']:+} dB")
    if "bars_rms_db" in rep:
        v = rep["bars_rms_db"]
        L.append("")
        L.append("## 小節ごとの音量")
        L.append(f"{_spark(v, lo=min(min(v), max(v) - 12), hi=max(v))}  ({min(v)}〜{max(v)} dB、1小節目から順に。目盛りは最低12dB幅)")
    if rep.get("parts"):
        L.append("")
        L.append("## パート")
        L.append("| パート | 音量(全体比) | 聞こえやすさ | 中心の高さ |")
        L.append("|---|---|---|---|")
        for k, p in sorted(rep["parts"].items(), key=lambda kv: -kv[1]["lufs"]):
            L.append(f"| {k} | {p['relative_db']:+.1f} dB | {p['audibility']:.2f} | {p['center_hz']} Hz |")
        L.append("(聞こえやすさ: そのパートの音のうち、他のパートに埋もれずに鳴っている割合。0.25未満は埋もれ気味)")
    if rep.get("clashes"):
        L.append("")
        L.append("## ぶつかっている帯域")
        for c in rep["clashes"]:
            more = f"、ほか {c['other_bands_hz']}Hz" if c.get("other_bands_hz") else ""
            L.append(f"- {c['parts'][0]} × {c['parts'][1]}: {c['band_hz']}Hz付近{more}(帯域内の割合 {c['share'][0]:.0%} / {c['share'][1]:.0%}、同時に鳴る割合 {c['together']:.0%})")
    sc = rep.get("score")
    if sc:
        L.append("")
        L.append("## 譜面")
        L.append(f"- 小節ごとの音の数: {_spark(sc['notes_per_bar'], lo=0)}  {sc['notes_per_bar']}")
        L.append(f"- 強拍で1拍以上鳴る非和声音: {len(sc['strong_beat_non_chord_tones'])} 個")
    L.append("")
    L.append("## 提案")
    for s in rep["suggestions"]:
        L.append(f"- {s}")
    return "\n".join(L)


def read_loop_points(path):
    """WAV の smpl チャンク、または OGG 等の LOOPSTART/LOOPLENGTH タグからループ位置を読む。無ければ None"""
    import shutil
    import struct
    import subprocess
    if path.lower().endswith(".wav"):
        data = open(path, "rb").read()
        i = data.find(b"smpl", 12)
        if i > 0 and len(data) >= i + 8 + 60:
            v = struct.unpack("<15I", data[i + 8:i + 68])
            if v[7] >= 1:
                return v[11], v[12] - v[11] + 1
        return None
    ff = shutil.which("ffprobe")
    if not ff:
        return None
    r = subprocess.run([ff, "-v", "error", "-show_entries", "stream_tags=LOOPSTART,LOOPLENGTH", "-of", "default=nw=1", path],
                       capture_output=True, text=True)
    tags = dict(line.split("=", 1) for line in r.stdout.split() if "=" in line)
    tags = {k.split(":")[-1].upper(): v for k, v in tags.items()}
    if "LOOPSTART" in tags and "LOOPLENGTH" in tags:
        return int(tags["LOOPSTART"]), int(tags["LOOPLENGTH"])
    return None


def analyze_file(path, target="portable", loop=True):
    """書き出し済みの音声ファイル(WAV。ffmpeg があれば OGG/MP3 も)を点検する。埋め込まれたループ位置があれば使う"""
    import os
    import shutil
    import subprocess
    import tempfile
    import warnings
    from scipy.io import wavfile
    lp = read_loop_points(path) if loop else None
    tmp = None
    src = path
    if not path.lower().endswith(".wav"):
        ff = shutil.which("ffmpeg")
        if not ff:
            raise RuntimeError("WAV 以外を読むには ffmpeg が必要です")
        fd, tmp = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        subprocess.run([ff, "-y", "-loglevel", "error", "-i", path, "-ar", str(SR), "-ac", "2", tmp], check=True)
        src = tmp
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # smpl チャンクについての警告は不要
        sr, x = wavfile.read(src)
    if tmp:
        os.remove(tmp)
    x = x.astype(float) / (32768.0 if x.dtype == np.int16 else 1.0)
    if x.ndim == 1:
        x = np.stack([x, x], 1)
    start = 0
    if lp:
        start = int(lp[0])
        x = x[: start + int(lp[1])]
    rep = analyze_audio(x, start, loop=loop)
    rep["kind"] = "loop" if loop else "sfx"
    if loop:
        rep["loop"] = {"intro_sec": round(start / SR, 2), "loop_sec": round((len(x) - start) / SR, 2),
                       "from_metadata": bool(lp)}
    rep["suggestions"] = _suggest(rep, target)
    return rep
