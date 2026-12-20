"""曲の構成(sections + form)を、エンジンが読める普通の指示書に展開する。

長い曲(2〜5分)を書くとき、全小節の和音と音符を並べると指示書が長くなりすぎて書き間違いも増える。
そこで「区間(section)」を一度だけ書き、`form` で並べる順番を決める:

    "sections": {"intro": {"bars": 4, "progression": [...]},
                 "A": {"bars": 8, "progression": [...]},
                 "B": {"bars": 8, "progression": [...]}},
    "form": [{"section": "intro", "once": true}, "A", "A", "B",
             {"section": "A", "mute": ["drums"]}, "B", "A"]

トラックは次の書き方ができる:
- `play_in`: 鳴らす区間の名前の配列(省略時は全区間)
- `section_notes`: {区間名: [[区間の頭からの拍, 長さ, 音名, 強さ], ...]}
- `section_steps`: {区間名: "x...x..."}(その区間だけドラム譜を差し替える。ほかの区間は pattern_steps)

form の1要素(文字列なら区間名だけ):
- `section`: 区間名
- `once`: true で「1回だけ鳴るイントロ」。form の先頭に続けて置いたものだけ使える
- `ending`: true で「曲を終えるときに1回だけ鳴るアウトロ」。form の最後に続けて置いたものだけ使える。
  ループには入らず、ループの最後から続けて別の音として書き出される(render_full の "outro")
- `mute`: その回だけ鳴らさないトラック名の配列 / `only`: その回だけ鳴らすトラック名の配列
- `transpose`: その回だけ半音でずらす(和音と section_notes。ドラムと notes には効かない)

展開しても seed とトラック名は変わらないので、1パートを直しても他のパートの揺らぎは変わらない。
"""
import copy

import numpy as np

from .engine import TONAL, PERC, note_to_midi, part_rng, bar_ranges

FORM_KEYS = {"section", "once", "ending", "mute", "only", "transpose"}


def has_form(spec):
    return isinstance(spec, dict) and "form" in spec


def _shift(n, semi):
    if not semi:
        return n
    if isinstance(n, list):
        return [_shift(x, semi) for x in n]
    return note_to_midi(n) + semi


def _tonal(tr):
    kind = tr.get("instrument")
    return kind in TONAL and kind not in PERC and kind not in ("riser", "whoosh", "crawl")


def _items(spec):
    sections = spec.get("sections")
    if not isinstance(sections, dict) or not sections:
        raise ValueError("form を使うときは sections({区間名: {\"bars\": 小節数, \"progression\": [...]}})が必要です")
    form = spec["form"]
    if not isinstance(form, list) or not form:
        raise ValueError("form は区間名の配列にしてください(例: [\"A\", \"A\", \"B\", \"A\"])")
    items, bar, intro_done, ending_started = [], 1, False, False
    for i, it in enumerate(form):
        it = {"section": it} if isinstance(it, str) else dict(it)
        unknown = set(it) - FORM_KEYS
        if unknown:
            raise ValueError(f"form[{i}]: 知らない項目 {sorted(unknown)}。使えるのは {sorted(FORM_KEYS)}")
        name = it.get("section")
        if name not in sections:
            raise ValueError(f"form[{i}]: 区間 '{name}' が sections にありません。あるもの: {sorted(sections)}")
        sec = sections[name]
        n = sec.get("bars")
        if not isinstance(n, int) or n < 1:
            raise ValueError(f"sections.{name}: bars(小節数・1以上の整数)が必要です")
        if it.get("once") and it.get("ending"):
            raise ValueError(f"form[{i}]: once と ending は同時に使えません")
        if it.get("once"):
            if intro_done:
                raise ValueError(f"form[{i}]: once(1回だけのイントロ)は form の先頭に続けて置いてください")
        elif it.get("ending"):
            intro_done = ending_started = True
        else:
            if ending_started:
                raise ValueError(f"form[{i}]: ending(アウトロ)は form の最後に続けて置いてください")
            intro_done = True
        items.append({**it, "start": bar, "bars": n})
        bar += n
    if all(it.get("once") or it.get("ending") for it in items):
        raise ValueError("form にループする区間がありません(once・ending 以外の区間を1つ以上入れてください)")
    return items, bar - 1


def _ranges(bars_on):
    """[1, 2, 3, 7, 8] → [[1, 3], [7, 8]]"""
    out = []
    for b in bars_on:
        if out and b == out[-1][1] + 1:
            out[-1][1] = b
        else:
            out.append([b, b])
    return out


