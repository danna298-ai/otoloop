import os
import shutil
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


def save_audio(audio, base_path, formats=("wav", "ogg")):
    """audio を base_path.<拡張子> に保存する。ogg/mp3 は ffmpeg が必要(無ければスキップして警告)。"""
    os.makedirs(os.path.dirname(os.path.abspath(base_path)), exist_ok=True)
    written = []
    ffmpeg = shutil.which("ffmpeg")
    tmp_wav = None
    for fmt in formats:
        path = f"{base_path}.{fmt}"
        if fmt == "wav":
            wavfile.write(path, SR, _to_pcm(audio))
        elif fmt in CODECS:
            if not ffmpeg:
                print(f"[soundflow] ffmpeg が見つからないため {fmt} を出力しませんでした")
                continue
            if tmp_wav is None:
                fd, tmp_wav = tempfile.mkstemp(suffix=".wav")
                os.close(fd)
                wavfile.write(tmp_wav, SR, _to_pcm(audio))
            subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", tmp_wav, *CODECS[fmt], path], check=True)
        else:
            raise ValueError(f"未対応の形式: {fmt}")
        written.append(path)
    if tmp_wav:
        os.remove(tmp_wav)
    return written


def make_listening(audio, loops, fade_sec=6.0):
    """試聴用に loops 周つなげて最後をフェードアウトする"""
    long = np.tile(audio, (loops, 1))
    fs = min(int(fade_sec * SR), len(long))
    long[-fs:] *= (np.linspace(1, 0, fs) ** 2)[:, None]
    return long


def render_file(spec_path, out_dir="out", formats=("wav", "ogg"), loops=0, solo=None, name=None):
    """指示書ファイルを読み込んでレンダリングし、書き出したファイルのパス一覧を返す"""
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
    audio = render(spec)
    if is_sfx:
        return save_audio(audio, os.path.join(out_dir, name), formats), len(audio) / SR
    files = save_audio(audio, os.path.join(out_dir, f"{name}_loop"), formats)
    if loops > 0:
        files += save_audio(make_listening(audio, loops), os.path.join(out_dir, f"{name}_{loops}loops"), ["mp3"] if shutil.which("ffmpeg") else ["wav"])
    return files, len(audio) / SR


def example_path(name="chill_ambient_01"):
    return str(resources.files("soundflow") / "examples" / f"{name}.json")


def list_examples():
    d = resources.files("soundflow") / "examples"
    return sorted(f.name[:-5] for f in d.iterdir() if f.name.endswith(".json"))


def guide_text():
    return (resources.files("soundflow") / "GUIDE.md").read_text(encoding="utf-8")
