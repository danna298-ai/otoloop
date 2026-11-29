"""soundflow: JSONの指示書から継ぎ目のないループBGMを合成する。

    from soundflow import render_spec, save_audio, load_spec
    audio = render_spec(load_spec("bgm.json"))     # (サンプル数, 2) の float 配列
    save_audio(audio, "out/bgm", formats=["wav", "ogg"])
"""
from .engine import SR, render as render_spec, load_spec, note_to_midi
from .io import save_audio, render_file, example_path, list_examples, guide_text

__all__ = ["SR", "render_spec", "load_spec", "note_to_midi", "save_audio", "render_file", "example_path", "list_examples", "guide_text"]
__version__ = "0.2.0"
