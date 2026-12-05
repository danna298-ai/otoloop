# soundflow 指示書ガイド(AIエージェント向け)

soundflow は JSON の「指示書」を読み、numpy だけで音を合成して **継ぎ目のないループ** を書き出す。
曲を作る・直すときは、指示書の JSON を書き換えて `soundflow render` を実行する。
音源ファイルは使わないので、出力は自由に使える(著作権の心配がない)。

## 基本の流れ

1. `soundflow example my_song.json` で見本をコピー(または一から書く)
2. 依頼された雰囲気に合わせて JSON を編集
3. `soundflow render my_song.json --out audio/bgm --loops 3`
4. **`soundflow analyze my_song.json` で点検し、提案を見て直す**(あなたは音を聴けないので、これが耳の代わり。下の「点検(analyze)」参照)
5. 曲の形が決まったら `--lock-gain` を付けて一度書き出し、全体音量を固定する
6. 「ここを直して」と言われたら、該当パートだけ JSON を直して再レンダリング(他のパートは触らない。下の「修正のルール」参照)

`--solo <トラック名>` でパート単体を確認できる。

## 全体の項目

| 項目 | 必須 | 説明 |
|---|---|---|
| `title`, `mood` | | メモ用。`mood` に狙いを書いておくと後の修正がしやすい |
| `bpm` | ○ | テンポ |
| `beats_per_bar` | | 1小節の拍数(既定 4) |
| `bars` | ○ | 小節数(イントロを含む全体)。長さ = bars × beats_per_bar × 60 / bpm 秒 |
| `intro_bars` | | 最初の何小節を「1回だけ鳴るイントロ」にするか(既定 0)。残りがループする。ループ位置はファイルに埋め込まれる |
| `seed` | | 乱数の種。人間らしい揺らぎやノイズが毎回同じになる |
| `swing` | | 0〜0.3 程度。8分の裏拍を後ろにずらす |
| `progression` | | 1小節に1つずつ並べたコード。長さは `bars` と一致させる |
| `tracks` | ○ | パートの配列 |
| `textures` | | 環境音の配列 |
| `reverb` | | `{"seconds": 残響秒, "damp": 高域を削る周波数, "level": 量}` |
| `master` | | `{"low_cut", "high_cut", "drive"(歪み 1〜2。0 で歪みなし), "peak"(最大音量 0.89 推奨), "gain_db"(全体音量の固定値。`--lock-gain` で自動記入), "target_lufs"(ラウドネスで全体音量を決める。例 -18)}` 全体音量は gain_db > target_lufs > ピーク合わせ の順で決まる |

### progression の1要素

```json
{"name": "Dmaj9", "bass": "D2", "notes": ["A3", "C#4", "E4", "F#4"]}
```

- `notes` は実際に鳴らすボイシング(音名は `C4`=ド中央、`#`/`b` 可、MIDI番号でも可)
- `bass` はベースパート(style=root)が弾く音

## tracks の1要素

共通: `name`(一意。途中で変えない), `instrument`, `volume`(0〜1), `gain_db`(volume に掛けるdB。「-6dB下げて」はここで), `eq`(`{"low_cut": Hz, "high_cut": Hz}` そのパートの低域・高域を削る。ぶつかり対策), `pan`(-1左〜1右), `reverb`(リバーブへ送る量 0〜1),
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
| `crawl` | 何かが床を這う音(長さ=音符の長さ。音名は体の大きさの目安で、低いほど大きい) | `speed`(1秒あたりの動き 0.5〜3), `drag`(引きずる音), `clicks`(爪のカチカチ), `wet`(湿った音 0〜1), `irregular`(ぎこちなさ 0〜1) |

### 生楽器っぽい音色

| 名前 | 音 | 主な params |
|---|---|---|
| `pluck` | 弦をはじく音(ギター・ハープ・ピチカート)。音程は正確 | `decay`(響きが消えるまでの秒数), `brightness`(0〜1 硬さ), `position`(はじく位置 0〜0.5。小さいほど硬い), `release`(離した後に止める速さ), `body`(胴鳴り) |
| `strings` | 弦楽合奏 | `attack`, `release`, `vibrato`(半音), `vibrato_delay`, `players`(重ねる人数), `bow`(弓のこすれ), `cutoff` |
| `choir` | 合唱風の声 | `vowel`(a / o / u / e / i), `voices`(人数), `vibrato`, `breath`(息), `attack`, `release`, `cutoff` |

