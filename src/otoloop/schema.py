"""指示書の JSON Schema(draft 2020-12)を作る。

項目の名前・型・範囲は、このファイルの表がおおもと。`otoloop validate`(check.py)も同じ Schema を使って調べるので、
楽器・環境音・項目を足したら、ここの表にも足す(engine.py が読む params と食い違うと tests/test_check.py が落ちる)。

Schema は、ローカルLLM の出力の形を縛る使い方(llama.cpp・Ollama・vLLM などの structured output)もできるように、
対応の広い書き方だけを使う: `$ref`(#/$defs の直下だけ)・`anyOf`・`const`・`enum`・`prefixItems`・`additionalProperties`。
`if` / `not` / `oneOf` / `patternProperties` は使わない。項目どうしの関係(コードの数 = bars など)は Schema では書けないので、
check.py が別に調べる。
"""
from .engine import CHIP, PERC, TEXTURE, TONAL, VOWELS, FOOT_SURFACES
from .arrange import MIRROR_FLIPS, SCATTER_SCALES

KINDS = ("song", "form", "sfx")


# ---------------------------------------------------------------- 値の型
def _num(lo=None, hi=None, above=None, desc=None, kind="number"):
    s = {"type": kind}
    if lo is not None:
        s["minimum"] = lo
    if above is not None:
        s["exclusiveMinimum"] = above
    if hi is not None:
        s["maximum"] = hi
    return _desc(s, desc)


def _int(lo=None, hi=None, desc=None):
    return _num(lo, hi, desc=desc, kind="integer")


def _desc(s, desc):
    return {**s, "description": desc} if desc else s


def _enum(*values, desc=None):
    return _desc({"type": "string", "enum": list(values)}, desc)


def _arr(items, lo=None, hi=None, desc=None):
    s = {"type": "array", "items": items}
    if lo is not None:
        s["minItems"] = lo
    if hi is not None:
        s["maxItems"] = hi
    return _desc(s, desc)


def _tuple(*items, desc=None):
    return _desc({"type": "array", "prefixItems": list(items), "minItems": len(items), "maxItems": len(items)}, desc)


def _obj(props, required=(), desc=None):
    return _desc({"type": "object", "properties": props, "required": list(required), "additionalProperties": False}, desc)


def _map(value, desc=None):
    return _desc({"type": "object", "additionalProperties": value}, desc)


def _ref(name):
    return {"$ref": f"#/$defs/{name}"}


NUM = _num()
NONNEG = _num(0)
POS = _num(above=0)
UNIT = _num(0, 1)
HZ = _num(1)
STR = {"type": "string"}
BOOL = {"type": "boolean"}

# ---------------------------------------------------------------- 楽器・環境音の params
_CHIP_FREQ = {"slide": NUM, "slide_time": NONNEG, "vibrato": NUM, "vibrato_delay": NONNEG, "vibrato_rate": NONNEG}
_CHIP_ENV = {"decay": NONNEG, "sustain": _num(0, 15), "release": NONNEG}

