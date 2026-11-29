"""試聴画面: パートごとの音を埋め込んだ1ファイルのHTMLを作る。

ブラウザで開くと、ループ再生しながらパートごとにミュート・ソロ・音量を変えられる。
--compare で別の指示書(修正前/修正後など)を渡すと、A/B を同じ再生位置のまま切り替えられる。
"""
import base64
import html
import json
import os
import shutil
import subprocess
import tempfile

import numpy as np
from scipy.io import wavfile

from .engine import SR, render_full, render_sfx


def _encode(audio):
    """音を埋め込み用の data URL にする(ffmpeg があれば OGG、なければ WAV)"""
    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
    fd, wav = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    wavfile.write(wav, SR, pcm)
    ff = shutil.which("ffmpeg")
    try:
        if ff:
            ogg = wav[:-4] + ".ogg"
            subprocess.run([ff, "-y", "-loglevel", "error", "-i", wav, "-c:a", "libvorbis", "-q:a", "4", ogg], check=True)
            data, mime = open(ogg, "rb").read(), "audio/ogg"
            os.remove(ogg)
        else:
            data, mime = open(wav, "rb").read(), "audio/wav"
    finally:
        os.remove(wav)
    return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")


def _render(spec):
    if spec.get("type") == "sfx":
        a = render_sfx(spec)
        return {"audio": a, "stems": {"mix": a}, "loop_start": 0, "loop_length": len(a), "sfx": True}
    r = render_full(spec, stems=True)
    r["sfx"] = False
    return r


def build_preview(spec, compare_spec=None, title=None):
    """試聴画面の HTML 文字列を返す"""
    r = _render(spec)
    data = {
        "title": title or spec.get("title", "soundflow"),
        "sfx": r["sfx"],
        "bpm": spec.get("bpm"),
        "beatsPerBar": spec.get("beats_per_bar", 4),
        "loopStart": r["loop_start"] / SR,
        "loopEnd": (r["loop_start"] + r["loop_length"]) / SR,
        "stems": [{"name": k, "url": _encode(v)} for k, v in r["stems"].items()],
        "mixA": None, "mixB": None,
        "labelA": spec.get("title", "A"), "labelB": None,
    }
    if compare_spec is not None:
        rb = _render(compare_spec)
        data["mixB"] = _encode(rb["audio"])
        data["labelB"] = compare_spec.get("title", "B")
        data["loopStartB"] = rb["loop_start"] / SR
        data["loopEndB"] = (rb["loop_start"] + rb["loop_length"]) / SR
    return TEMPLATE.replace("__TITLE__", html.escape(data["title"])).replace("__DATA__", json.dumps(data, ensure_ascii=False))


def write_preview(spec, path, compare_spec=None):
    with open(path, "w", encoding="utf-8") as f:
        f.write(build_preview(spec, compare_spec))
    return path


