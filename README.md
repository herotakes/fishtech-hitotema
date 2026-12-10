# send鮮度（fishtech-hitotema）

send鮮度：漁師のひと手間を、鮮度の根拠として仲卸・お店に届けるアプリのデモ（石川 Fish×Tech ハッカソン 2026）。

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
- 「終わり」は「終わり／終了／おしまい」のほか、文の最後（後ろが句読点だけ、または発話の最後）の「以上」「以上です」でも見つかります。「異常はないです」「それ以上は」「以上の」は終わりになりません（文の最後の「異常」は、「以上」の書き間違いとして終わりにします）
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
- 銘柄・本数の読み取り（処理の流れ 5）は、`utterance_text` と `other_segments` を AI に渡します

## 動画から記録を作る（処理の流れ 4〜8）

作業1の出力（`output/<動画名>/events.json` とコマ）から、画面が読む記録のJSONを1本作ります。
温度・銘柄・紹介文に Claude API を使います（`.env` に `ANTHROPIC_API_KEY`）。**先に `--estimate` で API を呼ぶ回数を見てから実行してください。**

```
# 1. 声と締めの時刻を取り出す（作業1）
python src/run_step1.py <動画のパス>

# 2. API を呼ぶ回数を見る（ここでは API を呼ばない）
python src/process_video.py <動画のパス> --vessel V001 --estimate

# 3. 書き出さずに結果を見る（API は呼ぶ。結果はキャッシュに残るので、4. では同じ分を呼ばない）
python src/process_video.py <動画のパス> --vessel V001 --as-of 2026-12-02T05:00 --emissivity 0.96 --distance 0.3 --dry-run

# 4. 書き出す（docs/records/prepared/<記録ID>.json と docs/frames/。--mode live なら docs/records/live/）。箱のQRの先にも出すなら --latest
python src/process_video.py <動画のパス> --vessel V001 --as-of 2026-12-02T05:00 --emissivity 0.96 --distance 0.3

# 5. 要確認（review_notes）を人が確かめたら、漁師の確認と漁協のお墨付きを付ける
python src/certify.py <記録ID>
```

| オプション | 中身 |
|---|---|
| `--vessel` | 船ID（必須）。漁法は船台帳から決める（漁師の声からは取らない） |
| `--as-of` | 鮮度時計の基準の時刻。デモでは「翌朝5時に豊洲で仲卸が箱を開けた」想定。既定は「終わり」の時刻（`--mode live` では入れない。画面で時計が進む） |
| `--start` | 録画の開始時刻を上書きする（既定はファイル名の日時など。events.json の `recording_start`） |
| `--emissivity` `--distance` | サーモの放射率・距離の設定値。無ければ要確認 |
| `--cooling` | 冷えていく様子も読む（既定は読まない） |
| `--cooling-interval` | `--cooling` のとき、読む間隔（秒。既定 10） |
| `--panel-crop` | 温度を読むときの切り抜き。既定 `auto`（サーモの映像の範囲を自動で見つける）。`x,y,幅,高さ` の割合か `none` も使える。切り抜いた画像は `output/<動画名>/crops/` で確かめる |
| `--estimate` / `--dry-run` / `--latest` / `--record-id` | process_images.py と同じ |
| `--mode live` | ライブモードのデータにする（既定 prepared） |
| `--no-cache` | キャッシュを使わずに API を呼び直す |

### 何をしているか
- **温度**（`src/read_temp.py`）：サーモの映像の範囲を切り抜いて、左上のパネルの全体の Max・Cen・Min と R1 の Max・Min・Avg を読む。見えない値は null
  - サーモの映像の範囲は自動で見つける。画面録画（縦長）なら、上下のステータスバー・ボタン・黒い余白を除いた横幅いっぱいの帯（moto g30 では y=322〜1042 の 720×720）。もともと正方形に近い画像（スクリーンショット）は画像全体
  - Cen はアプリの設定によって、パネルの中か、映像の中央の十字の印の横に出る（画面録画では十字の横だった）。どちらでも読む
  - 画面に出すサーモ画像（`thermal_frame`）も、同じ範囲だけを切り出して保存する
  - 画面に出す温度は **Cen（中心の温度）が主**、R1 の Avg は補助（`temp_source` に `"cen"` / `"avg"`、`r1_avg_temp_c` に補助の値）
  - 締めた時の温度は、締めの発話（締め方の言葉を言い始めた秒数）の**1〜4秒後**のコマを読み、**中央値**を使う。撮るときは、言ったあと3〜5秒そのまま映す
  - 点検（Python）：R1 の最高と最低の差が10℃以上、30℃以上（人の体温に近い）、コマごとの差が3℃以上、値が読めない → 要確認（範囲に背景や手・道具が重なっている可能性）
  - 冷えていく様子は**既定では読まない**。`--cooling` を付けたときだけ、締めた後、次の締めか「終わり」まで一定の間隔のコマの Cen を読む（画面では「目安」と出す。無ければ欄ごと出さない）
    - 締めの発話から5秒は使わない（手や包丁が映り込むため）
    - 次の発話（次の締め・「終わり」）の言い始めの直前5秒も使わない（次の魚が十字に入るため）
    - 締めの間が10秒以下だと、冷えていく様子の点は出ない（`--cooling` のときは要確認になる）
