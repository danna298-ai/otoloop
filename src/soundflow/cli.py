"""
soundflow render <指示書.json> [--out DIR] [--format wav,ogg] [--loops N] [--solo TRACK]
soundflow example [保存先.json]   # 見本の指示書をコピー
soundflow guide                   # 指示書の書き方(AIエージェント向け)を表示
"""
import argparse
import os
import shutil
import sys

from .io import render_file, example_path, guide_text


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
    r.add_argument("--format", default="wav,ogg", help="カンマ区切り: wav,ogg,mp3")
    r.add_argument("--loops", type=int, default=0, help="試聴用に何周つなぐか(0なら作らない)")
    r.add_argument("--solo", default=None, help="このトラック名だけ鳴らす")
    r.add_argument("--name", default=None, help="出力ファイル名の先頭(既定は指示書のファイル名)")

    e = sub.add_parser("example", help="見本の指示書をコピーする")
    e.add_argument("dest", nargs="?", default="chill_ambient_01.json")

    sub.add_parser("guide", help="指示書の書き方を表示する")

    a = ap.parse_args(argv)
    if a.cmd == "render":
        files, sec = render_file(a.spec, a.out, a.format.split(","), a.loops, a.solo, a.name)
        print(f"ループ長 {sec:.1f}秒")
        for f in files:
            print(f"  {f}")
    elif a.cmd == "example":
        if os.path.exists(a.dest):
            sys.exit(f"{a.dest} は既にあります")
        shutil.copy(example_path(), a.dest)
        print(f"見本を {a.dest} に作りました")
    elif a.cmd == "guide":
        print(guide_text())


if __name__ == "__main__":
    main()
