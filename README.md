# OtoLoop

JSONの「指示書」から、**継ぎ目のないループBGM** と **効果音(SE)** を合成するツールです。
曲はAI(Claude Code / Codex など)に指示書を書かせて作ります。気に入らない部分は、そのパートの指示書だけ直して作り直せます。

- 音源ファイル不要(numpy / scipy で一から合成)。著作権を気にせずゲームや動画に使えます
- リバーブやディレイまでループ内で循環させるので、末尾から先頭へ自然につながります
- 直したいパートだけ直せる。パートごとに乱数が独立し、全体音量も固定できるので、他のパートの音は1サンプルも変わらない
- アンビエント、ホラー、ファミコン/ゲームボーイ風チップチューン、アコースティック・弦楽・合唱、戦闘曲・ジングル、効果音(足音・爆発・魔法・金属音など)に対応
- コンプレッサーとサイドチェイン(キックに合わせてパッドを引っ込める)
- WAV / OGG / MP3 / MIDI で出力(OGG・MP3 には ffmpeg が必要)。ループ位置を WAV / OGG に埋め込み
- イントロ+ループ構成、パートごとのステム書き出し(ゲーム内で重ねて緊張感を変える用)
- 音を動かせる: 位置・距離・音量を時間で変える(何かが這い回る、近づいてくる)
- 雰囲気違いの版を自動で作る(夜版・緊迫版・静か版・ファミコン版など)
- 見本141本(CC0)。UI・工場/機械・ホラー・アクション・足音・レトロ・演出・生活音・ジングルの効果音パックと、環境音ループのパックをまとめて書き出せる
- 自動で何曲も作るときに似た曲が続かないよう、お題を引いたり曲どうしの似ている度を測ったりできる
- 試聴画面: パートごとにミュート・ソロ・音量、修正前後の A/B 比較ができる HTML を作る
- 鼻歌の録音からメロディを起こして、指示書に書き込める
- 旋律を上下逆さにして返すパートを、音符を書かずに足せる(`mirror`。元の旋律を直すと返事も変わる)
- `otoloop analyze` で、ラウドネス・帯域バランス・埋もれ・ぶつかり・つなぎ目などを点検し、直し方まで提案(AIが音を聴かずに品質を確かめるため)

## インストール

