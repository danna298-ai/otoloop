import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
from importlib import resources

import numpy as np
from scipy.io import wavfile

from .engine import SR, render, load_spec

CODECS = {
    "ogg": ["-c:a", "libvorbis", "-q:a", "6"],
    "mp3": ["-c:a", "libmp3lame", "-b:a", "256k"],
}


def _to_pcm(audio):
    return (np.clip(audio, -1, 1) * 32767).astype(np.int16)


def _add_smpl_chunk(path, loop_start, loop_length):
    """WAV にループ位置(smpl チャンク)を書き足す。Godot などがこれを読んでループする"""
    end = loop_start + loop_length - 1
    data = struct.pack("<9I", 0, 0, int(1e9 / SR), 60, 0, 0, 0, 1, 0)
    data += struct.pack("<6I", 0, 0, loop_start, end, 0, 0)
    chunk = b"smpl" + struct.pack("<I", len(data)) + data
    with open(path, "r+b") as f:
        f.seek(0, 2)
        f.write(chunk)
        size = f.tell() - 8
        f.seek(4)
        f.write(struct.pack("<I", size))


def save_audio(audio, base_path, formats=("wav", "ogg"), loop=None):
    """audio を base_path.<拡張子> に保存する。ogg/mp3 は ffmpeg が必要(無ければスキップして警告)。
    loop=(開始サンプル, 長さ) を渡すと、WAV(smpl)と OGG(LOOPSTART/LOOPLENGTH)にループ位置を埋め込む。"""
    os.makedirs(os.path.dirname(os.path.abspath(base_path)), exist_ok=True)
    written = []
    ffmpeg = shutil.which("ffmpeg")
    tmp_wav = None
    for fmt in formats:
        path = f"{base_path}.{fmt}"
        if fmt == "wav":
            wavfile.write(path, SR, _to_pcm(audio))
            if loop:
                _add_smpl_chunk(path, *loop)
        elif fmt in CODECS:
            if not ffmpeg:
                print(f"[otoloop] ffmpeg が見つからないため {fmt} を出力しませんでした")
                continue
            if tmp_wav is None:
                fd, tmp_wav = tempfile.mkstemp(suffix=".wav")
                os.close(fd)
                wavfile.write(tmp_wav, SR, _to_pcm(audio))
            meta = []
            if loop and fmt == "ogg":
                meta = ["-metadata", f"LOOPSTART={loop[0]}", "-metadata", f"LOOPLENGTH={loop[1]}"]
            subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", tmp_wav, *CODECS[fmt], *meta, path], check=True)
        else:
            raise ValueError(f"未対応の形式: {fmt}")
        written.append(path)
    if tmp_wav:
        os.remove(tmp_wav)
    return written


def make_listening(audio, loops, fade_sec=6.0, loop_start=0):
    """試聴用。イントロを1回鳴らしてから、ループ区間を loops 周つなげて最後をフェードアウトする"""
    long = np.concatenate([audio[:loop_start], np.tile(audio[loop_start:], (loops, 1))])
    fs = min(int(fade_sec * SR), len(long))
    long[-fs:] *= (np.linspace(1, 0, fs) ** 2)[:, None]
    return long


