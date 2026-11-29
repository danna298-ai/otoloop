# soundflow

JSONの「指示書」から、**継ぎ目のないループBGM** と **効果音(SE)** を合成するツールです。
曲はAI(Claude Code / Codex など)に指示書を書かせて作ります。気に入らない部分は、そのパートの指示書だけ直して作り直せます。

- 音源ファイル不要(numpy / scipy で一から合成)。著作権を気にせずゲームや動画に使えます
- リバーブやディレイまでループ内で循環させるので、末尾から先頭へ自然につながります
- WAV / OGG / MP3 で出力(OGG・MP3 には ffmpeg が必要)

## インストール

```bash
pip install git+https://github.com/danna298-ai/soundflow.git
```

更新するときは `pip install -U --force-reinstall git+https://github.com/danna298-ai/soundflow.git`。
プロジェクトの `requirements.txt` に `soundflow @ git+https://github.com/danna298-ai/soundflow.git` と書いても入ります。

OGG / MP3 も出すなら ffmpeg を入れてください(Windows: `winget install Gyan.FFmpeg`)。

## 使い方

```bash
soundflow example --list                               # 見本の一覧
soundflow example my_bgm.json                          # 見本の指示書をコピー
soundflow example scare.json --from sfx_jumpscare      # 見本を選んでコピー
soundflow render my_bgm.json --out audio --loops 3     # ループ音源 + 試聴用MP3
soundflow render my_bgm.json --solo bass               # ベースだけ鳴らして確認
soundflow guide                                        # 指示書の書き方を表示
```

`soundflow` コマンドが見つからないときは `python -m soundflow ...` でも動きます。

### Python から

```python
from soundflow import load_spec, render_spec, save_audio

audio = render_spec(load_spec("my_bgm.json"))   # shape (サンプル数, 2), 44.1kHz
save_audio(audio, "assets/bgm/title_loop", formats=["ogg"])
```

## ほかのプロジェクトのAIに使わせる

そのプロジェクトの `CLAUDE.md` や `AGENTS.md` に次の数行を書いておくと、Claude Code や Codex が自分で曲を作れます。

```markdown
## BGM・効果音
- BGMは soundflow で作る(`pip install git+https://github.com/danna298-ai/soundflow.git`)
- 書き方は `soundflow guide` を実行して読む
- 指示書は `audio/specs/*.json`、出力は `audio/bgm/` に置く
- 修正を頼まれたら、該当パートだけ指示書を直して `soundflow render` し直す
```

効果音は指示書に `"type": "sfx"` と書くだけで、同じ `soundflow render` で単発の音として書き出せます。

## 収録している見本

| 名前 | 内容 |
|---|---|
| `chill_ambient_01` | 午後の窓辺。68BPM、Dメジャー、16小節(56.5秒)のチル系アンビエント |
| `horror_ambient_01` | 誰もいない廊下。ドローン、金属、狂ったオルゴール、ノック、心音、隙間風(48秒ループ) |
| `sfx_jumpscare` | せり上がり → 衝撃 + 金属の悲鳴 + 砂嵐(4秒) |
| `sfx_door_knock` | ドアのノック3回 |
| `sfx_whoosh` | 何かが横切る音 |
| `sfx_metal_hit` | 遠くで鉄パイプが鳴る |

## 今後の予定

- ゲームボーイ風4チャンネル音源
- 鼻歌からメロディを起こす