INSTRUMENT_PARAMS = {
    "pad": {"attack": NONNEG, "release": NONNEG, "cutoff": HZ, "brightness": NONNEG, "detune": _arr(NUM, 1)},
    "epiano": {"cutoff": HZ, "tremolo": NONNEG, "decay": NONNEG, "release": NONNEG},
    "bass": {"cutoff": HZ, "release": NONNEG},
    "bell": {"ratio": POS, "decay": NONNEG, "cutoff": HZ, "release": NONNEG},
    "drone": {"intervals": _arr(NUM, 1), "drift": NONNEG, "motion": NONNEG, "attack": NONNEG, "release": NONNEG, "cutoff": HZ},
    "metal": {"bowed": BOOL, "scrape": NONNEG, "ring": POS, "attack": NONNEG, "release": NONNEG, "cutoff": HZ},
    "musicbox": {"detune": NUM, "wow": NONNEG, "wow_rate": NONNEG, "ring": POS, "cutoff": HZ},
    "riser": {"semitones": NUM, "curve": POS, "noise": NONNEG, "tone": NONNEG, "release": NONNEG},
    "whoosh": {"down": BOOL, "sharpness": NONNEG},
    "crawl": {"speed": POS, "drag": NONNEG, "clicks": NONNEG, "wet": UNIT, "irregular": UNIT},
    "tone": {"wave": _enum("sine", "triangle", "square", "saw"), "slide": NUM, "slide_time": NONNEG, "slide_curve": POS,
             "vibrato": NUM, "vibrato_rate": NONNEG, "attack": NONNEG, "decay": NONNEG, "sustain": UNIT, "release": NONNEG, "cutoff": HZ},
    "hiss": {"lo": HZ, "hi": HZ, "attack": NONNEG, "release": NONNEG, "flutter": NONNEG},
    "pluck": {"decay": POS, "brightness": UNIT, "position": _num(0, 0.5), "release": NONNEG, "body": NONNEG},
    "strings": {"attack": NONNEG, "release": NONNEG, "vibrato": NONNEG, "vibrato_delay": NONNEG, "players": _int(1),
                "bow": NONNEG, "cutoff": HZ},
    "choir": {"vowel": _enum(*VOWELS), "voices": _int(1), "vibrato": NONNEG, "breath": NONNEG, "attack": NONNEG,
              "release": NONNEG, "cutoff": HZ},
    "pulse": {"duty": UNIT, "duty_seq": _arr(UNIT, 1), "raw": BOOL, **_CHIP_ENV, **_CHIP_FREQ},
    "triangle": dict(_CHIP_FREQ),
    "wave": {"table": _arr(_num(0, 15), 32, 32), "shift": _int(0, 2), **_CHIP_ENV, **_CHIP_FREQ},
    "sparkle": {"density": NONNEG, "rise": UNIT, "shimmer": UNIT, "release": POS},
    "kick": {"cutoff": HZ, "decay": NONNEG},
    "rim": {},
    "hat": {"decay": NONNEG},
    "shaker": {},
    "heartbeat": {"gap": NONNEG, "cutoff": HZ},
    "knock": {"body": HZ, "hardness": UNIT},
    "impact": {"length": POS, "crack": NONNEG},
    "noise": {"period": _int(0, 15), "short": BOOL, "decay": NONNEG, "length": POS, "period_slide": NUM},
    "click": {"tone": HZ, "length": POS},
    "clank": {"size": POS},
    "footstep": {"surface": _enum(*FOOT_SURFACES), "weight": POS, "roll": NONNEG},
    "explosion": {"size": POS, "length": POS, "debris": UNIT, "crack": UNIT},
    "pipe": {"pitch": HZ, "ring": POS, "hit": UNIT},
    "creak": {"length": POS, "pitch": HZ, "sweep": POS, "wood": HZ, "rough": UNIT, "squeal": UNIT},
    "glass": {"break": BOOL, "size": UNIT, "fall": UNIT, "pitch": HZ, "decay": POS},
    "bird": {"call": _enum("chirp", "trill", "song", "coo"), "pitch": HZ},
    "drop": {"pitch": HZ, "splash": UNIT, "surface": _enum("water", "hard"), "wet": UNIT},
    "voice": {"whisper": UNIT, "vowels": {"type": "string", "pattern": "^[a-z]*[aiueon][a-z]*$", "description": "母音の並び(例 \"oau\")。使われるのは a i u e o n だけ"}, "length": POS, "pitch": HZ, "far": UNIT},
}

TEXTURE_PARAMS = {
    "vinyl": {"crackles_per_sec": NONNEG},
    "air": {},
    "rain": {},
    "wind": {"centers": _arr(HZ, 1), "gust": NONNEG},
    "static": {"noise": NONNEG, "hum": NONNEG},
    "rumble": {"hi": HZ},
    "machine": {"hum_hz": HZ, "rpm": POS, "motor_hz": HZ, "hum": NONNEG, "clatter": NONNEG, "motor": NONNEG},
    "conveyor": {"rate": POS, "rattle": NONNEG, "belt": NONNEG},
    "steam": {"lo": HZ, "hi": HZ},
    "waves": {"period": POS, "strength": UNIT, "shore": _enum("sand", "rock"), "irregular": UNIT},
    "train": {"speed": POS, "muffle": HZ, "crossings": _int(0)},
    "bubbles": {"rate": NONNEG, "size": UNIT, "pump": NONNEG,
                "pitch": _tuple(_num(40, 12000), _num(40, 12000), desc="[低, 高] Hz"), "decay": POS, "rise": NONNEG, "pop": UNIT},
    "cafe": {"rate": NONNEG, "distance": UNIT, "fridge": NONNEG, "clock": NONNEG},
    "birds": {"density": NONNEG, "kinds": _int(1), "far": UNIT},
    "drips": {"rate": NONNEG, "pitch": HZ, "echo": UNIT, "wet": UNIT},
    "fire": {"crackle": NONNEG, "roar": NONNEG},
}

