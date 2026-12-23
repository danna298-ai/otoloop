"""指示書の書き間違いを、場所つきでまとめて見つける(`otoloop validate`)。

    from otoloop.check import check
    for p in check(spec):
        print(p["level"], p["path"], p["message"])

engine.validate は最初の1件で止まり、知らない項目は黙って無視する。こちらは音を合成せずに全部を調べて一覧で返すので、
LLM に書き直させるときにそのまま渡せる。2段階で調べる:
1. 形(schema.py の JSON Schema): 項目名の誤字・型・範囲・音名・選べる値
2. 項目どうしの関係: 音を書いていないトラック、コードの数と小節数、名前の参照(duck.by・play_in など)
"""
import difflib
import json
import math
import re

from .arrange import SCATTER_SCALES, expand, key_scale
from .engine import PERC, TONAL, note_to_midi, track_events, validate
from .schema import INSTRUMENT_PARAMS, json_schema

SHOW_SAME = 5  # 同じ配列の中の同じ種類の誤りは、この数だけ出して残りは件数にする
_SCHEMAS = {}
_TYPES = {"object": "オブジェクト {...}", "array": "配列 [...]", "string": "文字列", "number": "数値",
          "integer": "整数", "boolean": "true / false"}


def _schema(kind):
    if kind not in _SCHEMAS:
        _SCHEMAS[kind] = json_schema(kind)
    return _SCHEMAS[kind]


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _type_ok(v, t):
    return {"object": isinstance(v, dict), "array": isinstance(v, list), "string": isinstance(v, str),
            "boolean": isinstance(v, bool), "integer": _is_int(v), "number": _is_num(v)}[t]


def _show(v):
    try:
        s = json.dumps(v, ensure_ascii=False)
    except (TypeError, ValueError):
        s = repr(v)
    return s if len(s) <= 60 else s[:57] + "..."


def _near(word, choices):
    hit = difflib.get_close_matches(str(word), [str(c) for c in choices], n=1, cutoff=0.6)
    return f"「{hit[0]}」の書き間違いではありませんか。" if hit else ""


def _join(path, key):
    return f"{path}[{key}]" if isinstance(key, int) else f"{path}.{key}" if path else str(key)


