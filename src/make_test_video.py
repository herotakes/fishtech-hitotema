"""動作確認用の短い動画を作る（試し撮りの動画が無いとき用。Windows のみ）。

Windows の日本語の読み上げ音声（Microsoft Haruka）で締めの発話を作り、
samples/thermal/ のサーモ画像を背景にして MP4 にする。発話の秒数が決まっているので、
events.json の秒数が合っているかを確かめられる。

使い方:
    python src/make_test_video.py
    python src/run_step1.py output/test_video/Screen_Recording_20261201-063000.mp4
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from extract import find_tool, run  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "output" / "test_video"
# ファイル名の日時が録画開始の時刻になる（Android の画面録画のファイル名に似せる）
VIDEO = OUT / "Screen_Recording_20261201-063000.mp4"

# (発話の前の無音の秒数, 発話)。発話の始まりはおよそ 2, 8, 14, 20, 26 秒
SCRIPT = [
    (2.0, "テスト丸、記録開始。"),
    (3.0, "ブリ3本、神経締め。"),
    (3.5, "マダイ1本、血抜き。"),
    (3.5, "アジ5本、活け締め。"),
    (3.5, "終わり。"),
]


def make_speech(wav: Path) -> None:
    ssml_parts = []
    for pause, text in SCRIPT:
        ssml_parts.append(f'<break time="{int(pause * 1000)}ms"/>{text}')
    ssml = ('<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="ja-JP">'
            + "".join(ssml_parts) + '<break time="2000ms"/></speak>')
    ssml_path = OUT / "speech.ssml"
    ssml_path.write_text(ssml, encoding="utf-8")
    ps = (
        "Add-Type -AssemblyName System.Speech;"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
        "$v = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -eq 'ja-JP' } | Select-Object -First 1;"
        "if (-not $v) { Write-Error '日本語の読み上げ音声がありません'; exit 1 };"
        "$s.SelectVoice($v.VoiceInfo.Name);"
        f"$s.SetOutputToWaveFile('{wav}');"
        f"$s.SpeakSsml([IO.File]::ReadAllText('{ssml_path}', [Text.Encoding]::UTF8));"
        "$s.Dispose()"
    )
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode != 0 or not wav.exists():
        raise SystemExit(f"読み上げ音声を作れませんでした（Windows の日本語音声が必要です）:\n{r.stderr}")


def main() -> None:
    if sys.platform != "win32":
        raise SystemExit("このスクリプトは Windows の読み上げ音声を使うため、Windows でだけ動きます")
    OUT.mkdir(parents=True, exist_ok=True)
    wav = OUT / "speech.wav"
    make_speech(wav)
    image = next((ROOT / "samples" / "thermal").glob("*/*.png"), None)
    ffmpeg = find_tool("ffmpeg")
    if image:  # サーモ画像を背景にする
        video_in = ["-loop", "1", "-framerate", "25", "-i", str(image)]
    else:  # 画像が無ければテスト用の模様
        video_in = ["-f", "lavfi", "-i", "testsrc=size=720x1280:rate=25"]
    run([ffmpeg, "-y", "-v", "error", *video_in, "-i", str(wav),
         # 秒数が分かるように、画面に動画内の時刻を出す
         "-vf", "scale=720:-2,drawtext=fontfile='C\\:/Windows/Fonts/arial.ttf':text='%{pts\\:hms}'"
                ":x=20:y=20:fontsize=48:fontcolor=white:box=1:boxcolor=black",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(VIDEO)])
    print(f"書き出し: {VIDEO}")
    print(f"次に: python src/run_step1.py {VIDEO.relative_to(ROOT)}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