# ---------------------------------------------------------------- 共通の部品
NOTE_PATTERN = "^[A-Ga-g][#b]?-?[0-9]$"
STEPS_PATTERN = "^[xX.]+$"
_NOTE_NAME = {"type": "string", "pattern": NOTE_PATTERN}
_MIDI = _num(0, 127)
_SCALE = {"type": "string", "pattern": "^[A-Ga-g][#b]? (" + "|".join(sorted(SCATTER_SCALES)) + ")$",
          "description": "主音と音階(例 \"D dorian\")。音階は " + " / ".join(sorted(SCATTER_SCALES))}
_BARS = {"anyOf": [_ref("bar_range"), _arr(_ref("bar_range"), 1)]}

_DEFS = {
    "pitch": {"anyOf": [_NOTE_NAME, _MIDI], "description": "音名(例 \"C4\"、\"F#3\"、\"Bb2\")か MIDI 番号"},
    "pitches": {"anyOf": [_NOTE_NAME, _MIDI, _arr(_ref("pitch"), 1)], "description": "音名か MIDI 番号。和音は配列(例 [\"C4\", \"E4\"])"},
    # 打楽器の events に書く pitch は使われない(高さは params で決める)。書いてあっても害はないので、値は問わない
    "unused_pitch": {"anyOf": [STR, NONNEG, _arr({"anyOf": [STR, NONNEG]})], "description": "打楽器では使われない(高さは params で決める)"},
    "note": _tuple(NONNEG, NONNEG, _ref("pitches"), UNIT, desc="[開始拍, 長さ(拍), 音名 or [音名...], 強さ(0〜1)]"),
    "hit": _tuple(NONNEG, NONNEG, UNIT, desc="[小節内の拍(0始まり), 長さ(拍), 強さ(0〜1)]"),
    "steps": {"type": "string", "pattern": STEPS_PATTERN, "description": "ドラム譜。X=強 x=弱 .=休み。文字数で1小節を等分する(例 \"x...x...x...x...\")"},
    "chord": _obj({"name": STR, "bass": _ref("pitch"), "notes": _arr(_ref("pitch"), 1)}, ["notes"],
                  desc="1小節分のコード(例 {\"name\": \"Dm7\", \"bass\": \"D2\", \"notes\": [\"F3\", \"A3\", \"C4\"]})"),
    "bar_range": _tuple(_int(1), _int(1), desc="[開始小節, 終了小節](1始まり)"),
    "pan_path": _arr(_tuple(NONNEG, _num(-1, 1), desc="[時刻, 位置(-1〜1)]"), 1),
    "distance_path": _arr(_tuple(NONNEG, UNIT, desc="[時刻, 距離(0〜1)]"), 1),
    "gain_path": _arr(_tuple(NONNEG, NUM, desc="[時刻, dB]"), 1),
    "eq": _obj({"low_cut": NONNEG, "high_cut": NONNEG}),
    "comp": _obj({"threshold_db": NUM, "ratio": _num(1), "attack": NONNEG, "release": NONNEG, "makeup_db": NUM, "knee_db": POS}),
    "duck": _obj({"by": STR, "amount_db": NUM, "attack": NONNEG, "release": NONNEG, "range_db": NONNEG, "makeup": BOOL}, ["by"]),
    "delay_beats": _obj({"beats": NONNEG, "feedback": UNIT, "mix": NONNEG, "hi": HZ}),
    "delay_seconds": _obj({"seconds": NONNEG, "feedback": UNIT, "mix": NONNEG, "hi": HZ}),
    "scatter": _obj({
        "per_bar": POS, "notes": {"anyOf": [_int(1), _tuple(_int(1), _int(1), desc="[最小, 最大]")]},
        "direction": _enum("down", "up", "random"), "gap": NONNEG, "length": NONNEG,
        "range": _tuple(_ref("pitch"), _ref("pitch"), desc="[低い音, 高い音]"),
        "scale": _SCALE,
        "pan": _tuple(_num(-1, 1), _num(-1, 1), desc="[左, 右]"), "pans": _int(1), "fade": UNIT, "vel": UNIT,
        "avoid": {"anyOf": [STR, _arr(STR)]}}),
    "reverb": _obj({"seconds": POS, "damp": HZ, "level": NONNEG}),
    "master": _obj({"low_cut": NONNEG, "high_cut": NONNEG, "drive": NONNEG, "peak": _num(above=0, hi=1),
                    "gain_db": NUM, "target_lufs": _num(hi=0)}),
}

