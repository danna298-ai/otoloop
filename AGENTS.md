# soundflow 開発メモ(このリポジトリで作業するエージェント向け)

- 本体: `src/soundflow/engine.py`(合成とループ処理), `io.py`(保存), `cli.py`(コマンド)
- 指示書の仕様は `src/soundflow/GUIDE.md` が正。仕様を変えたら GUIDE.md と README.md も更新する
- ループの継ぎ目を壊さないこと: 音はループ長+余韻でレンダリングして `fold` で先頭に戻す。ループ全体にかけるエフェクトは必ず循環処理(FFT・np.roll)で書く。普通の IIR フィルタを全体にかけると継ぎ目にクリックが出る
- 楽器を足すときは `TONAL`(音程あり: `f, gate, vel, rng, params`)か `PERC`(打楽器: `vel, rng, params`)に登録し、GUIDE.md の表にも追加する
- 依存は numpy / scipy のみに保つ。ffmpeg は任意(無ければ WAV だけ出す)
- テスト: `python -m pytest -q`(継ぎ目の段差と見本のレンダリングを確認する)
- 効果音(`"type": "sfx"`)は `render_sfx` で処理する。こちらはループしないので、余白を足して循環処理を普通の畳み込みとして使い、最後に `duration` で切ってフェードする
- 見本を追加したら `tests/test_render.py` の `test_all_examples_valid` と README の表にも足す
- 乱数は `part_rng(spec, トラック名)` でパートごとに作る。全体で1つの乱数を共有しないこと(1パートの修正が他パートの揺らぎを変えてしまう)
- 音量の最終処理は `apply_master` に集約。`master.gain_db` があればその値で固定し、無ければピークに合わせる
- チップ音源は `CHIP` にも登録する(humanize の既定が 0 になり、`fast_arp` が使える)
- MIDI 書き出しは `midi.py`。新しい楽器を足したら `GM_PROGRAM` か `GM_DRUM` にも対応を足す
