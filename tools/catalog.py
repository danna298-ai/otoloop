"""試聴カタログ(GitHub Pages)を作る。

    python tools/catalog.py [--out site] [--only 名前,名前]

見本・雰囲気違いの版・重ねて使う版を書き出し、WebM(Opus 96kbps)にして、1枚の index.html と
catalog.json を out に置く。音は Web Audio で鳴らし、ループ曲は継ぎ目なしで繰り返す。
重ねて使う版は3つの層を同時に鳴らし、層ごとにオン・オフできる。
GitHub Actions(.github/workflows/pages.yml)が main への push のたびに作り直して公開する。
ffmpeg(libopus)が必要。
"""
import argparse
import html
import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_release import ORDER, ROOT, category, render_layers, render_one, render_variant  # noqa: E402
from otoloop import example_path, list_examples, load_spec  # noqa: E402
from otoloop.io import PACKS  # noqa: E402

REPO = "https://github.com/danna298-ai/otoloop"
RAW = "https://raw.githubusercontent.com/danna298-ai/otoloop/main/src/otoloop/examples"


PAD = 0.1  # ループ曲の前後に足す余白(秒)。ブラウザごとに Opus の頭の削り方が数十サンプル違うので、
# 前にループの終わりを、後ろにループの頭を足しておき、ページ側で「終わりから数えた位置」でループする


def padded(src, tmpdir):
    """ループ1周の WAV の前後に、つながる音(終わり PAD 秒・頭 PAD 秒)を足した WAV を作る"""
    from scipy.io import wavfile
    import numpy as np
    sr, x = wavfile.read(src)
    n = int(PAD * sr)
    y = np.concatenate([x[-n:], x, x[:n]])
    dst = os.path.join(tmpdir, "pad_" + os.path.basename(src))
    wavfile.write(dst, sr, y)
    return dst


def encode(src, dst, loop=False):
    tmp = tempfile.mkdtemp() if loop else None
    if loop:
        src = padded(src, tmp)
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-c:a", "libopus", "-b:a", "96k",
                        "-vbr", "off", dst], capture_output=True, text=True)
    if tmp:
        shutil.rmtree(tmp, ignore_errors=True)
    if r.returncode != 0:
        raise RuntimeError(f"{src}: {r.stderr[-400:]}")
    return dst


def wav_seconds(path):
    import wave
    with wave.open(path) as w:
        return w.getnframes() / w.getframerate()


def info(name):
    spec = load_spec(example_path(name))
    return {"title": spec.get("title", name), "mood": spec.get("mood", ""),
            "loop": spec.get("type") != "sfx", "bpm": spec.get("bpm")}


