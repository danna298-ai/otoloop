# soundflow 指示書ガイド(AIエージェント向け)

soundflow は JSON の「指示書」を読み、numpy だけで音を合成して **継ぎ目のないループ** を書き出す。
曲を作る・直すときは、指示書の JSON を書き換えて `soundflow render` を実行する。
音源ファイルは使わないので、出力は自由に使える(著作権の心配がない)。

## 基本の流れ

1. `soundflow example my_song.json` で見本をコピー(または一から書く)
2. 依頼された雰囲気に合わせて JSON を編集
3. `soundflow render my_song.json --out audio/bgm --loops 3`
4. 曲の形が決まったら `--lock-gain` を付けて一度書き出し、全体音量を固定する
5. 「ここを直して」と言われたら、該当パートだけ JSON を直して再レンダリング(他のパートは触らない。下の「修正のルール」参照)

`--solo <トラック名>` でパート単体を確認できる。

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
| `master` | | `{"low_cut", "high_cut", "drive"(歪み 1〜2。0 で歪みなし), "peak"(最大音量 0.89 推奨), "gain_db"(全体音量の固定値。`--lock-gain` で自動記入)}` |

### progression の1要素

```json
{"name": "Dmaj9", "bass": "D2", "notes": ["A3", "C#4", "E4", "F#4"]}
```

- `notes` は実際に鳴らすボイシング(音名は `C4`=ド中央、`#`/`b` 可、MIDI番号でも可)
- `bass` はベースパート(style=root)が弾く音

## tracks の1要素

共通: `name`(一意。途中で変えない), `instrument`, `volume`(0〜1), `gain_db`(volume に掛けるdB。「-6dB下げて」はここで), `pan`(-1左〜1右), `reverb`(リバーブへ送る量 0〜1),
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

`fast_arp`: チップ音源(pulse / triangle / wave)で和音を鳴らすとき、構成音を N フレーム(1/60秒)ごとに高速で切り替える。ファミコンで和音を1音で鳴らす定番の技。`1` が実機らしい速さ

## 楽器(instrument)

| 名前 | 音 | 主な params |
|---|---|---|
| `pad` | 柔らかい持続音(ずらしたノコギリ波を重ねる) | `attack`, `release`, `cutoff`, `brightness`(大きいほど暗い), `detune`(半音単位の配列) |
| `epiano` | エレピ(FM合成) | `cutoff`, `tremolo`, `decay`, `release` |
| `bass` | 丸いベース | `cutoff`, `release` |
| `bell` | ベル・グロッケン | `ratio`(倍音の金属っぽさ), `decay`, `cutoff`, `release` |
| `drone` | うなりを含む不穏な持続音(ホラーの土台) | `intervals`(重ねる音程・半音の配列。0.1〜0.3 のずれでうなる、6 で三全音), `drift`(音程の揺れ), `motion`(明るさの揺れ), `attack`, `release`, `cutoff` |
| `metal` | 金属音 | `bowed`(true=こする持続音 / false=叩く), `scrape`, `ring`(叩いたときの響きの長さ), `attack`, `release`, `cutoff` |
| `musicbox` | オルゴール | `detune`(セント。30前後で狂った感じ), `wow`(テープのよれ 0〜0.5), `wow_rate`, `ring` |
| `riser` | だんだん高く大きくなる音(長さ=音符の長さ) | `semitones`(上がる幅), `curve`, `noise`, `tone` |
| `whoosh` | 風を切る音(長さ=音符の長さ。音名は中心の高さの目安) | `down`(true で高→低), `sharpness` |
| `kick` | キック | `cutoff`, `decay` |
| `rim` | リムショット | — |
| `hat` | ハイハット | `decay` |
| `shaker` | シェイカー | — |
| `heartbeat` | 心音(1打点でドクンの2拍) | `gap`, `cutoff` |
| `knock` | 木のドアを叩く音 | `body`(胴鳴りの周波数) |
| `impact` | ドーンという衝撃音 | `length`, `crack` |

### チップチューン(ファミコン / ゲームボーイ風)

音量と音程は 1/60 秒(1フレーム)単位で変わり、音量は16段階。人間らしい揺らぎ(humanize)は既定で 0。

