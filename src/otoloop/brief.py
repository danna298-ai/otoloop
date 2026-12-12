"""曲の「お題」を乱数で引く(brief)と、指示書どうしの似ている度を測る(similar)。

AI に「毎回違う雰囲気で」と頼んでも、AI はいちばんそれらしい答えに寄るので、似た曲が続く。
そこで、何を変えるか(テンポ帯・拍子・音階・編成・音域・リズム・響き・密度)はプログラムが引き、
AI はお題どおりに指示書を書くだけにする。できた指示書は直近の曲と比べ、似すぎていれば作り直させる。

    from otoloop.brief import draw_brief, signature, similarity
    b = draw_brief(rng, avoid=[signature(s) for s in recent_specs])
    prompt = b.text()                       # AI に渡すお題の文章
    sim = similarity(signature(new_spec), signature(old_spec))   # 0〜1。0.7 以上は似すぎ
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

from .engine import PERC, TEXTURE, note_to_midi, track_events

NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]

# ---------------------------------------------------------------- 軸の選択肢
TEMPOS = [  # (ラベル, 下限, 上限)
    ("ゆったり", 56, 80),
    ("歩く速さ", 82, 104),
    ("軽快", 106, 132),
    ("速い", 134, 170),
]
METERS = [(4, "4拍子"), (3, "3拍子"), (6, "6/8拍子")]
SCALES = {  # ラベル: 主音からの半音
    "長調": [0, 2, 4, 5, 7, 9, 11],
    "短調": [0, 2, 3, 5, 7, 8, 10],
    "ドリア": [0, 2, 3, 5, 7, 9, 10],
    "リディア": [0, 2, 4, 6, 7, 9, 11],
    "フリジア": [0, 1, 3, 5, 7, 8, 10],
    "和声的短音階": [0, 2, 3, 5, 7, 8, 11],
    "長調ペンタトニック": [0, 2, 4, 7, 9],
    "民謡音階": [0, 3, 5, 7, 10],
    "都節音階": [0, 1, 5, 7, 8],
    "琉球音階": [0, 4, 5, 7, 11],
    "全音音階": [0, 2, 4, 6, 8, 10],
}
SCALE_FEEL = {
    "長調": "明るい・素直", "短調": "切ない・暗い", "ドリア": "短調だが暗すぎない・旅",
    "リディア": "ふわっと明るい・不思議", "フリジア": "異国風・不穏", "和声的短音階": "劇的・クラシック風",
    "長調ペンタトニック": "素朴・のどか", "民謡音階": "和風・素朴", "都節音階": "和風で暗い・怪談",
    "琉球音階": "南国・明るい和風", "全音音階": "夢の中・浮遊",
}
# 楽器の系統(編成の比較に使う)。bass はどの編成でも使うので数えない
FAMILY = {
    "pad": "シンセ", "epiano": "シンセ", "tone": "電子音",
    "pluck": "撥弦", "strings": "弦楽・合唱", "choir": "弦楽・合唱",
    "pulse": "チップ音源", "triangle": "チップ音源", "wave": "チップ音源", "noise": "チップ音源",
    "drone": "ドローン・金属", "metal": "ドローン・金属", "riser": "ドローン・金属", "crawl": "ドローン・金属",
    "bell": "ベル・オルゴール", "musicbox": "ベル・オルゴール", "sparkle": "ベル・オルゴール",
    "kick": "打楽器", "rim": "打楽器", "hat": "打楽器", "shaker": "打楽器", "knock": "打楽器",
    "clank": "打楽器", "click": "打楽器", "heartbeat": "打楽器", "footstep": "打楽器", "impact": "打楽器",
    "explosion": "打楽器", "whoosh": "効果", "hiss": "効果",
}
ENSEMBLES = [  # (系統, 使う楽器, 説明)
    ("シンセ", ["pad", "epiano"], "パッドとエレピ"),
    ("撥弦", ["pluck"], "撥弦(ギター・ハープ・ピチカート)"),
    ("弦楽・合唱", ["strings", "choir"], "弦楽合奏と合唱"),
    ("チップ音源", ["pulse", "triangle", "wave", "noise"], "チップ音源(ファミコン・ゲームボーイ風)"),
    ("ドローン・金属", ["drone", "metal"], "ドローンと金属音"),
    ("ベル・オルゴール", ["bell", "musicbox"], "ベル・オルゴール"),
    ("電子音", ["tone"], "シンプルな電子音(tone)"),
]
REGISTERS = [("低め", "メロディ・和音は主に 2〜3 オクターブ"), ("中くらい", "メロディは主に 4 オクターブ"),
             ("高め", "メロディは主に 5〜6 オクターブ"), ("広い", "低い音から高い音まで広く使う")]
RHYTHMS = [("刻みなし", "持続音が中心。打楽器なし"), ("ゆったり", "4分音符くらいの動き"),
           ("8分", "8分音符で刻む"), ("16分", "細かい16分音符で刻む"),
           ("不規則", "休符が多く、間をあけて不規則に鳴る")]
SPACES = [("近い", 0.0, 1.0, "reverb.seconds 1 未満。すぐそこで鳴る"),
          ("部屋", 1.0, 3.0, "reverb.seconds 1〜3"),
          ("広い", 3.0, 99.0, "reverb.seconds 3 以上。広い空間")]
DENSITIES = [("少ない", 0, 3, "パートは2〜3つ。沈黙を生かす"), ("ふつう", 4, 5, "パートは4〜5つ"),
             ("厚い", 6, 99, "パートは6つ以上")]

AXES = ["tempo", "meter", "scale", "ensemble", "register", "rhythm", "space", "density"]
WEIGHTS = {"tempo": 1.0, "meter": 1.0, "scale": 1.5, "ensemble": 2.5,
           "register": 0.5, "rhythm": 1.0, "space": 1.0, "density": 0.5}
AXIS_LABEL = {"tempo": "テンポ", "meter": "拍子", "scale": "音階", "ensemble": "編成",
              "register": "音域", "rhythm": "リズム", "space": "響き", "density": "密度"}
TOO_SIMILAR = 0.7


# ---------------------------------------------------------------- 指示書の特徴
def _tempo_label(bpm):
    for lab, lo, hi in TEMPOS:
        if bpm <= hi:
            return lab
    return TEMPOS[-1][0]


def _meter_label(bpb):
    return {4: "4拍子", 3: "3拍子", 6: "6/8拍子", 12: "6/8拍子"}.get(int(bpb), f"{int(bpb)}拍子")


def _pitched_events(spec):
    """(MIDI, 重み, ベースか) を集める。打楽器・効果は除く"""
    out = []
    for tr in spec.get("tracks", []):
        if tr.get("mute") or tr["instrument"] in PERC or FAMILY.get(tr["instrument"]) == "効果":
            continue
        is_bass = tr["instrument"] == "bass" or tr.get("style") == "root"
        try:
            evs = track_events(spec, tr)
        except (KeyError, ValueError, TypeError):
            continue
        for _, ln, midis, _v in evs:
            for m in midis:
                out.append((m, max(float(ln), 0.25), is_bass, tr["instrument"]))
    for ch in spec.get("progression", []):
        if "bass" in ch:
            try:
                out.append((note_to_midi(ch["bass"]), 1.0, True, "bass"))
            except ValueError:
                pass
    return out


def _guess_scale(events):
    """使っている音の高さの集まりから、いちばん当てはまる音階と主音を推定する"""
    if not events:
        return None, None
    hist = [0.0] * 12
    bass = [0.0] * 12
    for m, w, is_bass, _ in events:
        pc = int(round(m)) % 12
        hist[pc] += w
        if is_bass:
            bass[pc] += w
    total = sum(hist) or 1.0
    btotal = sum(bass) or 1.0
    best = None
    for name, iv in SCALES.items():
        for root in range(12):
            pcs = {(root + i) % 12 for i in iv}
            fit = sum(hist[p] for p in pcs) / total
            tonic = (bass[root] / btotal) if sum(bass) else hist[root] / total
            score = fit + 0.15 * tonic - 0.004 * len(iv)  # 当てはまりが同じなら、音の少ない音階と主音らしい音を選ぶ
            if best is None or score > best[0]:
                best = (score, name, root)
    return best[1], NAMES[best[2]]


def _register_label(events):
    mel = sorted(m for m, _w, is_bass, inst in events if not is_bass and inst != "drone")
    if not mel:
        return "中くらい"
    lo, hi = mel[len(mel) // 10], mel[(len(mel) * 9) // 10]
    med = mel[len(mel) // 2]
    if hi - lo >= 30:
        return "広い"
    if med < 57:
        return "低め"
    if med >= 72:
        return "高め"
    return "中くらい"


def _rhythm_label(spec):
    bpb = spec.get("beats_per_bar", 4)
    beats = spec["bars"] * bpb
    onsets = set()
    perc = False
    sustained = 0
    for tr in spec.get("tracks", []):
        if tr.get("mute"):
            continue
        if tr["instrument"] in PERC or "pattern_steps" in tr:
            perc = True
        try:
            evs = track_events(spec, tr)
        except (KeyError, ValueError, TypeError):
            continue
        for b, ln, _m, _v in evs:
            onsets.add(round(b * 4) / 4)
            if ln >= bpb:
                sustained += 1
    per_beat = len(onsets) / max(beats, 1)
    if not perc and per_beat < 0.8:
        return "刻みなし"
    # 拍の頭から外れた打点が多く、すき間も多いときは不規則
    off = sum(1 for o in onsets if abs(o - round(o)) > 1e-6 and abs(o * 2 - round(o * 2)) > 1e-6)
    if per_beat < 1.2 and off > len(onsets) * 0.3:
        return "不規則"
    if per_beat < 1.3:
        return "ゆったり"
    if per_beat < 2.6:
        return "8分"
    return "16分"


def _space_label(spec):
    sec = float(spec.get("reverb", {}).get("seconds", 2.5))
    for lab, lo, hi, _ in SPACES:
        if lo <= sec < hi:
            return lab
    return SPACES[-1][0]


def _density_label(spec):
    n = sum(1 for t in spec.get("tracks", []) if not t.get("mute")) + len(spec.get("textures", []))
    for lab, lo, hi, _ in DENSITIES:
        if lo <= n <= hi:
            return lab
    return DENSITIES[-1][0]


def signature(spec):
    """指示書の特徴(各軸のラベル)。音を合成しないので速い"""
    from .arrange import expand
    spec = expand(spec)
    events = _pitched_events(spec)
    scale, tonic = _guess_scale(events)
    fams = sorted({FAMILY[t["instrument"]] for t in spec.get("tracks", [])
                   if not t.get("mute") and t["instrument"] in FAMILY
                   and FAMILY[t["instrument"]] not in ("打楽器", "効果")})
    return {
        # 6/8 拍子は bpm を8分音符の速さで書くので、感じるテンポは半分として扱う
        "tempo": _tempo_label(float(spec["bpm"]) / (2 if int(spec.get("beats_per_bar", 4)) == 6 else 1)),
        "meter": _meter_label(spec.get("beats_per_bar", 4)),
        "scale": scale,
        "tonic": tonic,
        "ensemble": fams,
        "register": _register_label(events),
        "rhythm": _rhythm_label(spec),
        "space": _space_label(spec),
        "density": _density_label(spec),
        "bpm": float(spec["bpm"]),
    }


# ---------------------------------------------------------------- 似ている度
def _axis_match(axis, a, b):
    va, vb = a.get(axis), b.get(axis)
    if va is None or vb is None:
        return 0.5
    if axis == "ensemble":
        sa, sb = set(va), set(vb)
        if not sa and not sb:
            return 1.0
        return len(sa & sb) / len(sa | sb)
    if axis == "tempo":
        order = [t[0] for t in TEMPOS]
        d = abs(order.index(va) - order.index(vb))
        return 1.0 if d == 0 else 0.4 if d == 1 else 0.0
    return 1.0 if va == vb else 0.0


def similarity(a, b, detail=False):
    """2つの特徴の似ている度(0〜1)。detail=True なら軸ごとの一致度も返す"""
    per = {ax: _axis_match(ax, a, b) for ax in AXES}
    score = sum(WEIGHTS[ax] * per[ax] for ax in AXES) / sum(WEIGHTS.values())
    return (round(score, 3), per) if detail else round(score, 3)


def describe_similarity(a, b):
    """同じ点を日本語で(AI への直しの頼みや報告に使う)"""
    _, per = similarity(a, b, detail=True)
    same = [f"{AXIS_LABEL[ax]}({'・'.join(a[ax]) if ax == 'ensemble' else a[ax]})" for ax in AXES if per[ax] >= 0.99]
    return "、".join(same) or "なし"


# ---------------------------------------------------------------- お題
@dataclass
class Brief:
    tempo: tuple
    meter: tuple
    scale: str
    tonic: int
    ensemble: tuple
    register: tuple
    rhythm: tuple
    space: tuple
    density: tuple
    nearest: list = field(default_factory=list)  # 直近の曲との似ている度

    def signature(self):
        return {"tempo": self.tempo[0], "meter": self.meter[1], "scale": self.scale, "tonic": NAMES[self.tonic],
                "ensemble": [self.ensemble[0]], "register": self.register[0], "rhythm": self.rhythm[0],
                "space": self.space[0], "density": self.density[0]}

    def scale_notes(self):
        return [NAMES[(self.tonic + i) % 12] for i in SCALES[self.scale]]

    def as_dict(self):
        return {
            "tempo": {"label": self.tempo[0],
                      "bpm": [self.tempo[1] * (2 if self.meter[0] == 6 else 1), self.tempo[2] * (2 if self.meter[0] == 6 else 1)]},
            "meter": {"label": self.meter[1], "beats_per_bar": self.meter[0]},
            "scale": {"label": self.scale, "tonic": NAMES[self.tonic], "notes": self.scale_notes(),
                      "feel": SCALE_FEEL[self.scale]},
            "ensemble": {"label": self.ensemble[2], "instruments": self.ensemble[1]},
            "register": {"label": self.register[0], "hint": self.register[1]},
            "rhythm": {"label": self.rhythm[0], "hint": self.rhythm[1]},
            "space": {"label": self.space[0], "hint": self.space[3]},
            "density": {"label": self.density[0], "hint": self.density[3]},
        }

    def text(self):
        """AI に渡すお題の文章"""
        insts = "・".join(f"`{i}`" for i in self.ensemble[1])
        steps = {4: "16文字", 3: "12文字", 6: "6文字か12文字"}[self.meter[0]]
        k = 2 if self.meter[0] == 6 else 1
        bpm_note = "。6/8 拍子なので bpm は8分音符の速さ" if k == 2 else ""
        return "\n".join([
            f"- テンポ: {self.tempo[0]}(`bpm` {self.tempo[1] * k}〜{self.tempo[2] * k}{bpm_note})",
            f"- 拍子: {self.meter[1]}(`beats_per_bar: {self.meter[0]}`。ドラム譜は1小節{steps})",
            f"- 音階: {self.scale}({SCALE_FEEL[self.scale]})。主音 {NAMES[self.tonic]}: {' '.join(self.scale_notes())}。"
            "メロディと和音はこの音を中心に使う",
            f"- 主役の編成: {self.ensemble[2]}({insts})。ベースや小物は足してよいが、目立つのはこれ",
            f"- 音域: {self.register[0]}({self.register[1]})",
            f"- リズム: {self.rhythm[0]}({self.rhythm[1]})",
            f"- 響き: {self.space[0]}({self.space[3]})",
            f"- 密度: {self.density[0]}({self.density[3]})",
        ])


def _allowed(axis, options, allow, key):
    """allow[axis](ラベルの配列)にあるものだけ残す。無い・空なら全部"""
    want = (allow or {}).get(axis)
    if not want:
        return options
    out = [o for o in options if key(o) in want]
    if not out:
        raise ValueError(f"お題の {axis} に使える選択肢がありません: {want}")
    return out


def draw_brief(rng=None, avoid=(), threshold=0.5, tries=300, allow=None):
    """お題を引く。avoid(直近の曲の特徴)のどれとも似ている度が threshold 未満になるまで引き直す。
    条件を満たすものが無ければ、いちばん似ていないものを返す。
    allow で軸ごとに選べるものを絞れる(配信の方針が決まっているとき)。例:
    {"tempo": ["ゆったり", "歩く速さ"], "meter": [4], "ensemble": ["シンセ", "撥弦"], "rhythm": ["ゆったり", "8分"]}
    キーは tempo / meter(拍数 4・3・6)/ scale / ensemble(系統)/ register / rhythm / space / density"""
    rng = rng or random.Random()
    avoid = [a for a in avoid if a]
    tempos = _allowed("tempo", TEMPOS, allow, lambda o: o[0])
    meters = _allowed("meter", list(zip(METERS, [3, 2, 2])), allow, lambda o: o[0][0])
    scales = _allowed("scale", list(SCALES), allow, lambda o: o)
    ensembles = _allowed("ensemble", ENSEMBLES, allow, lambda o: o[0])
    registers = _allowed("register", REGISTERS, allow, lambda o: o[0])
    rhythms = _allowed("rhythm", RHYTHMS, allow, lambda o: o[0])
    spaces = _allowed("space", SPACES, allow, lambda o: o[0])
    densities = _allowed("density", DENSITIES, allow, lambda o: o[0])
    best = None
    for _ in range(tries):
        b = Brief(
            tempo=rng.choice(tempos), meter=rng.choices([m for m, _ in meters], weights=[w for _, w in meters])[0],
            scale=rng.choice(scales), tonic=rng.randrange(12),
            ensemble=rng.choice(ensembles), register=rng.choice(registers),
            rhythm=rng.choice(rhythms), space=rng.choice(spaces), density=rng.choice(densities),
        )
        sig = b.signature()
        sims = [similarity(sig, a) for a in avoid]
        worst = max(sims, default=0.0)
        if best is None or worst < best[0]:
            best = (worst, b, sims)
        if worst < threshold:
            break
    best[1].nearest = best[2]
    return best[1]


def compliance(spec_sig, brief):
    """指示書がお題をどれだけ守ったか(0〜1)と、守れていない軸"""
    score, per = similarity(spec_sig, brief.signature(), detail=True)
    missed = [AXIS_LABEL[ax] for ax in AXES if per[ax] < 0.99 and ax != "ensemble"]
    if brief.ensemble[0] not in spec_sig.get("ensemble", []):
        missed.append(AXIS_LABEL["ensemble"])
    return score, missed