- **銘柄・本数**（`src/ai_text.py`）：締めの発話と、そのほかの発話から取り出す。銘柄マスタの候補の中からだけ選ばせ、決めきれないものは null で要確認
- **締めの言葉が1つも無いとき**：全部の発話をまとめて1回の問い合わせで、魚の名前が出てくる最初の発話を探す
  - 見つかれば、その発話の言い始めを締めた時刻とみなし、締め方 `action: "その他"` の締めを1つ作る（温度の読み方は同じ。本数は発話に無ければ要確認）
  - `transcript` に聞こえた言葉を全部入れ、`review_notes` に「締め方の言葉が無いため『その他』として記録（要確認）」と聞こえた言葉を書く。ほかの発話で別の魚が聞こえたら、それも要確認に書く
  - 紹介文には「締めた」と書かせない（記録した時刻・温度として渡す）。画面では「その他（要確認）」と聞こえた言葉を出し（銘柄CDが決まらなくても、聞こえた魚の名前を「サバ（聞こえた名前・要確認）」と出す）、鮮度時計は「その他」の時刻を数えない（「その他」しか無ければ「記録して○時間」と「締めた時刻 要確認」）
  - 魚の名前も無ければ止める（終了コード 1）
- **紹介文**（`src/ai_text.py`）：記録の事実だけを渡して作る。記録に無い数字があれば要確認。`text_generated` に AI が作った印を残し、画面に「AIが作成・漁師と漁協の確認前」と出す（certify.py の後は「確認済み」）
- **時刻**：録画の開始時刻＋動画内の秒数
- 同じ画像・同じ問い合わせは二度 API に送らない（`output/temp_cache.json`、`output/ai_cache.json`）

### API を呼ぶ回数の目安
- 温度：締め1回につき約4回（発話の1〜4秒後のコマ）。`--cooling` のときは冷えていく様子の点の数も足す。同じ画像はキャッシュを使う
- 銘柄・本数 1回、紹介文 1回
- 例：締め10回なら、温度は約40回

### 確認を付ける（certify.py）

```
python src/certify.py <記録ID>            # 漁師の確認と漁協のお墨付きを両方付ける
python src/certify.py <記録ID> --fisher   # 漁師の確認だけ（--coop で漁協だけ）
python src/certify.py <記録ID> --undo     # 外す
```

`docs/records/prepared/<記録ID>.json`（無ければ `live/`）を直し、latest.json が同じ記録ならそちらもそろえます。

### 試し撮りの動画が無いとき

```
python src/make_test_video.py
python src/run_step1.py output/test_video/Screen_Recording_20261201-063000.mp4
python src/process_video.py output/test_video/Screen_Recording_20261201-063000.mp4 --vessel V001 --estimate
```

テスト動画は締めの間が約6秒しかないので、`--cooling` を付けても冷えていく様子の点は出ません（前後5秒ずつを除くため。要確認になるのが正しい動き）。13秒から先はパネルが無く、中央の十字の印の横に温度が出ている画像です（パネルの外の Cen を読めるかの確かめ。R1 は読めないので Avg は null）。

## デモのモードを切り替える（switch_mode.py）

箱のQRの先（`docs/records/latest.json`）に、事前モード（`docs/records/prepared/`）かライブモード（`docs/records/live/`。コミットしない）の記録をコピーします。

```
python src/switch_mode.py status              # 今の latest.json の記録ID・モード・銘柄
python src/switch_mode.py prepared            # 事前モード（記録IDを省くと config/demo.json の prepared_record_id）
python src/switch_mode.py live                # ライブモード（省くと live/ の一番新しい記録）
python src/switch_mode.py prepared --push     # ライブで失敗したら、これだけで事前モードに戻す
```