- ギターのつま弾きは `pluck` を `style: "arp"` で。ハープはオクターブ上げて `brightness` 低め
- 弦は低音(チェロ役)と和音(バイオリン役)を別トラックに分けると厚みが出る
- 合唱は長い音で。`o` / `u` は暗く荘厳、`a` は明るく開いた響き

### UI・機械の効果音向け

| 名前 | 音 | 主な params |
|---|---|---|
| `tone` | シンプルな電子音(UIの決定・キャンセル・通知など) | `wave`(sine / triangle / square / saw), `slide`(半音)と `slide_time`・`slide_curve`, `vibrato`, `attack`, `decay`(秒。書くと減衰する音), `sustain`, `release`, `cutoff` |
| `hiss` | 蒸気・空気が抜ける音(長さ=音符の長さ) | `lo`, `hi`(帯域), `attack`, `release`, `flutter`(揺れ) |
| `click` | 短いクリック(打楽器扱い) | `tone`(音の高さ Hz), `length`(秒) |
| `clank` | 金属がぶつかる短い音(打楽器扱い。歯車・レバー・工具) | `size`(大きいほど低く長い) |

### アクション・環境の効果音向け

| 名前 | 音 | 主な params |
|---|---|---|
| `footstep` | 足音1歩(かかと→つま先。打楽器扱い)。1歩ごとに少しずつ変わる | `surface`(wood / stone / grass / gravel / metal / snow), `weight`(0.5〜1.5。重いほど低く強い), `roll`(かかと→つま先の秒。走るなら 0.02〜0.03) |
| `explosion` | 爆発(打楽器扱い) | `size`(0.3〜2。大きいほど低く長い), `length`(秒), `debris`(0〜1。破片が落ちる音), `crack`(0〜1。最初の破裂の鋭さ) |
| `sparkle` | キラキラ(魔法・回復・アイテム取得)。音符の長さのあいだ高い粒が鳴る。音名は粒の基準の高さ | `density`(1秒あたりの粒の数), `rise`(0〜1。だんだん上がる), `shimmer`(0〜1。空気感), `release` |

- 歩く足音は `at` を 0.45〜0.55 秒おき、走る足音は 0.28〜0.32 秒おきに並べ、`pan` を左右に少し振ると自然
- 爆発の大きさは `size` で決め、遠くの爆発は `volume` を下げて `reverb` を多めにする

### チップチューン(ファミコン / ゲームボーイ風)

音量と音程は 1/60 秒(1フレーム)単位で変わり、音量は16段階。人間らしい揺らぎ(humanize)は既定で 0。

| 名前 | 音 | 主な params |
|---|---|---|
| `pulse` | 矩形波。メロディ・和音 | `duty`(0.125=細い / 0.25 / 0.5=太い), `duty_seq`(フレームごとに切り替えるデューティ比の配列), `decay`(何フレームで1段下げるか。0で一定), `sustain`(下げ止まる段 0〜15), `release`(離した後の1段あたりフレーム数。0で即停止), `vibrato`(半音), `vibrato_delay`, `vibrato_rate`, `slide`(半音), `slide_time`, `raw`(true で折り返しノイズも実機並みに) |
| `triangle` | ファミコンの三角波(32段の階段)。ベース向き。実機同様に音量変化なし | `vibrato`, `slide`, `slide_time` |
| `wave` | ゲームボーイの波形メモリ | `table`(0〜15 の値を32個), `shift`(0/1/2 で音量 100/50/25%), `decay`, `sustain`, `release`, `vibrato` |
| `noise` | ファミコンのノイズ(打楽器扱い) | `period`(0〜15。小さいほど高い。ハット0〜3 / スネア5〜8 / キック風10〜13), `short`(true で金属っぽい音), `decay`, `length`(秒), `period_slide`(フレームごとに period をずらす) |