TEMPLATE = r"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  :root { --bg:#f6f5f2; --panel:#ffffff; --ink:#1d1d1b; --sub:#6b6b66; --line:#e4e2dc; --accent:#2f6f5e; --warn:#b4532a; --track:#ecebe6; }
  @media (prefers-color-scheme: dark) {
    :root { --bg:#141413; --panel:#1d1d1b; --ink:#ecebe6; --sub:#9c9b95; --line:#2c2c29; --accent:#6fb8a2; --warn:#e08a62; --track:#2a2a27; }
  }
  * { box-sizing: border-box; }
  body { margin:0; background:var(--bg); color:var(--ink); font:14px/1.5 system-ui, -apple-system, "Segoe UI", "Hiragino Sans", "Yu Gothic UI", sans-serif; }
  main { max-width: 860px; margin: 0 auto; padding: 28px 20px 60px; }
  h1 { font-size: 20px; margin: 0 0 4px; font-weight: 650; }
  .meta { color: var(--sub); font-size: 13px; margin-bottom: 20px; }
  .bar { display:flex; gap:10px; align-items:center; flex-wrap:wrap; background:var(--panel); border:1px solid var(--line); border-radius:12px; padding:12px 14px; }
  button { font:inherit; border:1px solid var(--line); background:var(--panel); color:var(--ink); border-radius:8px; padding:6px 12px; cursor:pointer; }
  button:hover { border-color: var(--sub); }
  button.primary { background: var(--accent); color: #fff; border-color: var(--accent); min-width: 92px; }
  button.on { background: var(--ink); color: var(--bg); border-color: var(--ink); }
  button.mute.on { background: var(--warn); border-color: var(--warn); color:#fff; }
  .pos { flex:1; min-width: 200px; }
  .timeline { position:relative; height: 10px; background: var(--track); border-radius: 5px; overflow:hidden; cursor:pointer; }
  .timeline .intro { position:absolute; top:0; bottom:0; left:0; background: repeating-linear-gradient(45deg, transparent 0 4px, rgba(127,127,127,.25) 4px 8px); }
  .timeline .head { position:absolute; top:0; bottom:0; width:2px; background: var(--accent); }
  .postext { display:flex; justify-content:space-between; color:var(--sub); font-size:12px; margin-top:4px; font-variant-numeric: tabular-nums; }
  .ab { display:flex; gap:6px; align-items:center; }
  .ab .lbl { color: var(--sub); font-size: 12px; }
  table { width:100%; border-collapse: collapse; margin-top: 16px; background: var(--panel); border:1px solid var(--line); border-radius: 12px; overflow:hidden; }
  th, td { padding: 8px 12px; text-align:left; border-bottom: 1px solid var(--line); }
  th { font-size: 12px; color: var(--sub); font-weight: 500; }
  tr:last-child td { border-bottom: none; }
  td.name { font-family: ui-monospace, "SF Mono", Consolas, monospace; font-size: 13px; }
  .meter { width: 90px; height: 6px; background: var(--track); border-radius: 3px; overflow: hidden; }
  .meter i { display:block; height:100%; width:0; background: var(--accent); transition: width 60ms linear; }
  input[type=range] { width: 130px; accent-color: var(--accent); }
  .db { color: var(--sub); font-size: 12px; width: 52px; display:inline-block; text-align:right; font-variant-numeric: tabular-nums; }
  .dim td { opacity: .45; }
  tr.sel td.name { color: var(--accent); font-weight: 600; }
  tr.sel td.name::before { content: "▸ "; }
  .hint { color: var(--sub); font-size: 12px; margin-top: 14px; }
  .loading { color: var(--sub); }
</style>
</head>
<body>
<main>
  <h1 id="title"></h1>
  <div class="meta" id="meta"></div>
  <div class="bar">
    <button class="primary" id="play" disabled>読み込み中…</button>
    <div class="pos">
      <div class="timeline" id="tl"><div class="intro" id="introMark"></div><div class="head" id="head"></div></div>
      <div class="postext"><span id="now">0:00.0</span><span id="barbeat"></span><span id="total"></span></div>
    </div>
    <div class="ab" id="abBox" hidden>
      <span class="lbl">比較</span>
      <button id="btnA" class="on">A</button><button id="btnB">B</button>
    </div>
  </div>
  <table id="stems">
    <thead><tr><th>パート</th><th></th><th>音量</th><th>レベル</th></tr></thead>
    <tbody></tbody>
  </table>
  <div class="hint" id="hint">Space: 再生/停止 ・ A / B キーで比較の切り替え ・ M でミュート・S でソロ(行を選んでから)・ タイムラインをクリックで移動</div>
</main>
<script>
const D = __DATA__;
const $ = (id) => document.getElementById(id);
$("title").textContent = D.title;
const fmt = (s) => { const m = Math.floor(s / 60); const r = s - m * 60; return m + ":" + r.toFixed(1).padStart(4, "0"); };
let ctx, master, buffers = [], bufB = null, sources = [], rows = [], playing = false, startedAt = 0, offset = 0, mode = "A", selected = 0;

function meta() {
  const parts = [];
  if (D.bpm) parts.push(D.bpm + " BPM");
  if (!D.sfx) parts.push("ループ " + (D.loopEnd - D.loopStart).toFixed(2) + " 秒" + (D.loopStart > 0 ? "(イントロ " + D.loopStart.toFixed(2) + " 秒)" : ""));
  else parts.push("効果音 " + D.loopEnd.toFixed(2) + " 秒");
  parts.push(D.stems.length + " パート");
  $("meta").textContent = parts.join(" ・ ");
  $("introMark").style.width = (D.loopStart / D.loopEnd * 100) + "%";
  $("total").textContent = fmt(D.loopEnd);
}
meta();

async function decode(url) {
  // data URL を自前で展開する(fetch が使えない環境でも動くように)
  const b64 = url.slice(url.indexOf(",") + 1);
  const bin = atob(b64);
  const arr = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
  return await new Promise((ok, ng) => ctx.decodeAudioData(arr.buffer, ok, ng));
}

async function init() {
  ctx = new (window.AudioContext || window.webkitAudioContext)();
  master = ctx.createGain(); master.connect(ctx.destination);
  const tbody = document.querySelector("#stems tbody");
  try {
    for (const [i, s] of D.stems.entries()) {
      const buf = await decode(s.url);
      buffers.push(buf);
      const gain = ctx.createGain(); const an = ctx.createAnalyser(); an.fftSize = 512;
      gain.connect(an); an.connect(master);
      const tr = document.createElement("tr");
      tr.innerHTML = `<td class="name"></td><td><button class="mute">M</button> <button class="solo">S</button></td>
        <td><input type="range" min="-24" max="6" step="0.5" value="0"> <span class="db">0.0 dB</span></td><td><div class="meter"><i></i></div></td>`;
      tr.querySelector(".name").textContent = s.name;
      tbody.appendChild(tr);
      const row = { tr, gain, an, mute: false, solo: false, db: 0, meter: tr.querySelector(".meter i") };
      tr.querySelector(".mute").onclick = () => { row.mute = !row.mute; refresh(); };
      tr.querySelector(".solo").onclick = () => { row.solo = !row.solo; refresh(); };
      const rg = tr.querySelector("input");
      rg.oninput = () => { row.db = parseFloat(rg.value); tr.querySelector(".db").textContent = row.db.toFixed(1) + " dB"; refresh(); };
      tr.onclick = () => { selected = i; rows.forEach((r, j) => r.tr.classList.toggle("sel", j === i)); };
      rows.push(row);
    }
    if (D.mixB) {
      bufB = await decode(D.mixB);
      $("abBox").hidden = false;
      $("btnA").title = D.labelA; $("btnB").title = D.labelB;
    }
  } catch (e) {
    $("play").textContent = "読み込めません";
    $("hint").textContent = "このブラウザでは音声を読み込めませんでした(OGG 非対応の可能性)。Chrome / Edge / Firefox で開いてください。";
    return;
  }
  $("play").disabled = false; $("play").textContent = "▶ 再生";
  if (rows[0]) rows[0].tr.classList.add("sel");
  refresh();
}

function refresh() {
  const anySolo = rows.some(r => r.solo);
  rows.forEach(r => {
    const audible = mode === "A" && !r.mute && (!anySolo || r.solo);
    r.gain.gain.setTargetAtTime(audible ? Math.pow(10, r.db / 20) : 0, ctx.currentTime, 0.015);
    r.tr.classList.toggle("dim", !audible);
    r.tr.querySelector(".mute").classList.toggle("on", r.mute);
    r.tr.querySelector(".solo").classList.toggle("on", r.solo);
  });
  if (bGain) bGain.gain.setTargetAtTime(mode === "B" ? 1 : 0, ctx.currentTime, 0.015);
  $("btnA").classList.toggle("on", mode === "A"); $("btnB").classList.toggle("on", mode === "B");
}

let bGain = null, bSrc = null;
function start(at) {
  stop(false);
  const when = ctx.currentTime + 0.05;
  sources = buffers.map((buf, i) => {
    const src = ctx.createBufferSource(); src.buffer = buf;
    if (!D.sfx) { src.loop = true; src.loopStart = D.loopStart; src.loopEnd = D.loopEnd; }
    src.connect(rows[i].gain); src.start(when, at); return src;
  });
  if (bufB) {
    if (!bGain) { bGain = ctx.createGain(); bGain.connect(master); }
    bSrc = ctx.createBufferSource(); bSrc.buffer = bufB;
    if (!D.sfx) { bSrc.loop = true; bSrc.loopStart = D.loopStartB; bSrc.loopEnd = D.loopEndB; }
    bSrc.connect(bGain); bSrc.start(when, Math.min(at, bufB.duration - 0.01));
  }
  startedAt = when - at; playing = true; refresh();
  $("play").textContent = "■ 停止";
  if (D.sfx) sources[0].onended = () => { if (playing) stop(true); };
}
function stop(reset) {
  sources.forEach(s => { try { s.stop(); } catch (e) {} }); sources = [];
  if (bSrc) { try { bSrc.stop(); } catch (e) {} bSrc = null; }
  if (playing) offset = position();
  if (reset) offset = 0;
  playing = false; $("play").textContent = "▶ 再生";
}
function position() {
  if (!playing) return offset;
  let t = ctx.currentTime - startedAt;
  if (!D.sfx && t >= D.loopEnd) t = D.loopStart + ((t - D.loopStart) % (D.loopEnd - D.loopStart));
  return Math.max(0, Math.min(t, D.loopEnd));
}

$("play").onclick = async () => {
  if (ctx.state === "suspended") await ctx.resume();
  if (playing) stop(false); else start(offset >= D.loopEnd ? 0 : offset);
};
$("tl").onclick = (e) => {
  const r = $("tl").getBoundingClientRect();
  const t = (e.clientX - r.left) / r.width * D.loopEnd;
  if (playing) start(t); else offset = t;
};
$("btnA").onclick = () => { mode = "A"; refresh(); };
$("btnB").onclick = () => { mode = "B"; refresh(); };
document.addEventListener("keydown", (e) => {
  if (e.target.tagName === "INPUT") return;
  if (e.code === "Space") { e.preventDefault(); $("play").click(); }
  else if (e.key === "a" || e.key === "A") { if (bufB) $("btnA").click(); }
  else if (e.key === "b" || e.key === "B") { if (bufB) $("btnB").click(); }
  else if ((e.key === "m" || e.key === "M") && rows[selected]) rows[selected].tr.querySelector(".mute").click();
  else if ((e.key === "s" || e.key === "S") && rows[selected]) rows[selected].tr.querySelector(".solo").click();
});

const tmp = new Float32Array(512);
function tick() {
  const t = position();
  $("head").style.left = (t / D.loopEnd * 100) + "%";
  $("now").textContent = fmt(t);
  if (D.bpm) {
    const beat = t * D.bpm / 60; const bar = Math.floor(beat / D.beatsPerBar) + 1; const b = Math.floor(beat % D.beatsPerBar) + 1;
    $("barbeat").textContent = bar + " 小節 " + b + " 拍";
  }
  rows.forEach(r => {
    if (!playing) { r.meter.style.width = "0%"; return; }
    r.an.getFloatTimeDomainData(tmp);
    let m = 0; for (let i = 0; i < tmp.length; i++) m = Math.max(m, Math.abs(tmp[i]));
    const db = 20 * Math.log10(m + 1e-6);
    r.meter.style.width = Math.max(0, Math.min(100, (db + 48) / 48 * 100)) + "%";
  });
  requestAnimationFrame(tick);
}
init().then(() => requestAnimationFrame(tick));
</script>
</body>
</html>
"""