def make_seam(audio, seconds=5.0, loop_start=0):
    """ループ区間の 末尾 seconds 秒 → 先頭 seconds 秒 をつないだ確認用の音。つなぎ目は中央に来る"""
    loop = audio[loop_start:]
    n = min(int(seconds * SR), len(loop) // 2)
    return np.concatenate([loop[-n:], loop[:n]])


def write_stems(result, spec, out_dir, name, formats):
    """パートごとの音を <name>_stems/ に書き出し、ゲーム側で使う情報を stems.json にまとめる"""
    d = os.path.join(out_dir, f"{name}_stems")
    os.makedirs(d, exist_ok=True)
    loop = (result["loop_start"], result["loop_length"])
    entries, files = [], []
    kinds = {t.get("name", f"track{i}"): t["instrument"] for i, t in enumerate(spec["tracks"])}
    for k, audio in result["stems"].items():
        safe = re.sub(r"[^0-9A-Za-z_.-]+", "_", k).strip("_") or "part"
        written = save_audio(np.clip(audio, -0.999, 0.999), os.path.join(d, safe), formats, loop=loop)
        files += written
        entries.append({"name": k, "instrument": kinds.get(k, k.split(":")[-1]),
                        "files": [os.path.basename(f) for f in written],
                        "peak_db": round(float(20 * np.log10(np.max(np.abs(audio)) + 1e-12)), 2)})
    drive = spec.get("master", {}).get("drive", 1.2)
    manifest = {
        "title": spec.get("title", name),
        "sample_rate": SR,
        "bpm": spec["bpm"],
        "length_samples": result["loop_start"] + result["loop_length"],
        "loop_start_samples": result["loop_start"],
        "loop_length_samples": result["loop_length"],
        "loop_start_seconds": round(result["loop_start"] / SR, 6),
        "loop_end_seconds": round((result["loop_start"] + result["loop_length"]) / SR, 6),
        "gain_db": spec.get("_render_info", {}).get("gain_db"),
        "sum_equals_mix": not (drive and drive > 0),
        "note": "すべて同じ長さ・同じ音量基準。同時に再生して音量を変えれば、場面に応じて重ねたり抜いたりできる。"
                + ("" if not (drive and drive > 0) else " master.drive が 0 でないので、全部足すと完成ミックスより少しだけ大きい(歪み分)。"),
        "stems": entries,
    }
    mpath = os.path.join(d, "stems.json")
    with open(mpath, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    return files + [mpath]


def lock_gain_in_file(spec_path, gain_db):
    """指示書ファイルに master.gain_db を書き込む(元の書式はなるべく崩さない)"""
    with open(spec_path, encoding="utf-8") as f:
        text = f.read()
    m = re.search(r'"master"\s*:\s*\{', text)
    if m:
        text = text[: m.end()] + f'"gain_db": {gain_db}, ' + text[m.end():]
    else:
        last = text.rstrip().rfind("}")
        text = text[:last].rstrip() + f',\n  "master": {{"gain_db": {gain_db}}}\n' + text[last:]
    json.loads(text)  # 壊していないか確認
    with open(spec_path, "w", encoding="utf-8") as f:
        f.write(text)


def render_file(spec_path, out_dir="out", formats=("wav", "ogg"), loops=0, solo=None, name=None,
                seam=False, lock_gain=False, stems=False):
    """指示書ファイルを読み込んでレンダリングし、(書き出したファイル, 長さ秒, 情報) を返す"""
    from .engine import render_full
    spec = load_spec(spec_path)
    is_sfx = spec.get("type") == "sfx"
    if solo:
        items = spec["events"] if is_sfx else spec["tracks"]
        names = [t.get("name", t.get("instrument")) for t in items]
        if solo not in names:
            raise ValueError(f"'{solo}' がありません。候補: {names}")
        for t in items:
            t["mute"] = t.get("name", t.get("instrument")) != solo
        spec["textures"] = []
    name = name or os.path.splitext(os.path.basename(spec_path))[0]
    if solo:
        name += f"_solo-{solo}"
    formats = list(formats)
    files = []
    os.makedirs(out_dir, exist_ok=True)
    if "mid" in formats:
        formats.remove("mid")
        from .midi import write_midi
        files.append(write_midi(spec, os.path.join(out_dir, f"{name}.mid")))
    if is_sfx:
        audio = render(spec)
        info = dict(spec.get("_render_info", {}))
        if lock_gain and not solo and not info.get("locked"):
            lock_gain_in_file(spec_path, info["gain_db"])
            info["locked_now"] = True
        files += save_audio(audio, os.path.join(out_dir, name), formats) if formats else []
        return files, len(audio) / SR, info
    result = render_full(spec, stems=stems)
    audio = result["audio"]
    info = dict(spec.get("_render_info", {}))
    if lock_gain and not solo and not info.get("locked"):
        lock_gain_in_file(spec_path, info["gain_db"])
        info["locked_now"] = True
    loop = (result["loop_start"], result["loop_length"])
    outro = result.get("outro")
    if formats:
        files += save_audio(audio, os.path.join(out_dir, f"{name}_loop"), formats, loop=loop)
        if outro is not None:  # ループの終わりから続けて鳴らす終わりの部分
            files += save_audio(outro, os.path.join(out_dir, f"{name}_outro"), formats)
    if stems:
        files += write_stems(result, spec, out_dir, name, [f for f in formats if f in ("wav", "ogg")] or ["wav"])
    if seam:
        files += save_audio(make_seam(audio, loop_start=loop[0]), os.path.join(out_dir, f"{name}_seam"), ["wav"])
    if loops > 0:
        if outro is not None:  # イントロ → ループ×loops → アウトロ(曲として終わる)
            from .engine import join_outro
            body = audio[loop[0]:]
            listen = join_outro(np.concatenate([audio] + [body] * (loops - 1)), outro, result["outro_lead"])
        else:
            listen = make_listening(audio, loops, loop_start=loop[0])
        files += save_audio(listen, os.path.join(out_dir, f"{name}_{loops}loops"), ["mp3"] if shutil.which("ffmpeg") else ["wav"])
    return files, len(audio) / SR, info


PACKS = {
    "ui": ("UI(クリック・決定・キャンセル・エラー・コイン・レベルアップ・通知・購入・開閉・切替・ページ・文字送り)", lambda n: n.startswith("sfx_ui_")),
    "industrial": ("工場・機械(プレス・蒸気・金属音・歯車・警報・生産完了・ドリル + 環境音ループ)",
                   lambda n: n.startswith("sfx_ind_") or n.startswith("ind_")),
    "horror": ("ホラー(ジャンプスケア・ノック・横切る音・金属音・這う音・引きずる音)",
               lambda n: n.startswith("sfx_horror_") or n in ("sfx_jumpscare", "sfx_door_knock", "sfx_whoosh", "sfx_metal_hit")),
    "action": ("アクション・魔法(爆発・剣・打撃・回復・詠唱・アイテム入手)", lambda n: n.startswith("sfx_act_")),
    "footsteps": ("足音(木・石・草・砂利)", lambda n: n.startswith("sfx_step_")),
    "retro": ("レトロ(8bit風のジャンプ・コイン・ダメージ・パワーアップ)", lambda n: n.startswith("sfx_retro_")),
    "jingles": ("ジングル(勝利・ゲームオーバー・レベルアップ・宿屋・クエスト達成・アイテム入手)", lambda n: n.startswith("jingle_")),
    "life": ("生活音(ドア・食器・陶器など)", lambda n: n.startswith("sfx_life_")),
    "toon": ("演出(バラエティ・アニメのお約束: ジャジャーン・テッテレー・ピンポン・ブブーなど)", lambda n: n.startswith("sfx_toon_")),
    "ambience": ("環境音ループ(波・電車・水槽の泡・閉店後の店・ストーブ・風鈴・森の鳥・洞窟の水滴)", lambda n: n.startswith("amb_")),
    "bgm": ("BGMの見本(チル・lo-fi・ホラー・ファミコン/ゲームボーイ風・ファンタジー・戦闘・メニュー・タイトル)",
            lambda n: not n.startswith(("sfx_", "ind_", "jingle_", "amb_"))),
}


def pack_members(pack):
    if pack == "all":
        return list_examples()
    if pack not in PACKS:
        raise ValueError(f"パックは {list(PACKS) + ['all']} のどれかです: {pack}")
    return [n for n in list_examples() if PACKS[pack][1](n)]


def render_pack(pack, out_dir="out", formats=("ogg",)):
    """パックの見本をまとめて書き出し、一覧(pack.json)を作る"""
    d = os.path.join(out_dir, pack)
    os.makedirs(d, exist_ok=True)
    index = []
    files = []
    for name in pack_members(pack):
        spec = load_spec(example_path(name))
        fs, sec, info = render_file(example_path(name), d, list(formats))
        files += fs
        index.append({"name": name, "title": spec.get("title", name), "type": "sfx" if spec.get("type") == "sfx" else "loop",
                      "seconds": round(sec, 3), "files": [os.path.basename(f) for f in fs],
                      **({"loop_start_samples": info.get("loop_start", 0), "loop_length_samples": info.get("loop_length")}
                         if spec.get("type") != "sfx" else {})})
    with open(os.path.join(d, "pack.json"), "w", encoding="utf-8") as f:
        json.dump({"pack": pack, "sample_rate": SR, "items": index}, f, ensure_ascii=False, indent=2)
    return files + [os.path.join(d, "pack.json")], index


def example_path(name="chill_ambient_01"):
    return str(resources.files("otoloop") / "examples" / f"{name}.json")


def list_examples():
    d = resources.files("otoloop") / "examples"
    return sorted(f.name[:-5] for f in d.iterdir() if f.name.endswith(".json"))


def guide_text():
    return (resources.files("otoloop") / "GUIDE.md").read_text(encoding="utf-8")
