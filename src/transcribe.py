"""処理の流れ 2：音声を文字起こしし、発話ごとの開始・終了の秒数と文字を残す。

faster-whisper をパソコン上で動かす（APIキー不要。初回だけモデルをダウンロードする。small で約 0.5GB）。

使い方:
    python src/transcribe.py output/<動画名>                  # extract.py の出力フォルダを渡す
    python src/transcribe.py output/<動画名> --model medium   # 精度が足りないとき

出力: output/<動画名>/transcript.json
    segments[]: 発話ごとの {id, start, end, text, words[]}。秒数は動画の先頭から
    words[]:    単語（ことばの切れ目）ごとの {start, end, word}。締めの言葉の秒数を細かく出すのに使う
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from image_sources.base import JST  # noqa: E402

DEFAULT_MODEL = "small"

# 締めの場面で出てくる言葉を Whisper に先に見せておくと、漢字の当て方がそろいやすい
# （方言・言い間違いはここでは直さない。detect_events.py で表記ゆれとして吸収する）
HINT = "記録開始。ブリ、神経締め。マダイ、血抜き。アジ、活け締め。氷水に入れる。終わり。"


def load_wav(path: Path):
    """extract.py が作った wav（16kHz・モノラル・16bit）を読む。
    faster-whisper の読み込み（av）は版によって動かないことがあるため、こちらで読んで渡す"""
    import wave

    import numpy as np
    with wave.open(str(path), "rb") as w:
        if w.getframerate() != 16000 or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise SystemExit(f"{path} が 16kHz・モノラル・16bit ではありません（extract.py で取り出し直す）")
        data = w.readframes(w.getnframes())
    return np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0


def transcribe(out_dir: Path, model_name: str = DEFAULT_MODEL, vad: bool = True) -> Path:
    audio = out_dir / "audio.wav"
    if not audio.exists():
        raise SystemExit(f"音声がありません: {audio}（先に extract.py を実行。動画に音声が無い可能性もある）")
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise SystemExit("faster-whisper が入っていません（pip install -r requirements.txt）")

    print(f"  モデル {model_name} を読み込みます（初回はダウンロードに数分かかります）")
    t0 = time.time()
    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    segments, info = model.transcribe(
        load_wav(audio),
        language="ja",
        initial_prompt=HINT,
        word_timestamps=True,
        vad_filter=vad,          # 無音や雑音だけの部分を飛ばす（無音から文字をでっち上げるのを防ぐ）
        condition_on_previous_text=False,  # 前の発話につられて同じ言葉を繰り返すのを防ぐ
    )
    out_segments = []
    for s in segments:  # ここで実際に文字起こしが進む
        text = s.text.strip()
        print(f"    {s.start:7.1f}〜{s.end:7.1f} 秒  {text}")
        out_segments.append({
            "id": len(out_segments),
            "start": round(s.start, 2),
            "end": round(s.end, 2),
            "text": text,
            "avg_logprob": round(s.avg_logprob, 3),    # 低いほど自信がない（-1 より下は要注意）
            "no_speech_prob": round(s.no_speech_prob, 3),
            "words": [{"start": round(w.start, 2), "end": round(w.end, 2), "word": w.word}
                      for w in (s.words or [])],
        })

    result = {
        "audio": "audio.wav",
        "model": model_name,
        "language": "ja",
        "duration_s": round(info.duration, 2),
        "vad_filter": vad,
        "elapsed_s": round(time.time() - t0, 1),
        "transcribed_at": datetime.now(JST).isoformat(timespec="seconds"),
        "segments": out_segments,
    }
    path = out_dir / "transcript.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"  発話 {len(out_segments)} 件（{result['elapsed_s']} 秒かかりました）")
    return path


def main() -> None:
    ap = argparse.ArgumentParser(description="音声を文字起こしする（faster-whisper）")
    ap.add_argument("out_dir", help="extract.py の出力フォルダ（output/<動画名>）")
    ap.add_argument("--model", default=DEFAULT_MODEL, help="Whisper のモデル（small / medium / large-v3。既定 small）")
    ap.add_argument("--no-vad", action="store_true", help="無音の部分を飛ばさない（発話が抜けるときに試す）")
    args = ap.parse_args()
    path = transcribe(Path(args.out_dir), args.model, vad=not args.no_vad)
    print(f"書き出し: {path}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