ファミコン風なら pulse×2(メロディ+和音)、triangle(ベース)、noise(ドラム)の4音、ゲームボーイ風なら pulse×2、wave、noise が基本の編成。リバーブは控えめ(level 0.3〜0.5、seconds 1前後)、`master.drive` は 0 にすると素直な音になる。

打楽器(kick〜shaker, heartbeat, knock, impact, click, clank, noise, footstep, explosion)は `pattern_steps` か `notes` で鳴らす。`notes` の場合、音名は無視される(`"C4"` などを入れておけばよい)。

## textures(環境音)

`{"type": "...", "volume": 0.02〜0.08, "name": "...", "pan": -1〜1, "width": 0〜1, "reverb": 0〜1, "params": {...}}`

- `name` … ステムや点検で表示される名前(省略時は `texture0:wind` など)
- `pan` … 聞こえる位置。-1 が左、1 が右。書かなければ中央
- `width` … 広がり。0 で一点から、1 で左右いっぱい。pan を書いたときの既定は 0.3、書かないときは 1
- `reverb` … リバーブに送る量(既定 0)。部屋の響きに馴染ませたいときに 0.1〜0.3
- 低音(150Hz以下)は pan に関係なく中央に置かれる(モノラル再生で痩せないように)。位置の感じは主に高めの音で決まる
- `vinyl` … レコードのノイズ(`crackles_per_sec`)
- `air` … ゆっくり揺れる空気感
- `rain` … 雨音
- `wind` … 隙間風(`centers`: 鳴らす帯域の配列, `gust`: 強弱の激しさ)
- `static` … 壊れたラジオの砂嵐(`noise`, `hum`: 50Hzのハム)
- `rumble` … 建物がうなるような低い響き(`hi`)
- `machine` … 工場の機械。電源のうなり(`hum_hz` 50/60)+ 回転のガタつき(`rpm`)+ モーター音(`motor_hz`)。`hum` `clatter` `motor` で各要素の量
- `conveyor` … ベルトコンベア。ローラーのカタカタ(`rate` 回/秒)とベルトの音(`rattle` `belt`)
- `steam` … 配管から漏れ続ける蒸気(`lo` `hi`)

周期のある環境音(machine・conveyor)は、ループ長で割り切れる速さに自動で丸めるので、継ぎ目で途切れない。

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

## 定位(左右の位置)で空間を作る

「右の窓から風、左にテレビの砂嵐、部屋全体にドローン」のような配置は、パートごとの位置で作る(見本 `horror_room_01`)。

```json
"tracks": [
  {"name": "drone_center", "instrument": "drone", "pan": 0.0, "notes": [[0, 32, "D2", 0.8]], "reverb": 0.4},
  {"name": "drone_wide_l", "instrument": "drone", "pan": -0.9, "notes": [[0, 16, "A3", 0.6], [16, 16, "Bb3", 0.6]], "volume": 0.16},
  {"name": "drone_wide_r", "instrument": "drone", "pan": 0.9, "notes": [[0, 16, "D4", 0.6], [16, 16, "C#4", 0.6]], "volume": 0.16}
],
"textures": [
  {"name": "wind_right", "type": "wind", "pan": 0.85, "width": 0.2, "volume": 0.12, "reverb": 0.25},
  {"name": "tv_left", "type": "static", "pan": -0.85, "width": 0.1, "volume": 0.08, "params": {"hum": 0.4}}
]
```

- 「全体を包む」音は、中央の低い音 + 左右に少しずらした高めの音(音程やうなりを左右で変える)で作る。1つのパートを広げるより自然に広がる
- 「どこかにある」音は pan を ±0.8 前後、width を 0〜0.2 にする。±1 にすると片耳だけで鳴って不自然になりやすい
- 物の音(テレビ・窓)のリバーブは少なめ、部屋全体の音は多めにすると、手前と奥ができる
- 確認は `--stems` で書き出したパートを聴くか、`soundflow analyze` の「左右の相関」を見る

## 動かす(位置・距離・音量の時間変化)

