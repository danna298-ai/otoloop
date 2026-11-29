"""
soundflow render <指示書.json> [--out DIR] [--format wav,ogg] [--loops N] [--solo TRACK]
soundflow example [保存先.json] [--from 見本名]   # 見本の指示書をコピー(--list で一覧)
soundflow guide                   # 指示書の書き方(AIエージェント向け)を表示
"""
import argparse
import os
import shutil
import sys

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
    r.add_argument("--lock-gain", action="store_true", help="今の全体音量を指示書の master.gain_db に書き込んで固定する")

    e = sub.add_parser("example", help="見本の指示書をコピーする")
    e.add_argument("dest", nargs="?", default=None)
    e.add_argument("--from", dest="src", default="chill_ambient_01", help="コピー元の見本名")
    e.add_argument("--list", action="store_true", help="見本の一覧を表示")

    sub.add_parser("guide", help="指示書の書き方を表示する")

    a = ap.parse_args(argv)
    if a.cmd == "render":
        files, sec, info = render_file(a.spec, a.out, a.format.split(","), a.loops, a.solo, a.name,
                                       seam=a.seam, lock_gain=a.lock_gain)
        from .engine import load_spec
        kind = "長さ" if load_spec(a.spec).get("type") == "sfx" else "ループ長"
        print(f"{kind} {sec:.1f}秒")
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
    elif a.cmd == "guide":
        print(guide_text())


if __name__ == "__main__":
    main()