class _Checker:
    def __init__(self, spec, kind):
        self.spec, self.kind = spec, kind
        self.defs = _schema(kind)["$defs"]
        self.found = []

    def add(self, path, code, message, level="error"):
        p = {"level": level, "path": path, "code": code, "message": message}
        m = re.match(r"(tracks|events|textures)\[(\d+)\]", path)
        if m:  # どのパートかも書く(番号だけだと数え間違えるため)
            item = self.spec[m[1]][int(m[2])]
            name = item.get("name", item.get("instrument", item.get("type"))) if isinstance(item, dict) else None
            if isinstance(name, str):
                p["name"] = name
        self.found.append(p)

    # ------------------------------------------------------------ 1. 形
    def resolve(self, s):
        while "$ref" in s:
            s = self.defs[s["$ref"].rsplit("/", 1)[1]]
        return s

    def walk(self, s, v, path):
        s = self.resolve(s)
        if "anyOf" in s:
            return self.any_of(s, v, path)
        if "const" in s:
            if v != s["const"] or isinstance(v, bool):
                self.add(path, "value", f"{_show(v)} は使えません。書けるのは {_show(s['const'])} だけです")
            return
        t = s["type"]
        if not _type_ok(v, t):
            return self.wrong_type(s, [t], v, path)
        getattr(self, "_" + ("number" if t == "integer" else t))(s, v, path)

    def wrong_type(self, s, types, v, path):
        want = " か ".join(_TYPES[t] for t in types)
        hint = ""
        if isinstance(v, str) and {"number", "integer"} & set(types) and "string" not in types:
            try:
                f = float(v)
                if math.isfinite(f):
                    hint = f"引用符を外して {int(f) if f == int(f) else f} と書いてください。"
            except ValueError:
                pass
        elif isinstance(v, float) and v.is_integer() and "integer" in types:
            hint = f"{int(v)} と書いてください。"
        elif isinstance(v, str) and v.lower() in ("true", "false") and types == ["boolean"]:
            hint = f"引用符を外して {v.lower()} と書いてください。"
        desc = f"書き方: {s['description']}" if s.get("description") else ""
        self.add(path, "type", f"{want}で書いてください(今の値: {_show(v)})。{hint}{desc}")

    def any_of(self, s, v, path):
        branches = [self.resolve(b) for b in s["anyOf"]]
        key = next((k for k in ("instrument", "type")
                    if all("const" in b.get("properties", {}).get(k, {}) for b in branches)), None)
        if key and isinstance(v, dict):
            return self.pick(branches, key, v, path)
        types = [b["type"] for b in branches]
        fit = [b for b in branches if _type_ok(v, b["type"])]
        if not fit:
            return self.wrong_type(s, list(dict.fromkeys(types)), v, path)
        # 当てはまる書き方が複数あれば、誤りの少ないほうの書き方だと見なす
        best = None
        for b in fit:
            keep, self.found = self.found, []
            self.walk({**b, **({"description": s["description"]} if "description" in s and b["type"] == "string" else {})}, v, path)
            got, self.found = self.found, keep
            if best is None or len(got) < len(best):
                best = got
        self.found += best

    def pick(self, branches, key, v, path):
        """楽器・環境音の名前で、どの形と比べるかを決める"""
        for b in branches:
            if v.get(key) == b["properties"][key]["const"]:
                return self._object(b, v, path, branches)
        names = [b["properties"][key]["const"] for b in branches]
        if key not in v:
            typo = next((k for k in v if difflib.get_close_matches(k, [key], cutoff=0.7)), None)
            self.add(path, "missing", f"{key} がありません" + (f"(「{typo}」は「{key}」の書き間違いではありませんか)" if typo else ""))
        else:
            self.add(_join(path, key), "value", f"{_show(v[key])} はありません。{_near(v[key], names)}使えるもの: {', '.join(names)}")
        # 楽器が分からなくても、共通の項目は調べる(params は楽器しだいなので調べない)
        props = {}
        for b in branches:
            for k, d in b["properties"].items():
                props.setdefault(k, d)
        rest = {k: d for k, d in v.items() if k not in (key, "params")}
        self._object({"properties": props, "required": []}, rest, path, branches)

    def _object(self, s, v, path, siblings=()):
        props, extra = s.get("properties", {}), s.get("additionalProperties")
        for k, x in v.items():
            if k in props:
                self.walk(props[k], x, _join(path, k))
            elif isinstance(extra, dict):
                self.walk(extra, x, _join(path, k))
            elif not str(k).startswith("_"):  # _ で始まるのは、合成したときに書き足される記録
                self.unknown(k, props, path, siblings)
        for k in s.get("required", []):
            if k not in v:
                self.add(path, "missing", f"{k} がありません")

    def unknown(self, k, props, path, siblings):
        at = _join(path, k)
        users = [b for b in siblings if k in b["properties"]]
        if users:
            who = props.get("instrument", props.get("type", {})).get("const")
            self.add(at, "unknown_key", f"「{k}」は {who} では使えません(書いても効きません)。{self.why_not(k)}")
        elif path == "" and self.kind == "form" and k in ("bars", "intro_bars", "outro_bars", "progression"):
            self.form_root(k, at)
        elif k == "bars" and self.kind == "form" and path.startswith("tracks["):
            self.add(at, "unknown_key", "form を使うときは bars ではなく play_in(鳴らす区間名の配列)で書いてください")
        elif k in ("play_in", "section_notes", "section_steps") and self.kind == "song":
            self.add(at, "unknown_key", f"「{k}」は sections と form で書いた曲だけで使えます")
        else:
            can = ", ".join(props) if props else "なし"
            self.add(at, "unknown_key", f"「{k}」という項目はありません(書いても効きません)。{_near(k, props)}使える項目: {can}")

    @staticmethod
    def why_not(k):
        if k in ("pattern_steps", "section_steps"):
            return "音程のある楽器は notes か source: \"progression\" で書いてください"
        if k in ("source", "style", "pattern", "scatter", "mirror"):
            return "打楽器は pattern_steps か notes で書いてください"
        return ""

    def form_root(self, k, at):
        if k in ("bars", "progression"):
            self.add(at, "ignored", f"form を使うときは {k} を書きません(sections の {k} から決まるので、ここの値は使われません)", "warning")
        else:
            flag, pos = ("once", "先頭") if k == "intro_bars" else ("ending", "最後")
            self.add(at, "unknown_key", f"form を使うときは {k} を書かず、form の{pos}の区間に \"{flag}\": true を付けてください")

    def _array(self, s, v, path):
        items = s.get("prefixItems")
        lo, hi = s.get("minItems", 0), s.get("maxItems", math.inf)
        if not lo <= len(v) <= hi:
            want = f"{lo} 個" if lo == hi else f"{lo} 個以上"
            desc = f"書き方: {s['description']}" if s.get("description") else ""
            self.add(path, "length", f"要素は{want}にしてください(今は {len(v)} 個: {_show(v)})。{desc}")
            if items:  # 個数が違うと、どれがどれか分からない
                return
        for i, x in enumerate(v):
            self.walk(items[i] if items else s["items"], x, _join(path, i))

    def _string(self, s, v, path):
        if "enum" in s and v not in s["enum"]:
            self.add(path, "value", f"{_show(v)} は使えません。{_near(v, s['enum'])}使えるもの: {', '.join(s['enum'])}")
        elif "pattern" in s and not re.fullmatch(s["pattern"], v):
            desc = f"書き方: {s['description']}" if s.get("description") else f"使える形: {s['pattern']}"
            what = "音名として読めません" if s["pattern"].startswith("^[A-Ga-g][#b]?-") else "読めません"
            self.add(path, "value", f"{_show(v)} は{what}。{desc}")

    def _number(self, s, v, path):
        lo, hi, above = s.get("minimum"), s.get("maximum"), s.get("exclusiveMinimum")
        if (lo is not None and v < lo) or (hi is not None and v > hi) or (above is not None and v <= above):
            low = f"{lo:g} 以上" if lo is not None else f"{above:g} より大きく" if above is not None else ""
            high = f"{hi:g} 以下" if hi is not None else ""
            both = "・".join(x for x in (low, high) if x)
            self.add(path, "range", f"{both}にしてください(今の値: {_show(v)})")

    def _boolean(self, s, v, path):
        pass

    # ------------------------------------------------------------ 2. 項目どうしの関係
    def items(self, key):
        """形の正しい要素だけを (番号, 中身) で返す"""
        v = self.spec.get(key)
        return [(i, x) for i, x in enumerate(v) if isinstance(x, dict)] if isinstance(v, list) else []

    def relations(self):
        if self.kind == "sfx":
            return self.sfx()
        spec = self.spec
        sections = spec.get("sections") if isinstance(spec.get("sections"), dict) else {}
        if self.kind == "form":
            self.form(sections)
        else:
            self.song()
        tracks = self.items("tracks")
        if isinstance(spec.get("tracks"), list) and not spec["tracks"] and not spec.get("textures"):
            self.add("tracks", "silent", "音がありません。tracks か textures を1つ以上書いてください")
        names = [tr.get("name", f"track{i}") for i, tr in tracks]
        names = [n for n in names if isinstance(n, str)]
        seen = set()
        for i, tr in tracks:
            nm = tr.get("name")
            if isinstance(nm, str):
                if nm in seen:
                    self.add(f"tracks[{i}].name", "duplicate", f"トラック名「{nm}」が重なっています。1つずつ違う名前にしてください")
                seen.add(nm)
            self.track(i, tr, names, sections)
        if self.kind == "form":
            for i, it in enumerate(spec["form"] if isinstance(spec.get("form"), list) else []):
                for key in ("mute", "only") if isinstance(it, dict) else ():
                    self.refs(it.get(key), names, f"form[{i}].{key}", "トラック")

    def refs(self, values, known, path, what):
        for j, n in enumerate(values if isinstance(values, list) else []):
            if isinstance(n, str) and n not in known:
                self.ref(n, known, _join(path, j), what)

    def ref(self, n, known, path, what):
        self.add(path, "reference", f"{what}「{n}」がありません。{_near(n, known)}あるもの: {', '.join(known) or 'なし'}")

    def song(self):
        spec = self.spec
        bars, prog = spec.get("bars"), spec.get("progression")
        if not _is_int(bars):
            return
        ends = [spec.get(k, 0) for k in ("intro_bars", "outro_bars")]
        if all(_is_int(x) for x in ends) and sum(ends) >= bars > 0:
            self.add("bars", "bars", f"intro_bars + outro_bars({sum(ends)})は bars({bars})未満にしてください(bars は全体の小節数。ループする小節が残るように)")
        if isinstance(prog, list) and prog and len(prog) != bars:
            self.add("progression", "bars", f"コードの数({len(prog)})が bars({bars})と一致しません。1小節に1つずつ書いてください")

    def form(self, sections):
        with_prog = [n for n, s in sections.items() if isinstance(s, dict) and s.get("progression")]
        for n, s in sections.items():
            if not isinstance(s, dict):
                continue
            bars, prog = s.get("bars"), s.get("progression")
            if isinstance(prog, list) and prog and _is_int(bars) and len(prog) != bars:
                self.add(f"sections.{n}.progression", "bars", f"コードの数({len(prog)})が、この区間の bars({bars})と一致しません")
        form = self.spec.get("form")
        looped, ending = False, False
        bare = set()
        for i, it in enumerate(form if isinstance(form, list) else []):
            name = it.get("section") if isinstance(it, dict) else it
            if isinstance(name, str):
                if name not in sections:
                    self.ref(name, list(sections), f"form[{i}]" + (".section" if isinstance(it, dict) else ""), "区間")
                elif with_prog and name not in with_prog and isinstance(sections[name], dict) and name not in bare:
                    bare.add(name)
                    self.add(f"sections.{name}", "missing", "progression がありません(ほかの区間には書かれています)")
            once, end = (it.get("once") is True, it.get("ending") is True) if isinstance(it, dict) else (False, False)
            if once and end:
                self.add(f"form[{i}]", "form", "once と ending は同時に使えません")
            elif once and (looped or ending):
                self.add(f"form[{i}].once", "form", "once(1回だけのイントロ)は form の先頭に続けて置いてください")
            elif not end and ending:
                self.add(f"form[{i}]", "form", "ending(アウトロ)の後には、ending 以外の区間を置けません")
            looped = looped or not (once or end)
            ending = ending or end
        if isinstance(form, list) and form and not looped:
            self.add("form", "form", "ループする区間がありません(once・ending 以外の区間を1つ以上入れてください)")

    def has_progression(self):
        if self.kind == "form":
            secs = self.spec.get("sections")
            return any(isinstance(s, dict) and s.get("progression") for s in secs.values()) if isinstance(secs, dict) else True
        return bool(self.spec.get("progression"))

    def track(self, i, tr, names, sections):
        at = f"tracks[{i}]"
        inst = tr.get("instrument")
        inst = inst if isinstance(inst, str) else None
        bpb = self.spec.get("beats_per_bar", 4)
        if inst in PERC:
            keys = ("pattern_steps", "notes", "section_steps", "section_notes")
            how = "pattern_steps(例 \"x...x...x...x...\")か notes"
        else:
            keys = ("source", "notes", "section_notes", "scatter", "mirror")
            how = "source: \"progression\"、notes、scatter、mirror のどれか"
        if self.kind == "form":
            how += "(区間ごとなら section_notes" + ("・section_steps)" if inst in PERC else ")")
        if (inst in PERC or inst in TONAL) and not any(tr.get(k) not in (None, [], {}, "") for k in keys):
            more = "style を書くときは source: \"progression\" も要ります。" if "style" in tr and inst in TONAL else ""
            self.add(at, "silent", f"音が1つも書かれていません。{more}{how}を書いてください")
        if tr.get("source") == "progression" and inst not in PERC:
            if not self.has_progression():
                self.add(f"{at}.source", "missing", "source: \"progression\" ですが、曲に progression がありません")
            style = tr.get("style", "sustain")
            if style in ("hits", "root", "arp") and "pattern" not in tr:
                self.add(at, "missing", f"style: \"{style}\" には pattern(例 [[0, 1, 0.8], [2, 1, 0.6]])が必要です")
            for j, h in enumerate(tr["pattern"] if isinstance(tr.get("pattern"), list) else []):
                if isinstance(h, list) and h and _is_num(h[0]) and _is_num(bpb) and h[0] >= bpb:
                    self.add(f"{at}.pattern[{j}]", "timing", f"拍 {h[0]:g} が1小節({bpb:g} 拍)を超えています(小節内の拍を 0 から数えます)", "warning")
        by = tr["duck"].get("by") if isinstance(tr.get("duck"), dict) else None
        if isinstance(by, str) and by not in names:
            self.ref(by, names, f"{at}.duck.by", "トラック")
        if self.kind == "form":
            known = list(sections)
            self.refs(tr.get("play_in"), known, f"{at}.play_in", "区間")
            for key in ("section_notes", "section_steps"):
                for n, notes in (tr[key].items() if isinstance(tr.get(key), dict) else ()):
                    if n not in sections:
                        self.ref(n, known, f"{at}.{key}.{n}", "区間")
                    elif key == "section_notes" and isinstance(sections[n], dict):
                        self.beats(notes, sections[n].get("bars"), bpb, f"{at}.{key}.{n}", "この区間", "error")
        else:
            self.beats(tr.get("notes"), self.spec.get("bars"), bpb, f"{at}.notes", "曲", "warning")
            self.bar_range(tr.get("bars"), f"{at}.bars")
        if isinstance(tr.get("scatter"), dict):
            self.scatter(tr["scatter"], f"{at}.scatter", names)
        if isinstance(tr.get("mirror"), dict):
            self.mirror(tr["mirror"], f"{at}.mirror", names, sections)

    def beats(self, notes, bars, bpb, path, what, level):
        if not (_is_int(bars) and _is_num(bpb)):
            return
        for j, n in enumerate(notes if isinstance(notes, list) else []):
            if isinstance(n, list) and n and _is_num(n[0]) and n[0] >= bars * bpb:
                self.add(f"{path}[{j}]", "timing", f"開始拍 {n[0]:g} が{what}の長さ({bars * bpb:g} 拍)を超えているので鳴りません", level)

    def bar_range(self, b, path, total=None, what="曲"):
        if not isinstance(b, list) or not b:
            return
        many = isinstance(b[0], list)
        total = self.spec.get("bars") if total is None else total
        for j, r in enumerate(b if many else [b]):
            if not (isinstance(r, list) and len(r) == 2 and all(_is_int(x) for x in r)):
                continue
            at = f"{path}[{j}]" if many else path
            if r[0] > r[1]:
                self.add(at, "bars", f"開始小節({r[0]})が終了小節({r[1]})より後です")
            elif _is_int(total) and r[1] > total:
                self.add(at, "bars", f"小節 {r[1]} は{what}の長さ({total} 小節)を超えています", "warning")

    def scatter(self, sc, at, names):
        if "scale" not in sc and not self.has_progression():
            self.add(at, "missing", "和音の進行(progression)が無い曲では、scale(例 \"C major\")を書いてください。音階: " + ", ".join(sorted(SCATTER_SCALES)))
        n = sc.get("notes")
        if isinstance(n, list) and len(n) == 2 and all(_is_int(x) for x in n) and n[0] > n[1]:
            self.add(f"{at}.notes", "range", f"[最小, 最大] の順に書いてください(今の値: {n})")
        r = sc.get("range")
        if isinstance(r, list) and len(r) == 2:
            try:
                if note_to_midi(r[0]) >= note_to_midi(r[1]):
                    self.add(f"{at}.range", "range", f"[低い音, 高い音] の順に書いてください(今の値: {_show(r)})")
            except (ValueError, AttributeError):
                pass  # 音名の誤りは形の検査で出ている
        avoid = sc.get("avoid")
        if isinstance(avoid, str):
            if avoid not in names:
                self.ref(avoid, names, f"{at}.avoid", "トラック")
        else:
            self.refs(avoid, names, f"{at}.avoid", "トラック")

    def mirror(self, mi, at, names, sections):
        of = mi.get("of")
        if isinstance(of, str):
            src = next((t for i, t in self.items("tracks") if t.get("name", f"track{i}") == of), None)
            if src is None:
                self.ref(of, names, f"{at}.of", "トラック")
            elif "mirror" in src:
                self.add(f"{at}.of", "reference", f"「{of}」も mirror のトラックです。元の旋律のトラックを書いてください")
            elif not any(src.get(k) for k in ("notes", "section_notes")) or src.get("instrument") in PERC:
                self.add(f"{at}.of", "reference", f"「{of}」には旋律がありません。notes か section_notes を持つ、音程のある楽器のトラックを書いてください")
        if mi.get("flip", "scale") == "scale" and "scale" not in mi and not key_scale(self.spec.get("key")):
            self.add(at, "missing", "折り返す音階が分かりません。scale(例 \"C major\")を書くか、曲の key を同じ形で書いてください。音階: " + ", ".join(sorted(SCATTER_SCALES)))
        only = mi.get("only")
        if self.kind != "form":
            self.bar_range(only, f"{at}.only")
            return
        for n, b in (only.items() if isinstance(only, dict) else ()):
            if n not in sections:
                self.ref(n, list(sections), f"{at}.only.{n}", "区間")
            elif isinstance(sections[n], dict):
                self.bar_range(b, f"{at}.only.{n}", sections[n].get("bars"), "区間")

    def sfx(self):
        spec = self.spec
        if not spec.get("events") and not spec.get("textures"):
            self.add("events", "silent", "音がありません。events か textures を1つ以上書いてください")
        dur = spec.get("duration")
        for key in ("events", "textures"):
            for i, ev in self.items(key):
                if _is_num(dur) and _is_num(ev.get("at")) and ev["at"] >= dur > 0:
                    self.add(f"{key}[{i}].at", "timing", f"開始 {ev['at']:g} 秒が duration({dur:g} 秒)を超えているので鳴りません", "warning")
        for i, ev in self.items("events"):
            inst, params = ev.get("instrument"), ev.get("params", {})
            if _is_num(ev.get("pitch")) and isinstance(inst, str) and inst in PERC and isinstance(params, dict) \
                    and "pitch" in INSTRUMENT_PARAMS[inst] and "pitch" not in params:
                self.add(f"events[{i}].pitch", "ignored", f"{inst} では pitch は使われず、既定の高さで鳴ります。高さは params の pitch(Hz)に書いてください", "warning")

    def bubbles(self):
        for i, tx in self.items("textures"):
            p = tx["params"].get("pitch") if tx.get("type") == "bubbles" and isinstance(tx.get("params"), dict) else None
            if isinstance(p, list) and len(p) == 2 and all(_is_num(x) for x in p) and p[0] >= p[1]:
                self.add(f"textures[{i}].params.pitch", "range", f"[低, 高] の順に書いてください(今の値: {p})")

    # ------------------------------------------------------------ 3. 合成の手前まで進めて確かめる
    def dry_run(self):
        try:
            if self.kind == "sfx":
                from .engine import validate_sfx
                return validate_sfx(self.spec)
            validate(self.spec)
            flat = expand(self.spec)
            heard = {}
            for tr in flat["tracks"]:
                nm = tr.get("_scatter_of", tr.get("name"))
                if nm is not None and not tr.get("mute"):
                    heard[nm] = heard.get(nm, False) or bool(track_events(flat, tr))
        except Exception as e:  # ここで落ちる指示書は合成もできない
            return self.add("", "engine", str(e) or type(e).__name__)
        for i, tr in self.items("tracks"):
            if heard.get(tr.get("name")) is False:
                self.add(f"tracks[{i}]", "silent", "音符はありますが、曲の中で1つも鳴りません(bars・play_in・form の mute / only と、音符の位置を確かめてください)", "warning")