トラック・環境音・効果音のイベントに「経路」を書くと、時間とともに動く。何かが這いずり回る、近づいてくる、遠ざかる、などに使う(見本 `horror_crawl_01` / `sfx_horror_crawl_pass` / `sfx_horror_drag`)。

```json
{"name": "crawler", "instrument": "crawl", "notes": [[1, 12, "A2", 0.85], [17, 12, "A2", 0.8]],
 "params": {"speed": 1.6, "wet": 0.35},
 "pan_path":      [[1, -0.9], [13, 0.7], [17, 0.9], [29, -0.2]],
 "distance_path": [[1, 1.0], [7, 0.45], [13, 0.85], [17, 0.9], [25, 0.15], [29, 0.5]],
 "reverb": 0.05}
```

- 点は `[時刻, 値]`。時刻はループ曲では **拍**(曲頭から通し)、効果音では **秒**。間は直線でつなぐ
- `pan_path` … 左右の位置(-1〜1)
- `distance_path` … 距離(0=すぐそば 〜 1=遠く)。遠いほど小さく(-10dB、`distance_db` で変更)、こもり(`far_cutoff`)、響きが少し増える
- `gain_path` … 音量の変化(dB)。フェードイン・アウトや、だんだん大きくなる音に
- ループ曲では、最後の点から最初の点へ回り込んでつながるので、継ぎ目で位置が飛ばない
- 動きを聞かせたい音は `reverb` を少なめに(0〜0.1)。リバーブは中央から鳴るので、多いと位置が分かりにくくなる

## コンプレッサーとダッキング

```json
{"name": "bass", "comp": {"threshold_db": -24, "ratio": 4, "attack": 0.002, "release": 0.1, "makeup_db": 2}},
{"name": "pad",  "duck": {"by": "kick", "amount_db": 7, "release": 0.3}}
```

- `comp` … 大きすぎる所を縮めて音量をそろえる。`threshold_db` を超えた分を `ratio` 分の1に。`attack` が速い(0.001〜0.005)と立ち上がりまで抑えて平らに、遅い(0.01〜0.03)と立ち上がりが残ってアタック感が増す。`makeup_db` で縮めた分を持ち上げる
- `duck` … `by` のトラック(キックなど)が鳴った瞬間だけ、このトラックを `amount_db` 下げて `release` 秒で戻す。キックの邪魔をせず、パッドが「息をする」ようなうねりが出る。`range_db`(既定20)は `by` の音をどこまで「鳴っている」とみなすか
- ダッキングで下がるのはそのトラックの音とリバーブへの送り。すでに鳴っている残響は下がらないので、はっきり効かせたいトラックは `reverb` を少なめに
- どちらもループの継ぎ目をまたいで途切れないように処理される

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

- `<名前>_loop.wav` / `.ogg` … ゲームエンジンでそのままループ再生できる。ループ位置を WAV(smpl チャンク)と OGG(LOOPSTART / LOOPLENGTH タグ)に埋め込む。RPGツクールMV/MZ は OGG のタグを、Godot は WAV の smpl を読む。イントロ付きなら、イントロの後のループ区間だけが繰り返される
- `<名前>_<N>loops.mp3` … 試聴用(`--loops N` 指定時)
- `<名前>_seam.wav` … 末尾5秒→先頭5秒をつないだ確認用(`--seam` 指定時)。真ん中で音が途切れたり、プツッと鳴ったりしないか聴く
- `<名前>_stems/` … パートごとのループ音源と `stems.json`(`--stems` 指定時)。下の「ステム」参照
- `<名前>.mid` … MIDI(`--format wav,ogg,mid` のように指定)。DAWで開いて好きな音源に差し替えたり、仕上げたりできる。音色は近いGM音色を割り当て、打楽器は10chのGMドラムにまとめる
- ogg/mp3 には ffmpeg が必要。無ければ WAV のみ出力
- 書き出しのたびにピーク(dBFS)と全体音量(gain_db)が表示される。ピークは -1〜-3 dBFS が目安

## ステム(ゲーム内で重ねる)

`--stems` を付けると、全パートを **同じ長さ・同じ音量基準** で別々に書き出す(各パートのリバーブ込み)。
ゲーム側で全部を同時に再生し、音量を上げ下げすれば場面に合わせて重ねたり抜いたりできる。

