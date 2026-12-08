# OtoLoop の Windows 動作確認
# PowerShell に貼り付けて実行する(ファイルとして実行してもよい。Windows PowerShell 5.1 向けに BOM 付き UTF-8)。結果はデスクトップの otoloop_windows_check.txt に保存される
# 前提: Python 3.9 以上と Git が入っていて、GitHub にログインできること(非公開の間)

$log = Join-Path ([Environment]::GetFolderPath("Desktop")) "otoloop_windows_check.txt"
$dir = Join-Path $env:TEMP "otoloop-check"
Remove-Item -Recurse -Force $dir -ErrorAction SilentlyContinue
New-Item -ItemType Directory $dir | Out-Null
Set-Location $dir

& {
  "== 環境 =="
  [Environment]::OSVersion.VersionString
  "PowerShell $($PSVersionTable.PSVersion)"
  python --version
  git --version
  $ff = Get-Command ffmpeg -ErrorAction SilentlyContinue
  if ($ff) { (ffmpeg -version 2>&1 | Select-Object -First 1) } else { "ffmpeg: 見つからない(WAV だけ書き出せる)" }

  "== インストール =="
  python -m venv .venv
  .\.venv\Scripts\python -m pip install -q "git+https://github.com/danna298-ai/otoloop.git" 2>&1 | Select-Object -Last 3
  .\.venv\Scripts\python -c "import otoloop; print('otoloop', otoloop.__version__)"

  "== 見本の一覧(日本語が化けずに出るか) =="
  .\.venv\Scripts\otoloop example --list | Select-Object -First 6

  "== 書き出し =="
  .\.venv\Scripts\otoloop example song.json --from horror_room_01
  $fmt = if ($ff) { "wav,ogg,mp3,mid" } else { "wav,mid" }
  .\.venv\Scripts\otoloop render song.json --out out --format $fmt --stems
  Get-ChildItem out -Recurse -File | Select-Object -First 12 | ForEach-Object { "{0}  {1:N0} bytes" -f $_.Name, $_.Length }

  "== 効果音パック =="
  .\.venv\Scripts\otoloop pack ui --out pack --format ($(if ($ff) { "ogg" } else { "wav" })) | Select-Object -Last 3

  "== 点検 =="
  .\.venv\Scripts\otoloop analyze song.json | Select-Object -First 10

  "== お題と似ている度 =="
  .\.venv\Scripts\otoloop brief --seed 1
  .\.venv\Scripts\otoloop example town.json --from gb_town_01
  .\.venv\Scripts\otoloop similar song.json town.json

  "== 試聴画面 =="
  .\.venv\Scripts\otoloop preview song.json -o preview.html
  Start-Process (Join-Path $dir "preview.html")
  "ブラウザで試聴画面が開き、再生・ミュート・音量が動けば OK"
} *>&1 | Tee-Object -FilePath $log

"`n結果を $log に保存しました。中身をそのまま貼り付けて送ってください。"
