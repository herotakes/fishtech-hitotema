# fishtech-hitotema

漁師のひと手間を、鮮度の根拠として届けるデモ（石川 Fish×Tech ハッカソン 2026）。

- `CLAUDE.md`：Claude Code 向けの指示書（プロジェクトの方針・作るもの）
- `design/`：データ設計メモ（チーム向け）
- `data/`：銘柄マスタ、船台帳、漁CD（元データ。`python src/build_site_data.py` で画面用に `docs/data/` へ書き出す）
- `src/`：処理スクリプト（Python）
- `docs/`：表示画面（GitHub Pages で公開。アドレスは `https://<GitHubのユーザー名>.github.io/fishtech-hitotema/`）
- `samples/`：記録データの例、サーモ画像の例
- `output/`：処理の途中のファイル（コミットしない）

## 準備

```
pip install -r requirements.txt
```

### ffmpeg の入れ方（Windows）

動画から音声とコマを取り出すのに ffmpeg を使います。

1. PowerShell で次を実行する
   ```
   winget install --id Gyan.FFmpeg -e --source winget
   ```
   （`--source winget` を付けないと、Microsoft Store の検索で止まることがあります）
2. **ターミナル（VS Code も）を開き直す**。PATH が新しくなります
3. `ffmpeg -version` で確かめる

winget が使えないときは、https://www.gyan.dev/ffmpeg/builds/ から `ffmpeg-release-full.zip` を取って展開し、
中の `bin` フォルダを PATH に足すか、`.env` に `FFMPEG_PATH=C:\...\bin\ffmpeg.exe` と書きます。

### 文字起こしのモデル

faster-whisper はパソコン上で動きます（APIキー不要）。初回だけモデルをダウンロードします（small で約 0.5GB、medium で約 1.5GB）。
「symlinks」の注意が出ることがありますが、動作には関係ありません。

## 動画から締めの発話を探す（処理の流れ 1〜3）

```
python src/run_step1.py <動画のパス>                    # 1→2→3 を通しで実行
python src/run_step1.py <動画のパス> --model medium     # 文字起こしの精度が足りないとき
python src/run_step1.py <動画のパス> --skip-transcribe  # 文字起こしはそのまま、探し直すだけ
```

1つずつ実行することもできます。

```
python src/extract.py <動画のパス>              # 1. 音声（16kHz・モノラル）とコマ（1秒ごと）を取り出す
python src/transcribe.py output/<動画名>        # 2. 文字起こし（faster-whisper、日本語）
python src/detect_events.py output/<動画名>     # 3. 「記録開始」「神経締め」「血抜き」「活け締め」「終わり」を探す
```

### 試し撮りの動画が無いとき

Windows の日本語の読み上げ音声で、締めの発話が入った30秒ほどの動画を作れます。

```
python src/make_test_video.py
python src/run_step1.py output/test_video/Screen_Recording_20261201-063000.mp4
```

発話の始まりはおよそ 2・8・14・20・26 秒です。events.json の秒数がこれに合っていれば正しく動いています。

### 出力（output/<動画名>/）

| ファイル | 中身 |
|---|---|
| `video.json` | 動画の長さ、録画の開始時刻、コマの一覧 |
| `audio.wav` | 音声（16kHz・モノラル） |
| `frames/t0009.00.jpg` | コマ。ファイル名の数字が動画の先頭からの秒数（コマの実際の時刻） |
| `transcript.json` | 文字起こし。発話ごとの開始・終了の秒数と文字、単語ごとの秒数 |
| `events.json` | 締めの発話の一覧（次の作業へ渡すファイル） |

### 表記ゆれ・聞き間違いの扱い

- 文字をひらがなの読みにそろえてから探します。「神経締め／神経絞め／神経〆／神経じめ／しんけいじめ／しんけーじめ」は同じものとして見つかります
- 完全には合わないが似ている言葉（例：「しんけいしま」）は拾ったうえで、`needs_review: true`（要確認）にします
- 「締」「〆」「しめ」などを含むのに締め方が分からない発話（例：「心経締め」）は、`review_notes` に要確認として出します
- 「記録開始」「終わり」が見つからなくても処理は止めず、動画の先頭・最後とみなして `review_notes` に残します
- 探す言葉は `src/detect_events.py` の `KEYWORDS` で足せます

## 次の作業（温度の読み取り）へ渡すファイル：events.json

温度の読み取り（処理の流れ 4）は、`events.json` の締め（`type: "kill"`）ごとに、`frames` のコマから画面の温度の数字を読みます。
秒数はすべて**動画の先頭からの秒数**です。実際の時刻は `recording_start` ＋ 秒数（処理の流れ 8）。

```jsonc
{
  "video_name": "Screen_Recording_20261201-063000.mp4",
  "recording_start": "2026-12-01T06:30:00+09:00",   // 録画を始めた時刻
  "recording_start_source": "filename",             // filename / creation_time / file_time（file_time は要確認）
  "duration_s": 31.68,
  "whisper_model": "small",
  "frame_window_s": 3.0,       // 締めの発話の前後何秒のコマを frames に入れたか
  "start_s": 3.22,             // 「記録開始」の秒数（無ければ 0）
  "end_s": 26.19,              // 「終わり」の秒数（無ければ動画の長さ）
  "events": [
    {
      "id": "e02",
      "type": "kill",          // start（記録開始）/ kill（締め）/ end（終わり）
      "kind": "神経締め",       // 神経締め / 血抜き / 活け締め / 記録開始 / 終わり
      "time_s": 9.07,          // 締めの言葉を言い始めた秒数
      "end_s": 10.35,
      "matched_text": "神経締め",          // 文字起こしの中で見つかった文字
      "match": "exact",                   // exact（そのまま）/ fuzzy（似ているだけ。要確認）
      "similarity": 1.0,
      "utterance_text": "ブリ3本、神経締め。",  // 締めの言葉を含む1文（銘柄・本数を読むのに使う）
      "utterance_start": 7.75,
      "utterance_end": 10.35,
      "segment_id": 0,                    // transcript.json の発話の番号
      "segment_start": 1.74,
      "segment_end": 26.59,
      "segment_text": "テストマル、記録開始。ブリ3本、神経締め。…",
      "needs_review": false,
      "review_reason": null,
      "frames": [                         // time_s の前後 frame_window_s 秒のコマ（type が kill のときだけ）
        { "time_s": 7.0, "file": "frames/t0007.00.jpg" },
        { "time_s": 8.0, "file": "frames/t0008.00.jpg" }
      ]
    }
  ],
  "other_segments": [          // 締めの言葉が無かった発話（銘柄・本数・ひと言が入っていることがある）
    { "id": 3, "start": 40.1, "end": 42.0, "text": "氷水に入れるで" }
  ],
  "review_notes": []           // 要確認の理由（人が確かめる）
}
```

- `frames[].file` は `output/<動画名>/` からの相対パス
- 同じ締めを数秒のうちに言い直したときは1つにまとめ、`repeated` に回数を入れます
- 銘柄・本数の読み取り（処理の流れ 5）は、`utterance_text` と `other_segments` を AI に渡す想定です
