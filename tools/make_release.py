"""配布用の音声 zip(CC0)を作る。

    python tools/make_release.py 0.7.0 [--out dist]

dist/otoloop-samples-v0.7.0-ogg.zip と -wav.zip ができる。中身は分類(パック)ごとのフォルダに
見本の音声と指示書(.json)、LICENSE-SAMPLES、README.txt。tools/extras.json に挙げた
雰囲気違いの版(variants/)と重ねて使う版(layers/)も入れる(--no-extras で外す)。BGM・環境音はループ1周ぶんで、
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


def render_variant(args):
    name, preset, fmt, tmp = args
    from otoloop.variant import make_variant
    spec, _ = make_variant(load_spec(example_path(name)), preset)
    label = f"{name}_{preset}"
    sp = os.path.join(tmp, label + ".json")
    with open(sp, "w", encoding="utf-8") as f:
        json.dump(spec, f, ensure_ascii=False, indent=2)
    out = os.path.join(tmp, label)
    r = subprocess.run([sys.executable, "-m", "otoloop", "render", sp, "--out", out, "--format", fmt],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"{label}: {r.stderr[-500:]}")
    files = [f for f in os.listdir(out) if f.endswith("." + fmt)]
    loop = [f for f in files if f.endswith("_loop." + fmt)]
    return label, os.path.join(out, (loop or files)[0]), sp


def render_layers(args):
    name, fmt, tmp = args
    out = os.path.join(tmp, "layers_" + name)
    r = subprocess.run([sys.executable, "-m", "otoloop", "layers", example_path(name), "--out", out, "--format", fmt],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"{name} layers: {r.stderr[-500:]}")
    d = os.path.join(out, f"{name}_layers")
    return name, [os.path.join(d, f) for f in sorted(os.listdir(d))]


EXTRAS_README = """
雰囲気違いの版(variants/)
------------------------
BGM の見本を otoloop variant で作り変えたものです。名前の後ろがプリセット:
night(夜版: 遅く・暗く・響き多め)/ tense(緊迫版: 速く・鋭く・半音上げ)/ calm(静か版: 打楽器なし)/
chip(ファミコン版)。元の曲と同じ旋律なので、昼と夜、平常と緊迫で切り替えて使えます。

重ねて使う版(layers/)
----------------------
曲を3つの層に分けたものです(otoloop layers)。すべて同じ長さで、同時に再生するとぴったり重なります。
1_bed(土台)だけ → 1+2_rhythm(刻み)→ 1+2+3_lead(旋律)と、場面の緊張に合わせて音量を上げ下げしてください。
全部を鳴らすと完成した曲(-18 LUFS)になります。どのパートがどの層かは layers.json にあります。
"""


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
variants/ holds night / tense / calm / chiptune versions of some BGM; layers/ holds BGM split into three
synchronized layers (bed, rhythm, lead) for adaptive music: play them together and fade layers in and out.
"""


def build(ver, fmt, outdir, rendered, variants=None, layers=None):
    base = f"otoloop-samples-v{ver}"
    zpath = os.path.join(outdir, f"{base}-{fmt}.zip")
    counts = {}
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for name, path in sorted(rendered.items()):
            cat = category(name)
            counts[cat] = counts.get(cat, 0) + 1
            z.write(path, f"{base}/{cat}/{name}.{fmt}")
            z.write(example_path(name), f"{base}/{cat}/{name}.json")
        for label, (path, sp) in sorted((variants or {}).items()):
            z.write(path, f"{base}/variants/{label}.{fmt}")
            z.write(sp, f"{base}/variants/{label}.json")
        for name, files in sorted((layers or {}).items()):
            for f in files:
                z.write(f, f"{base}/layers/{name}/{os.path.basename(f)}")
            z.write(example_path(name), f"{base}/layers/{name}/{name}.json")
        z.write(os.path.join(ROOT, "LICENSE-SAMPLES"), f"{base}/LICENSE-SAMPLES.txt")
        folders = "\n".join(f"- {c}/ … {PACKS[c][0]}({counts[c]} 本)" for c in ORDER if c in counts)
        if variants:
            folders += f"\n- variants/ … 雰囲気違いの版({len(variants)} 本)"
            counts["variants"] = len(variants)
        if layers:
            folders += f"\n- layers/ … 重ねて使う版({len(layers)} 曲 × 3 層)"
            counts["layers"] = len(layers)
        text = README.format(ver=ver, n=len(rendered), folders=folders)
        if variants or layers:
            text = text.replace("\n----\n", EXTRAS_README + "\n----\n", 1)
        z.writestr(f"{base}/README.txt", text)
    return zpath, counts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("version")
    ap.add_argument("--out", default=os.path.join(ROOT, "dist"))
    ap.add_argument("--formats", default="ogg,wav")
    ap.add_argument("--no-extras", action="store_true", help="雰囲気違いの版・重ねて使う版を入れない")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    names = list_examples()
    for fmt in a.formats.split(","):
        if fmt == "ogg" and not shutil.which("ffmpeg"):
            print("ffmpeg が無いので OGG は作れません")
            continue
        with tempfile.TemporaryDirectory() as tmp, ProcessPoolExecutor() as ex:
            rendered = dict(ex.map(render_one, [(n, fmt, tmp) for n in names]))
            variants, layers = {}, {}
            if not a.no_extras:
                with open(os.path.join(ROOT, "tools", "extras.json"), encoding="utf-8") as f:
                    ext = json.load(f)
                for label, path, sp in ex.map(render_variant, [(n, p, fmt, tmp) for n, p in ext["variants"]]):
                    variants[label] = (path, sp)
                layers = dict(ex.map(render_layers, [(n, fmt, tmp) for n in ext["layers"]]))
            zpath, counts = build(a.version, fmt, a.out, rendered, variants, layers)
        print(f"{zpath}  {os.path.getsize(zpath) / 1e6:.1f} MB  {json.dumps(counts, ensure_ascii=False)}")


if __name__ == "__main__":
    main()