すぐ使える音だけ欲しい場合は、[Releases](https://github.com/danna298-ai/otoloop/releases) から見本57本の音声(OGG / WAV、CC0)の zip をダウンロードできます。


```bash
pip install git+https://github.com/danna298-ai/otoloop.git
```

更新するときは `pip install -U --force-reinstall git+https://github.com/danna298-ai/otoloop.git`。
プロジェクトの `requirements.txt` に `otoloop @ git+https://github.com/danna298-ai/otoloop.git` と書いても入ります。

OGG / MP3 も出すなら ffmpeg を入れてください(Windows: `winget install Gyan.FFmpeg` のあと、PowerShell を開き直す)。Windows 11・Python 3.14・PowerShell 7 で動作を確認しています。

## 使い方

```bash
otoloop example --list                               # 見本の一覧
otoloop example my_bgm.json                          # 見本の指示書をコピー
otoloop example scare.json --from sfx_jumpscare      # 見本を選んでコピー
otoloop render my_bgm.json --out audio --loops 3     # ループ音源 + 試聴用MP3
otoloop render my_bgm.json --solo bass               # ベースだけ鳴らして確認
otoloop render my_bgm.json --seam                    # 末尾→先頭のつなぎ目を聴く確認用WAVも出す
otoloop render my_bgm.json --lock-gain               # 全体音量を指示書に書き込んで固定(修正前に一度)
otoloop render my_bgm.json --format wav,ogg,mid      # MIDIも出してDAWで仕上げる
otoloop render my_bgm.json --stems                   # パートごとのループ音源 + stems.json
otoloop analyze my_bgm.json                          # 点検レポート(--target mobile/portable/console)
otoloop analyze out/my_bgm_loop.ogg                  # 書き出した音声も点検できる
otoloop validate my_bgm.json                         # 書き間違い(項目名の誤字・型・音名など)を場所つきでまとめて出す
otoloop schema --kind song -o song.schema.json       # 指示書の JSON Schema(エディタの補完・LLM の出力の形を縛る)
otoloop variant my_bgm.json --preset night           # 夜版の指示書を作る(night/tense/calm/chip/title)
otoloop layers my_bgm.json                           # 重ねて使う版: 土台・刻み・旋律の3層に分けて書き出す
otoloop pack ui --out audio/sfx                      # 効果音パックをまとめて書き出す(ui/industrial/horror/action/footsteps/retro/toon/life/jingles/ambience/bgm/all)
otoloop preview my_bgm.json --compare old.json       # 試聴画面(HTML)。ミュート・ソロ・A/B比較
otoloop hum humming.wav --bpm 100 --into my_bgm.json # 鼻歌からメロディを起こして書き込む
otoloop guide                                        # 指示書の書き方を表示
otoloop brief --avoid a.json b.json                  # 直近の曲と似ないお題(テンポ・拍子・音階・編成…)を引く
otoloop similar new.json a.json b.json               # 曲どうしの似ている度(0.7 以上は似すぎ)
otoloop match 参考.wav sfx_door_knock.json           # 参考の音と比べて直し方を出す(参考の音は測るだけ)
```

`otoloop` コマンドが見つからないときは `python -m otoloop ...` でも動きます。

### Python から

```python
from otoloop import load_spec, render_spec, save_audio, write_midi, render_file

spec = load_spec("my_bgm.json")
audio = render_spec(spec)                         # shape (サンプル数, 2), 44.1kHz
save_audio(audio, "assets/bgm/title_loop", formats=["ogg"])
write_midi(spec, "assets/bgm/title.mid")

# まとめて書き出し: (ファイル一覧, 長さ秒, {"peak_db", "gain_db", "loop_start", "loop_length", ...})
files, seconds, info = render_file("my_bgm.json", "out", ["wav", "ogg"], seam=True, stems=True)

# 点検
from otoloop.analysis import analyze_spec, text_report
print(text_report(analyze_spec(load_spec("my_bgm.json"), target="portable")))
```

## ほかのプロジェクトのAIに使わせる

そのプロジェクトの `CLAUDE.md` や `AGENTS.md` に次の数行を書いておくと、Claude Code や Codex が自分で曲を作れます。

```markdown
## BGM・効果音
- BGMは OtoLoop で作る(`pip install git+https://github.com/danna298-ai/otoloop.git`)
- 書き方は `otoloop guide` を実行して読む
- 指示書は `audio/specs/*.json`、出力は `audio/bgm/` に置く
- 修正を頼まれたら、該当パートだけ指示書を直して `otoloop render` し直す
```

効果音は指示書に `"type": "sfx"` と書くだけで、同じ `otoloop render` で単発の音として書き出せます。

## 収録している見本

`otoloop example --list` で一覧、`otoloop pack --list` でパックごとの中身が見られます。

### BGM

| 名前 | 内容 |
|---|---|
| `chill_ambient_01` | 午後の窓辺。68BPM、Dメジャー、16小節(56.5秒)のチル系アンビエント |
| `chill_shooting_stars_01` | 流れ星の夜。72BPM、Fmaj7 の進行に、ベルの流れ星が左右からときどき流れる(`scatter` の見本) |
| `horror_ambient_01` | 誰もいない廊下。ドローン、金属、狂ったオルゴール、ノック、心音、隙間風(48秒ループ) |
| `horror_layers_01` | ゲーム内で重ねる前提のホラー。パート名が l1(平常)/ l2(気配)/ l3(接近)。`--stems` で書き出して使う。-18 LUFS |
| `horror_room_01` | 砂嵐のテレビがある部屋。右から隙間風、左にテレビの砂嵐、全体にドローン。定位で空間を作る例 |
| `horror_crawl_01` | horror_room_01 に、部屋を這い回る何かを足した例(位置と距離が動く) |
| `chip_field_01` | 草原の冒険(ファミコン風)。150BPM、矩形波2・三角波・ノイズ、16小節(25.6秒) |
| `gb_town_01` | 港町(ゲームボーイ風)。112BPM、矩形波2・波形メモリ・ノイズ、8小節 |
| `strings_choir_01` | 祈りの間。弦楽合奏・チェロ・合唱・ハープ。荘厳で少し不穏 |
| `battle_01` | 迫る影(通常戦闘)。152BPM・ニ短調、弦のリード・撥弦の刻み・ドラム、16小節 |
| `title_01` | はじまりの地図(タイトル画面)。84BPM・3拍子、オルゴール・ハープ・パッド、16小節 |
| `chip_town_01` | 風車の村(ファミコン風)。126BPM・ト長調、16小節 |
| `chip_shop_01` | 道具屋(ファミコン風)。118BPM・ヘ長調、はずむリズム、16小節 |
| `chip_dungeon_01` | 地下迷宮(ファミコン風)。132BPM・イ短調(和声的短音階)、16小節 |
| `chip_boss_01` | 魔王の間(ファミコン風のボス戦)。172BPM・ホ短調、16分の刻み、16小節 |
| `gb_route_01` | 次の町への道(ゲームボーイ風)。144BPM・ハ長調、16小節 |
| `gb_cave_01` | 洞くつ(ゲームボーイ風)。96BPM・ニのドリア旋法、16小節 |
| `fantasy_village_01` | 麦畑の村(ファンタジー)。96BPM・ニ長調、笛のような旋律・ハープ・弦・シェイカー、16小節 |
| `fantasy_forest_01` | 木漏れ日の森(ファンタジー)。108BPM・3拍子・ホのドリア旋法、ベル・ハープ・パッド・遠くの鳥、16小節 |
| `fantasy_castle_01` | 王城の大広間(ファンタジー)。76BPM・変ロ長調、弦の旋律・合唱・ティンパニ風の太鼓、16小節 |
| `fantasy_dungeon_01` | 封じられた遺跡(ファンタジー)。70BPM・ハのフリギア旋法、ベル・ドローン・撥弦・水滴、16小節 |
| `chill_night_cafe_01` | 夜のカフェ(チル)。84BPM・スウィング、エレピのジャズ寄りの和音・ビブラフォン風のベル・ブラシ風のドラム、16小節 |
| `battle_boss_01` | 立ちはだかる者(ボス戦)。162BPM・ニ短調(和声的短音階)、弦のリード・合唱・太鼓、16小節 |
| `menu_settings_01` | 設定画面・ロード画面。90BPM・ト のリディア旋法、エレピの分散和音・間のあるベル、8小節 |
| `menu_result_01` | リザルト画面。112BPM・ト長調、撥弦・弦・軽いドラム、16小節 |
| `lofi_study_01` | 雨の日の机。76BPM の lo-fi。区間(sections)と構成(form)で書いた約3分の長い曲(イントロ + 3分強のループ + アウトロ) |
| `acoustic_chill_01` | 縁側の午後。ギターのつま弾き、キックに合わせて引っ込むパッド(ダッキング)、コンプ |

### 効果音パック

| パック | 中身 |
|---|---|
| `ui` | `sfx_ui_click` `_hover` `_confirm` `_cancel` `_error` `_coin` `_levelup` `_notify` `_upgrade` `_open` `_close` `_toggle` `_page` `_type` `_slider` `_tab` `_drag_drop` `_save` `_warning` `_denied`(購入できない) |
| `industrial` | `sfx_ind_press` `_steam` `_clank` `_gear` `_alarm` `_complete` `_drill` `_conveyor_start_stop` `_spark`(電気のスパーク)`_furnace`(溶鉱炉)`_research_done` `_delivery`(納品)、環境音ループ `ind_factory_loop` `ind_machine_room_loop` |
| `horror` | `sfx_jumpscare` `sfx_door_knock` `sfx_whoosh` `sfx_metal_hit` `sfx_horror_crawl_pass` `sfx_horror_drag` `sfx_horror_door_creak`(ドアのきしみ)`_floor_creak`(床のきしみ)`_glass_break`(ガラス)`_whisper`(ささやき)`_distant_voice` `_distant_voice_unison` `_distant_voice_long`(遠くの声のような音。高さの違う2人・同じ高さの2人・長く伸びる)`_bell`(鈴)`_light_flicker`(電灯のちらつき)`_presence`(背後の気配) |
| `action` | `sfx_act_explosion_small` `_explosion_big` `_sword_swing` `_hit` `_heal` `_magic_cast` `_item_get` `_bow`(弓)`_shield`(盾で防ぐ)`_damage`(ダメージ)`_dodge`(回避)`_fire_magic` `_ice_magic` `_thunder_magic`(炎・氷・雷の魔法)`_poison`(毒)`_buff`(強化) |
| `footsteps` | `sfx_step_wood` `_stone` `_grass` `_gravel`(4歩ずつ)`_puddle`(水たまり)`_metal`(金属の床)`_snow`(雪)`_stairs`(木の階段)、走る `_wood_run` `_stone_run` `_grass_run` `_gravel_run`(6歩ずつ) |
| `retro` | `sfx_retro_jump` `_coin` `_hit` `_powerup` `_block_break` `_1up` `_enemy_down` `_gameover_short`(ファミコン風) |
| `jingles` | `jingle_victory`(勝利のファンファーレ)`jingle_gameover`(ゲームオーバー)`jingle_levelup`(レベルアップ)`jingle_inn`(宿屋で回復)`jingle_quest_clear`(クエスト達成)`jingle_item_long`(だいじな物を手に入れた) |
| `ambience` | 環境音ループ(曲の下にずっと流す): `amb_seaside_waves`(波)`amb_night_train`(電車)`amb_aquarium_bubbles`(水槽の泡)`amb_aquarium_low_bubbles`(大きな水槽の低い泡)`amb_cafe_closed`(閉店後の店)`amb_winter_stove`(ストーブ)`amb_furin_summer`(風鈴)`amb_forest_birds`(森の鳥)`amb_cave_drips`(洞窟の水滴) |
| `toon` | 演出(バラエティ・アニメのお約束): `sfx_toon_tadaa`(ジャジャーン)`_success`(テッテレー)`_flashback`(ほわほわ・回想)`_fall`(落下のヒュー)`_tsukkomi`(ツッコミ)`_transition`(場面転換)`_correct`(ピンポン)`_wrong`(ブブー)`_surprise`(ビックリ) |
| `life` | 生活音: `sfx_life_door_open_close`(ドアの開け閉め)`_dishes`(磁器の食器が当たる)`_dishes_pottery`(陶器の食器が当たる)`_ceramic_break`(陶器が割れる) |

### 品質基準

見本はすべて次の基準を満たしていて、CI(`python tools/quality.py`)で毎回確かめています。

| 種類 | ラウドネスの目安 | ピーク | ループのつなぎ目 |
|---|---|---|---|
| BGM | -18 LUFS ±1 | -1 dBTP 以下 | 段差の比 1 未満 |
| 環境音ループ(`ind_` など) | -20 LUFS ±1 | 同上 | 同上 |
| 効果音(UI・工場・アクション)・ジングル | -16 LUFS ±1 | 同上 | — |
| 効果音(ホラー) | -18 LUFS ±1(ジャンプスケアは -14) | 同上 | — |
| 足音 | -20 LUFS ±1 | 同上 | — |

ゲームに入れるときに音量の基準がそろっているので、まずはそのまま並べて使えます。

## ゲームでの使い方

- **ループ再生**: `_loop.ogg` にはループ位置のタグ(LOOPSTART / LOOPLENGTH)、`_loop.wav` には smpl チャンクが入っています。RPGツクールMV/MZ はそのままループ、Godot は WAV を読み込むとループ位置が反映されます。そのほかのエンジンでは `stems.json` か書き出し時に表示される値を使ってください
- **重ねて使う(ステム)**: `--stems` で書き出した各パートを同時に再生し、場面に応じて音量を変えます。全パートが同じ長さ・同じ音量基準なので、ずれません。パートが多いときは `otoloop layers` で3つの層(土台・刻み・旋律)にまとめると扱いやすくなります
- **試聴カタログ**: https://danna298-ai.github.io/otoloop/ (全部の見本・雰囲気違いの版・重ねて使う版をブラウザで聞ける。`tools/catalog.py` で作り、Actions の pages ワークフローが公開する)
- **配布 zip の追加分**: `variants/` に夜版・緊迫版・静か版・ファミコン版を12本、`layers/` に5曲の3層版が入っています(一覧は `tools/extras.json`)

## AIへの頼み方

`otoloop guide` の最後に「依頼テンプレート」(新しく作る / 直す)があります。
出力形式・ピーク・つなぎ目の確認まで完了条件に入っているので、そのまま貼って使えます。

作った曲が似たような雰囲気になるときは、「前の曲から変えること」(テンポ・拍子・音階・楽器・響きなど)と「使わないもの」を具体的に書いて頼んでください。ガイドの「雰囲気を大きく変える」に、変える軸と音階の早見表があります。

## ライセンス

- **プログラム(src/otoloop/ のコード)**: MIT License([LICENSE](LICENSE))
- **見本の指示書(src/otoloop/examples/)と、そこから書き出した音声**: CC0 1.0([LICENSE-SAMPLES](LICENSE-SAMPLES))。クレジット表記なしで、商用ゲームを含めて自由に使えます
- **あなたが書いた指示書と、そこから書き出した音声**: あなたのものです。OtoLoop 側は権利を主張しません

音はすべて OtoLoop 内の合成で作っており、外部の録音素材やサンプル音源は使っていません。

## AI 利用についての注意

- 見本の指示書と OtoLoop のコードは、AI(Claude)の補助を受けて作成しています
- Steam で配信するゲームに使う場合、AI で作った素材は「事前生成コンテンツ(Pre-Generated)」として開示が求められることがあります。ストアの最新の規約を確認してください
- AI が作った部分が大きい素材は、国によっては著作権で保護されない場合があります。独自性を主張したい場合は、指示書を人の手で調整した記録を残してください

## 既知の制約

- 鼻歌の取り込み(`otoloop hum`)は合成音で調整しており、実際の声ではまだ十分に試していません
- 音の確認は主に数値(ラウドネス・ピーク・継ぎ目の段差・帯域)で行っています。聴いて直すのが前提です
- 試聴画面(`otoloop preview`)は Chrome と Firefox で確認しています。Safari は未確認です
- 書き出しは CPU で行い、1分のループで十数秒〜数十秒かかります
- OGG と MP3 の書き出しには ffmpeg が必要です。無い場合は WAV だけを書き出します

## やらないこと

- **外部の音源(録音素材・サンプル音源・SFZ など)の読み込み**: OtoLoop の音はすべて合成なので、書き出した音のライセンスがはっきりしています(見本は CC0、あなたの指示書の音はあなたのもの)。外部の音源を混ぜると、その音源のライセンスが関わってくるため対応しません
- **本格的な楽器の音色**: 本物のピアノや生ドラム、歌声などの音が欲しいときは、`--format mid` で MIDI を書き出し、DAW で好きな音源に差し替えてください。MIDI には「どの楽器が、いつ、どの高さで鳴るか」だけが入ります。次のものは入らないので、DAW 側で付け直してください
  - リバーブ・ディレイ、定位や音の動き、環境音(雨・風・砂嵐など)、コンプやダッキング、音量の基準(-18 LUFS)
  - ループの継ぎ目の処理(OtoLoop は末尾の響きを先頭に戻して継ぎ目をなくしています。DAW で書き出したループには、この処理が入りません)
- 効果音は MIDI では意味がないので、効果音の音色は今後も OtoLoop の中で磨きます。欲しい音色があれば [Issue の「音色のリクエスト」](https://github.com/danna298-ai/otoloop/issues/new?template=timbre_request.yml)で教えてください
- 参考の音を渡して「こんな感じに」と頼むことはできます(ガイドの「音色を言葉で直す」)。参考の音は測るだけで、出力には含めません。特定の作品の音をそっくり真似る目的には使わないでください

## 今後の予定

- 見本の拡充(効果音を約80種、BGM を約30曲に。試聴できるカタログページも用意)
- 修正→書き出しのくり返しを速くする(変えていないパートの再利用、並列書き出し)
- Godot 向けの書き出し(`otoloop export godot`)
- ゲーム内でのリアルタイム生成(素材を事前に書き出し、ゲーム側で小節ごとに組み立てる方式)