def _steps_to_notes(steps, b0, bpb, nbars):
    notes = []
    for k in range(nbars):
        for si, c in enumerate(steps):
            if c in "xX":
                notes.append([(b0 + k) * bpb + si * bpb / len(steps), 0.25, "C4", 1.0 if c == "X" else 0.6])
    return notes


def expand(spec):
    """form のある指示書を普通の指示書(bars・progression・トラックごとの bars 範囲)にし、
    scatter(散らす音)を音符に書き出す。どちらも無ければそのまま返す。元の指示書は変えない。"""
    if not isinstance(spec, dict) or spec.get("type") == "sfx":
        return spec
    out = _expand_form(spec) if has_form(spec) else spec
    if any("scatter" in tr for tr in out.get("tracks", [])):
        out = expand_scatter(out if out is not spec else copy.deepcopy(spec))
    return out


def _expand_form(spec):
    items, total = _items(spec)
    sections = spec["sections"]
    bpb = spec.get("beats_per_bar", 4)
    out = copy.deepcopy({k: v for k, v in spec.items() if k not in ("sections", "form")})
    out["bars"] = total
    out["intro_bars"] = sum(it["bars"] for it in items if it.get("once"))
    out["outro_bars"] = sum(it["bars"] for it in items if it.get("ending"))
    if "outro_bars" in spec:
        raise ValueError("form を使うときは outro_bars を書かず、form の最後の区間に \"ending\": true を付けてください")
    if "intro_bars" in spec and spec["intro_bars"] != out["intro_bars"]:
        raise ValueError("form を使うときは intro_bars を書かず、form の先頭の区間に \"once\": true を付けてください")

    with_prog = [n for n, s in sections.items() if s.get("progression")]
    if with_prog:
        prog = []
        for it in items:
            sec = sections[it["section"]]
            p = sec.get("progression")
            if not p:
                raise ValueError(f"sections.{it['section']}: progression がありません(ほかの区間には書かれています)")
            if len(p) != it["bars"]:
                raise ValueError(f"sections.{it['section']}: progression の長さ({len(p)})が bars({it['bars']})と一致しません")
            semi = it.get("transpose", 0)
            for ch in p:
                ch = copy.deepcopy(ch)
                if semi:
                    ch["notes"] = _shift(ch["notes"], semi)
                    if "bass" in ch:
                        ch["bass"] = _shift(ch["bass"], semi)
                prog.append(ch)
        out["progression"] = prog
    else:
        out.pop("progression", None)

    names = [tr.get("name", f"track{i}") for i, tr in enumerate(spec.get("tracks", []))]
    for i, tr in enumerate(out.get("tracks", [])):
        name = names[i]
        if "bars" in tr:
            raise ValueError(f"トラック {name}: form を使うときは bars ではなく play_in(鳴らす区間名の配列)で書いてください")
        play_in = tr.pop("play_in", None)
        sec_notes = tr.pop("section_notes", {}) or {}
        sec_steps = tr.pop("section_steps", {}) or {}
        for key, d in (("play_in", play_in or []), ("section_notes", sec_notes), ("section_steps", sec_steps)):
            for sname in d:
                if sname not in sections:
                    raise ValueError(f"トラック {name}: {key} の区間 '{sname}' が sections にありません")
        active = []
        for it in items:
            on = (play_in is None or it["section"] in play_in) and name not in it.get("mute", [])
            if "only" in it:
                on = on and name in it["only"]
            if on:
                active.append(it)
        tr["bars"] = _ranges([it["start"] + k for it in active for k in range(it["bars"])])

        extra = []
        for it in active:
            notes = sec_notes.get(it["section"])
            if not notes:
                continue
            b0 = (it["start"] - 1) * bpb
            limit = it["bars"] * bpb
            semi = it.get("transpose", 0) if _tonal(tr) else 0
            for n in notes:
                if len(n) != 4:
                    raise ValueError(f"トラック {name}: section_notes の要素は [区間の頭からの拍, 長さ, 音名, 強さ] の4つです: {n}")
                if not (0 <= n[0] < limit):
                    raise ValueError(f"トラック {name}: section_notes.{it['section']} の拍 {n[0]} が区間の長さ({limit}拍)を超えています")
                extra.append([b0 + n[0], n[1], _shift(n[2], semi), n[3]])
        if sec_steps:
            if tr.get("instrument") not in PERC:
                raise ValueError(f"トラック {name}: section_steps は打楽器だけに使えます")
            base = tr.pop("pattern_steps", None)
            for it in active:
                steps = sec_steps.get(it["section"], base)
                if steps:
                    extra += _steps_to_notes(steps, it["start"] - 1, bpb, it["bars"])
        if extra:
            tr["notes"] = sorted(tr.get("notes", []) + extra, key=lambda n: n[0])
    out["_form"] = [{"section": it["section"], "start_bar": it["start"], "bars": it["bars"],
                     **({"once": True} if it.get("once") else {}), **({"ending": True} if it.get("ending") else {})}
                    for it in items]
    return out