- コピーの前に点検し（JSON・必要な項目・data_mode・画像があるか）、だめなら latest.json を変えずに止めます
- 上書き前の latest.json は `output/latest_backup/` に残ります
- `--push` は latest.json とその記録の画像だけをコミットして push します。リモートの方が新しくて断られたら、`git pull` してからもう一度実行します（自動では pull しません）

## ライブモードの監視（watch_inbox.py）

会場で撮った動画が Googleドライブの `fish-demo/inbox` に届いたら、自動で処理して箱のQRの先（latest.json）に出します。

```
python src/watch_inbox.py                       # 監視を始める（Ctrl+C で止める）
python src/watch_inbox.py --no-push             # リハーサル：GitHub に上げずに latest.json まで
python src/watch_inbox.py --once <動画のパス>   # 1本だけ処理する（同期が来ないとき、USB で PC に移した動画など）
python src/watch_inbox.py --vessel V002         # 船ID（既定は config/demo.json の live_vessel_id。無ければ V001）
python src/watch_inbox.py --settle 20           # 同期が終わったとみなすまでの秒数（既定 10）
python src/watch_inbox.py --no-tally            # 会場の合計（tally.json）に足さない
python src/watch_inbox.py --no-landings         # 水揚げを探さない（今までどおり「その他」だけ）
py src/watch_inbox.py --no-place                # 声から水揚げした地区を探さない（地区はいつも船台帳）
```

**準備**：`.env` に inbox の場所を書きます（`.env.example` を参照）。

```
INBOX_DIR=G:\マイドライブ\fish-demo\inbox
```

**何をするか**
- 3秒ごとに inbox を見ます。起動したときにすでにある動画は処理しません。処理した動画は `output/watch_state.json` に残り、二度処理しません
- 新しい動画が届いたら、大きさが10秒変わらず、開けるようになるのを待ちます。そのあと `output/<動画名>/` に丸ごとコピーしてから処理します（G: はストリーミングのドライブで、大きさが先に見えて中身があとから降りてくることがあるため。コピーに失敗したら、待つところに戻って3回までやり直します）
- 処理は既存のスクリプトを順に呼びます：`run_step1.py` → `process_video.py --mode live` → `tally.py <記録ID>`（会場の合計に足す）→ `switch_mode.py live <記録ID> --push`（tally.json も一緒に push）。tally.py が失敗しても、ログに残して公開は続けます。水揚げだけの記録（「イワシ 30キロ」だけなど）は latest.json を変えず、`tally.py <記録ID> --push` で会場の合計だけを公開します。`--as-of`（鮮度時計が進む）・`--cooling`・確認（certify）は付けません。画面には「確認前」と出ます
- PC の画面に、段階（動画が届きました → 同期の完了を待っています → 動画を取り込んでいます → 声を文字にしています → 温度を読んでいます → 紹介文を作っています → 会場の合計に足しています → 公開しています → 完了）と、段階ごとの秒数・合計を出します。文字にした発話・見つかった締め・読めた温度・要確認は、分かったところですぐ出します
- 1本ずつ順番に処理します。inbox の動画は消したり動かしたりしません
- 子の出力は全部 `output/<動画名>/watch.log` に残ります

**リハーサル**
1. `python src/watch_inbox.py --no-push` で監視を始める
2. スマホで画面録画 → FolderSync で同期（手動同期でよい）
3. PC の画面で「完了」まで進むか、かかった秒数を見る。`python src/serve.py` を起動して `http://localhost:8000/record.html?id=latest` で確かめる
4. 終わったら `python src/switch_mode.py prepared` で事前モードに戻す。会場の合計も `python src/tally.py --reset` で空にする

**失敗したとき**
- どの段階で失敗したか・エラーの要点が出て、その動画はやめて監視を続けます。latest.json は変えません
  - 事前モードのままなら「戻す必要はありません」と出ます
  - 前のライブの記録を出しているときは、戻し方（`python src/switch_mode.py prepared --push`）が出ます
- 締めの言葉が無くても、魚の名前が聞き取れれば、締め方「その他」（要確認）として公開します。魚の名前も無い動画は公開しません（「ブリ、神経締め」のように言ってもう一度撮る）
- 失敗した動画は自動ではやり直しません（`watch_state.json` に「失敗」として残る）。直したら、出てきた `--once` のコマンドでやり直します
- push だけ失敗したときは、latest.json は書き換わっています。`git pull` してから `python src/switch_mode.py live <記録ID> --push`、または事前モードに戻します

