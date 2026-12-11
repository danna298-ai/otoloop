# 変更履歴

## 0.7.0(2026-12-11)— 最初の公開版

- ガイドに「音色を言葉で直す」(こもった・硬い・太いなどの言葉と、動かすパラメータの早見表)を追加。README に「やらないこと」(外部音源は読み込まない。本格的な音色は MIDI で DAW へ)を追加。Issue テンプレート「音色のリクエスト」を追加
- `tools/make_release.py`: 見本57本の音声と指示書を分類ごとにまとめた配布用 zip(OGG / WAV、CC0)を作る
- 試聴の感想を受けて効果音を作り直し: ノックを「ポン」から「コン」に(板の鳴りと硬い当たり)、足音をノイズ中心に(太鼓っぽさを解消)、鉄パイプは新しい音源 `pipe` で鐘っぽさを解消、ジャンプスケアを弦の不協和音のスティンガーに、ジングルの弦・合唱のこすれノイズを減らした
- `tools/windows_check.ps1`: Windows での動作確認(インストール・書き出し・パック・点検・お題・試聴画面)をまとめて行い、結果をファイルに残す
- 見本を追加: BGM `battle_01`(通常戦闘)・`title_01`(タイトル画面)、ジングル `jingle_victory`・`jingle_gameover`(パック `jingles`)
- `otoloop brief`(直近の曲と似ないお題を乱数で引く)と `otoloop similar`(指示書の特徴と似ている度)を追加。自動で何曲も作るときに同じような曲が続くのを防ぐ
- ガイドに「雰囲気を大きく変える」を追加(前の曲と変える軸の表、和風・全音音階などの早見表)。依頼テンプレートに「前の曲から変えたいこと」の欄
- 名前を soundflow から **OtoLoop** に変更(リポジトリも danna298-ai/otoloop に移動)。パッケージ名・import 名・コマンドは `otoloop`(同名の音楽ソフトとの混同を避けるため)
- ライセンスを追加: コードは MIT、見本の指示書と書き出した音声は CC0 1.0
- README にライセンスの範囲・AI 利用の注意・既知の制約を追記
- pyproject.toml に作者・ライセンス・URL・キーワードを追加
- GitHub Actions でテストを実行(Ubuntu 24.04 / Windows、Python 3.9 / 3.13 / 3.14)。Windows 11 の実機でも動作を確認
- 見本の品質基準(ラウドネス・true peak・つなぎ目)を `tools/quality.py` で点検し、CI でも実行。基準から外れていた11本の音量を調整
- ピーク合わせをサンプル値ではなく true peak(4倍オーバーサンプリング)で行うように変更。短く鋭い音で -1 dBTP を超えなくなった
- 新しい音源: `footstep`(木・石・草・砂利・金属・雪の足音)、`explosion`(爆発)、`sparkle`(キラキラ)
- 効果音の見本を20本追加(アクション7・足音4・UI 5・レトロ4)し、パック `action` `footsteps` `retro` を新設

## 0.6.0

- 生楽器系の音色(pluck / strings / choir)、コンプレッサーとダッキング
- 試聴画面(`otoloop preview`)、鼻歌からメロディを起こす `otoloop hum`
- 見本 `gb_town_01` `strings_choir_01` `acoustic_chill_01`

## 0.5.0

- 動く音(`pan_path` / `distance_path` / `gain_path`)と這う音(crawl)
- バリエーション生成(`otoloop variant`)、効果音パック(`otoloop pack`: ui / industrial / horror)

## 0.4.1

- 環境音の定位(pan / width / reverb / name)と見本 `horror_room_01`

## 0.4.0

- ステム書き出し、イントロ+ループ構成、点検コマンド(`otoloop analyze`)

## 0.3.0

- 修正の安定化(パートごとの乱数、音量の固定)、つなぎ目確認、チップチューン、MIDI 書き出し

## 0.2.0

- ホラー向けの音色と効果音の書き出し

## 0.1.0

- JSON の指示書から継ぎ目のないループ BGM を合成する最初の版
