# soundflow 指示書ガイド(AIエージェント向け)

soundflow は JSON の「指示書」を読み、numpy だけで音を合成して **継ぎ目のないループ** を書き出す。
曲を作る・直すときは、指示書の JSON を書き換えて `soundflow render` を実行する。
音源ファイルは使わないので、出力は自由に使える(著作権の心配がない)。

## 基本の流れ

1. `soundflow example my_song.json` で見本をコピー(または一から書く)
2. 依頼された雰囲気に合わせて JSON を編集
3. `soundflow render my_song.json --out audio/bgm --loops 3`
4. 「ここを直して」と言われたら、該当パートだけ JSON を直して再レンダリング(他のパートは触らない)

`--solo <トラック名>` でパート単体を確認できる。`seed` を変えずにおけば、変えていないパートは同じ音のまま残る。

## 全体の項目

| 項目 | 必須 | 説明 |
|---|---|---|
| `title`, `mood` | | メモ用。`mood` に狙いを書いておくと後の修正がしやすい |
| `bpm` | ○ | テンポ |
| `beats_per_bar` | | 1小節の拍数(既定 4) |
| `bars` | ○ | 小節数。ループ長 = bars × beats_per_bar × 60 / bpm 秒 |
| `seed` | | 乱数の種。人間らしい揺らぎやノイズが毎回同じになる |
| `swing` | | 0〜0.3 程度。8分の裏拍を後ろにずらす |
| `progression` | | 1小節に1つずつ並べたコード。長さは `bars` と一致させる |
| `tracks` | ○ | パートの配列 |
| `textures` | | 環境音の配列 |
| `reverb` | | `{"seconds": 残響秒, "damp": 高域を削る周波数, "level": 量}` |
| `master` | | `{"low_cut", "high_cut", "drive"(歪み 1〜2), "peak"(最大音量 0.89 推奨)}` |

### progression の1要素

```json
{"name": "Dmaj9", "bass": "D2", "notes": ["A3", "C#4", "E4", "F#4"]}
```

- `notes` は実際に鳴らすボイシング(音名は `C4`=ド中央、`#`/`b` 可、MIDI番号でも可)
- `bass` はベースパート(style=root)が弾く音

## tracks の1要素

共通: `name`(一意), `instrument`, `volume`(0〜1), `pan`(-1左〜1右), `reverb`(リバーブへ送る量 0〜1),
`bars`([開始小節, 終了小節] 1始まり。そのパートを鳴らす範囲), `humanize_ms`, `humanize_vel`, `params`(楽器ごとの調整), `mute`

### 音の出し方は3通り(併用可)

1. **コード進行から** `"source": "progression"` と `style`:
   - `sustain` … 各小節の和音を1小節伸ばす(`velocity` で強さ)
   - `hits` … `pattern: [[拍, 長さ, 強さ], ...]` のタイミングで和音を鳴らす(拍は小節内 0 始まり)
   - `root` … 同じ pattern で `bass` の音を鳴らす
   - `arp` … pattern の各打点で和音の構成音を低い順に1つずつ鳴らす
   - `octave_shift` で全体をオクターブ移動、`strum_ms` で和音をばらして鳴らす
2. **音符を直接** `"notes": [[開始拍, 長さ(拍), 音名 or [音名...], 強さ], ...]`
   - 開始拍は曲頭からの通し拍(2小節目の頭 = 4)
3. **ドラム譜** `"pattern_steps": "x...x...x...x..."`
   - 文字数で1小節を等分(16文字=16分音符)。`X`=強, `x`=弱, `.`=休み。全小節で繰り返す

`delay`: `{"beats": 0.75, "feedback": 0.3, "mix": 0.3, "hi": 3500}` で曲に同期したディレイ

## 楽器(instrument)

| 名前 | 音 | 主な params |
|---|---|---|
| `pad` | 柔らかい持続音(ずらしたノコギリ波を重ねる) | `attack`, `release`, `cutoff`, `brightness`(大きいほど暗い), `detune`(半音単位の配列) |
| `epiano` | エレピ(FM合成) | `cutoff`, `tremolo`, `decay`, `release` |
| `bass` | 丸いベース | `cutoff`, `release` |
| `bell` | ベル・グロッケン | `ratio`(倍音の金属っぽさ), `decay`, `cutoff`, `release` |
| `kick` | キック | `cutoff`, `decay` |
| `rim` | リムショット | — |
| `hat` | ハイハット | `decay` |
| `shaker` | シェイカー | — |

## textures(環境音)

`{"type": "vinyl" | "air" | "rain", "volume": 0.02〜0.08, "params": {...}}`
- `vinyl` … レコードのノイズ(`crackles_per_sec`)
- `air` … ゆっくり揺れる空気感
- `rain` … 雨音

## 作曲のコツ

- 先に `progression` を決め、pad → bass → keys → melody → drums の順に重ねる
- 長く流すBGMは、16小節(8小節×2で後半を少し変える)が扱いやすい
- パートを `bars` で途中から入れると展開が出る。ただしループの頭に戻ったときに急に消えて気にならないかを考える
- メロディはコードの構成音を中心に、拍の頭で長い音を置くと落ち着く
- 音量の目安: pad 0.3 / keys 0.25 / bass 0.4 / melody 0.2 / kick 0.35 / 小物 0.07〜0.12
- 書き出した後は `--solo` で各パートを、`--loops 3` でつなぎ目を確認する

## 出力

- `<名前>_loop.wav` / `.ogg` … ゲームエンジンでそのままループ再生できる(先頭と末尾がつながる)
- `<名前>_<N>loops.mp3` … 試聴用(`--loops N` 指定時)
- ogg/mp3 には ffmpeg が必要。無ければ WAV のみ出力