## 本番用の事前の記録を作る

事前モードで見せる記録を、試し撮りの動画から作り直す手順です。冷えていく様子は今回のデモでは扱わないので、`--cooling` は付けません（`design/変更記録.md` 2026-12-04）。

1. 試し撮りの動画を処理する。`--as-of` は撮影の翌朝5時ごろ、`--emissivity` と `--distance` は撮影のときの値にする。まず `--estimate`、次に `--dry-run` で確かめてから本番を実行する
   ```
   python src/run_step1.py <動画のパス>
   python src/process_video.py <動画のパス> --vessel V001 --as-of 2026-12-11T05:00 --emissivity 0.96 --distance 0.3 --estimate
   python src/process_video.py <動画のパス> --vessel V001 --as-of 2026-12-11T05:00 --emissivity 0.96 --distance 0.3 --dry-run
   python src/process_video.py <動画のパス> --vessel V001 --as-of 2026-12-11T05:00 --emissivity 0.96 --distance 0.3
   ```
   （日付と値は例。最後に表示される新しい記録IDを控える）
2. 漁師と漁協の確認を付ける：`python src/certify.py <新しい記録ID>`
3. `config/demo.json` の `prepared_record_id` を新しい記録IDに替える
4. `python src/switch_mode.py prepared --push`。1分ほど待って、箱のQRで画面を確かめる（冷えていく様子の欄が出ないこと、上に「事前に処理したデータ」と出ること）

## 評価を Google フォームで受ける（gas/Code.gs）

記録の画面の「あんやと」「この船を指名したい」を Google フォームに送り、Apps Script でメールを出します。評価はすべて漁協役に届き、良い評価（あんやと・指名）は漁師役にも届きます。改善のヒントは漁協役にだけ届きます。

1. デモ用の Google アカウントで https://script.google.com を開き、「新しいプロジェクト」を作る。`gas/Code.gs` の中身を全部貼って保存する
2. 「プロジェクトの設定」（歯車）でタイムゾーンを「(GMT+09:00) 日本標準時」にする
3. エディタの上で関数 `setup` を選んで「実行」をクリックする。権限の確認が出たら、デモ用アカウントで許可する（「このアプリは確認されていません」→「詳細」→「（安全ではないページ）に移動」、すべて許可する）
   - フォーム「send鮮度 評価」と回答のスプレッドシートができ、送信のトリガーが入る
   - **前の名前（「Hero takes デモ 評価」）でフォームを作ってあるとき**：setup() の2回目では作り直されないので、手で直す
     1. 新しい `gas/Code.gs` を貼って保存する（次のメールから差出人の名前が「send鮮度」になる）
     2. Google フォームを開き、一番上の題名を「send鮮度 評価」に直す。ドライブ上のファイル名も同じにする
     3. 回答のスプレッドシートの名前を、ドライブで「send鮮度 評価（回答）」に変える
     4. フォームのURL・entry 番号は変わらないので、`docs/data/feedback_form.json` はそのままでよい
   - 「実行ログ」に formResponse のURL・各質問の entry 番号・`feedback_form.json` に貼る JSON が出る（2回目からは何も作らずログだけ出す）
4. 「プロジェクトの設定」→「スクリプト プロパティ」に次を入れる（メールアドレスはコードに書かない）
   - `COOP_EMAIL`：漁協役のメールアドレス
   - `FISHER_EMAIL_V001`：船 V001 の漁師役のメールアドレス（船ごとに `FISHER_EMAIL_<船ID>`）
   - 無ければメールは出さず、ログに残します
5. ログの JSON を `docs/data/feedback_form.json` に保存して push する（秘密ではない）。形は次のとおり
   ```json
   {
     "response_url": "https://docs.google.com/forms/d/e/…/formResponse",
     "view_url": "https://docs.google.com/forms/d/e/…/viewform",
     "entry": {"record_id": "entry.…", "viewer": "entry.…", "rating": "entry.…", "comment": "entry.…", "name": "entry.…"},
     "values": {"viewer": {"buyer": "仲卸", "shop": "お店"}, "rating": {"thanks": "あんやと", "nominate": "この船を指名したい"}}
   }
   ```
   ファイルが無い・空のときは、今までどおりの仮の動き（押すと「漁協に届きました」と出るだけ）になります
