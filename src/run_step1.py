"""処理の流れ 1〜3 を通しで実行する：動画 → 音声とコマ → 文字起こし → 締めの発話の一覧。

使い方:
    python src/run_step1.py <動画のパス>
    python src/run_step1.py <動画のパス> --model medium     # 文字起こしの精度が足りないとき
    python src/run_step1.py <動画のパス> --skip-transcribe  # 文字起こしをやり直さず、探し直すだけ

出力: output/<動画名>/ に video.json・audio.wav・frames/・transcript.json・events.json
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from detect_events import detect  # noqa: E402
from extract import extract, out_dir_for  # noqa: E402
from transcribe import DEFAULT_MODEL, transcribe  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description="動画から締めの発話と秒数の一覧を作る（処理の流れ 1〜3）")
    ap.add_argument("video", help="動画のパス（mp4 / mov）")
    ap.add_argument("--model", default=DEFAULT_MODEL, help="Whisper のモデル（small / medium / large-v3。既定 small）")
    ap.add_argument("--interval", type=float, default=1.0, help="コマを取り出す間隔（秒。既定 1）")
    ap.add_argument("--window", type=float, default=3.0, help="締めの発話の前後何秒のコマを渡すか（既定 3）")
    ap.add_argument("--no-vad", action="store_true", help="無音の部分を飛ばさない（発話が抜けるときに試す）")
    ap.add_argument("--skip-transcribe", action="store_true", help="取り出しと文字起こしは前の結果を使う")
    args = ap.parse_args()

    video = Path(args.video)
    t0 = time.time()
    if args.skip_transcribe:
        out = out_dir_for(video)
    else:
        print("1. 音声とコマを取り出す")
        out = extract(video, args.interval)
        print("2. 文字起こし")
        transcribe(out, args.model, vad=not args.no_vad)
    print("3. 締めの発話を探す")
    path = detect(out, args.window)
    print(f"\n書き出し: {path}（{time.time() - t0:.0f} 秒）")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