def form_summary(spec):
    """「intro(4) → A(8) ×2 → B(8) → A(8)」のような1行の説明"""
    items = spec["_form"] if "_form" in spec else (_items(spec)[0] if has_form(spec) else None)
    if not items:
        return ""
    parts, prev, count = [], None, 0
    for it in items:
        key = (it["section"] + ("[終わり]" if it.get("ending") else ""), it["bars"])
        if key == prev:
            count += 1
            continue
        if prev:
            parts.append(f"{prev[0]}({prev[1]})" + (f" ×{count}" if count > 1 else ""))
        prev, count = key, 1
    parts.append(f"{prev[0]}({prev[1]})" + (f" ×{count}" if count > 1 else ""))
    return " → ".join(parts)


# ---------------------------------------------------------------- 散らす音(scatter)
SCATTER_KEYS = {"per_bar", "notes", "direction", "gap", "range", "pan", "fade", "vel", "scale", "avoid", "length", "pans"}
SCATTER_SCALES = {"major": [0, 2, 4, 5, 7, 9, 11], "minor": [0, 2, 3, 5, 7, 8, 10], "dorian": [0, 2, 3, 5, 7, 9, 10],
                  "phrygian": [0, 1, 3, 5, 7, 8, 10], "lydian": [0, 2, 4, 6, 7, 9, 11], "mixolydian": [0, 2, 4, 5, 7, 9, 10],
                  "harmonic": [0, 2, 3, 5, 7, 8, 11], "penta": [0, 2, 4, 7, 9], "minor_penta": [0, 3, 5, 7, 10]}


def _scale_pcs(text):
    """"D dorian" → 音名のピッチクラスの集合"""
    parts = str(text).split()
    if len(parts) != 2 or parts[1] not in SCATTER_SCALES:
        raise ValueError(f"scatter の scale は「主音 音階」で書いてください(例 \"D dorian\")。音階は {sorted(SCATTER_SCALES)}(指定: {text})")
    root = int(round(note_to_midi(parts[0] + "4"))) % 12
    return {(root + x) % 12 for x in SCATTER_SCALES[parts[1]]}