6. 確かめる：画面の「評価・声」で「あんやと」を押す → スプレッドシートに1行増え、漁協役と漁師役にメールが届く。「ひと言を書く」から「改善のヒント」を送る → 漁協役にだけ届く

- 送った後は同じ記録で同じボタンは押せません。会場のスマホを使い回すときは、アドレスの最後に `&reset=1` を付けて開くと、押した記録が消えます
- 一般の Google アカウントで送れるメールは1日約100通です。残りが10通未満になったら漁師役には送らず、漁協役にだけ送ります（実行ログに送った数と残りが出ます）
- 画面からはフォームに直接送るので、届いたかどうかは画面では分かりません（表示は「送りました」）。届いたかはスプレッドシートで確かめます

## 漁獲量ダッシュボード（Touch 用）

石川県の地図（地区ごとの量、金沢へ集まる流れ）のページです。見た目は `design/catch_mock.html`。

- `catch.html`：県の固定の数字だけ（今は「モック・仮の数字」）
- `catch_live.html?id=latest`：**会場で記録した魚（`records/tally.json`）だけ**で同じ地図を描く（県の仮の数字は使わない）。30秒ごとに読み直す
  - 記録がある地区だけ、代表の漁港から金沢へ線（太さはその地区の会場の合計キロで段階的に）。「地区ごと」は記録がある地区だけ円
  - 朱色の線と輪は、tally.json の一番新しい記録の地区（水揚げだけの動画でも、撮った人の地区が光る）。地区の名前の横に「最新」。tally.json が空なら線も円も出さない
  - 一番新しい記録の中身は、地図のすぐ上の朱色の帯に1行で出す（例：「● 最新の記録：輪島市 マイワシ 水揚げ 30キロ（12/11 01:05）十一月幸丸（仮）」）。記録が無いときは帯を出さない
  - 地区の名前は円の外側に出す
  - 魚種のボタンは会場で記録された魚種だけ
  - 「箱のQRの記録」の欄は `records/latest.json`（水揚げだけの記録はここには出ない）（`?id=<記録ID>` で `records/prepared/` の記録も読める）

ローカルで見るときは `python src/serve.py` を起動して、`http://localhost:8000/catch.html?v=N` と `http://localhost:8000/catch_live.html?id=latest&v=N` を開きます（N は画面の一番下の「send鮮度 画面 vN」）。

- 数字は `data/catch_mock.json`。直したら `python src/build_site_data.py` で `docs/data/` に書き出す
- 県の実データに差し替えるときは、同じ形の JSON を作って `data/catch_mock.json` を置き換え、`is_mock` を `false` にする（「モック・仮の数字」の札が消える）
- 水揚げした地区は、声で言った漁港・市町の名前から決める（下の「水揚げした地区」）。言わなければ船台帳 `data/vessels.json` の `district`（catch_mock.json の `district` と同じ書き方。合わない名前だと build_site_data.py が止まる）
- 戻し方は `design/ロールバック手順.md`

### 今日の会場で記録された魚（tally.py）

catch_live.html の「今日の会場で記録された魚」は `docs/records/tally.json` を30秒ごとに読み直します。ライブモードでは watch_inbox.py が自動で足して push します。

```
python src/tally.py --reset --push               # 本番の朝：会場の合計を空にして公開する
python src/tally.py R20261212-V001-03            # 手動で足す（USB で移した動画を --once で処理したときなどは自動で足される）
python src/tally.py R20261212-V001-03 --dry-run  # 書かずに、足すものを見る
python src/tally.py R20261212-V001-03 --push     # 足して、tally.json だけをコミットして push する
```

- 声の言い方：締める魚は「ブリ 3本 神経締め」（今までどおり）。締めない魚は「イワシ 30キロ」「アジ 20本」のように魚の名前と量だけ（締め方の言葉が無いものを「水揚げ」として記録する）
- 量の単位は「本」と「キロ」だけ（「匹」は「本」として数える）。それ以外の単位や量が無いものは要確認にして、合計には足さない
- 締めで本数を言わなかったものは「1本」として足す（画面は「1本（本数 要確認）」）
- 締めた魚を最後に言い直すと二重に数えるので、会場で「締めた魚は最後に言い直さない」と案内する
- キロは目安（「本」は `data/catch_mock.json` の species の `kg_per_piece` でキロにする。species に無い魚の「本」はキロに入れない）
- 同じ記録は二度足さない