_MOTION = {"pan_path": _ref("pan_path"), "distance_path": _ref("distance_path"), "distance_db": NUM, "far_cutoff": HZ,
           "gain_path": _ref("gain_path")}
_LEVEL = {"volume": UNIT, "gain_db": NUM, "pan": _num(-1, 1)}


def _mirror(form):
    return _obj({"of": STR, "flip": _enum(*MIRROR_FLIPS), "axis": _ref("pitch"), "scale": _SCALE, "delay": NONNEG,
                 "octave_shift": _int(), "only": _map(_BARS) if form else _BARS, "reverse": BOOL, "fit_chord": BOOL}, ["of"])


def _track(inst, form):
    """トラック1つ分。楽器ごとに分けるのは、params と、その楽器で効く項目が違うため。
    instrument を先頭に置くのは、文法で縛る生成がどの楽器の形かをすぐ決められるように(候補を抱えたまま進むと遅い)"""
    p = {"instrument": {"const": inst}, "name": STR, "params": _obj(INSTRUMENT_PARAMS[inst]), **_LEVEL, "reverb": UNIT, "mute": BOOL}
    if form:
        p["play_in"] = _arr(STR)
    else:
        p["bars"] = _BARS
    if inst in PERC:
        p["pattern_steps"] = _ref("steps")
        if form:
            p["section_steps"] = _map(_ref("steps"))
    else:
        p.update({"source": {"const": "progression"}, "style": _enum("sustain", "hits", "root", "arp"),
                  "pattern": _arr(_ref("hit"), 1), "velocity": UNIT, "octave_shift": _int(), "strum_ms": NONNEG})
        if inst in CHIP:
            p["fast_arp"] = _int(0)
        p["scatter"] = _ref("scatter")
        if inst not in ("riser", "whoosh", "crawl"):
            p["mirror"] = _ref("form_mirror" if form else "song_mirror")
    p["notes"] = _arr(_ref("note"))
    if form:
        p["section_notes"] = _map(_arr(_ref("note")))
    p.update({"humanize_ms": NONNEG, "humanize_vel": UNIT, "eq": _ref("eq"), "comp": _ref("comp"), "duck": _ref("duck"),
              "delay": _ref("delay_beats"), **_MOTION})
    return _obj(p, ["instrument"])


def _event(inst):
    p = {"instrument": {"const": inst}, "name": STR, "at": NONNEG, "length": POS, "pitch": _ref("unused_pitch" if inst in PERC else "pitches"), "vel": UNIT,
         "params": _obj(INSTRUMENT_PARAMS[inst]), **_LEVEL, "reverb": UNIT, "mute": BOOL}
    if inst in CHIP:
        p["fast_arp"] = _int(0)
    p.update({"delay": _ref("delay_seconds"), **_MOTION})
    return _obj(p, ["instrument"] if inst in PERC else ["instrument", "pitch"])


def _texture(kind, sfx):
    p = {"type": {"const": kind}, "name": STR, "params": _obj(TEXTURE_PARAMS[kind]), **_LEVEL, "width": UNIT, "stereo": _enum("spread", "linked"), "reverb": UNIT, "mute": BOOL}
    p.update({"at": NONNEG, "length": POS, "fade": NONNEG} if sfx else _MOTION)
    return _obj(p, ["type"])


def _root(kind):
    memo = {"$schema": STR, "title": STR, "mood": STR, "key": STR}
    tail = {"reverb": _ref("reverb"), "master": _ref("master")}
    if kind == "sfx":
        return _obj({"type": {"const": "sfx"}, **memo, "duration": POS, "seed": _int(0),
                     "events": _arr(_ref("sfx_event")), "textures": _arr(_ref("sfx_texture")), **tail,
                     "fade_in": NONNEG, "fade_out": NONNEG}, ["type", "duration"], desc="効果音(ループしない)")
    props = {**memo, "bpm": POS, "beats_per_bar": _int(1)}
    if kind == "song":
        props.update({"bars": _int(1), "intro_bars": _int(0), "outro_bars": _int(0)})
    props.update({"seed": _int(0), "swing": UNIT})
    if kind == "song":
        props["progression"] = _arr(_ref("chord"), desc="1小節に1つずつのコード。長さは bars と同じ")
        need = ["bpm", "bars", "tracks"]
    else:
        props["sections"] = _map(_ref("section"), desc="区間名 → 区間")
        props["form"] = _arr({"anyOf": [STR, _ref("form_item")]}, 1, desc="区間を並べる順番")
        need = ["bpm", "sections", "form", "tracks"]
    props.update({"tracks": _arr(_ref(f"{kind}_track")), "textures": _arr(_ref("texture")), **tail})
    return _obj(props, need, desc="ループ曲" if kind == "song" else "構成(sections + form)で書いたループ曲")