def expand_scatter(spec):
    """scatter を持つトラックを、散らした音符を持つ普通のトラックにする(左右の位置ごとに分ける)。
    並びは part_rng(spec, "トラック名:scatter") だけで決まるので、ほかのトラックを直しても変わらない"""
    bpb = spec.get("beats_per_bar", 4)
    bars = spec["bars"]
    intro_beats = spec.get("intro_bars", 0) * bpb
    loop_end = (bars - spec.get("outro_bars", 0)) * bpb
    prog = spec.get("progression")
    tracks = []
    names = {t.get("name") for t in spec.get("tracks", [])}
    for tr in spec.get("tracks", []):
        if "scatter" not in tr:
            tracks.append(tr)
            continue
        sc = tr["scatter"]
        name = tr.get("name", tr.get("instrument", "scatter"))
        unknown = set(sc) - SCATTER_KEYS
        if unknown:
            raise ValueError(f"トラック {name}: scatter の知らない項目 {sorted(unknown)}。使えるのは {sorted(SCATTER_KEYS)}")
        if tr.get("instrument") in PERC or tr.get("instrument") not in TONAL:
            raise ValueError(f"トラック {name}: scatter は音程のある楽器(bell・pluck・musicbox など)に使ってください")
        rng = part_rng(spec, f"{name}:scatter")
        per_bar = float(sc.get("per_bar", 0.5))
        n_lo, n_hi = (sc.get("notes", [3, 6]) + [None])[:2] if isinstance(sc.get("notes", [3, 6]), list) else (sc["notes"], sc["notes"])
        n_hi = n_hi if n_hi is not None else n_lo
        direction = sc.get("direction", "down")
        if direction not in ("down", "up", "random"):
            raise ValueError(f"トラック {name}: scatter の direction は down / up / random のどれか(指定: {direction})")
        gap = float(sc.get("gap", 0.25))
        length = float(sc.get("length", max(gap * 1.5, 0.5)))
        lo, hi = (int(round(note_to_midi(x))) for x in sc.get("range", ["C5", "C7"]))
        fade = float(sc.get("fade", 0.85))
        vel0 = float(sc.get("vel", 0.7))
        scale = _scale_pcs(sc["scale"]) if "scale" in sc else None
        if scale is None and not prog:
            raise ValueError(f"トラック {name}: 和音の進行(progression)が無い曲では、scatter に scale(例 \"C major\")を書いてください")
        # 避けるトラック: その音が鳴っている拍の範囲
        busy = []
        avoid = sc.get("avoid", [])
        for a in ([avoid] if isinstance(avoid, str) else avoid):
            if a not in names:
                raise ValueError(f"トラック {name}: scatter の avoid にあるトラック '{a}' がありません")
            src = next(t for t in spec["tracks"] if t.get("name") == a)
            busy += [(n[0], n[0] + n[1]) for n in src.get("notes", [])]
        active = {b for a_, b_ in bar_ranges(tr, bars) for b in range(a_, b_ + 1)}
        span = loop_end - intro_beats  # 散らすのはループの区間(区切りをまたぐ列は頭へ回す)
        mean = bpb / max(per_bar, 1e-3)
        runs = []
        t = rng.uniform(0, mean)
        while t < span:
            start = intro_beats + t
            bar = int(start // bpb) + 1
            ok = bar in active
            k = int(rng.integers(n_lo, n_hi + 1))
            dur = k * gap
            if ok and busy:
                spans = [(start, min(start + dur, loop_end))]
                if start + dur > loop_end:  # 頭へ回る分も確かめる
                    spans.append((intro_beats, intro_beats + start + dur - loop_end))
                ok = not any(s0 < b1 and a1 < s1 for s0, s1 in busy for a1, b1 in spans)
            pan_u = rng.random()  # 位置は黄金比で順に散らす(数が少なくても左右に偏らない)
            seed_pitch = rng.random()
            if ok:
                runs.append((start, k, pan_u, seed_pitch))
            t += float(np.clip(rng.exponential(mean), 0.4 * mean, 2.5 * mean))
        # 左右の位置は5段階にまとめ、段ごとに1トラックにする
        p_lo, p_hi = sc.get("pan", [tr.get("pan", 0), tr.get("pan", 0)])
        off = runs[0][2] if runs else 0.0
        runs = [(st, k, p_lo + (p_hi - p_lo) * ((off + j * 0.6180339887) % 1.0), sp)
                for j, (st, k, _, sp) in enumerate(runs)]
        steps = int(sc.get("pans", 5)) if p_hi > p_lo else 1
        buckets = [p_lo + (p_hi - p_lo) * i / max(steps - 1, 1) for i in range(steps)]
        notes_by = {i: [] for i in range(steps)}
        for start, k, pan, sp in runs:
            bi = min(range(steps), key=lambda i: abs(buckets[i] - pan))
            bar_i = min(int(start // bpb), bars - 1)
            if scale is not None:
                pcs = scale
            else:
                ch = prog[bar_i]
                pcs = {int(round(note_to_midi(x))) % 12 for x in ch["notes"]}
            pool = [m for m in range(lo, hi + 1) if m % 12 in pcs]
            if not pool:
                raise ValueError(f"トラック {name}: scatter の range に使える音がありません(range {sc.get('range')})")
            if direction == "down":
                top = len(pool) - 1 - int(sp * max(1, len(pool) // 3))
                idx = [max(0, top - i) for i in range(k)]
            elif direction == "up":
                bot = int(sp * max(1, len(pool) // 3))
                idx = [min(len(pool) - 1, bot + i) for i in range(k)]
            else:
                idx = [int(rng.integers(0, len(pool))) for _ in range(k)]
            for i in range(k):
                beat = start + i * gap
                if beat >= loop_end:  # ループの終わりをまたぐ音は、ループの頭へ回す
                    beat -= span
                notes_by[bi].append([round(beat, 4), length, pool[idx[i]], round(vel0 * fade ** i, 3)])
        base = {k: v for k, v in tr.items() if k != "scatter"}
        used = [i for i in range(steps) if notes_by[i]] or [0]
        for i in used:  # 列が1つも入らなかった段はトラックにしない
            sub = copy.deepcopy(base)
            if steps > 1:
                sub["name"] = f"{name}@{i + 1}"
                sub["pan"] = round(buckets[i], 3)
            sub["notes"] = sorted((base.get("notes", []) if i == used[0] else []) + notes_by[i], key=lambda n: n[0])
            sub["_scatter_of"] = name
            tracks.append(sub)
    out = dict(spec)
    out["tracks"] = tracks
    return out