### 水揚げした地区（声から）

「輪島 イワシ 30キロ」「七尾港でブリ 3本 神経締め」のように、魚の前後に漁港か市町の名前を言うと、その地区に記録します（記録の events・landings と tally.json の `district`、`district_source: "spoken"`）。言わなければ船台帳の地区（`"vessel"`。V001 は珠洲市）です。AI は使わず、`src/place_names.py` が名前を照らし合わせます。

```
py src/place_names.py "輪島 イワシ 30キロ" "七尾港でブリ3本 神経締め"   # 照らし合わせを試す
py src/process_video.py output\<動画名> --vessel V001 --no-place        # 声から探さない（いつも船台帳）
```

- 当たる名前：`data/catch_mock.json` の districts の地区名と代表の漁港名、「市」「町」「港」を省いた形（輪島市・輪島・輪島港、蛸島漁港・蛸島 など）。ひらがな・カタカナで書かれても読みで当たる（「わじま」「ナナオ」）
- 「能登」「加賀」だけでは当てない（能登町は「能登町」「小木」、加賀市は「加賀市」「橋立」）
- 地図に無い地名（「富山港」など）や、1つの文に地区が2つ → 船台帳の地区にして要確認
- record.html の表示は変わらない（漁港は船台帳の port のまま）

## QR を作る（make_qr.py）

```
py src/make_qr.py                              # 5種類を全部作る（見本の記録は R20261201-V001-01）
py src/make_qr.py --sample R20261201-V001-01   # 見本の箱のQR に使う記録IDを指定する
py src/make_qr.py --no-icon                    # 真ん中のイラスト無しで作る
```

`output/qr/` に PNG で作ります（コミットしない）。300dpi で印刷すると約5cm角です。QR には `?v=` を付けません（印刷し直さないため）。

| QR | 開く画面 | ファイル名 | 下の文字 | イラスト |
|---|---|---|---|---|
| 箱のQR（ライブ） | `record.html?id=latest` | `box_latest.png` | 箱のQR（ライブ） | 魚 |
| 箱のQR（見本） | `record.html?id=<記録ID>` | `box_sample_<記録ID>.png` | 箱のQR（見本） | 魚 |
| 船のQR | `vessel.html?id=<船ID>` | `vessel_<船ID>.png`（台帳の全部の船） | 船のQR V001 十一月幸丸（仮） | 船 |
| ダッシュボード（ライブ） | `catch_live.html?id=latest` | `dashboard_live.png` | ダッシュボード（ライブ） | 棒グラフ |
| ダッシュボード（見本） | `catch.html` | `dashboard_sample.png` | ダッシュボード（見本） | 棒グラフ |

- `--sample` の記録は `docs/records/prepared/<記録ID>.json` にあるもの。無ければ何も作らずに止まります
- 誤り訂正は H。真ん中に白い角丸の四角（QR の模様の幅の約2割）を敷いて、イラストを描きます（画像ファイルは使わず Pillow で描く）
- 作った QR は OpenCV（`opencv-python-headless`）で読み取って確かめます（そのままの大きさと 0.4倍に縮小したもの）。読めなければ、その QR だけイラストを 2割 → 1割5分 → 1割と小さくして作り直し、どの大きさで作ったかを表示します。1割でも読めなければイラスト無しで作り、警告を出します。OpenCV が無いときは確かめずに2割で作ります
- 箱のQR（ライブ）と船のQR の URL は前と同じです（誤り訂正を変えたので模様は変わりましたが、前に印刷したものもそのまま使えます）

### スマホで確かめる（印刷の前に）

1. `py src/make_qr.py` を実行し、全部「読み取り OK」になっているか見る（警告があればその QR は印刷しない）
2. `output/qr/` の PNG をパソコンの画面に出す（1枚ずつ開くか、並べて表示する）
3. Android（カメラアプリ、または Google レンズ）と iPhone（カメラアプリ）で1枚ずつ読み、上の表の「開く画面」が開くか確かめる。箱のQR（見本）は「事前に処理したデータ」、箱のQR（ライブ）は latest.json の記録が出る
4. 印刷したら、紙でも同じように読む（会場の明るさ・少し離れた距離でも）
5. 読めないものがあれば、イラストを小さくして作り直す（`make_qr.py` の `ICON_RATIOS` の最初の値を 0.15 などにする）か、`--no-icon` で作る