# llm=True のとき必ず書かせる項目。文法で縛る生成は必須の項目を先に書かせるものがあり(llama.cpp)、
# progression が任意のままだと tracks の後に回って、和音を決める前に音符を書くことになる
_LLM_REQUIRED = {
    "song": ["title", "bpm", "beats_per_bar", "bars", "seed", "progression", "tracks", "reverb", "master"],
    "form": ["title", "bpm", "beats_per_bar", "seed", "sections", "form", "tracks", "reverb", "master"],
    "sfx": ["type", "title", "duration", "seed", "events", "reverb", "master"],
}


def json_schema(kind="all", llm=False):
    """指示書の JSON Schema。kind: song(ループ曲)/ form(構成で書いた長い曲)/ sfx(効果音)/ all(3つのどれか)。
    llm=True は LLM の出力の形を縛る用途向け: 1種類だけを受け付け、題名・和音・音量なども必須にする"""
    if kind != "all" and kind not in KINDS:
        raise ValueError(f"kind は {' / '.join(KINDS)} / all のどれか(指定: {kind})")
    if llm and kind == "all":
        raise ValueError("LLM 向けの Schema は、kind に song / form / sfx のどれかを指定してください")
    kinds = KINDS if kind == "all" else (kind,)
    defs = dict(_DEFS)

    def variants(name, table, make):
        for k in table:
            defs[f"{name}_{k}"] = make(k)
        defs[name] = {"anyOf": [_ref(f"{name}_{k}") for k in table]}

    insts = [*TONAL, *PERC]
    for k in kinds:
        if k == "sfx":
            variants("sfx_event", insts, _event)
            variants("sfx_texture", TEXTURE, lambda t: _texture(t, True))
        else:
            defs[f"{k}_mirror"] = _mirror(k == "form")
            variants(f"{k}_track", insts, lambda i, k=k: _track(i, k == "form"))
            variants("texture", TEXTURE, lambda t: _texture(t, False))
    if "form" in kinds:
        defs["section"] = _obj({"bars": _int(1), "progression": _arr(_ref("chord"))}, ["bars"])
        defs["form_item"] = _obj({"section": STR, "once": BOOL, "ending": BOOL, "mute": _arr(STR), "only": _arr(STR),
                                  "transpose": _int()}, ["section"])
    roots = {k: _root(k) for k in kinds}
    if llm:
        root = roots[kind]
        root["required"] = list(_LLM_REQUIRED[kind])
        root["properties"].pop("$schema")
        for i in insts:
            if kind != "sfx":
                defs[f"{kind}_track_{i}"]["required"] = ["name", "instrument", "volume"]
                continue
            ev = defs[f"sfx_event_{i}"]
            if i in PERC:
                del ev["properties"]["pitch"]
            ev["required"] += ["at", "vel", "volume"]
        if kind == "form":
            defs["section"]["required"] = ["bars", "progression"]
    body = roots[kind] if kind != "all" else {"anyOf": [_ref(f"root_{k}") for k in kinds]}
    if kind == "all":
        defs.update({f"root_{k}": r for k, r in roots.items()})
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "title": "OtoLoop 指示書", **body,
            "$defs": _reachable(body, defs)}


def _reachable(body, defs):
    """使っていない $defs を落とす"""
    seen, todo = set(), [body]
    while todo:
        x = todo.pop()
        if isinstance(x, dict):
            name = x["$ref"].rsplit("/", 1)[1] if isinstance(x.get("$ref"), str) else None
            if name and name not in seen:
                seen.add(name)
                todo.append(defs[name])
            todo.extend(x.values())
        elif isinstance(x, list):
            todo.extend(x)
    return {k: v for k, v in defs.items() if k in seen}
