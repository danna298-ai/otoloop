"""重ねて使う版(緊張度ごとのレイヤー)。

ループ曲をパートごとに合成し(ステム)、3つの層にまとめて書き出す。
層はすべて同じ長さ・同じ音量基準で、全部を同時に鳴らすと完成ミックスと同じ音になる。
ゲームでは 1 だけ(落ち着いた場面)→ 1+2(何か起きそう)→ 1+2+3(追われる・戦闘)のように重ねて使う。

層の決め方:
- トラック名(環境音は name)が l1_ / l2_ / l3_ で始まればそれに従う
- `assign`(名前 → 1〜3)で個別に決められる(CLI の --layer 名前=2)
- それ以外は楽器から: 持続する音(pad・strings・choir・drone・環境音など)= 1、ベースと打楽器 = 2、旋律 = 3
"""
import copy
import json
import os
import re

import numpy as np

from .engine import PERC, SR, render_full

LAYER_NAMES = {1: "bed", 2: "rhythm", 3: "lead"}
LAYER_LABELS = {1: "土台(持続音・和音)", 2: "刻み(ベース・打楽器)", 3: "旋律・飾り"}
RHYTHM_TONAL = {"bass", "sub", "triangle"}


def _track_info(spec):
    info = {}
    for i, t in enumerate(spec.get("tracks", [])):
        name = t.get("name", f"track{i}")
        info[name] = t
    for i, t in enumerate(spec.get("textures", [])):
        info[t.get("name", f"texture{i}:{t.get('type')}")] = {"instrument": "texture"}
    return info


def classify(name, track):
    """パートの名前と指示書の内容から層(1〜3)を決める"""
    m = re.match(r"l([123])_", name)
    if m:
        return int(m.group(1))
    inst = track.get("instrument", "")
    if inst == "texture":
        return 1
    if inst in PERC or track.get("pattern_steps") or inst in RHYTHM_TONAL:
        return 2
    if track.get("source") == "progression":
        # 伸ばす和音は土台、刻む伴奏(hits・arp など)は刻みの層
        return 1 if track.get("style") in ("sustain", None) else 2
    if inst in ("drone", "pad", "noise_pad"):
        return 1
    return 3  # 音符で書いた旋律・飾り


def make_layers(spec, assign=None):
    """層ごとの音を返す: {"layers": {1: (N,2), ...}, "members": {1: [名前...]}, 結果の loop_start など}"""
    s = copy.deepcopy(spec)
    if s.get("type") == "sfx":
        raise ValueError("効果音の指示書からは層を作れません(ループ曲のみ)")
    s.setdefault("master", {})["drive"] = 0  # 歪みがあると層の和が完成ミックスとずれるので切る
    res = render_full(s, stems=True)
    flat = res.get("spec", s)
    info = _track_info(flat)
    assign = assign or {}
    members = {1: [], 2: [], 3: []}
    n = res["audio"].shape[0]
    layers = {k: np.zeros((n, 2), dtype=np.float64) for k in members}
    for name, audio in res["stems"].items():
        base = name.split("@")[0]  # 散らす音のサブトラック(名前@1…)は元の名前で決める
        tr = info.get(name) or info.get(base) or {}
        k = int(assign.get(name, assign.get(base, classify(base, tr))))
        if k not in members:
            raise ValueError(f"層は 1〜3 で指定してください({name}={k})")
        members[k].append(name)
        layers[k] += audio
    if not members[1]:
        # 持続音が無い曲(バトルなど)は、和音の伴奏を土台にする(ベース・打楽器は刻みのまま)
        for name in list(members[2]):
            base = name.split("@")[0]
            tr = info.get(name) or info.get(base) or {}
            if name in assign or base in assign:
                continue
            if tr.get("source") == "progression" and tr.get("instrument") not in PERC and tr.get("instrument") not in RHYTHM_TONAL:
                members[2].remove(name)
                members[1].append(name)
                layers[2] -= res["stems"][name]
                layers[1] += res["stems"][name]
    empty = [k for k in members if not members[k]]
    if len(empty) >= 2:
        raise ValueError("パートが1つの層にしか入りませんでした。--layer 名前=層 で分け方を指定してください")
    return {"layers": layers, "members": members, "loop_start": res["loop_start"],
            "loop_length": res["loop_length"], "audio": res["audio"],
            "gain_db": flat.get("_render_info", {}).get("gain_db")}


def write_layers(spec, out_dir, name, formats=("wav",), assign=None):
    """<name>_layers/ に層ごとの音と layers.json を書き出し、書いたファイルを返す"""
    from .io import save_audio
    r = make_layers(spec, assign)
    d = os.path.join(out_dir, f"{name}_layers")
    os.makedirs(d, exist_ok=True)
    loop = (r["loop_start"], r["loop_length"])
    files, entries = [], []
    for k, audio in r["layers"].items():
        if not r["members"][k]:
            continue
        base = os.path.join(d, f"{name}_{k}_{LAYER_NAMES[k]}")
        written = save_audio(np.clip(audio, -0.999, 0.999), base, formats, loop=loop)
        files += written
        entries.append({"layer": k, "role": LAYER_LABELS[k], "parts": r["members"][k],
                        "files": [os.path.basename(f) for f in written]})
    manifest = {
        "title": spec.get("title", name),
        "sample_rate": SR,
        "bpm": spec.get("bpm"),
        "loop_start_samples": r["loop_start"],
        "loop_length_samples": r["loop_length"],
        "note": "すべて同じ長さ・同じ音量基準。同時に再生し、場面の緊張に合わせて 2・3 の音量を上げ下げする。"
                "全部を鳴らすと完成ミックス(master.drive 0)と同じ音になる。",
        "layers": entries,
    }
    mpath = os.path.join(d, "layers.json")
    with open(mpath, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    return files + [mpath], r
