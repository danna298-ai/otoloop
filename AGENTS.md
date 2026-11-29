# soundflow 開発メモ(このリポジトリで作業するエージェント向け)

- 本体: `src/soundflow/engine.py`(合成とループ処理), `io.py`(保存), `cli.py`(コマンド)
- 指示書の仕様は `src/soundflow/GUIDE.md` が正。仕様を変えたら GUIDE.md と README.md も更新する
- ループの継ぎ目を壊さないこと: 音はループ長+余韻でレンダリングして `fold` で先頭に戻す。ループ全体にかけるエフェクトは必ず循環処理(FFT・np.roll)で書く。普通の IIR フィルタを全体にかけると継ぎ目にクリックが出る
- 楽器を足すときは `TONAL`(音程あり: `f, gate, vel, rng, params`)か `PERC`(打楽器: `vel, rng, params`)に登録し、GUIDE.md の表にも追加する
- 依存は numpy / scipy のみに保つ。ffmpeg は任意(無ければ WAV だけ出す)
- テスト: `python -m pytest -q`(継ぎ目の段差と見本のレンダリングを確認する)
- 効果音(`"type": "sfx"`)は `render_sfx` で処理する。こちらはループしないので、余白を足して循環処理を普通の畳み込みとして使い、最後に `duration` で切ってフェードする
- 見本を追加したら `tests/test_render.py` の `test_all_examples_valid` と README の表にも足す
