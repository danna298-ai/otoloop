"""配布用の音声 zip(CC0)を作る。

    python tools/make_release.py 0.7.0 [--out dist]

dist/otoloop-samples-v0.7.0-ogg.zip と -wav.zip ができる。中身は分類(パック)ごとのフォルダに
見本の音声と指示書(.json)、LICENSE-SAMPLES、README.txt。BGM・環境音はループ1周ぶんで、
ループ位置を WAV(smpl チャンク)と OGG(LOOPSTART/LOOPLENGTH)に書き込んである。
OGG には ffmpeg が必要。
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from concurrent.futures import ProcessPoolExecutor

from otoloop import example_path, list_examples, load_spec
from otoloop.io import PACKS, pack_members

ORDER = ["bgm", "ambience", "horror", "industrial", "ui", "action", "footsteps", "retro", "jingles", "toon", "life"]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def category(name):
    for p in ORDER:
        if name in pack_members(p):
            return p
    return "bgm"


def render_one(args):
    name, fmt, tmp = args
    out = os.path.join(tmp, name)
    r = subprocess.run([sys.executable, "-m", "otoloop", "render", example_path(name), "--out", out, "--format", fmt],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"{name}: {r.stderr[-500:]}")
    files = [f for f in os.listdir(out) if f.endswith("." + fmt)]
    loop = [f for f in files if f.endswith("_loop." + fmt)]
    return name, os.path.join(out, (loop or files)[0])


README = """OtoLoop サンプル音源 v{ver}
====================================

OtoLoop(https://github.com/danna298-ai/otoloop)の見本 {n} 本を書き出した音声です。
すべて CC0 1.0(パブリックドメイン)。クレジット表記なしで、商用のゲームや動画を含めて自由に使えます。
音はすべて OtoLoop の合成で作っていて、外部の録音素材やサンプル音源は使っていません。
見本の指示書と音声は AI(Claude)の補助を受けて作成しました。Steam などでは AI 利用の開示が
求められることがあるので、配信先の規約を確認してください。

フォルダ
--------
{folders}

使い方
------
- BGM・環境音はループ1周ぶんです。そのままループ再生すると継ぎ目なしでつながります。
  ループ位置を WAV(smpl チャンク)と OGG(LOOPSTART / LOOPLENGTH タグ)に書き込んであります。
- 音量の目安: BGM -18 LUFS / 環境音 -20 LUFS / 効果音・ジングル -16 LUFS(ホラー -18、足音 -20)。
  ピークは -1 dBTP 以下。並べてそのまま使えるようにそろえてあります。
- 同じフォルダの .json は、その音の指示書です。OtoLoop で開けば、テンポや楽器を変えて作り直せます
  (otoloop render 名前.json)。

----

OtoLoop sample sounds v{ver} — {n} sounds rendered from the OtoLoop examples.
All files are CC0 1.0 (public domain): use them freely, commercially, without credit.
Loops are one cycle each, with loop points in WAV (smpl) and OGG (LOOPSTART/LOOPLENGTH) metadata.
"""


def build(ver, fmt, outdir, rendered):
    base = f"otoloop-samples-v{ver}"
    zpath = os.path.join(outdir, f"{base}-{fmt}.zip")
    counts = {}
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for name, path in sorted(rendered.items()):
            cat = category(name)
            counts[cat] = counts.get(cat, 0) + 1
            z.write(path, f"{base}/{cat}/{name}.{fmt}")
            z.write(example_path(name), f"{base}/{cat}/{name}.json")
        z.write(os.path.join(ROOT, "LICENSE-SAMPLES"), f"{base}/LICENSE-SAMPLES.txt")
        folders = "\n".join(f"- {c}/ … {PACKS[c][0]}({counts[c]} 本)" for c in ORDER if c in counts)
        z.writestr(f"{base}/README.txt", README.format(ver=ver, n=len(rendered), folders=folders))
    return zpath, counts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("version")
    ap.add_argument("--out", default=os.path.join(ROOT, "dist"))
    ap.add_argument("--formats", default="ogg,wav")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    names = list_examples()
    for fmt in a.formats.split(","):
        if fmt == "ogg" and not shutil.which("ffmpeg"):
            print("ffmpeg が無いので OGG は作れません")
            continue
        with tempfile.TemporaryDirectory() as tmp, ProcessPoolExecutor() as ex:
            rendered = dict(ex.map(render_one, [(n, fmt, tmp) for n in names]))
            zpath, counts = build(a.version, fmt, a.out, rendered)
        print(f"{zpath}  {os.path.getsize(zpath) / 1e6:.1f} MB  {json.dumps(counts, ensure_ascii=False)}")


if __name__ == "__main__":
    main()
