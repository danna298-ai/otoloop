"""
otoloop render <指示書.json> [--out DIR] [--format wav,ogg] [--loops N] [--solo TRACK]
otoloop example [保存先.json] [--from 見本名]   # 見本の指示書をコピー(--list で一覧)
otoloop guide                   # 指示書の書き方(AIエージェント向け)を表示
otoloop validate <指示書.json>  # 書き間違いを場所つきでまとめて出す(音は作らない)
otoloop schema [--kind song]    # 指示書の JSON Schema を出す
"""
import argparse
import os
import shutil
import sys

from .engine import load_spec
from .io import render_file, example_path, list_examples, guide_text


def _validate(paths, as_json):
    """指示書を調べて結果を出し、終了コードを返す(エラーがあれば 1。注意だけなら 0)"""
    import json as _json
    from .check import check_text, format_problems
    results = []
    for path in paths:
        try:
            if path == "-":
                data = sys.stdin.buffer.read()
            else:
                with open(path, "rb") as f:
                    data = f.read()
            problems = check_text(data.decode("utf-8"))
        except (OSError, UnicodeDecodeError) as e:
            why = "UTF-8 で保存してください" if isinstance(e, UnicodeDecodeError) else e.strerror
            problems = [{"level": "error", "path": "", "code": "file", "message": f"ファイルを読めません: {why}"}]
        errors = sum(p["level"] == "error" for p in problems)
        results.append({"spec": path, "ok": errors == 0, "problems": problems})
        if not as_json:
            head = "問題ありません" if not problems else f"エラー {errors} 件・注意 {len(problems) - errors} 件"
            print(f"{path}: {head}")
            for line in format_problems(problems).splitlines():
                print(f"  {line}")
    ok = all(r["ok"] for r in results)
    if as_json:
        print(_json.dumps({"ok": ok, "results": results}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


def main(argv=None):
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    ap = argparse.ArgumentParser(prog="otoloop", description="JSONの指示書からループBGMを合成する")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("render", help="指示書を音にする")
    r.add_argument("spec")
    r.add_argument("--out", default="out")
    r.add_argument("--format", default="wav,ogg", help="カンマ区切り: wav,ogg,mp3,mid")
    r.add_argument("--loops", type=int, default=0, help="試聴用に何周つなぐか(0なら作らない)")
    r.add_argument("--solo", default=None, help="このトラック名だけ鳴らす")
    r.add_argument("--name", default=None, help="出力ファイル名の先頭(既定は指示書のファイル名)")
    r.add_argument("--seam", action="store_true", help="末尾5秒→先頭5秒をつないだ確認用WAVも出す")
    r.add_argument("--stems", action="store_true", help="パートごとのループ音源と stems.json も書き出す(ゲーム内で重ねる用)")
    r.add_argument("--lock-gain", action="store_true", help="今の全体音量を指示書の master.gain_db に書き込んで固定する")

    e = sub.add_parser("example", help="見本の指示書をコピーする")
    e.add_argument("dest", nargs="?", default=None)
    e.add_argument("--from", dest="src", default="chill_ambient_01", help="コピー元の見本名")
    e.add_argument("--list", action="store_true", help="見本の一覧を表示")

    sub.add_parser("guide", help="指示書の書き方を表示する")

    c = sub.add_parser("validate", help="指示書の書き間違いを、場所つきでまとめて出す(音は作らない)")
    c.add_argument("specs", nargs="+", metavar="spec", help="指示書(.json)。- なら標準入力から読む")
    c.add_argument("--json", action="store_true", help="JSONで出力する(LLM に直させるときなど)")

    j = sub.add_parser("schema", help="指示書の JSON Schema を出す(エディタの補完、LLM の出力の形を縛る用途)")
    j.add_argument("--kind", default="all", choices=["song", "form", "sfx", "all"],
                   help="song: ループ曲 / form: 構成で書いた長い曲 / sfx: 効果音 / all: どれでも(既定)")
    j.add_argument("--llm", action="store_true", help="LLM の出力を縛る用の版(題名・和音・音量なども必須にする。--kind で1種類を選ぶ)")
    j.add_argument("-o", "--output", default=None, help="保存先(既定: 画面に出す)")

    v = sub.add_parser("variant", help="雰囲気違いの指示書を作る(夜版・緊迫版など)")
    v.add_argument("spec", nargs="?", default=None)
    v.add_argument("--preset", default=None, help="night / tense / calm / chip / title")
    v.add_argument("--transpose", type=int, default=0, help="移調(半音)")
    v.add_argument("--tempo", type=float, default=None, help="テンポの倍率(例 0.9)")
    v.add_argument("-o", "--output", default=None, help="保存先(既定: 元の名前_プリセット名.json)")
    v.add_argument("--render", action="store_true", help="作った指示書をそのまま書き出す")
    v.add_argument("--out", default="out", help="--render のときの出力先")
    v.add_argument("--list", action="store_true", help="プリセットの一覧")

    y = sub.add_parser("layers", help="重ねて使う版: パートを3つの層(土台・刻み・旋律)にまとめて書き出す")
    y.add_argument("spec")
    y.add_argument("--out", default="out")
    y.add_argument("--format", default="wav,ogg", help="wav / ogg(カンマ区切り)")
    y.add_argument("--layer", action="append", default=[], metavar="名前=層",
                   help="パートの層を指定する(例 --layer lead=3)。何度でも書ける")

    k = sub.add_parser("pack", help="効果音・BGMの見本をまとめて書き出す(ui / industrial / horror / bgm / all)")
    k.add_argument("pack", nargs="?", default=None)
    k.add_argument("--out", default="out")
    k.add_argument("--format", default="ogg", help="カンマ区切り: wav,ogg,mp3")
    k.add_argument("--list", action="store_true", help="パックと中身の一覧")

    w = sub.add_parser("preview", help="パートごとにミュート・ソロできる試聴画面(HTML 1ファイル)を作る")
    w.add_argument("spec")
    w.add_argument("--compare", default=None, help="比べる指示書(修正前など)。A/B で切り替えられる")
    w.add_argument("-o", "--output", default=None, help="保存先(既定: 指示書と同じ名前の .html)")

    h = sub.add_parser("hum", help="鼻歌などの録音からメロディ(notes)を起こす")
    h.add_argument("audio", help="録音ファイル(.wav。ffmpeg があれば .m4a / .mp3 / .ogg なども)")
    h.add_argument("--bpm", type=float, required=True, help="歌ったテンポ")
    h.add_argument("--grid", type=float, default=0.5, help="音符をそろえる細かさ(拍)。0.5=8分、0.25=16分")
    h.add_argument("--key", default=None, help="音階に合わせる(例: \"C major\" / \"A minor\" / \"D pentatonic\")")
    h.add_argument("--octave", type=int, default=0, help="オクターブ移動(鼻歌は低くなりがちなので +1 など)")
    h.add_argument("--into", default=None, help="この指示書のトラックに書き込む")
    h.add_argument("--track", default="melody", help="--into で書き込むトラック名(無ければ作る)")
    h.add_argument("--instrument", default="bell", help="新しくトラックを作るときの楽器")
    h.add_argument("--at", type=float, default=0.0, help="--into で書き込む開始拍")
    h.add_argument("-o", "--output", default=None, help="notes を JSON で保存する先")

    z = sub.add_parser("analyze", help="指示書(または書き出した音声)を点検してレポートを出す")
    z.add_argument("target_file", help="指示書(.json)か音声ファイル(.wav/.ogg/.mp3)")
    z.add_argument("--target", default="portable", help="ラウドネスの目安: mobile(-16) / portable(-18) / console(-24) / 数値")
    z.add_argument("--json", action="store_true", help="JSONで出力する")
    z.add_argument("--sfx", action="store_true", help="音声ファイルを効果音(ループしない)として点検する")

    b = sub.add_parser("brief", help="曲のお題(テンポ・拍子・音階・編成など)を乱数で引く。直近の曲と似ないように")
    b.add_argument("--avoid", nargs="*", default=[], help="似せたくない指示書(直近の曲など)")
    b.add_argument("--seed", type=int, default=None, help="同じお題を再現したいときの乱数の種")
    b.add_argument("--json", action="store_true", help="JSONで出力する")

    s = sub.add_parser("similar", help="指示書の特徴を出し、ほかの指示書との似ている度(0〜1)を測る")
    s.add_argument("spec", help="調べる指示書")
    s.add_argument("others", nargs="*", help="比べる指示書(直近の曲など)")
    s.add_argument("--json", action="store_true", help="JSONで出力する")

    m = sub.add_parser("match", help="参考の音と指示書の音を比べ、近づける直し方を出す(参考の音は測るだけ)")
    m.add_argument("reference", help="参考の音(WAV。ffmpeg があれば OGG・MP3 なども)")
    m.add_argument("spec", help="近づけたい指示書")
    m.add_argument("--json", action="store_true", help="JSONで出力する")

    a = ap.parse_args(argv)
    if a.cmd == "render":
        files, sec, info = render_file(a.spec, a.out, a.format.split(","), a.loops, a.solo, a.name,
                                       seam=a.seam, lock_gain=a.lock_gain, stems=a.stems)
        if load_spec(a.spec).get("type") == "sfx":
            print(f"長さ {sec:.1f}秒")
        elif info.get("loop_start"):
            ls, ll = info["loop_start"], info["loop_length"]
            print(f"全体 {sec:.1f}秒(イントロ {ls / 44100:.2f}秒 → ループ {ll / 44100:.2f}秒)  ループ位置: LOOPSTART={ls} LOOPLENGTH={ll}")
        else:
            print(f"ループ長 {sec:.1f}秒")
        for f in files:
            print(f"  {f}")
        if info:
            print(f"ピーク {info['peak_db']} dBFS / 全体音量 gain_db={info['gain_db']}", end="")
            if info.get("locked_now"):
                print("(指示書に書き込んで固定しました)")
            elif info.get("locked"):
                print("(固定済み)")
            else:
                print("(未固定。パートを修正する前に --lock-gain で固定すると、他のパートの音量が変わりません)")
            if info.get("clipped"):
                print("注意: 音が割れる大きさになったので切りました。master.gain_db を下げてください")
    elif a.cmd == "example":
        if a.list:
            for n in list_examples():
                print(n)
            return
        if a.src not in list_examples():
            sys.exit(f"見本 '{a.src}' はありません。候補: {list_examples()}")
        dest = a.dest or f"{a.src}.json"
        if os.path.exists(dest):
            sys.exit(f"{dest} は既にあります")
        shutil.copy(example_path(a.src), dest)
        print(f"見本 {a.src} を {dest} に作りました")
    elif a.cmd == "validate":
        sys.exit(_validate(a.specs, a.json))
    elif a.cmd == "schema":
        import json as _json
        from .schema import json_schema
        if a.llm and a.kind == "all":
            sys.exit("--llm を使うときは --kind song / form / sfx のどれかを選んでください")
        text = _json.dumps(json_schema(a.kind, llm=a.llm), ensure_ascii=False, indent=None if a.llm else 1)
        if a.output:
            with open(a.output, "w", encoding="utf-8") as f:
                f.write(text + "\n")
            print(f"{a.output} に保存しました")
        else:
            print(text)
    elif a.cmd == "variant":
        import json as _json
        from .variant import make_variant, PRESETS
        if a.list:
            for k, d in PRESETS.items():
                print(f"{k:6s} {d}")
            return
        if not a.spec:
            sys.exit("指示書を指定してください(例: otoloop variant 曲.json --preset night)")
        spec = load_spec(a.spec)
        new, log = make_variant(spec, a.preset, a.transpose, a.tempo)
        base = os.path.splitext(a.spec)[0]
        out_path = a.output or f"{base}_{a.preset or 'variant'}.json"
        with open(out_path, "w", encoding="utf-8") as f:
            _json.dump(new, f, ensure_ascii=False, indent=2)
        print(f"{out_path} を作りました")
        for line in log:
            print(f"  - {line}")
        if a.render:
            files, sec, info = render_file(out_path, a.out, ["wav", "ogg"])
            for f in files:
                print(f"  {f}")
    elif a.cmd == "layers":
        from .layers import write_layers, LAYER_LABELS
        assign = {}
        for item in a.layer:
            nm, _, lv = item.partition("=")
            if not lv.isdigit():
                sys.exit(f"--layer は 名前=層(1〜3)で書いてください: {item}")
            assign[nm] = int(lv)
        spec = load_spec(a.spec)
        name = os.path.splitext(os.path.basename(a.spec))[0]
        files, r = write_layers(spec, a.out, name, tuple(a.format.split(",")), assign)
        for k, parts in r["members"].items():
            if parts:
                print(f"層{k} {LAYER_LABELS[k]}: {', '.join(parts)}")
        for f in files:
            print(f"  {f}")
    elif a.cmd == "pack":
        from .io import PACKS, pack_members, render_pack
        if a.list or not a.pack:
            for key, (desc, _) in PACKS.items():
                print(f"{key}: {desc}")
                print("   " + ", ".join(pack_members(key)))
            return
        files, index = render_pack(a.pack, a.out, a.format.split(","))
        for it in index:
            print(f"  {it['name']:24s} {it['seconds']:6.2f}秒  {it['title']}")
        print(f"{len(index)} 個を {os.path.join(a.out, a.pack)} に書き出しました(一覧: pack.json)")
    elif a.cmd == "preview":
        from .preview import write_preview
        out = a.output or os.path.splitext(a.spec)[0] + "_preview.html"
        cmp_spec = load_spec(a.compare) if a.compare else None
        write_preview(load_spec(a.spec), out, cmp_spec)
        print(f"{out} を作りました(ブラウザで開いてください。Chrome / Edge / Firefox 推奨)")
    elif a.cmd == "hum":
        import json as _json
        from .hum import transcribe, load_audio, insert_into_spec
        notes, info = transcribe(load_audio(a.audio), bpm=a.bpm, grid=a.grid, key=a.key, octave=a.octave)
        if not notes:
            sys.exit("音程のある音が見つかりませんでした(録音の音量や、周りの雑音を確認してください)")
        total = notes[-1][0] + notes[-1][1]
        print(f"{len(notes)} 音 / {total:g} 拍(声のある時間 {info['voiced_ratio']:.0%})")
        for n in notes:
            print(f"  拍 {n[0]:>6g}  長さ {n[1]:>4g}  {n[2]:4s} 強さ {n[3]}")
        if a.output:
            with open(a.output, "w", encoding="utf-8") as f:
                _json.dump(notes, f, ensure_ascii=False)
            print(f"{a.output} に保存しました")
        if a.into:
            spec = load_spec(a.into)
            spec, how = insert_into_spec(spec, notes, a.track, a.instrument, a.at)
            with open(a.into, "w", encoding="utf-8") as f:
                _json.dump(spec, f, ensure_ascii=False, indent=2)
            print(f"{a.into} のトラック「{a.track}」に{'書き込みました' if how == 'replaced' else '追加しました'}")
            from .arrange import expand
            song_bars = expand(spec)["bars"]
            bars_needed = (a.at + total) / spec.get("beats_per_bar", 4)
            if bars_needed > song_bars:
                print(f"注意: メロディが {bars_needed:.1f} 小節分あり、曲の長さ({song_bars} 小節)を超えています")
    elif a.cmd == "analyze":
        import json as _json
        from .analysis import analyze_spec, analyze_file, text_report
        tgt = a.target
        try:
            tgt = float(tgt)
        except ValueError:
            pass
        if a.target_file.lower().endswith(".json"):
            spec = load_spec(a.target_file)
            rep = analyze_spec(spec, tgt)
        else:
            rep = analyze_file(a.target_file, tgt, loop=not a.sfx)
        if a.json:
            print(_json.dumps(rep, ensure_ascii=False, indent=2, default=float))
        else:
            print(text_report(rep, os.path.basename(a.target_file)))
    elif a.cmd == "guide":
        print(guide_text())
    elif a.cmd == "brief":
        import json as _json
        import random as _random
        from .brief import draw_brief, signature
        avoid = [signature(load_spec(p)) for p in a.avoid]
        br = draw_brief(_random.Random(a.seed), avoid=avoid)
        if a.json:
            print(_json.dumps({**br.as_dict(), "nearest": dict(zip(a.avoid, br.nearest))}, ensure_ascii=False, indent=2))
        else:
            print("# お題\n")
            print(br.text())
            if a.avoid:
                print(f"\n直近の曲との似ている度: いちばん近くて {max(br.nearest):.2f}(0.7 以上は似すぎ)")
    elif a.cmd == "match":
        import json as _json
        from .match import match, text_report
        rep = match(a.reference, load_spec(a.spec))
        if a.json:
            print(_json.dumps(rep, ensure_ascii=False, indent=2))
        else:
            print(text_report(rep, os.path.basename(a.reference), os.path.basename(a.spec)))
    elif a.cmd == "similar":
        import json as _json
        from .brief import signature, similarity, describe_similarity, AXES, AXIS_LABEL, TOO_SIMILAR
        me = signature(load_spec(a.spec))
        rows = []
        for p in a.others:
            sig = signature(load_spec(p))
            rows.append({"spec": p, "similarity": similarity(me, sig), "same": describe_similarity(me, sig)})
        rows.sort(key=lambda r: -r["similarity"])
        if a.json:
            print(_json.dumps({"signature": me, "others": rows, "too_similar": TOO_SIMILAR}, ensure_ascii=False, indent=2))
        else:
            print(f"# {os.path.basename(a.spec)} の特徴\n")
            for ax in AXES:
                v = me[ax]
                v = "・".join(v) if isinstance(v, list) else v
                if ax == "scale" and me.get("tonic"):
                    v = f"{v}(主音 {me['tonic']})"
                print(f"- {AXIS_LABEL[ax]}: {v}")
            if rows:
                print("\n## ほかの曲との似ている度(0.7 以上は似すぎ)\n")
                for r in rows:
                    mark = "  ← 似すぎ" if r["similarity"] >= TOO_SIMILAR else ""
                    print(f"- {r['similarity']:.2f} {os.path.basename(r['spec'])}  同じ点: {r['same']}{mark}")


if __name__ == "__main__":
    main()