PAGE = """<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>OtoLoop 試聴カタログ</title>
<meta name="description" content="OtoLoop の見本(BGM・環境音・効果音)を試聴できるページ。すべて CC0">
<style>
:root {{ --bg:#f7f6f2; --fg:#1d1d1b; --sub:#6b6a64; --line:#e2e0d8; --acc:#2f6f5e; --card:#fff; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#171715; --fg:#ecebe6; --sub:#a09f98; --line:#2f2e2a; --acc:#7cc4ad; --card:#201f1d; }} }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bg); color:var(--fg); font:15px/1.6 system-ui,-apple-system,"Hiragino Sans","Yu Gothic UI",sans-serif; }}
header {{ padding:32px 20px 12px; max-width:1100px; margin:auto; }}
h1 {{ font-size:26px; margin:0 0 4px; letter-spacing:.02em; }}
header p {{ margin:4px 0; color:var(--sub); }}
a {{ color:var(--acc); }}
nav {{ position:sticky; top:0; background:var(--bg); border-bottom:1px solid var(--line); z-index:2; }}
nav .in {{ max-width:1100px; margin:auto; padding:8px 20px; display:flex; gap:6px; flex-wrap:wrap; align-items:center; }}
nav a {{ text-decoration:none; padding:3px 10px; border:1px solid var(--line); border-radius:999px; font-size:13px; color:var(--fg); }}
nav input {{ margin-left:auto; padding:5px 10px; border:1px solid var(--line); border-radius:8px; background:var(--card); color:var(--fg); min-width:180px; }}
main {{ max-width:1100px; margin:auto; padding:0 20px 60px; }}
section h2 {{ font-size:18px; margin:28px 0 2px; }}
section > p {{ margin:0 0 10px; color:var(--sub); font-size:13px; }}
.grid {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(300px,1fr)); gap:8px; }}
.item {{ background:var(--card); border:1px solid var(--line); border-radius:10px; padding:10px 12px; display:flex; gap:10px; align-items:flex-start; }}
.item.playing {{ border-color:var(--acc); }}
button.play {{ flex:none; width:34px; height:34px; border-radius:50%; border:none; background:var(--acc); color:var(--bg); cursor:pointer; font-size:13px; }}
.meta {{ min-width:0; flex:1; }}
.meta b {{ display:block; font-size:14px; font-weight:600; }}
.meta code {{ font-size:12px; color:var(--sub); }}
.meta .mood {{ font-size:12px; color:var(--sub); margin-top:2px; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }}
.meta .links {{ font-size:12px; margin-top:4px; }}
.layers {{ display:flex; gap:6px; margin-top:6px; flex-wrap:wrap; }}
.layers label {{ font-size:12px; border:1px solid var(--line); border-radius:6px; padding:1px 8px; cursor:pointer; user-select:none; }}
footer {{ max-width:1100px; margin:auto; padding:20px; color:var(--sub); font-size:12px; border-top:1px solid var(--line); }}
.hidden {{ display:none !important; }}
#err {{ color:#c0392b; }}
</style>
</head>
<body>
<header>
<h1>OtoLoop 試聴カタログ</h1>
<p>AI が書いた指示書(JSON)から作った BGM・環境音・効果音 {count} 本と、雰囲気違いの版・重ねて使う版。すべて <b>CC0</b>(クレジット不要・商用可)。外部の録音素材は使っていません。</p>
<p>まとめてダウンロード: <a href="{repo}/releases/latest">最新のリリース</a>(OGG / WAV。ループ位置入り)・ 作り方: <a href="{repo}">GitHub</a></p>
<p id="err"></p>
</header>
<nav><div class="in">{nav}<input id="q" type="search" placeholder="名前・雰囲気で絞り込む"></div></nav>
<main>
{sections}
</main>
<footer>ループ曲はページ上で継ぎ目なしに繰り返し再生されます。試聴用に圧縮しています(Opus 96kbps)。配布ファイルは非圧縮の WAV と OGG です。
見本の指示書と音声は AI(Claude)の補助を受けて作成しました。 生成日 {date}</footer>
<script>
const CAT = {catalog};
let ctx = null, current = null;
const cache = new Map();
function audio() {{ if (!ctx) ctx = new (window.AudioContext || window.webkitAudioContext)(); return ctx; }}
async function load(url) {{
  if (!cache.has(url)) cache.set(url, fetch(url).then(r => r.arrayBuffer()).then(b => audio().decodeAudioData(b)));
  return cache.get(url);
}}
function stop() {{
  if (!current) return;
  for (const s of current.sources) {{ try {{ s.stop(); }} catch (e) {{}} }}
  current.el.classList.remove("playing"); current.btn.textContent = "▶"; current = null;
}}
async function play(el) {{
  const btn = el.querySelector("button.play");
  if (current && current.el === el) {{ stop(); return; }}
  stop();
  btn.textContent = "…";
  try {{
    const c = audio(); if (c.state === "suspended") await c.resume();
    const files = el.dataset.files.split(",");
    const bufs = await Promise.all(files.map(load));
    const loop = el.dataset.loop === "1";
    const t = c.currentTime + 0.05;
    const sources = [], gains = [];
    const len = parseFloat(el.dataset.len);
    bufs.forEach((b, i) => {{
      const s = c.createBufferSource(); s.buffer = b; s.loop = loop;
      let offset = 0;
      if (loop) {{
        // 前後に {pad} 秒ずつ余白がある。頭の削られ方はブラウザで違うので、終わりから数えて位置を決める
        s.loopEnd = b.duration - {pad}; s.loopStart = s.loopEnd - len; offset = s.loopStart;
      }}
      const g = c.createGain();
      const box = el.querySelectorAll(".layers input")[i];
      g.gain.value = box && !box.checked ? 0 : 1;
      s.connect(g).connect(c.destination); s.start(t, offset); sources.push(s); gains.push(g);
    }});
    if (!loop) sources[0].onended = () => {{ if (current && current.el === el) stop(); }};
    current = {{ el, btn, sources, gains }};
    el.classList.add("playing"); btn.textContent = "■";
  }} catch (e) {{
    btn.textContent = "▶";
    document.getElementById("err").textContent = "このブラウザでは再生できませんでした。最新の Chrome・Edge・Firefox・Safari でお試しください。";
  }}
}}
document.addEventListener("click", e => {{
  const b = e.target.closest("button.play"); if (b) play(b.closest(".item"));
}});
document.addEventListener("change", e => {{
  const box = e.target.closest(".layers input"); if (!box) return;
  const el = box.closest(".item");
  if (current && current.el === el) {{
    const i = [...el.querySelectorAll(".layers input")].indexOf(box);
    const g = current.gains[i].gain, t = audio().currentTime;
    g.cancelScheduledValues(t); g.setValueAtTime(g.value, t); g.linearRampToValueAtTime(box.checked ? 1 : 0, t + 0.6);
  }}
}});
document.getElementById("q").addEventListener("input", e => {{
  const q = e.target.value.trim().toLowerCase();
  document.querySelectorAll(".item").forEach(it => it.classList.toggle("hidden", q && !it.dataset.text.includes(q)));
  document.querySelectorAll("section").forEach(s => s.classList.toggle("hidden", !s.querySelector(".item:not(.hidden)")));
}});
</script>
</body>
</html>
"""

LAYER_LABEL = {"1_bed": "1 土台", "2_rhythm": "2 刻み", "3_lead": "3 旋律"}


