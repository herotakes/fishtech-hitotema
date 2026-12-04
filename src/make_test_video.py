"""動作確認用の短い動画を作る（試し撮りの動画が無いとき用。Windows のみ）。

Windows の日本語の読み上げ音声（Microsoft Haruka）で締めの発話を作り、
samples/thermal/ のサーモ画像を背景にして MP4 にする（13秒から2枚目の画像に替える）。発話の秒数が決まっているので、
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

# 2枚目のサンプル画像に替える秒数（「血抜き」の少し前）
SWITCH_AT = 13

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
    images = sorted((ROOT / "samples" / "thermal").glob("*/*.png"))
    ffmpeg = find_tool("ffmpeg")
    # 秒数が分かるように、画面の下の中央に動画内の時刻を出す（左上の温度のパネルに重ならないように）
    stamp = (r"drawtext=fontfile='C\:/Windows/Fonts/arial.ttf':text='%{pts\:hms}'"
             ":x=(w-tw)/2:y=h-th-8:fontsize=36:fontcolor=white:box=1:boxcolor=black")
    if len(images) >= 2:  # 1枚目を背景にし、SWITCH_AT 秒から2枚目に替える（締めごとに温度の表示が変わるように）
        inputs = ["-loop", "1", "-framerate", "25", "-i", str(images[0]),
                  "-loop", "1", "-framerate", "25", "-i", str(images[1]), "-i", str(wav)]
        vf = f"[0][1]overlay=enable='gte(t,{SWITCH_AT})',scale=720:-2,{stamp}[v]"
        audio = "2:a"
    elif images:
        inputs = ["-loop", "1", "-framerate", "25", "-i", str(images[0]), "-i", str(wav)]
        vf, audio = f"[0]scale=720:-2,{stamp}[v]", "1:a"
    else:  # 画像が無ければテスト用の模様
        inputs = ["-f", "lavfi", "-i", "testsrc=size=720x1280:rate=25", "-i", str(wav)]
        vf, audio = f"[0]{stamp}[v]", "1:a"
    run([ffmpeg, "-y", "-v", "error", *inputs, "-filter_complex", vf, "-map", "[v]", "-map", audio,
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(VIDEO)])
    print(f"書き出し: {VIDEO}")
    print(f"次に: python src/run_step1.py {VIDEO.relative_to(ROOT)}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