| 名前 | 音 | 主な params |
|---|---|---|
| `pulse` | 矩形波。メロディ・和音 | `duty`(0.125=細い / 0.25 / 0.5=太い), `duty_seq`(フレームごとに切り替えるデューティ比の配列), `decay`(何フレームで1段下げるか。0で一定), `sustain`(下げ止まる段 0〜15), `release`(離した後の1段あたりフレーム数。0で即停止), `vibrato`(半音), `vibrato_delay`, `vibrato_rate`, `slide`(半音), `slide_time`, `raw`(true で折り返しノイズも実機並みに) |
| `triangle` | ファミコンの三角波(32段の階段)。ベース向き。実機同様に音量変化なし | `vibrato`, `slide`, `slide_time` |
| `wave` | ゲームボーイの波形メモリ | `table`(0〜15 の値を32個), `shift`(0/1/2 で音量 100/50/25%), `decay`, `sustain`, `release`, `vibrato` |
| `noise` | ファミコンのノイズ(打楽器扱い) | `period`(0〜15。小さいほど高い。ハット0〜3 / スネア5〜8 / キック風10〜13), `short`(true で金属っぽい音), `decay`, `length`(秒), `period_slide`(フレームごとに period をずらす) |

ファミコン風なら pulse×2(メロディ+和音)、triangle(ベース)、noise(ドラム)の4音、ゲームボーイ風なら pulse×2、wave、noise が基本の編成。リバーブは控えめ(level 0.3〜0.5、seconds 1前後)、`master.drive` は 0 にすると素直な音になる。

打楽器(kick〜shaker, heartbeat, knock, impact)は `pattern_steps` か `notes` で鳴らす。`notes` の場合、音名は無視される(`"C4"` などを入れておけばよい)。

## textures(環境音)

`{"type": "...", "volume": 0.02〜0.08, "params": {...}}`
- `vinyl` … レコードのノイズ(`crackles_per_sec`)
- `air` … ゆっくり揺れる空気感
- `rain` … 雨音
- `wind` … 隙間風(`centers`: 鳴らす帯域の配列, `gust`: 強弱の激しさ)
- `static` … 壊れたラジオの砂嵐(`noise`, `hum`: 50Hzのハム)
- `rumble` … 建物がうなるような低い響き(`hi`)

## 効果音(SE)の指示書

`"type": "sfx"` を書くとループしない単発の音になる。**時間はすべて秒**。

```json
{
  "type": "sfx",
  "duration": 4.0,
  "seed": 3,
  "events": [
    {"name": "riser", "instrument": "riser", "at": 0.0, "length": 0.75, "pitch": "C3", "vel": 0.7, "volume": 0.5},
    {"name": "impact", "instrument": "impact", "at": 0.75, "vel": 1.0, "volume": 0.9, "reverb": 0.5},
    {"instrument": "metal", "at": 0.75, "pitch": ["C3", "F#3"], "params": {"bowed": false}}
  ],
  "textures": [{"type": "static", "at": 0.75, "length": 0.8, "volume": 0.35, "fade": 0.02}],
  "reverb": {"seconds": 3.0, "damp": 5000, "level": 0.8},
  "master": {"drive": 1.6, "peak": 0.89},
  "fade_in": 0.0,
  "fade_out": 0.4
}
```

- `events` の項目: `instrument`, `at`(開始秒), `length`(音程楽器の長さ・秒), `pitch`(音名か配列。音程楽器では必須), `vel`, `volume`, `pan`, `reverb`, `params`, `delay`(`{"seconds", "feedback", "mix", "hi"}`), `name`(`--solo` 用)
- `textures` は `at` と `length` で鳴らす区間を指定できる。`reverb` でリバーブにも送れる
- 余韻は `duration` で切れるので、リバーブ秒数より少し長めにとる
- 出力ファイル名に `_loop` は付かない

## ホラーのコツ

- 土台は `drone`。2〜3小節ごとに半音ずらす(D→E♭)と、気づかないうちに不安が増す
- 高音の `drone` で短2度(A4+B♭4)をうっすら重ねると、耳鳴りのような緊張が出る
- メロディは `musicbox` に `detune` と `wow` をかけ、短く・途中で途切れさせる
- 「何か起きそう」で終わらせ、ループの頭で静かに戻す。ドンと鳴らすのは効果音に任せる
- リバーブは長め(5〜7秒)、`damp` を低め(3000〜4000)にすると、こもった広い空間になる

## 作曲のコツ