- 例(ホラー): 平常時は drone だけ → 気配がしたら wind と musicbox → 敵が近いと heart と metal を上げる
- `stems.json` に、ループ位置(サンプル数と秒)、各ファイル名、ピークが入る。ゲームのコードはこれを読めばよい
- `master.drive` が 0 なら、全ステムを足すと完成ミックスと完全に一致する。drive があると少しだけ大きくなる(歪みの分)ので、ステムを使う曲は drive 0 を推奨
- 重ねる前提の曲では、パートごとに役割(土台・気配・緊張)を分けて名前を付けると扱いやすい

## 点検(analyze)

```
soundflow analyze 曲.json                 # 指示書を点検(パートごとの情報も出る)
soundflow analyze 曲.json --target mobile # ラウドネスの目安: mobile(-16) / portable(-18, 既定) / console(-24) / 数値
soundflow analyze audio/bgm/曲_loop.ogg   # 書き出した音声も点検できる(ループ位置を自動で読む)
soundflow analyze 曲.json --json          # 機械で読みやすい形
```

読み方と直し方:

| 項目 | 意味 | 気になるときの直し方 |
|---|---|---|
| ラウドネス(LUFS) | 聴感上の音量。曲どうしで揃えるのに使う | `master.target_lufs` に目安の値を書く |
| トゥルーピーク | 一番大きい瞬間。-1 dBTP 以下が目安 | `master.peak` を下げる |
| 帯域バランス | 低い音〜高い音の割合 | 低域が多すぎる→低いパートの gain_db を下げる / eq.low_cut。高域がない→高い音のパートを足す |
| 150Hz以下の相関 | 1に近いほど低音が中央にまとまっている | 低音パートの pan を 0 に |
| つなぎ目 | 段差の比(曲の中で一番大きい変化に対する割合)が1未満なら問題なし。頭での音量変化は大きすぎないか | `--seam` で確認、最後の小節を調整 |
| 小節ごとの音量 | 曲の起伏。ずっと平らなら単調、極端な谷は無音 | パートの bars で出入りを付ける |
| 聞こえやすさ | そのパートが他に埋もれずに鳴っている割合。0.25未満は埋もれ気味 | gain_db を上げる / オクターブをずらす / 相手を下げる |
| ぶつかっている帯域 | 2つのパートが同じ高さで同時に鳴っている | 片方を下げる / ボイシングを離す / 低い側に eq.high_cut・高い側に eq.low_cut |
| 強拍の非和声音 | 拍の頭で長く鳴る、コードにない音 | 狙った響きなら残す。濁るならコードの構成音へ |

提案はあくまで目安。曲の狙い(ホラーなら低音多め・こもり気味でよい等)と照らして、直すかどうか決める。

## バリエーション(雰囲気違いの版を作る)

```
soundflow variant 曲.json --preset night            # 曲_night.json を作る
soundflow variant 曲.json --preset tense --render   # 作ってそのまま書き出す
soundflow variant 曲.json --transpose -3 --tempo 0.9 -o 曲_low.json
soundflow variant --list                            # プリセット一覧
```

| プリセット | 変わること |
|---|---|
| `night` | 少し遅く(×0.88)・暗く・響きを多く。打楽器 -6dB、メロディ -2dB |
| `tense` | 速く(×1.15)・半音上げ・明るく鋭く。打楽器 +2dB |
| `calm` | 打楽器を抜き、少し遅く、響きを多く |
| `chip` | 音色をファミコン風に置き換え(和音→矩形波アルペジオ、メロディ→矩形波、ベース→三角波、打楽器→ノイズ。環境音などは外す) |
| `title` | 少しゆったり、メロディを前に |

- 作られるのは **指示書** なので、そのあと普通に手直しできる。seed とトラック名は元のまま
- `master.gain_db` は外れる(音量は書き出し時に決め直し)。曲どうしの音量を揃えたいなら `master.target_lufs` を使う

## 効果音パック

```
soundflow pack --list                         # パックと中身
soundflow pack ui --out audio/sfx             # UI音をまとめて書き出す(一覧 pack.json つき)
soundflow pack industrial --format ogg,wav    # 工場・機械の音
soundflow pack horror                         # ホラーの効果音
```

