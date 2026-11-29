"""
soundflow render <指示書.json> [--out DIR] [--format wav,ogg] [--loops N] [--solo TRACK]
soundflow example [保存先.json] [--from 見本名]   # 見本の指示書をコピー(--list で一覧)
soundflow guide                   # 指示書の書き方(AIエージェント向け)を表示
"""
import argparse
import os
import shutil
import sys

from .engine import load_spec
from .io import render_file, example_path, list_examples, guide_text


def main(argv=None):
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    ap = argparse.ArgumentParser(prog="soundflow", description="JSONの指示書からループBGMを合成する")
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

    v = sub.add_parser("variant", help="雰囲気違いの指示書を作る(夜版・緊迫版など)")
    v.add_argument("spec", nargs="?", default=None)
    v.add_argument("--preset", default=None, help="night / tense / calm / chip / title")
    v.add_argument("--transpose", type=int, default=0, help="移調(半音)")
    v.add_argument("--tempo", type=float, default=None, help="テンポの倍率(例 0.9)")
    v.add_argument("-o", "--output", default=None, help="保存先(既定: 元の名前_プリセット名.json)")
    v.add_argument("--render", action="store_true", help="作った指示書をそのまま書き出す")
    v.add_argument("--out", default="out", help="--render のときの出力先")
    v.add_argument("--list", action="store_true", help="プリセットの一覧")

    k = sub.add_parser("pack", help="効果音・BGMの見本をまとめて書き出す(ui / industrial / horror / bgm / all)")
    k.add_argument("pack", nargs="?", default=None)
    k.add_argument("--out", default="out")
    k.add_argument("--format", default="ogg", help="カンマ区切り: wav,ogg,mp3")
    k.add_argument("--list", action="store_true", help="パックと中身の一覧")

    z = sub.add_parser("analyze", help="指示書(または書き出した音声)を点検してレポートを出す")
    z.add_argument("target_file", help="指示書(.json)か音声ファイル(.wav/.ogg/.mp3)")
    z.add_argument("--target", default="portable", help="ラウドネスの目安: mobile(-16) / portable(-18) / console(-24) / 数値")
    z.add_argument("--json", action="store_true", help="JSONで出力する")
    z.add_argument("--sfx", action="store_true", help="音声ファイルを効果音(ループしない)として点検する")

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
    elif a.cmd == "variant":
        import json as _json
        from .variant import make_variant, PRESETS
        if a.list:
            for k, d in PRESETS.items():
                print(f"{k:6s} {d}")
            return
        if not a.spec:
            sys.exit("指示書を指定してください(例: soundflow variant 曲.json --preset night)")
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


if __name__ == "__main__":
    main()