- 先に `progression` を決め、pad → bass → keys → melody → drums の順に重ねる
- 長く流すBGMは、16小節(8小節×2で後半を少し変える)が扱いやすい
- パートを `bars` で途中から入れると展開が出る。ただしループの頭に戻ったときに急に消えて気にならないかを考える
- メロディはコードの構成音を中心に、拍の頭で長い音を置くと落ち着く
- 音量の目安: pad 0.3 / keys 0.25 / bass 0.4 / melody 0.2 / kick 0.35 / 小物 0.07〜0.12
- 書き出した後は `--solo` で各パートを、`--loops 3` でつなぎ目を確認する

## 修正のルール

- 修正の前に全体音量を固定しておく(`soundflow render 曲.json --lock-gain`)。固定していないと、あるパートを小さくしたとき全体が持ち上がって、他のパートが大きく聞こえてしまう
- 音量の修正は `gain_db` で。「ドラムを6dB下げて」なら、ドラムの各トラックに `"gain_db": -6` を足すだけ
- 乱数はトラック名(`name`)と `seed` から決まる。**`seed` と、触らないトラックの `name` は変えない**。そうすれば、触らないパートの音は1サンプルも変わらない
- 「前半はそのまま、後半だけ」→ 後半用のトラックを新しく足して `bars` で範囲を絞るか、既存トラックの後半の notes だけを書き換える。前半の notes には触らない
- `master.drive` を 0 にしておくと音が完全に足し算になり、修正の影響が他に一切及ばない(1前後でもほぼ影響はない)

## 出力

- `<名前>_loop.wav` / `.ogg` … ゲームエンジンでそのままループ再生できる(先頭と末尾がつながる)
- `<名前>_<N>loops.mp3` … 試聴用(`--loops N` 指定時)
- `<名前>_seam.wav` … 末尾5秒→先頭5秒をつないだ確認用(`--seam` 指定時)。真ん中で音が途切れたり、プツッと鳴ったりしないか聴く
- `<名前>.mid` … MIDI(`--format wav,ogg,mid` のように指定)。DAWで開いて好きな音源に差し替えたり、仕上げたりできる。音色は近いGM音色を割り当て、打楽器は10chのGMドラムにまとめる
- ogg/mp3 には ffmpeg が必要。無ければ WAV のみ出力
- 書き出しのたびにピーク(dBFS)と全体音量(gain_db)が表示される。ピークは -1〜-3 dBFS が目安

## 依頼テンプレート

人がAIエージェントに頼むとき、またはエージェントが自分の作業を確認するときの雛形。`〈〉` を埋めて使う。

### 新しく作る

```markdown
# BGM制作依頼:〈曲名〉
## イメージ
- 用途:〈どの場面で流すか。例: ホラーゲームの探索パート〉
- 雰囲気:〈例: 静かで不穏、何かがいる気配〉
- 音のスタイル:〈例: アンビエント / ファミコン風 / ゲームボーイ風〉
- 参考にする見本:〈soundflow example --list から。例: horror_ambient_01〉

## 仕様
- 長さ:〈約30〜60秒〉。末尾から先頭へ継ぎ目なくループすること
- テンポ・キー:〈指定がなければおまかせ〉
- 出力:`audio/bgm/` に wav と ogg。試聴用に `--loops 3`、確認用に `--seam`

## 手順と完了条件
1. `soundflow guide` を読んでから、`audio/specs/〈名前〉.json` に指示書を書く
2. `soundflow render audio/specs/〈名前〉.json --out audio/bgm --loops 3 --seam --lock-gain`
3. 表示されたピークが -1〜-3 dBFS に収まっていること。音割れの注意が出たら直す
4. 曲の構成(テンポ・キー・コード進行・各パートの役割)を短く報告する
```

### 直す

```markdown
# BGM修正依頼:〈曲名〉
- 対象:`audio/specs/〈名前〉.json`
- 直したいこと:〈例: ドラムの音量だけ6dB下げる / 前半8小節とメロディはそのまま、後半8小節だけ盛り上げる〉
- 守ること:直す部分以外の音は変えない(seed と、触らないトラックの name・notes・音量を変えない)
- 手順:master.gain_db が無ければ、修正前に一度 `--lock-gain` で固定してから直す
- 完了条件:変更したトラックと変更内容を一覧で報告する
```