def _kind(spec):
    if spec.get("type") == "sfx" or ("type" not in spec and "bpm" not in spec and "tracks" not in spec
                                     and ("events" in spec or "duration" in spec)):
        return "sfx"
    return "form" if "form" in spec or "sections" in spec else "song"


def _collapse(found):
    """同じ配列の中で同じ誤りが続くとき、先頭の数件だけ残して件数を書く"""
    out, groups = [], {}
    for p in found:
        head, *rest = re.split(r"(?<=\])", p["path"], maxsplit=1)
        key = (p["code"], p["level"], head, re.sub(r"\[\d+\]", "[]", "".join(rest)))
        g = groups.setdefault(key, [])
        g.append(p)
        if len(g) <= SHOW_SAME or not rest or not rest[0]:
            out.append(p)
        else:
            last = g[SHOW_SAME - 1]
            last["more"] = last.get("more", 0) + 1
    return out


def check(spec):
    """指示書を調べ、見つけた問題を全部返す(無ければ空の配列)。指示書は変えない。
    1件は {"level": "error" | "warning", "path": "tracks[1].volum", "code": 種類, "message": 直し方, "name": パート名(あれば),
    "more": 同じ誤りの残りの件数(あれば)}。error は合成できないか、書いたとおりに鳴らないもの"""
    if not isinstance(spec, dict):
        return [{"level": "error", "path": "", "code": "type", "message": f"指示書は {{...}} の形で書いてください(今の値: {_show(spec)})"}]
    kind = _kind(spec)
    c = _Checker(spec, kind)
    root = _schema(kind)
    if kind != "sfx" and "type" in spec:
        c.add("type", "value", f"{_show(spec['type'])} は使えません。書けるのは \"sfx\"(効果音)だけです。ループ曲なら type を書かないでください")
        c._object(root, {k: v for k, v in spec.items() if k != "type"}, "")
    else:
        c._object(root, spec, "")
    c.relations()
    c.bubbles()
    if not any(p["level"] == "error" for p in c.found):
        c.dry_run()
    return _collapse(c.found)


def check_text(text):
    """JSON の文字列(ファイルの中身・LLM の出力)を調べる。JSON として読めないときも、場所つきの問題として返す"""
    try:
        spec = json.loads(text)
    except json.JSONDecodeError as e:
        line = text.splitlines()[e.lineno - 1].strip() if text.strip() else ""
        return [{"level": "error", "path": f"{e.lineno}行{e.colno}文字目", "code": "json",
                 "message": f"JSON として読めません: {e.msg}(この行: {_show(line)})"}]
    except RecursionError:
        return [{"level": "error", "path": "", "code": "json", "message": "JSON の入れ子が深すぎます"}]
    return check(spec)


def format_problems(problems):
    """1件1行の文章にする(エラーが先)"""
    lines = []
    for p in sorted(problems, key=lambda p: p["level"] != "error"):
        who = f"({p['name']})" if p.get("name") else ""
        more = f"(同じ誤りがほかに {p['more']} 件)" if p.get("more") else ""
        lines.append(f"{'エラー' if p['level'] == 'error' else '注意'} {p['path'] or '全体'}{who}: {p['message']}{more}")
    return "\n".join(lines)