- `ui` … クリック・カーソル・決定・キャンセル・エラー・コイン・レベルアップ・通知・購入
- `industrial` … プレス・蒸気・金属音・歯車・警報・生産完了・ドリル + 工場/機械室の環境音ループ
- `horror` … ジャンプスケア・ノック・横切る音・金属音・這って横切る音・引きずって近づく音
- UI と工場の効果音は -16 LUFS に揃えてある(`master.target_lufs`)。とても短い音はピークで止まるので少し小さめ
- 音を変えたいときは `soundflow example --from sfx_ui_coin` でコピーして直す

## 試聴画面(preview)

```
soundflow preview 曲.json                       # 曲_preview.html を作る
soundflow preview 曲.json --compare 修正前.json  # A/B で聴き比べ
```

- パートごとの音を埋め込んだ HTML 1ファイル。ブラウザ(Chrome / Edge / Firefox)で開くと、ループ再生しながらパートごとにミュート(M)・ソロ(S)・音量を変えられる
- `--compare` を付けると、同じ再生位置のまま A(この曲)と B(比べる曲)を切り替えられる。修正の前後や、バリエーションの比較に
- キーボード: Space 再生/停止、A / B 切り替え、行を選んで M / S

## 鼻歌からメロディ(hum)

```
soundflow hum 録音.wav --bpm 100                                  # notes を表示
soundflow hum 録音.m4a --bpm 100 --key "C major" --octave 1 -o melody.json
soundflow hum 録音.wav --bpm 100 --into 曲.json --track melody --at 16   # 曲の17拍目からに書き込む
```

- 鼻歌・ハミング・口笛・楽器の単音を、`notes`([開始拍, 長さ, 音名, 強さ])に起こす
- `--bpm` は歌ったテンポ(メトロノームに合わせて歌うと正確)。`--grid` は時間をそろえる細かさ(0.5 = 8分、0.25 = 16分)
- `--key` を付けると音階の音に丸める(major / minor / dorian / pentatonic / minor_pentatonic)。音程が不安定な鼻歌に効く
- 鼻歌は低くなりがちなので `--octave 1` で持ち上げると楽器で使いやすい
- 同じ高さの音を続けるときは、音と音の間に少し切れ目(息継ぎ・「タタ」と区切る)を入れると別の音符として拾える
- 1行目の音が拍0になるようにそろえる。`--into` で指示書に書き込むと、同名トラックがあれば差し替え、なければ追加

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
- 構成:〈必要なら。例: 最初の2小節はイントロ(intro_bars: 2)、ゲーム内で重ねるので --stems も〉
- 音量:〈例: target_lufs -18〉

## 手順と完了条件
1. `soundflow guide` を読んでから、`audio/specs/〈名前〉.json` に指示書を書く
2. `soundflow render audio/specs/〈名前〉.json --out audio/bgm --loops 3 --seam --lock-gain`
3. `soundflow analyze audio/specs/〈名前〉.json` で点検し、提案のうち曲の狙いに合わないものを直して、もう一度書き出す
4. 表示されたピークが -1〜-3 dBFS に収まり、つなぎ目の段差の比が1未満であること(target_lufs を使うならピークはそれより低くてよい)
5. 曲の構成(テンポ・キー・コード進行・各パートの役割)と、点検で直した点・あえて残した点を短く報告する
```

### 直す

```markdown
# BGM修正依頼:〈曲名〉
- 対象:`audio/specs/〈名前〉.json`
- 直したいこと:〈例: ドラムの音量だけ6dB下げる / 前半8小節とメロディはそのまま、後半8小節だけ盛り上げる〉
- 守ること:直す部分以外の音は変えない(seed と、触らないトラックの name・notes・音量を変えない)
- 手順:master.gain_db が無ければ、修正前に一度 `--lock-gain` で固定してから直す
- 完了条件:変更したトラックと変更内容を一覧で報告する。修正前後で `soundflow analyze` を比べ、狙った変化(例: ドラムのパートだけ -6 dB)になっていることを確認する
```