def item_html(e):
    esc = html.escape
    text = esc(f"{e['name']} {e['title']} {e['mood']}".lower(), quote=True)
    layers = ""
    if e.get("layers"):
        layers = '<div class="layers">' + "".join(
            f'<label><input type="checkbox" checked> {esc(LAYER_LABEL.get(l, l))}</label>' for l in e["layers"]) + "</div>"
    sec = f" · {e['seconds']:.1f}秒" if e.get("seconds") else ""
    links = f'<a href="{RAW}/{esc(e["spec"])}.json">指示書</a>'
    return (f'<div class="item" data-files="{esc(",".join(e["files"]))}" data-loop="{1 if e["loop"] else 0}" data-len="{e.get("seconds", 0):.6f}" data-text="{text}">'
            f'<button class="play" aria-label="再生">▶</button><div class="meta"><b>{esc(e["title"])}</b>'
            f'<code>{esc(e["name"])}</code>{esc(sec)}<div class="mood">{esc(e["mood"])}</div>{layers}'
            f'<div class="links">{links}</div></div></div>')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "site"))
    ap.add_argument("--only", default=None, help="試しに一部だけ作る(カンマ区切りの名前)")
    a = ap.parse_args()
    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg が必要です")
    names = a.only.split(",") if a.only else list_examples()
    with open(os.path.join(ROOT, "tools", "extras.json"), encoding="utf-8") as f:
        ext = json.load(f)
    variants = [v for v in ext["variants"] if not a.only or v[0] in names]
    layer_names = [n for n in ext["layers"] if not a.only or n in names]
    snd = os.path.join(a.out, "sounds")
    os.makedirs(snd, exist_ok=True)
    entries = {}
    with tempfile.TemporaryDirectory() as tmp, ProcessPoolExecutor() as ex:
        rendered = dict(ex.map(render_one, [(n, "wav", tmp) for n in names]))
        vr = list(ex.map(render_variant, [(n, p, "wav", tmp) for n, p in variants]))
        lr = dict(ex.map(render_layers, [(n, "wav", tmp) for n in layer_names]))
        jobs, meta = [], {}
        for n, path in rendered.items():
            dst = os.path.join(snd, f"{n}.webm")
            jobs.append((path, dst, info(n)["loop"]))
            meta[n] = dict(info(n), name=n, spec=n, cat=category(n), files=[f"sounds/{n}.webm"], seconds=wav_seconds(path))
        for (n, p), (label, path, sp) in zip(variants, vr):
            dst = os.path.join(snd, f"{label}.webm")
            jobs.append((path, dst, True))
            i = info(n)
            meta[label] = dict(i, name=label, spec=n, cat="variants", title=f"{i['title']} [{p}]", files=[f"sounds/{label}.webm"],
                               seconds=wav_seconds(path))
        for n, files in lr.items():
            wavs = [f for f in files if f.endswith(".wav")]
            outs = []
            for w in wavs:
                stem = os.path.splitext(os.path.basename(w))[0]
                jobs.append((w, os.path.join(snd, f"{stem}.webm"), True))
                outs.append(f"sounds/{stem}.webm")
            i = info(n)
            meta[f"{n}_layers"] = dict(i, name=f"{n}_layers", spec=n, cat="layers", files=outs, seconds=wav_seconds(wavs[0]),
                                       layers=[os.path.splitext(os.path.basename(w))[0][len(n) + 1:] for w in wavs])
        list(ex.map(encode, *zip(*jobs)))
        entries = meta
    groups = [(c, PACKS[c][0]) for c in ORDER] + [
        ("variants", "雰囲気違いの版(otoloop variant。night 夜版 / tense 緊迫版 / calm 静か版 / chip ファミコン版)"),
        ("layers", "重ねて使う版(otoloop layers。3つの層を同時に鳴らし、チェックで層を抜き差しできる)")]
    nav, sections = [], []
    for c, desc in groups:
        items = sorted((e for e in entries.values() if e["cat"] == c), key=lambda e: e["name"])
        if not items:
            continue
        title = desc.split("(")[0]
        nav.append(f'<a href="#{c}">{html.escape(title)}</a>')
        sections.append(f'<section id="{c}"><h2>{html.escape(title)} <small>({len(items)})</small></h2>'
                        f'<p>{html.escape(desc)}</p><div class="grid">' + "".join(item_html(e) for e in items) + "</div></section>")
    import datetime
    page = PAGE.format(count=len(rendered), repo=REPO, nav="".join(nav), sections="\n".join(sections),
                       date=datetime.date.today().isoformat(), pad=PAD,
                       catalog=json.dumps({k: {"files": v["files"], "loop": v["loop"]} for k, v in entries.items()}))
    with open(os.path.join(a.out, "index.html"), "w", encoding="utf-8") as f:
        f.write(page)
    with open(os.path.join(a.out, "catalog.json"), "w", encoding="utf-8") as f:
        json.dump(sorted(entries.values(), key=lambda e: (e["cat"], e["name"])), f, ensure_ascii=False, indent=1)
    open(os.path.join(a.out, ".nojekyll"), "w").close()
    total = sum(os.path.getsize(os.path.join(snd, x)) for x in os.listdir(snd))
    print(f"{a.out}: {len(entries)} 項目、音声 {total / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
